# apps/readerx/readerx/parsers/so.py
import json
import re
import math
from datetime import datetime
from typing import List, Dict, Optional, Any
from html import unescape as _html_unescape
from collections import OrderedDict

from readerx.parsers.base import BaseParser

# ---------- Frappe logging ----------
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


# ---------- helpers ----------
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
        for p in parts:
            if not isinstance(cur, dict) or p not in cur:
                break
            cur = cur[p]
        else:
            return cur
        grp, leaf = key.split(".", 1)
        grp_val = h.get(grp)
        if isinstance(grp_val, dict) and leaf in grp_val:
            return grp_val[leaf]
    return default


def _get_list(h: Dict[str, Any], key: str) -> List[str]:
    return _as_list(_get(h, key, None))


def _safe_compile(pat: Optional[str], flags=0, label: str = "") -> Optional[re.Pattern]:
    """Compile DB regexes safely (handles HTML entities), log on failure."""
    if not pat:
        return None
    s = _html_unescape(pat)
    try:
        return re.compile(s, flags)
    except re.error:
        try:
            s2 = s.replace("&amp;", "&")
            return re.compile(s2, flags)
        except re.error as e2:
            _elog("ReaderX: bad regex pattern", {"label": label, "original": pat, "unescaped": s, "error": str(e2)})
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
    out, i, N = [], 0, len(lines)
    while i < N:
        cur = lines[i]
        if len(list(NUM_RX.finditer(cur))) >= need_nums:
            out.append(cur)
            i += 1
            continue
        merged = cur
        consumed = 0
        for k in range(1, lookahead + 1):
            if i + k >= N:
                break
            candidate = merged + " " + lines[i + k]
            if len(list(NUM_RX.finditer(candidate))) >= need_nums:
                merged = candidate
                consumed = k
                break
            merged = candidate
        out.append(merged)
        i += consumed + 1
    return out


def _sizes_from_header_block(lines: List[str], header_key: str = "Color/Size", total_key: str = "Total") -> List[str]:
    """Find size labels near the 'Color/Size' header (same line or next line)."""
    H = header_key.lower()
    T = total_key.lower()
    
    for i, ln in enumerate(lines):
        s = (ln or "").strip()
        low = s.lower()
        if H not in low:
            continue
            
        # Extract text after the header key
        hpos = low.find(H) + len(H)
        same = re.sub(r"\[[^\]]*\]", "", s[hpos:]).strip()
        same_low = same.lower()
        
        # Remove "Total" if present
        if T in same_low:
            same = same[: same_low.index(T)].strip()
        
        # Smart tokenization: merge tokens that look like compound sizes
        tokens = same.split()
        merged = []
        j = 0
        while j < len(tokens):
            current = tokens[j]
            # Check if next token is a unit/qualifier (yrs, years, months, etc)
            if j + 1 < len(tokens) and tokens[j + 1].lower() in ['yrs', 'years', 'yr', 'months', 'mos', 'mo']:
                merged.append(f"{current} {tokens[j + 1]}")
                j += 2
            else:
                merged.append(current)
                j += 1
        
        # Valid size labels should:
        # 1. Have 2-16 items
        # 2. Not contain common non-size words
        invalid_keywords = ['iridescent', 'apparels', 'pvt', 'ltd', 'gstin', 'company', 'customer']
        if 2 <= len(merged) <= 16:
            # Check if any token contains invalid keywords
            has_invalid = any(
                any(keyword in token.lower() for keyword in invalid_keywords)
                for token in merged
            )
            if not has_invalid:
                return merged
        
        # Try next line if same line didn't work
        if i + 1 < len(lines):
            nxt = re.sub(r"\[[^\]]*\]", "", (lines[i + 1] or "").strip())
            nxt_low = nxt.lower()
            if T in nxt_low:
                nxt = nxt[: nxt_low.index(T)].strip()
            
            # Same smart tokenization for next line
            tokens2 = nxt.split()
            merged2 = []
            k = 0
            while k < len(tokens2):
                current = tokens2[k]
                if k + 1 < len(tokens2) and tokens2[k + 1].lower() in ['yrs', 'years', 'yr', 'months', 'mos', 'mo']:
                    merged2.append(f"{current} {tokens2[k + 1]}")
                    k += 2
                else:
                    merged2.append(current)
                    k += 1
            
            if 2 <= len(merged2) <= 16:
                # Check if any token contains invalid keywords
                has_invalid2 = any(
                    any(keyword in token.lower() for keyword in invalid_keywords)
                    for token in merged2
                )
                if not has_invalid2:
                    return merged2
    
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
    """1) color.extract_regex (?P<color>), 2) color.trailing_alpha_regex, 3) fallback to rowid."""
    for pat in _get_list(hints, "color.extract_regex"):
        try:
            m = re.search(_html_unescape(pat), rowid, flags=re.I)
        except re.error:
            m = None
        if m and ("color" in m.groupdict()):
            c = (m.group("color") or "").strip()
            if c:
                return c

    trailing_pat = _get(hints, "color.trailing_alpha_regex", r"(?P<color>[A-Za-z][A-Za-z\s/\-()]{1,})$")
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


