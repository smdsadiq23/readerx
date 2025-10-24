# apps/readerx/readerx/parsers/so.py
import json, re
from datetime import datetime
from typing import List, Dict, Optional, Any
from readerx.parsers.base import BaseParser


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
        # try JSON array
        try:
            j = json.loads(v)
            if isinstance(j, list):
                return [str(x) for x in j]
        except Exception:
            pass
        # csv fallback
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(v)]


def _get(h: Dict[str, Any], key: str, default=None):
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


def _detect_labels_from_header(lines: List[str]) -> List[str]:
    """Find a line like 'Color/Size ... Total' and return tokens in between."""
    for ln in lines:
        s = (ln or "").strip()
        low = s.lower()
        if "color/size" in low and "total" in low:
            s_clean = re.sub(r"\[[^\]]*\]", "", s)
            toks = s_clean.split()
            csi = toti = None
            for i, t in enumerate(toks):
                if t.lower().startswith("color/size"):
                    csi = i
                if t.lower() == "total":
                    toti = i
                    break
            if csi is not None and toti is not None and toti > csi + 1:
                return toks[csi + 1 : toti]
    return []


def _merge_wrapped_lines(lines: List[str], need_nums: int, num_token: str, lookahead: int = 2) -> List[str]:
    """
    Join lines that belong to the same row (when PDF text wraps).
    We try to ensure each logical row has at least 'need_nums' numbers.
    """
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


