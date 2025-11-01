# apps/readerx/readerx/parsers/so.py
import json, re
from datetime import datetime
from typing import List, Dict, Optional, Any
from html import unescape as _html_unescape
import math

from readerx.parsers.base import BaseParser

# Frappe logging --------------------------------------------------------------
try:
    import frappe
except Exception:
    frappe = None  # allow import outside Frappe (tests)


def _elog(title: str, payload: Any):
    """Log to Frappe Error Log (safe, size-limited)."""
    try:
        msg = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    except Exception:
        msg = str(payload)
    if frappe and hasattr(frappe, "log_error"):
        try:
            frappe.log_error(message=msg[:100000], title=title)
        except Exception:
            pass


# ---------- generic helpers ----------
def _norm_date(s: Optional[str], in_fmt: str, out_fmt: str) -> Optional[str]:
    if not s:
        return None
    try:
        return datetime.strptime(s.strip(), in_fmt).strftime(out_fmt)
    except Exception:
        return s.strip()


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
    """Dot-lookup (flat or grouped)."""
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


def _safe_compile(pat: Optional[str], flags=0, label: str = "") -> Optional[re.Pattern]:
    """Compile DB regexes safely (handles < > &amp;), log on failure."""
    if not pat:
        return None
    s = _html_unescape(pat)
    try:
        return re.compile(s, flags)
    except re.error:
        try:
            s2 = s.replace("<", "<").replace(">", ">").replace("&amp;", "&")
            return re.compile(s2, flags)
        except re.error as e2:
            _elog("ReaderX: bad regex pattern", {
                "label": label, "original": pat, "after_unescape": s, "error": str(e2)
            })
            return None


def _to_number(s: str, primary_rx: Optional[re.Pattern], fallback_rx: Optional[re.Pattern]) -> Optional[float]:
    if not s:
        return None
    t = s.strip()
    for rx in (primary_rx, fallback_rx):
        if rx:
            m = rx.search(t)
            if m:
                t = (m.group(1) if m.lastindex else m.group(0))
                break
    t = t.replace(",", "").replace(" ", "")
    if not t:
        return None
    try:
        return float(t)
    except Exception:
        return None


def _merge_wrapped_lines(lines: List[str], need_nums: int, num_token: str, lookahead: int = 2) -> List[str]:
    """Join wrapped rows until we see enough numeric tokens."""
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


def _sizes_from_header_block(lines: List[str],
                             header_key: str = "Color/Size",
                             total_key: str = "Total") -> List[str]:
    """Find size labels near the 'Color/Size' header (same line or next line)."""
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


def _extract_color(rowid: str, hints: Dict[str, Any], default_rowid: str) -> str:
    """
    1) Try config regex(es) in color.extract_regex (must have (?P<color>...)).
    2) Else use trailing alpha fallback (configurable via color.trailing_alpha_regex).
    3) Else return default_rowid.
    """
    for pat in _get_list(hints, "color.extract_regex"):
        try:
            m = re.search(_html_unescape(pat), rowid, flags=re.I)
        except re.error:
            m = None
        if m and ("color" in m.groupdict()):
            c = (m.group("color") or "").strip()
            if c:
                return c

    trailing_pat = _get(hints, "color.trailing_alpha_regex",
                        r"(?P<color>[A-Za-z][A-Za-z\s/\-()]{1,})$")
    try:
        m2 = re.search(_html_unescape(trailing_pat), rowid, flags=re.I)
    except re.error:
        m2 = None
    if m2 and ("color" in m2.groupdict()):
        c2 = (m2.group("color") or "").strip()
        if c2:
            return c2

    return default_rowid.strip()


def _sanitize_code(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9\-]+", "", s or "")