def _group_color(raw_data: List[tuple]) -> "OrderedDict[tuple, list]":
    """Group by (style, color) preserving order."""
    groups: "OrderedDict[tuple, list]" = OrderedDict()
    for color, size, qty, style in raw_data:
        key = ((style or ""), (color or ""))
        if key not in groups:
            groups[key] = []
        groups[key].append((size, qty))
    return groups


def _split_groups(ms: re.Match, hints: Dict[str, Any], fallback_rowid: str) -> (str, str):
    """
    Read configurable group names for style/color from hints:
      hints["regex.row_split_groups"] = {"style": "<group_for_style>", "color": "<group_for_color>"}
    Falls back to 'style'/'color' when present; otherwise returns ("", fallback_rowid).
    """
    group_names = _get(hints, "regex.row_split_groups", {}) or {}
    g_style = group_names.get("style", "style")
    g_color = group_names.get("color", "color")
    gd = ms.groupdict() if ms else {}

    style_val = (ms.group(g_style) or "").strip() if g_style in gd else ""
    color_val = (ms.group(g_color) or "").strip() if g_color in gd else fallback_rowid
    return style_val, color_val


def _extract_tolerance_from_taxonomy_mapping(cfg: dict) -> float:
    """Extract tolerance value from taxonomy mapping structure."""
    tolerance_value = None
    
    # Try multiple approaches to extract tolerance
    
    # Approach 1: manual_child_defaults might be a JSON string
    manual_child_defaults = cfg.get("manual_child_defaults")
    if isinstance(manual_child_defaults, str):
        try:
            parsed_defaults = json.loads(manual_child_defaults)
            if isinstance(parsed_defaults, list):
                for item in parsed_defaults:
                    if isinstance(item, dict) and item.get("fieldname") == "tolerance":
                        tolerance_value = item.get("value")
                        break
            elif isinstance(parsed_defaults, dict):
                tolerance_value = parsed_defaults.get("tolerance")
        except (json.JSONDecodeError, TypeError):
            pass
    
    # Approach 2: manual_child_defaults is already a list/dict
    elif isinstance(manual_child_defaults, list):
        for item in manual_child_defaults:
            if isinstance(item, dict) and item.get("fieldname") == "tolerance":
                tolerance_value = item.get("value")
                break
    elif isinstance(manual_child_defaults, dict):
        tolerance_value = manual_child_defaults.get("tolerance")
    
    # Approach 3: Check if tolerance is directly in cfg
    if tolerance_value is None:
        tolerance_value = cfg.get("tolerance")
    
    # Convert to float
    if tolerance_value is not None:
        try:
            return float(tolerance_value)
        except (ValueError, TypeError):
            pass
    
    # Final fallback
    return 2.0


# add near other helpers
def _name_to_domain_email(name: str, domain: str = "iapl.com") -> str:
    if not name:
        return ""
    raw = name.strip().lower()
    # keep letters, digits, dot, underscore, hyphen; turn spaces into a single dot
    raw = re.sub(r"\s+", ".", raw)
    raw = re.sub(r"[^a-z0-9._\-]", "", raw)
    # if it already looks like an email, just return lowercased
    if "@" in raw:
        return raw
    return f"{raw}@{domain}"