# ---------- parser ----------
class SOParser(BaseParser):
    key = "so"

    def parse(self, pdf_path: str, cfg: dict) -> dict:
        hints: Dict[str, Any] = cfg.get("column_hints_json") or {}
        header_rx: Dict[str, str] = cfg.get("header_regex_json") or {}

        # Output keys
        out_keys = _get(hints, "output_keys", {}) or {}
        key_color = _get(out_keys, "color", "color")
        key_size = _get(out_keys, "size", "Size")
        key_qty = _get(out_keys, "qty", "Line Item Quantity")

        # Dates
        in_fmt = _get(hints, "input_date_format", "%d/%m/%Y")
        out_fmt = _get(hints, "output_date_format", "%Y-%m-%d")

        # Ignore tokens (from config only)
        ignored_tokens = [t.lower() for t in _get_list(hints, "ignored_labels")]

        # Split regex & enforcement
        row_split_pat = _get(hints, "regex.row_split") or (_get(hints, "regex", {}) or {}).get("row_split")
        SPLIT = re.compile(row_split_pat, re.I) if row_split_pat else None
        must_match_split = _truthy(_get(hints, "rowid.must_match_split", "0"))

        # Number token & hints
        NUM = _get(hints, "number_token_regex", r"\d+(?:,\d{3})*(?:\.\d+)?")

        size_labels = _get_list(hints, "text_fallback.size_labels")
        line_rx_str = _get(hints, "text_fallback.line_regex")
        allow_autodetect = _truthy(_get(hints, "text_fallback.allow_autodetect", "1"))

        has_total = _truthy(_get(hints, "row_total.has_total", "1"))  # NEW: allow rows without a 'Total' column

        # normalize any provided line_regex numbers by literal replacement
        if isinstance(line_rx_str, str) and line_rx_str.strip():
            for v in [
                r"\d{1,3}(?:,\d{3})*", r"\\d{1,3}(?:,\\d{3})*",
                r"\d{1,3}(?:,\d{3})*(?:\.\d+)?", r"\\d{1,3}(?:,\\d{3})*(?:\.\\d+)?",
            ]:
                if v in line_rx_str:
                    line_rx_str = line_rx_str.replace(v, NUM)
        LINE_RX = re.compile(line_rx_str, re.I) if isinstance(line_rx_str, str) and line_rx_str.strip() else None

        # qty cleaning
        qty_primary = re.compile(_get(hints, "matrix.qty_clean_regex", r"([0-9.,]+)"), re.I)
        qfb = _get(hints, "qty.fallback_regex")
        qty_fallback = re.compile(qfb, re.I) if isinstance(qfb, str) else None

        # tolerance
        tol = None
        if _get(hints, "row_total.tolerance") is not None:
            try: tol = float(_get(hints, "row_total.tolerance"))
            except Exception: tol = None

        # read PDF text
        import pdfplumber
        texts: List[str] = []
        with pdfplumber.open(pdf_path) as pdf:
            for p in pdf.pages:
                texts.append(p.extract_text() or "")
        full_text = "\n".join(texts)
        lines_all = [(ln or "").strip() for ln in full_text.splitlines()]
        nonempty_lines = [ln for ln in lines_all if ln]

        # meta via header regex
        meta: Dict[str, Optional[str]] = {}
        for k, pat in (header_rx or {}).items():
            try: m = re.search(pat, full_text, re.I)
            except re.error: m = None
            if not m:
                meta[k] = None
            else:
                val = m.group(1) if m.lastindex else m.group(0)
                meta[k] = (_norm_date(val, in_fmt, out_fmt)
                           if k in {"transaction_date","posting_date","delivery_date","shipment_date"}
                           else val.strip())

        # candidate lines (ignore tokens)
        data_lines: List[str] = []
        if ignored_tokens:
            for s in nonempty_lines:
                low = s.lower()
                if any(tok in low for tok in ignored_tokens):
                    continue
                data_lines.append(s)
        else:
            data_lines = nonempty_lines

        # determine size labels or at least n_sizes
        try:
            n_sizes = int(_get(hints, "text_fallback.n_sizes", 0))
        except Exception:
            n_sizes = 0

        if not size_labels and allow_autodetect:
            auto = _detect_labels_from_header(nonempty_lines)
            if auto:
                size_labels = auto
                n_sizes = len(size_labels)

        # If we still don't know n_sizes, infer from first plausible data row
        if not n_sizes:
            num_rx = re.compile(rf"({NUM})")
            for s in data_lines:
                nums = list(num_rx.finditer(s))
                if not nums:
                    continue
                # try with total
                if has_total and len(nums) >= 2:
                    # require at least sizes + total; we can't know exact count yet → try 4..10
                    for guess in range(10, 2, -1):
                        if len(nums) >= (guess + 1):  # sizes + total
                            n_sizes = guess
                            break
                    if n_sizes:
                        break
                else:
                    # no total present; take 3..10
                    for guess in range(10, 2, -1):
                        if len(nums) >= guess:
                            n_sizes = guess
                            break
                    if n_sizes:
                        break

        # If labels still empty but n_sizes known, we run by position (labels will be whatever header says, if any)
        # merge wrapped lines BEFORE parsing (need sizes + total = n_sizes + has_total)
        join_wrapped = _truthy(_get(hints, "text_fallback.join_wrapped_lines", "1"))
        try:
            lookahead = int(_get(hints, "text_fallback.wrap_merge_window", 2))
        except Exception:
            lookahead = 2
        need_numbers = n_sizes + (1 if has_total else 0)
        if join_wrapped and n_sizes:
            data_lines = _merge_wrapped_lines(data_lines, need_numbers, NUM, lookahead)

        # If LINE_RX not provided, synthesize one for n_sizes (+ optional total)
        if not LINE_RX and n_sizes > 0:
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

        rows: List[Dict] = []

        def push(color: str, size: str, qty: Optional[float], style: str = ""):
            if qty is None or qty <= 0:
                return
            rows.append({
                "item_code": style or "",
                "desc": style or "",
                "qty": qty,
                "rate": None,
                "warehouse": None,
                "delivery_date": meta.get("delivery_date"),
                key_color: color,
                key_size: size if size_labels else size,  # if no labels, we still fill with the header token when known
                key_qty: qty,
            })

        # regex pass (strict)
        if LINE_RX and n_sizes:
            for s in data_lines:
                m = LINE_RX.match(s)
                if not m:
                    continue
                gd = m.groupdict()
                rowid = (gd.get("rowid") or "").strip()
                if must_match_split and SPLIT and not SPLIT.match(rowid):
                    continue

                # extract qtys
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

                # style/color split (optional)
                style = ""
                color = rowid
                if SPLIT:
                    ms = SPLIT.match(rowid)
                    if ms:
                        style = (ms.group("style") or "").strip()
                        color = (ms.group("color") or "").strip()
                    elif must_match_split:
                        continue

                # use detected labels if present; else use positions as labels
                labels = size_labels if size_labels else [f"SZ{i}" for i in range(1, n_sizes + 1)]
                for lbl, q in zip(labels, qtys):
                    if q and q > 0:
                        push(color, lbl, q, style=style)

        # last-N fallback (pure numeric slicing from end)
        if not rows and n_sizes:
            num_rx = re.compile(rf"({NUM})")
            for s in data_lines:
                its = list(num_rx.finditer(s))
                need = n_sizes + (1 if has_total else 0)
                if len(its) < need:
                    continue

                size_tokens = its[-need : -(1 if has_total else 0)] if has_total else its[-need:]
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

                if must_match_split and SPLIT and not SPLIT.match(rowid):
                    continue

                style = ""
                color = rowid
                if SPLIT:
                    ms = SPLIT.match(rowid)
                    if ms:
                        style = (ms.group("style") or "").strip()
                        color = (ms.group("color") or "").strip()

                labels = size_labels if size_labels else [f"SZ{i}" for i in range(1, n_sizes + 1)]
                for lbl, q in zip(labels, sizes):
                    if q > 0:
                        push(color, lbl, q, style=style)

        placeholder = _get(hints, "empty_rows_placeholder", "No matrix parsed.")
        if not rows:
            rows = [{
                "item_code": "",
                "desc": placeholder,
                "qty": "",
                key_color: "",
                key_size: "",
                key_qty: "",
            }]

        return {"meta": meta, "rows": rows}
