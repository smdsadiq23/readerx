# apps/readerx/readerx/parsers/item.py
import json, re
from datetime import datetime
from typing import List, Dict, Optional, Any, Tuple
from collections import defaultdict

from readerx.parsers.base import BaseParser

# ---- Frappe-safe logging (minimal) ----
try:
    import frappe
except Exception:
    frappe = None


def _elog(title: str, payload: Any):
    """Minimal safe logger to Frappe Error Log."""
    if not frappe:
        return
    try:
        msg = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    except Exception:
        msg = str(payload)
    try:
        frappe.log_error(title=title, message=str(msg)[:100000])
    except Exception:
        try:
            frappe.get_doc({
                "doctype": "Error Log",
                "method": title,
                "error": str(msg)[:100000],
            }).insert(ignore_permissions=True)
        except Exception:
            try:
                frappe.db.rollback()
            except Exception:
                pass


# ---- tiny utils ----
def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in {"1", "true", "yes", "y"}


def _as_list(v: Any) -> List[str]:
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x) for x in v]
    if isinstance(v, str):
        try:
            j = json.loads(v)
            if isinstance(j, list):
                return [str(x) for x in j]
        except Exception:
            pass
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(v)]


def _get(h: Dict[str, Any], key: str, default=None):
    """dot-access with a fallback on nested dicts"""
    if key in h:
        return h[key]
    if "." in key:
        parts = key.split(".")
        cur = h
        ok = True
        for p in parts:
            if not isinstance(cur, dict) or p not in cur:
                ok = False
                break
            cur = cur[p]
        if ok:
            return cur
        grp, leaf = key.split(".", 1)
        grp_val = h.get(grp)
        if isinstance(grp_val, dict) and leaf in grp_val:
            return grp_val[leaf]
    return default


def _get_list(h: Dict[str, Any], key: str) -> List[str]:
    return _as_list(_get(h, key, None))


def _norm_date(s: Optional[str], in_fmt: str, out_fmt: str) -> Optional[str]:
    if not s:
        return None
    try:
        return datetime.strptime(s.strip(), in_fmt).strftime(out_fmt)
    except Exception:
        return s.strip()


def _safe_compile(pat: Optional[str], flags=0, label: str = "") -> Optional[re.Pattern]:
    """Compile DB regexes safely (handles HTML entities), log on failure."""
    if not pat:
        return None
    # convert common HTML escapes (Frappe WYSIWYG)
    pat_unesc = (
        pat.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
           .replace("&#60;", "<").replace("&#62;", ">")
    )
    try:
        return re.compile(pat_unesc, flags)
    except re.error as e:
        _elog("ReaderX Item Parser: bad regex", {"label": label, "pattern": pat, "unescaped": pat_unesc, "error": str(e)})
        return None


def _merge_wrapped_lines(lines: List[str], need_nums: int, num_token: str, lookahead: int = 2) -> List[str]:
    if need_nums <= 0:
        return lines
    NUM_RX = re.compile(rf"({num_token})")
    out = []
    i = 0
    N = len(lines)
    while i < N:
        cur = lines[i]
        cur_nums = len(list(NUM_RX.finditer(cur)))
        if cur_nums >= need_nums:
            out.append(cur)
            i += 1
            continue
        merged = cur
        consumed = 0
        for k in range(1, lookahead + 1):
            if i + k >= N:
                break
            candidate = merged + " " + lines[i + k]
            cand_nums = len(list(NUM_RX.finditer(candidate)))
            merged = candidate
            if cand_nums >= need_nums:
                consumed = k
                break
        out.append(merged)
        i += consumed + 1
    return out


def _sizes_from_header_block(lines: List[str], header_key: str = "Color/Size", total_key: str = "Total") -> List[str]:
    H = header_key.lower()
    T = total_key.lower()
    for i, ln in enumerate(lines):
        s = (ln or "").strip()
        low = s.lower()
        if H in low:
            try:
                hpos = low.index(H) + len(H)
            except ValueError:
                hpos = 0
            same = re.sub(r"\[[^\]]*\]", "", s[hpos:]).strip()
            same_low = same.lower()
            if T in same_low:
                same = same[: same_low.index(T)].strip()
            toks = [t for t in same.split() if t]
            if 2 <= len(toks) <= 16:
                return toks
            if i + 1 < len(lines):
                nxt = (lines[i + 1] or "").strip()
                nxt = re.sub(r"\[[^\]]*\]", "", nxt)
                nxt_low = nxt.lower()
                if T in nxt_low:
                    nxt = nxt[: nxt_low.index(T)].strip()
                toks2 = [t for t in nxt.split() if t]
                if 2 <= len(toks2) <= 16:
                    return toks2
    return []