# ---------- parser ----------
class SOParser(BaseParser):
    key = "so"

    def parse(self, pdf_path: str, cfg: dict) -> dict:
        try:
            hints: Dict[str, Any] = cfg.get("column_hints_json") or {}
            header_rx: Dict[str, str] = cfg.get("header_regex_json") or {}
            
            # Get tolerance from taxonomy mapping structure with debugging
            tolerance_pct = _extract_tolerance_from_taxonomy_mapping(cfg)

            # Allow configurable meta keys referenced by child rows / code formats
            meta_keys = {
                "style": _get(hints, "meta_keys.style", "style"),
                "garment_item": _get(hints, "meta_keys.garment_item", "garment_item"),
                "shipment_date": _get(hints, "meta_keys.shipment_date", "shipment_date"),
                "order_no": _get(hints, "meta_keys.order_no", "order_no"),
                "customer": _get(hints, "meta_keys.customer", "customer"),
            }

            # Child/output key names (so we don't hardcode "Size", "color", "qty", etc.)
            out_keys = _get(hints, "output_keys", {}) or {}
            key_color = _get(out_keys, "color", "color")
            key_size = _get(out_keys, "size", "Size")
            key_qty = _get(out_keys, "qty", "qty")
            key_order_qty = _get(out_keys, "order_qty", "order_qty")
            key_item_code = _get(out_keys, "item_code", "item_code")
            key_item_name = _get(out_keys, "item_name", "item_name")
            key_tolerance = _get(out_keys, "tolerance", "tolerance")
            # key_uom = _get(out_keys, "uom", "uom")
            # key_ex_fty = _get(out_keys, "ex_fty_date", "ex_fty_date")
            key_shipdate = _get(out_keys, "shipment_date", "shipment_date")
            key_style = _get(out_keys, "style", "style")
            key_line_item = _get(out_keys, "line_item", "line_item")

            # Item naming/format configs
            item_code_fmt = _get(hints, "item.item_code_format", "FG-{style}-{color}")
            item_name_order = _get_list(hints, "item.item_name_order") or ["garment_item", "style", "item_code"]
            # default_uom = _get(hints, "item.default_uom", None)

            # Line item numbering configs
            try:
                li_start = int(_get(hints, "line_item.start", "10"))
            except Exception:
                li_start = 10
            try:
                li_step = int(_get(hints, "line_item.step", "10"))
            except Exception:
                li_step = 10

            # Date formats
            in_fmt = _get(hints, "input_date_format", "%d/%m/%Y")
            out_fmt = _get(hints, "output_date_format", "%Y-%m-%d")

            # Filters & patterns
            ignored_tokens = [t.lower() for t in _get_list(hints, "ignored_labels")]
            row_split_pat = _get(hints, "regex.row_split") or (_get(hints, "regex", {}) or {}).get("row_split")
            SPLIT = _safe_compile(row_split_pat, re.I, label="regex.row_split")
            must_match_split = _truthy(_get(hints, "rowid.must_match_split", "0"))

            NUM = _get(hints, "number_token_regex", r"\d+(?:,\d{3})*(?:\.\d+)?")
            has_total = _truthy(_get(hints, "row_total.has_total", "1"))
            tol = None
            if _get(hints, "row_total.tolerance") is not None:
                try:
                    tol = float(_get(hints, "row_total.tolerance"))
                except Exception:
                    tol = None

            qty_primary = _safe_compile(_get(hints, "matrix.qty_clean_regex", r"([0-9.,]+)"), re.I, "matrix.qty_clean_regex")
            qfb = _get(hints, "qty.fallback_regex")
            qty_fallback = _safe_compile(qfb, re.I, "qty.fallback_regex") if isinstance(qfb, str) else None

            # Read PDF
            import pdfplumber
            texts: List[str] = []
            with pdfplumber.open(pdf_path) as pdf:
                for p in pdf.pages:
                    texts.append(p.extract_text() or "")
            full_text = "\n".join(texts)
            lines_all = [(ln or "").strip() for ln in full_text.splitlines()]
            nonempty_lines = [ln for ln in lines_all if ln]

            # Meta via header regexes (normalize date-like keys)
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
                    if k in {"transaction_date", "posting_date", "delivery_date", "shipment_date"}:
                        meta[k] = _norm_date(val, in_fmt, out_fmt)
                    elif k == "merchandiser":
                        # <<< ensure lowercase and append @iapl.com >>>
                        meta[k] = _name_to_domain_email(val, "iapl.com")
                    else:
                        meta[k] = val.strip()
                    
            # --- Clean up garment_item if needed (same as Item parser)
            garment_cleanup_patterns = _get_list(hints, "garment_item.cleanup_patterns")
            if garment_cleanup_patterns and "garment_item" in meta and meta["garment_item"]:
                meta["garment_item"] = _apply_cleanups(meta["garment_item"], garment_cleanup_patterns)                    

            # Size labels
            size_labels_cfg = _get_list(hints, "text_fallback.size_labels")
            if size_labels_cfg:
                size_labels = size_labels_cfg
            else:
                header_key = str(_get(hints, "text_fallback.header_match", "Color/Size"))
                total_key = str(_get(hints, "text_fallback.total_key", "Total"))
                size_labels = _sizes_from_header_block(nonempty_lines, header_key, total_key)

            # Filter lines AFTER header detection
            if ignored_tokens:
                data_lines = [s for s in nonempty_lines if not any(tok in s.lower() for tok in ignored_tokens)]
            else:
                data_lines = nonempty_lines

            # How many sizes?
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

            # Merge wrapped lines
            join_wrapped = _truthy(_get(hints, "text_fallback.join_wrapped_lines", "1"))
            try:
                lookahead = int(_get(hints, "text_fallback.wrap_merge_window", 2))
            except Exception:
                lookahead = 2
            need_numbers = n_sizes + (1 if has_total else 0)
            if join_wrapped and n_sizes:
                data_lines = _merge_wrapped_lines(data_lines, need_numbers, NUM, lookahead)

            # Build/compile row regex
            line_rx_str = _get(hints, "text_fallback.line_regex")
            if isinstance(line_rx_str, str) and line_rx_str.strip():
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

            # Collect raw (color, size, qty, style)
            raw_data: List[tuple] = []

            def collect(color: str, size: str, qty: Optional[float], style: str = ""):
                if qty is not None and qty > 0:
                    raw_data.append((color, size, qty, style))

            # Pass A: regex path
            if LINE_RX and n_sizes:
                labels = size_labels if size_labels else [f"SZ{i}" for i in range(1, n_sizes + 1)]
                for s in data_lines:
                    m = LINE_RX.match(s)
                    if not m:
                        continue
                    gd = m.groupdict()
                    rowid = _apply_cleanups((gd.get("rowid") or "").strip(), _get_list(hints, "rowid.cleanup_patterns"))
                    if must_match_split and SPLIT and not SPLIT.match(rowid):
                        continue

                    qtys: List[Optional[float]] = [_to_number(gd.get(f"q{i}", ""), qty_primary, qty_fallback)
                                                   for i in range(1, n_sizes + 1)]
                    if not any(q for q in qtys if q and q > 0):
                        continue

                    if has_total and "tot" in gd and gd["tot"] is not None and tol is not None:
                        total = _to_number(gd.get("tot", ""), qty_primary, qty_fallback)
                        if total is not None:
                            sum_sizes = sum(q for q in qtys if q)
                            if abs(sum_sizes - total) > tol:
                                continue

                    # Style/Color from configurable split groups
                    style_val = ""
                    color_val = rowid
                    if SPLIT:
                        ms = SPLIT.match(rowid)
                        if ms:
                            style_val, color_val = _split_groups(ms, hints, fallback_rowid=rowid)
                        elif must_match_split:
                            continue

                    color_val = _apply_cleanups(color_val, _get_list(hints, "color.cleanup_patterns"))
                    color_val = _extract_color(color_val, hints, default_rowid=rowid)

                    for lbl, q in zip(labels, qtys):
                        if q and q > 0:
                            collect(color_val, lbl, q, style=style_val)

            # Pass B: last-N fallback
            if not raw_data and n_sizes:
                labels = size_labels if size_labels else [f"SZ{i}" for i in range(1, n_sizes + 1)]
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
                    rowid = _apply_cleanups(s[:first_size_start].rstrip(), _get_list(hints, "rowid.cleanup_patterns"))
                    if must_match_split and SPLIT and not SPLIT.match(rowid):
                        continue

                    style_val = ""
                    color_val = rowid
                    if SPLIT:
                        ms = SPLIT.match(rowid)
                        if ms:
                            style_val, color_val = _split_groups(ms, hints, fallback_rowid=rowid)

                    color_val = _apply_cleanups(color_val, _get_list(hints, "color.cleanup_patterns"))
                    color_val = _extract_color(color_val, hints, default_rowid=rowid)

                    for lbl, q in zip(labels, sizes):
                        if q > 0:
                            collect(color_val, lbl, q, style=style_val)

            # Build child rows (all field names configurable)
            rows_out: List[Dict[str, Any]] = []
            line_item_val = li_start

            # Pull meta values through configured meta_keys
            meta_style = (meta.get(meta_keys["style"]) or "").strip()
            meta_garment_item = (meta.get(meta_keys["garment_item"]) or "").strip()
            meta_shipdate = (meta.get(meta_keys["shipment_date"]) or "").strip()
            meta_order_no = (meta.get(meta_keys["order_no"]) or "").strip()
            meta_customer = (meta.get(meta_keys["customer"]) or "").strip()

            for (style_val, color_val), size_qty_list in _group_color(raw_data).items():
                current_line_item = str(line_item_val)
                line_item_val += li_step

                effective_style = style_val or meta_style
                # uom_val = default_uom

                for size, qty in size_qty_list:
                    if qty is None or qty <= 0:
                        continue

                    # Apply tolerance calculation using external tolerance_pct
                    final_qty = qty
                    if tolerance_pct >= 0:
                        order_qty = final_qty / (1 + tolerance_pct / 100.0)
                    else:
                        # Handle negative tolerance (rare, but safe)
                        order_qty = final_qty / (1 + tolerance_pct / 100.0)

                    # Build item_code from format (fully configurable)
                    try:
                        item_code_raw = item_code_fmt.format(
                            style=(effective_style or "").replace(" ", ""),
                            color=(color_val or "").replace(" ", ""),
                            order_no=meta_order_no,
                            customer=meta_customer,
                        )
                        item_code = _sanitize_code(item_code_raw)
                    except Exception:
                        item_code = _sanitize_code(f"{effective_style}-{color_val}")

                    # Build item_name using first non-empty from the configured order
                    name_candidates = {
                        "garment_item": meta_garment_item,
                        "style": effective_style,
                        "item_code": item_code,
                    }
                    item_name = ""
                    for key in item_name_order:
                        v = name_candidates.get(key, "")
                        if v:
                            item_name = v
                            break

                    rows_out.append({
                        key_item_code: item_code,
                        key_item_name: item_name or item_code,
                        key_order_qty: order_qty,
                        key_qty: final_qty,
                        key_tolerance: tolerance_pct,  # Include tolerance in output
                        # key_uom: uom_val,
                        # key_ex_fty: "",
                        key_shipdate: meta_shipdate,
                        key_color: color_val,
                        key_size: size,
                        key_style: effective_style,
                        key_line_item: current_line_item,
                    })

            # Success log
            _elog("ReaderX SO Parser Summary", {
                "pdf_path": pdf_path,
                "sizes_detected": n_sizes,
                "size_labels": size_labels,
                "lines_total": len(nonempty_lines),
                "lines_after_filter": len(data_lines),
                "raw_data_count": len(raw_data),
                "rows_out_count": len(rows_out),
                "tolerance_percent_used": tolerance_pct,
                "meta_present": sorted([k for k, v in meta.items() if v]),
                "output_keys": {
                    "color": key_color, "size": key_size, "qty": key_qty, "order_qty": key_order_qty,
                    "item_code": key_item_code, "item_name": key_item_name, "tolerance": key_tolerance,
                    "shipment_date": key_shipdate,
                    "style": key_style, "line_item": key_line_item
                },
                "meta_keys": meta_keys,
                "split_group_names": _get(hints, "regex.row_split_groups", {}),
                "sample_rows": rows_out[:3],
            })

            return {"meta": meta, "rows": rows_out}

        except Exception:
            if frappe and hasattr(frappe, "get_traceback"):
                _elog("ReaderX SO Parser Crash", frappe.get_traceback())
            else:
                _elog("ReaderX SO Parser Crash", "Unhandled exception (traceback unavailable)")
            raise