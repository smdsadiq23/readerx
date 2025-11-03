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
            # Fallback direct doc insert if log_error signature differs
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


def _color_from_rowid(rowid: str, hints: Dict[str, Any], default_rowid: str) -> str:
    # 1) try explicit extractors (must expose (?P<color>...))
    for pat in _get_list(hints, "color.extract_regex"):
        try:
            m = re.search(pat, rowid, flags=re.I)
        except re.error:
            m = None
        if m and ("color" in m.groupdict()):
            c = (m.group("color") or "").strip()
            if c:
                return c
    # 2) configured trailing fallback
    trailing_pat = _get(hints, "color.trailing_alpha_regex",
                        r"(?P<color>[A-Za-z][A-Za-z\s/\-()]{1,})$")
    try:
        m2 = re.search(trailing_pat, rowid, flags=re.I)
    except re.error:
        m2 = None
    if m2 and ("color" in m2.groupdict()):
        c2 = (m2.group("color") or "").strip()
        if c2:
            return c2
    # 3) default: entire rowid
    return default_rowid.strip()


def _style_from_rowid(rowid: str, split_rx: Optional[re.Pattern]) -> Tuple[str, str]:
    """return (style, colorish_text) using row split regex if present"""
    style, colorish = "", rowid
    if split_rx:
        m = split_rx.match(rowid)
        if m:
            style = (m.group("style") or "").strip()
            colorish = (m.group("color") or "").strip()
    return style, colorish


def _gender_from_style(style: str, hints: Dict[str, Any]) -> str:
    # Configurable: capture (?P<gender>...) from style
    rx = _get(hints, "style.gender_regex")
    if isinstance(rx, str) and rx.strip():
        try:
            m = re.search(rx, style or "", flags=re.I)
            if m and "gender" in m.groupdict():
                return (m.group("gender") or "").strip()
        except re.error:
            pass
    # soft fallback (kept generic; override with regex in config)
    s = (style or "").lower()
    if any(k in s for k in ["boys", "men", "gents"]):
        return "Male"
    if any(k in s for k in ["girls", "women", "ladies"]):
        return "Female"
    return ""


def _color_code(color_name: str, hints: Dict[str, Any]) -> str:
    # 1) explicit map (JSON object)  e.g. {"ESTATE BLUE":"EB","WHITE":"W"}
    cmap = _get(hints, "color.code_map")
    if isinstance(cmap, str):
        try:
            cmap = json.loads(cmap)
        except Exception:
            cmap = None
    if isinstance(cmap, dict):
        v = cmap.get(color_name) or cmap.get(color_name.upper())
        if v:
            return str(v)
    # 2) regex extract: (?P<code>...) or group(0)
    cpat = _get(hints, "color.code_extract")
    if isinstance(cpat, str) and cpat.strip():
        try:
            m = re.search(cpat, color_name)
            if m:
                if "code" in m.groupdict():
                    return (m.group("code") or "").strip()
                return (m.group(0) or "").strip()
        except re.error:
            pass
    # 3) default: initials of words
    words = re.findall(r"[A-Za-z0-9]+", color_name.upper())
    return "".join(w[0] for w in words)[:6]


def _sanitize_code(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9\-]+", "", s or "")