# ---------- parser ----------
class SOParser(BaseParser):
    key = "so"

    def parse(self, pdf_path: str, cfg: dict) -> dict:
        try:
            hints: Dict[str, Any] = cfg.get("column_hints_json") or {}
            header_rx: Dict[str, str] = cfg.get("header_regex_json") or {}
            debug_on = _truthy(_get(hints, "debug.log", "0"))

            # Output keys
            out_keys = _get(hints, "output_keys", {}) or {}
            key_color = _get(out_keys, "color", "color")
            key_size  = _get(out_keys, "size",  "Size")
            key_qty   = _get(out_keys, "qty",   "Line Item Quantity")

            # Date formats
            in_fmt  = _get(hints, "input_date_format",  "%d/%m/%Y")
            out_fmt = _get(hints, "output_date_format", "%Y-%m-%d")

            # tokens to skip entire lines (lowercased contains-check)
            ignored_tokens = [t.lower() for t in _get_list(hints, "ignored_labels")]

            # Row split regex
            row_split_pat = _get(hints, "regex.row_split") or (_get(hints, "regex", {}) or {}).get("row_split")
            SPLIT = _safe_compile(row_split_pat, re.I, label="regex.row_split")

            # Require rowid to match split?
            must_match_split = _truthy(_get(hints, "rowid.must_match_split", "0"))

            # Numeric token & total tolerance
            NUM = _get(hints, "number_token_regex", r"\d+(?:,\d{3})*(?:\.\d+)?")
            has_total = _truthy(_get(hints, "row_total.has_total", "1"))
            tol = None
            if _get(hints, "row_total.tolerance") is not None:
                try:
                    tol = float(_get(hints, "row_total.tolerance"))
                except Exception:
                    tol = None

            # Quantity parsing
            qty_primary  = _safe_compile(_get(hints, "matrix.qty_clean_regex", r"([0-9.,]+)"), re.I, "matrix.qty_clean_regex")
            qfb          = _get(hints, "qty.fallback_regex")
            qty_fallback = _safe_compile(qfb, re.I, "qty.fallback_regex") if isinstance(qfb, str) else None

            # --- Read PDF text
            import pdfplumber
            texts: List[str] = []
            with pdfplumber.open(pdf_path) as pdf:
                for p in pdf.pages:
                    texts.append(p.extract_text() or "")
            full_text = "\n".join(texts)
            lines_all = [(ln or "").strip() for ln in full_text.splitlines()]
            nonempty_lines = [ln for ln in lines_all if ln]

            # --- Meta via header regexes
            meta: Dict[str, Optional[str]] = {}
            for k, pat in (header_rx or {}).items():
                rx = _safe_compile(pat, re.I, f"header_regex.{k}")
                if not rx:
                    meta[k] = None
                    continue
                m = rx.search(full_text)
                if not m:
                    meta[k] = None
                else:
                    val = m.group(1) if m.lastindex else m.group(0)
                    meta[k] = (_norm_date(val, in_fmt, out_fmt)
                               if k in {"transaction_date","posting_date","delivery_date","shipment_date"}
                               else val.strip())

            # --- Size labels
            size_labels_cfg = _get_list(hints, "text_fallback.size_labels")
            if size_labels_cfg:
                size_labels = size_labels_cfg
            else:
                header_key = str(_get(hints, "text_fallback.header_match", "Color/Size"))
                total_key  = str(_get(hints, "text_fallback.total_key",  "Total"))
                size_labels = _sizes_from_header_block(nonempty_lines, header_key, total_key)
                if not size_labels:
                    size_labels = _sizes_from_header_block(nonempty_lines, header_key, total_key)

            # --- Filter AFTER header detection
            if ignored_tokens:
                data_lines: List[str] = []
                for s in nonempty_lines:
                    low = s.lower()
                    if any(tok in low for tok in ignored_tokens):
                        continue
                    data_lines.append(s)
            else:
                data_lines = nonempty_lines

            # --- Sizing heuristics & wrap merge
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

            join_wrapped = _truthy(_get(hints, "text_fallback.join_wrapped_lines", "1"))
            try:
                lookahead = int(_get(hints, "text_fallback.wrap_merge_window", 2))
            except Exception:
                lookahead = 2
            need_numbers = n_sizes + (1 if has_total else 0)
            if join_wrapped and n_sizes:
                data_lines = _merge_wrapped_lines(data_lines, need_numbers, NUM, lookahead)

            # --- Build/compile row regex
            line_rx_str = _get(hints, "text_fallback.line_regex")
            if isinstance(line_rx_str, str) and line_rx_str.strip():
                # normalize any hardcoded \d-group patterns to NUM token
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

            # --- COLLECT RAW DATA (do not output yet) ---
            raw_data = []  # List of (color, size, qty, style)

            def collect(color: str, size: str, qty: Optional[float], style: str = ""):
                if qty is not None and qty > 0:
                    raw_data.append((color, size, qty, style))

            # PASS A: regex path
            if LINE_RX and n_sizes:
                labels = size_labels if size_labels else [f"SZ{i}" for i in range(1, n_sizes + 1)]
                for s in data_lines:
                    m = LINE_RX.match(s)
                    if not m:
                        continue
                    gd = m.groupdict()
                    rowid = (gd.get("rowid") or "").strip()
                    rowid = _apply_cleanups(rowid, _get_list(hints, "rowid.cleanup_patterns"))

                    if must_match_split and SPLIT and not SPLIT.match(rowid):
                        continue

                    qtys: List[Optional[float]] = []
                    for i in range(1, n_sizes + 1):
                        qtys.append(_to_number(gd.get(f"q{i}", ""), qty_primary, qty_fallback))

                    if not any(q for q in qtys if q and q > 0):
                        continue

                    if has_total and "tot" in gd and gd["tot"] is not None and tol is not None:
                        total = _to_number(gd.get("tot", ""), qty_primary, qty_fallback)
                        if total is not None:
                            sum_sizes = sum(q for q in qtys if q)
                            if abs(sum_sizes - total) > tol:
                                continue

                    style = ""
                    color = rowid
                    if SPLIT:
                        ms = SPLIT.match(rowid)
                        if ms:
                            style = (ms.group("style") or "").strip()
                            color = (ms.group("color")  or "").strip()
                        elif must_match_split:
                            continue

                    color = _apply_cleanups(color, _get_list(hints, "color.cleanup_patterns"))
                    color = _extract_color(color, hints, default_rowid=rowid)

                    for lbl, q in zip(labels, qtys):
                        if q and q > 0:
                            collect(color, lbl, q, style=style)

            # PASS B: last-N fallback
            if not raw_data and n_sizes:
                labels = size_labels if size_labels else [f"SZ{i}" for i in range(1, n_sizes + 1)]
                num_rx = _safe_compile(rf"({NUM})", 0, "tokenized.NUM") or re.compile(r"$^")
                for s in data_lines:
                    its = list(num_rx.finditer(s))
                    need = n_sizes + (1 if has_total else 0)
                    if len(its) < need:
                        continue

                    size_tokens = its[-need : -(1 if has_total else 0)] if has_total else its[-need:]
                    total_tok   = its[-1] if has_total else None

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
                    rowid = _apply_cleanups(rowid, _get_list(hints, "rowid.cleanup_patterns"))

                    if must_match_split and SPLIT and not SPLIT.match(rowid):
                        continue

                    style = ""
                    color = rowid
                    if SPLIT:
                        ms = SPLIT.match(rowid)
                        if ms:
                            style = (ms.group("style") or "").strip()
                            color = (ms.group("color")  or "").strip()

                    color = _apply_cleanups(color, _get_list(hints, "color.cleanup_patterns"))
                    color = _extract_color(color, hints, default_rowid=rowid)

                    for lbl, q in zip(labels, sizes):
                        if q > 0:
                            collect(color, lbl, q, style=style)

            # --- GROUP BY (style, color) AND BUILD ROWS ---
            from collections import OrderedDict
            color_groups = OrderedDict()
            for color, size, qty, style in raw_data:
                key = (style or "", color or "")
                if key not in color_groups:
                    color_groups[key] = []
                color_groups[key].append((size, qty))

            rows: List[Dict] = []
            line_item_counter = 1

            for (style, color), size_qty_list in color_groups.items():
                line_item = line_item_counter * 10
                line_item_counter += 1

                effective_style = style or meta.get("style") or ""
                garment_item = (meta.get("garment_item") or "").strip()
                shipment_date = (meta.get("shipment_date") or "").strip()

                for size, qty in size_qty_list:
                    if qty is None or qty <= 0:
                        continue

                    try:
                        tolerance_pct = float(_get(hints, "item.tolerance_percent", "2"))
                    except Exception:
                        tolerance_pct = 2.0

                    order_qty = qty
                    final_qty = math.ceil(order_qty * (1 + tolerance_pct / 100.0))

                    item_code_fmt = _get(hints, "item.item_code_format", "FG-{style}-{color}")
                    try:
                        item_code_raw = item_code_fmt.format(
                            style=effective_style.replace(" ", "") if effective_style else "",
                            color=color.replace(" ", "") if color else "",
                            order_no=(meta.get("order_no") or "").strip(),
                            customer=(meta.get("customer") or "").strip(),
                        )
                        item_code = _sanitize_code(item_code_raw)
                    except Exception:
                        item_code = _sanitize_code(f"FG-{effective_style}-{color}")

                    rows.append({
                        "item_code": item_code,
                        "item_name": garment_item or effective_style or item_code,
                        "order_qty": order_qty,
                        "qty": final_qty,
                        "tolerance": tolerance_pct,
                        "rate": None,
                        "warehouse": None,
                        "shipment_date": shipment_date,
                        "color": color,
                        "Size": size,
                        "style": effective_style,
                        "line_item": str(line_item),  # ← Incrementing by color group
                    })

            if debug_on:
                _elog("ReaderX SO Parser Debug", {
                    "n_sizes": n_sizes,
                    "size_labels": size_labels,
                    "has_total": has_total,
                    "must_match_split": must_match_split,
                    "ignored_tokens": ignored_tokens,
                    "line_regex": _get(hints, "text_fallback.line_regex"),
                    "sample_lines": nonempty_lines[:20],
                })

            placeholder = _get(hints, "empty_rows_placeholder", "No matrix parsed.")
            if not rows:
                _elog("ReaderX SO Parser: No rows parsed", {
                    "n_sizes": n_sizes,
                    "size_labels": size_labels,
                    "has_total": has_total,
                    "must_match_split": must_match_split,
                    "ignored_tokens": ignored_tokens,
                    "line_regex": _get(hints, "text_fallback.line_regex"),
                    "sample_lines": nonempty_lines[:20],
                })
                rows = [{
                    "item_code": "",
                    "desc": placeholder,
                    "qty": "",
                    key_color: "",
                    key_size:  "",
                    key_qty:   "",
                }]

            # --- POST-PROCESS: Sparse format (parent fields only in first row) ---
            sparse_rows = []
            if rows:
                parent_fields = [
                    "Sales Order No",
                    "Customer",
                    "Order Type",
                    "FOB",
                    "Company",
                    "Currency",
                    "Set Source Warehouse",
                    "Delivery Date"
                ]
                parent_values = {
                    "Sales Order No": meta.get("order_no") or "",
                    "Customer": meta.get("customer") or "",
                    "Order Type": meta.get("order_type") or "Sales",
                    "FOB": meta.get("fob") or "200",
                    "Company": meta.get("company") or "CognitionX Logic India Private Limited",
                    "Currency": meta.get("currency") or "INR",
                    "Set Source Warehouse": meta.get("source_warehouse") or "Finished Goods - CA",
                    "Delivery Date": meta.get("shipment_date") or "",
                }

                # First row: child + parent
                first_row = rows[0].copy()
                first_row.update(parent_values)
                sparse_rows.append(first_row)

                # Subsequent rows: child only (parent = "")
                for row in rows[1:]:
                    sparse_row = row.copy()
                    for field in parent_fields:
                        sparse_row[field] = ""
                    sparse_rows.append(sparse_row)
            else:
                sparse_rows = rows

            return {"meta": meta, "rows": sparse_rows}

        except Exception:
            if frappe and hasattr(frappe, "get_traceback"):
                _elog("ReaderX SO Parser Crash", frappe.get_traceback())
            else:
                _elog("ReaderX SO Parser Crash", "Unhandled exception (traceback unavailable)")
            raise