def _apply_cleanups(text: str, patterns: List[str]) -> str:
    out = text or ""
    for pat in patterns or []:
        try:
            out = re.sub(pat, "", out, flags=re.I).strip()
        except re.error:
            pass
    return out


def _extract_group(m: re.Match, desired: str, group_map: Dict[str, str]) -> str:
    """
    Extract a named group from regex match with optional alias map.
    desired: logical name ('style' or 'color').
    group_map: e.g. {'style': 'sty', 'color': 'color'}
    """
    gname = group_map.get(desired, desired)
    try:
        return (m.group(gname) or "").strip()
    except IndexError:
        return ""


def _color_from_rowid(rowid: str, hints: Dict[str, Any], default_rowid: str) -> str:
    # 1) try explicit extractors (must expose (?P<color>...))
    for pat in _get_list(hints, "color.extract_regex"):
        rx = _safe_compile(pat, re.I, "color.extract_regex")
        m = rx.search(rowid) if rx else None
        if m and ("color" in m.groupdict()):
            c = (m.group("color") or "").strip()
            if c:
                return c
    # 2) configured trailing fallback
    trailing_pat = _get(hints, "color.trailing_alpha_regex",
                        r"(?P<color>[A-Za-z][A-Za-z\s/\-()]{1,})$")
    rx2 = _safe_compile(trailing_pat, re.I, "color.trailing_alpha_regex")
    m2 = rx2.search(rowid) if rx2 else None
    if m2 and ("color" in m2.groupdict()):
        c2 = (m2.group("color") or "").strip()
        if c2:
            return c2
    # 3) default: entire rowid
    return default_rowid.strip()


def _gender_from_style(style: str, hints: Dict[str, Any]) -> str:
    # Configurable: capture (?P<gender>...) from style
    rx = _get(hints, "style.gender_regex")
    if isinstance(rx, str) and rx.strip():
        R = _safe_compile(rx, re.I, "style.gender_regex")
        if R:
            m = R.search(style or "")
            if m and "gender" in m.groupdict():
                return (m.group("gender") or "").strip()
    # soft fallback (override with regex in config if needed)
    s = (style or "").lower()
    if any(k in s for k in ["boys", "men", "gents"]):
        return "Male"
    if any(k in s for k in ["girls", "women", "ladies"]):
        return "Female"
    return ""


def _sanitize_code(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9\-]+", "", s or "")