class ItemParser(BaseParser):
    """Build one Item per color, collapsing sizes"""
    key = "item"

    def parse(self, pdf_path: str, cfg: dict) -> dict:
        try:
            hints: Dict[str, Any] = cfg.get("column_hints_json") or {}
            header_rx: Dict[str, str] = cfg.get("header_regex_json") or {}

            in_fmt = _get(hints, "input_date_format", "%d/%m/%Y")
            out_fmt = _get(hints, "output_date_format", "%Y-%m-%d")

            # Row-split & tokens
            row_split_pat = _get(hints, "regex.row_split") or (_get(hints, "regex", {}) or {}).get("row_split")
            try:
                SPLIT = re.compile(row_split_pat, re.I) if row_split_pat else None
            except re.error:
                SPLIT = None
            must_match_split = _truthy(_get(hints, "rowid.must_match_split", "0"))

            NUM = _get(hints, "number_token_regex", r"\d+(?:,\d{3})*(?:\.\d+)?")
            has_total = _truthy(_get(hints, "row_total.has_total", "1"))
            tol = None
            if _get(hints, "row_total.tolerance") is not None:
                try:
                    tol = float(_get(hints, "row_total.tolerance"))
                except Exception:
                    tol = None

            ignored_tokens = [t.lower() for t in _get_list(hints, "ignored_labels")]

            # Extract text
            import pdfplumber
            texts: List[str] = []
            with pdfplumber.open(pdf_path) as pdf:
                for p in pdf.pages:
                    texts.append(p.extract_text() or "")
            full_text = "\n".join(texts)
            lines_all = [(ln or "").strip() for ln in full_text.splitlines()]
            nonempty = [ln for ln in lines_all if ln]

            # meta (order_no/customer/style/garment item etc)
            meta: Dict[str, Optional[str]] = {}
            for k, pat in (header_rx or {}).items():
                try:
                    m = re.search(pat, full_text, re.I)
                except re.error:
                    m = None
                if not m:
                    meta[k] = None
                else:
                    val = m.group(1) if m.lastindex else m.group(0)
                    meta[k] = (_norm_date(val, in_fmt, out_fmt)
                               if k in {"transaction_date", "posting_date", "delivery_date", "shipment_date"}
                               else val.strip())

            # sizes detection
            size_labels_cfg = _get_list(hints, "text_fallback.size_labels")
            if size_labels_cfg:
                size_labels = size_labels_cfg
            else:
                header_key = str(_get(hints, "text_fallback.header_match", "Color/Size"))
                total_key = str(_get(hints, "text_fallback.total_key", "Total"))
                size_labels = _sizes_from_header_block(nonempty, header_key, total_key)

            # filter lines AFTER detecting header
            data_lines: List[str] = []
            if ignored_tokens:
                for s in nonempty:
                    low = s.lower()
                    if any(tok in low for tok in ignored_tokens):
                        continue
                    data_lines.append(s)
            else:
                data_lines = nonempty

            # sizes count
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

            # merge wrapped
            join_wrapped = _truthy(_get(hints, "text_fallback.join_wrapped_lines", "1"))
            try:
                lookahead = int(_get(hints, "text_fallback.wrap_merge_window", 2))
            except Exception:
                lookahead = 2
            need_numbers = n_sizes + (1 if has_total else 0)
            if join_wrapped and n_sizes:
                data_lines = _merge_wrapped_lines(data_lines, need_numbers, NUM, lookahead)

            # Build per-line regex or lastN fallback
            line_rx_str = _get(hints, "text_fallback.line_regex")
            if isinstance(line_rx_str, str) and line_rx_str.strip():
                # normalize embedded number patterns with NUM
                for v in [
                    r"\d{1,3}(?:,\d{3})*", r"\\d{1,3}(?:,\\d{3})*",
                    r"\d{1,3}(?:,\d{3})*(?:\.\d+)?", r"\\d{1,3}(?:,\\d{3})*(?:\.\\d+)?",
                ]:
                    if v in line_rx_str:
                        line_rx_str = line_rx_str.replace(v, NUM)
                try:
                    LINE_RX = re.compile(line_rx_str, re.I)
                except re.error:
                    LINE_RX = None
            else:
                LINE_RX = None
                if n_sizes > 0:
                    parts = [rf"^(?P<rowid>\D.*?\S)"]
                    for i in range(1, n_sizes + 1):
                        parts.append(rf"\s+(?P<q{i}>{NUM})")
                    if has_total:
                        parts.append(rf"\s+(?P<tot>{NUM})")
                    parts.append(rf"\s*$")
                    try:
                        LINE_RX = re.compile("".join(parts), re.I)
                    except re.error:
                        LINE_RX = None

            # --- PARSE and group by color ---
            color_sum = defaultdict(float)

            def _consume_line(rowid: str, qtys: List[float]):
                rid = _apply_cleanups(rowid, _get_list(hints, "rowid.cleanup_patterns"))

                # Require split when configured
                if must_match_split and (not row_split_pat):
                    return

                style_text, colorish = _style_from_rowid(rid, SPLIT)
                if must_match_split and SPLIT and (not SPLIT.match(rid)):
                    return

                colorish = _apply_cleanups(colorish, _get_list(hints, "color.cleanup_patterns"))
                color_name = _color_from_rowid(colorish or rid, hints, default_rowid=rid)

                # sum positive sizes only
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
                num_rx = re.compile(rf"({NUM})")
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
            order_no = (meta.get("order_no") or "").strip()
            customer = (meta.get("customer") or "").strip()
            garment_item = (meta.get("garment_item") or meta.get("item") or "").strip()

            item_code_fmt = _get(hints, "item.item_code_format", "FG-{style}-{color}")
            item_group = _get(hints, "item.item_group", "Finished Goods")
            stock_uom = _get(hints, "item.stock_uom", "Nos")
            season = _get(hints, "item.season", "WA")
            construction = _get(hints, "item.construction_type", "Cut to Pack")
            size_filter = _get(hints, "item.size_filter", "Apparel")
            size_std = _get(hints, "item.size_standard", "Asia")
            material_comp = _get(hints, "item.material_composition", "100% Cotton")

            preview = []
            for (color_name, style_text), _qty in color_sum.items():
                style_master = (style_text or "").strip()

                # PATCH: derive gender from both header Style and row style
                gender_source = " ".join([meta.get("style") or "", style_master or ""]).strip()
                gender = _gender_from_style(gender_source, hints)
                
                color_code = _color_code(color_name, hints)

                try:
                    code_raw = item_code_fmt.format(
                        order_no=order_no or "",
                        color=color_name.replace(" ", ""),
                        color_code=color_code,
                        customer=customer.replace(" ", ""),
                        style=style_master.replace(" ", "")
                    )
                except Exception:
                    code_raw = f"FG-{style_master.replace(" ", "")}-{color_code or color_name.replace(' ', '')}"

                code = _sanitize_code(code_raw)

                row = {
                    "item_code": code,
                    "item_name": (garment_item or style_master or code),
                    "item_group": item_group,
                    "stock_uom": stock_uom,
                    "style_master": style_master,
                    "colour_name": color_name,
                    "colour_code": color_code,
                    "brand": customer,
                    "gender": gender,
                    "season": season,
                    "construction_type": construction,
                    "size_filter": size_filter,
                    "size_standard": size_std,
                    "material_composition": material_comp,
                    # context
                    "order_no": order_no,
                    "customer": customer,
                    "total_qty_from_so": _qty,
                }

                # Allow renaming of color output field if configured
                output_color_key = _get(hints, "output_keys.color", "colour_name")
                if output_color_key != "colour_name":
                    row[output_color_key] = row.pop("colour_name", "")

                rows.append(row)
                if len(preview) < 5:
                    preview.append({
                        "item_code": row["item_code"],
                        "style_master": row["style_master"],
                        "colour_name": row.get("colour_name", row.get(output_color_key, "")),
                        "colour_code": row["colour_code"],
                        "gender": row["gender"],
                    })

            # concise summary (useful, not noisy)
            _elog("ReaderX Item Parser: summary", {
                "rows_built": len(rows),
                "order_no": order_no,
                "customer": customer,
                "size_labels": size_labels,
                "n_sizes": n_sizes,
                "rows_preview": preview,
            })

            return {"meta": meta, "rows": rows}

        except Exception:
            if frappe and hasattr(frappe, "get_traceback"):
                _elog("ReaderX Item Parser Crash", frappe.get_traceback())
            else:
                _elog("ReaderX Item Parser Crash", "Unhandled exception")
            raise