class ItemParser(BaseParser):
    """Build one Item per color, collapsing sizes"""
    key = "item"

    def parse(self, pdf_path: str, cfg: dict) -> dict:
        try:
            hints: Dict[str, Any] = cfg.get("column_hints_json") or {}
            header_rx: Dict[str, str] = cfg.get("header_regex_json") or {}

            # --- Configurable meta keys (so we don't hardcode)
            meta_keys = {
                "order_no": _get(hints, "meta_keys.order_no", "order_no"),
                "customer": _get(hints, "meta_keys.customer", "customer"),
                "style": _get(hints, "meta_keys.style", "style"),
                "garment_item": _get(hints, "meta_keys.garment_item", "garment_item"),
            }

            # --- Configurable output keys (single place)
            out_keys = _get(hints, "output_keys", {}) or {}
            k_item_code   = _get(out_keys, "item_code", "item_code")
            k_item_name   = _get(out_keys, "item_name", "item_name")
            # k_item_group  = _get(out_keys, "item_group", "item_group")
            # k_stock_uom   = _get(out_keys, "stock_uom", "stock_uom")
            k_style       = _get(out_keys, "style", "style_master")
            k_color_name  = _get(out_keys, "color_name", "colour_name")
            k_color_code  = _get(out_keys, "color_code", "colour_code")
            k_brand       = _get(out_keys, "brand", "brand")
            k_gender      = _get(out_keys, "gender", "gender")
            # k_season      = _get(out_keys, "season", "season")
            # k_construction= _get(out_keys, "construction_type", "construction_type")
            # k_size_filter = _get(out_keys, "size_filter", "size_filter")
            # k_size_std    = _get(out_keys, "size_standard", "size_standard")
            # k_material    = _get(out_keys, "material_composition", "material_composition")
            # context keys (handy for mapping later)
            k_order_no    = _get(out_keys, "order_no", "order_no")
            k_customer    = _get(out_keys, "customer", "customer")
            k_total_qty   = _get(out_keys, "total_qty_from_so", "total_qty_from_so")

            # --- Item default values (configurable)
            item_code_fmt = _get(hints, "item.item_code_format", "FG-{style}-{color}")
            # default_item_group = _get(hints, "item.item_group", "Finished Goods")
            # default_stock_uom  = _get(hints, "item.stock_uom", "Nos")
            # default_season     = _get(hints, "item.season", "WA")
            # default_construction = _get(hints, "item.construction_type", "Cut to Pack")
            # default_size_filter  = _get(hints, "item.size_filter", "Apparel")
            # default_size_std     = _get(hints, "item.size_standard", "Asia")
            # default_material     = _get(hints, "item.material_composition", "100% Cotton")

            # --- Dates
            in_fmt  = _get(hints, "input_date_format", "%d/%m/%Y")
            out_fmt = _get(hints, "output_date_format", "%Y-%m-%d")

            # --- Row-split & tokens
            row_split_pat = _get(hints, "regex.row_split") or (_get(hints, "regex", {}) or {}).get("row_split")
            SPLIT = _safe_compile(row_split_pat, re.I, "regex.row_split")
            must_match_split = _truthy(_get(hints, "rowid.must_match_split", "0"))
            # optional group-name aliasing: {'style':'sty','color':'color'}
            group_map = _get(hints, "regex.row_split_groups", {}) or {}
            if isinstance(group_map, str):
                try:
                    group_map = json.loads(group_map)
                except Exception:
                    group_map = {}

            NUM = _get(hints, "number_token_regex", r"\d+(?:,\d{3})*(?:\.\d+)?")
            has_total = _truthy(_get(hints, "row_total.has_total", "1"))
            tol = None
            if _get(hints, "row_total.tolerance") is not None:
                try:
                    tol = float(_get(hints, "row_total.tolerance"))
                except Exception:
                    tol = None

            ignored_tokens = [t.lower() for t in _get_list(hints, "ignored_labels")]

            # --- Extract text
            import pdfplumber
            texts: List[str] = []
            with pdfplumber.open(pdf_path) as pdf:
                for p in pdf.pages:
                    texts.append(p.extract_text() or "")
            full_text = "\n".join(texts)
            lines_all = [(ln or "").strip() for ln in full_text.splitlines()]
            nonempty = [ln for ln in lines_all if ln]

            # --- Meta (normalize date-like keys)
            meta: Dict[str, Optional[str]] = {}
            for k, pat in (header_rx or {}).items():
                RX = _safe_compile(pat, re.I, f"header_regex.{k}")
                m = RX.search(full_text) if RX else None
                if not m:
                    meta[k] = None
                else:
                    val = m.group(1) if m.lastindex else m.group(0)
                    meta[k] = (_norm_date(val, in_fmt, out_fmt)
                               if k in {"transaction_date", "posting_date", "delivery_date", "shipment_date"}
                               else val.strip())
                    
            # --- Clean up garment_item if needed
            garment_cleanup_patterns = _get_list(hints, "garment_item.cleanup_patterns")
            if garment_cleanup_patterns and "garment_item" in meta and meta["garment_item"]:
                meta["garment_item"] = _apply_cleanups(meta["garment_item"], garment_cleanup_patterns)                    

            # --- sizes detection
            size_labels_cfg = _get_list(hints, "text_fallback.size_labels")
            if size_labels_cfg:
                size_labels = size_labels_cfg
            else:
                header_key = str(_get(hints, "text_fallback.header_match", "Color/Size"))
                total_key = str(_get(hints, "text_fallback.total_key", "Total"))
                size_labels = _sizes_from_header_block(nonempty, header_key, total_key)

            # --- filter lines AFTER detecting header
            if ignored_tokens:
                data_lines = [s for s in nonempty if not any(tok in s.lower() for tok in ignored_tokens)]
            else:
                data_lines = nonempty

            # --- sizes count
            try:
                min_sizes = int(_get(hints, "text_fallback.min_sizes", 3))
            except Exception:
                min_sizes = 3
            try:
                max_sizes = int(_get(hints, "text_fallback.max_sizes", 8))
            except Exception:
                max_sizes = 8
            if max_sizes < min_sizes:
                max_sizes = min_sizes
            try:
                n_sizes = int(_get(hints, "text_fallback.n_sizes", 0))
            except Exception:
                n_sizes = 0
            if size_labels and not n_sizes:
                n_sizes = len(size_labels)
            if not n_sizes:
                num_rx = re.compile(rf"({NUM})")
                for s in data_lines:
                    nums = list(num_rx.finditer(s))
                    if not nums:
                        continue
                    for guess in range(max_sizes, min_sizes - 1, -1):
                        need = guess + (1 if has_total else 0)
                        if len(nums) >= need:
                            n_sizes = guess
                            break
                    if n_sizes:
                        break

            # --- merge wrapped
            join_wrapped = _truthy(_get(hints, "text_fallback.join_wrapped_lines", "1"))
            try:
                lookahead = int(_get(hints, "text_fallback.wrap_merge_window", 2))
            except Exception:
                lookahead = 2
            need_numbers = n_sizes + (1 if has_total else 0)
            if join_wrapped and n_sizes:
                data_lines = _merge_wrapped_lines(data_lines, need_numbers, NUM, lookahead)

            # --- Build per-line regex or lastN fallback
            line_rx_str = _get(hints, "text_fallback.line_regex")
            if isinstance(line_rx_str, str) and line_rx_str.strip():
                # normalize embedded number patterns with NUM
                for v in [
                    r"\d{1,3}(?:,\d{3})*", r"\\d{1,3}(?:,\\d{3})*",
                    r"\d{1,3}(?:,\d{3})*(?:\.\d+)?", r"\\d{1,3}(?:,\\d{3})*(?:\.\\d+)?",
                ]:
                    if v in line_rx_str:
                        line_rx_str = line_rx_str.replace(v, NUM)
                LINE_RX = _safe_compile(line_rx_str, re.I, "text_fallback.line_regex")
            else:
                LINE_RX = None
                if n_sizes > 0:
                    parts = [rf"^(?P<rowid>\D.*?\S)"]
                    for i in range(1, n_sizes + 1):
                        parts.append(rf"\s+(?P<q{i}>{NUM})")
                    if has_total:
                        parts.append(rf"\s+(?P<tot>{NUM})")
                    parts.append(rf"\s*$")
                    LINE_RX = _safe_compile("".join(parts), re.I, "auto.line_regex")

            # --- PARSE and group by color ---
            color_sum = defaultdict(float)

            def _consume_line(rowid: str, qtys: List[float]):
                rid = _apply_cleanups(rowid, _get_list(hints, "rowid.cleanup_patterns"))

                # Must match split when required
                if must_match_split and (not SPLIT):
                    return

                style_text, colorish = "", rid
                if SPLIT:
                    m = SPLIT.match(rid)
                    if m:
                        style_text = _extract_group(m, "style", group_map)
                        colorish   = _extract_group(m, "color", group_map)
                    elif must_match_split:
                        return

                colorish = _apply_cleanups(colorish, _get_list(hints, "color.cleanup_patterns"))
                color_name = _color_from_rowid(colorish or rid, hints, default_rowid=rid)

                total = sum(q for q in qtys if (q is not None and q > 0))
                if total > 0:
                    color_sum[(color_name, style_text)] += total

            # A) regex path
            if LINE_RX and n_sizes:
                for s in data_lines:
                    m = LINE_RX.match(s)
                    if not m:
                        continue
                    gd = m.groupdict()
                    rowid = (gd.get("rowid") or "").strip()

                    # quantities
                    qtys: List[float] = []
                    ok = False
                    for i in range(1, n_sizes + 1):
                        token = gd.get(f"q{i}", "")
                        if not token:
                            qtys.append(0.0)
                            continue
                        try:
                            qtys.append(float(token.replace(",", "")))
                        except Exception:
                            qtys.append(0.0)
                        if qtys[-1] > 0:
                            ok = True
                    if not ok:
                        continue

                    if has_total and "tot" in gd and gd["tot"] is not None and tol is not None:
                        try:
                            tot = float((gd["tot"] or "").replace(",", ""))
                        except Exception:
                            tot = None
                        if tot is not None and abs(sum(qtys) - tot) > tol:
                            continue

                    _consume_line(rowid, qtys)

            # B) lastN fallback
            if not color_sum and n_sizes:
                num_rx = _safe_compile(rf"({NUM})", 0, "tokenized.NUM") or re.compile(r"$^")
                for s in data_lines:
                    its = list(num_rx.finditer(s))
                    need = n_sizes + (1 if has_total else 0)
                    if len(its) < need:
                        continue
                    size_tokens = its[-need:-(1 if has_total else 0)] if has_total else its[-need:]
                    total_tok = its[-1] if has_total else None

                    try:
                        sizes = [float(m.group(1).replace(",", "")) for m in size_tokens]
                        total = float(total_tok.group(1).replace(",", "")) if total_tok else None
                    except Exception:
                        continue

                    if sum(sizes) <= 0:
                        continue
                    if has_total and tol is not None and total is not None and abs(sum(sizes) - total) > tol:
                        continue

                    first_size_start = size_tokens[0].start()
                    rowid = s[:first_size_start].rstrip()
                    _consume_line(rowid, sizes)

            # --- Build Item rows (one per color) ---
            rows: List[Dict[str, Any]] = []

            order_no = (meta.get(meta_keys["order_no"]) or "").strip()
            customer = (meta.get(meta_keys["customer"]) or "").strip()
            garment_item = (meta.get(meta_keys["garment_item"]) or meta.get("item") or "").strip()
            header_style = (meta.get(meta_keys["style"]) or "").strip()

            preview = []
            for (color_name, style_text), total_qty in color_sum.items():
                style_master = (style_text or header_style or "").strip()
                # gender from both header and row style, configurable
                gender_source = " ".join([header_style, style_master]).strip()
                gender = _gender_from_style(gender_source, hints)

                # optional color short code
                color_code = None
                # color.code_map / color.code_extract supported via _color_code-style logic:
                cmap = _get(hints, "color.code_map")
                if isinstance(cmap, str):
                    try:
                        cmap = json.loads(cmap)
                    except Exception:
                        cmap = None
                if isinstance(cmap, dict):
                    color_code = cmap.get(color_name) or cmap.get(color_name.upper())
                if not color_code:
                    cpat = _get(hints, "color.code_extract")
                    if isinstance(cpat, str) and cpat.strip():
                        R = _safe_compile(cpat, 0, "color.code_extract")
                        if R:
                            mm = R.search(color_name)
                            if mm:
                                color_code = (mm.group("code") if "code" in mm.groupdict() else mm.group(0)) or ""
                                color_code = color_code.strip()
                if not color_code:
                    # initials fallback
                    words = re.findall(r"[A-Za-z0-9]+", color_name.upper())
                    color_code = "".join(w[0] for w in words)[:6]

                # item_code from format
                try:
                    code_raw = item_code_fmt.format(
                        order_no=order_no or "",
                        color=color_name.replace(" ", ""),
                        color_code=color_code,
                        customer=customer.replace(" ", ""),
                        style=style_master.replace(" ", "")
                    )
                except Exception:
                    code_raw = f"FG-{style_master.replace(' ', '')}-{color_name.replace(' ', '')}"
                code = _sanitize_code(code_raw)

                row = {
                    k_item_code: code,
                    k_item_name: (garment_item or style_master or code),
                    # k_item_group: default_item_group,
                    # k_stock_uom: default_stock_uom,
                    k_style: style_master,
                    k_color_name: color_name,
                    k_color_code: color_code,
                    k_brand: customer,
                    k_gender: gender,
                    # k_season: default_season,
                    # k_construction: default_construction,
                    # k_size_filter: default_size_filter,
                    # k_size_std: default_size_std,
                    # k_material: default_material,
                    # context for downstream mapping:
                    k_order_no: order_no,
                    k_customer: customer,
                    k_total_qty: total_qty,
                }

                rows.append(row)
                if len(preview) < 5:
                    preview.append({k: row[k] for k in [k_item_code, k_style, k_color_name, k_color_code, k_gender] if k in row})

            _elog("ReaderX Item Parser: summary", {
                "rows_built": len(rows),
                "order_no": order_no,
                "customer": customer,
                "n_sizes": int(_get(hints, "text_fallback.n_sizes", 0) or 0),
                "size_labels": size_labels,
                "output_keys": out_keys,
                "meta_keys": meta_keys,
                "regex_row_split_groups": group_map,
                "rows_preview": preview,
            })

            return {"meta": meta, "rows": rows}

        except Exception:
            if frappe and hasattr(frappe, "get_traceback"):
                _elog("ReaderX Item Parser Crash", frappe.get_traceback())
            else:
                _elog("ReaderX Item Parser Crash", "Unhandled exception")
            raise
