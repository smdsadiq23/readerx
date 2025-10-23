# apps/readerx/readerx/parsers/so.py
import re
from datetime import datetime
from typing import List, Dict, Optional

from readerx.parsers.base import BaseParser

def _norm_date(s: Optional[str], in_fmt: str, out_fmt: str) -> Optional[str]:
    if not s:
        return None
    try:
        return datetime.strptime(s.strip(), in_fmt).strftime(out_fmt)
    except Exception:
        return s.strip()

def _find_idx(headers: List[str], synonyms: List[str]) -> Optional[int]:
    L = [h.strip().lower() for h in headers]
    for syn in synonyms:
        for i, h in enumerate(L):
            if syn.lower() in h:
                return i
    return None

def _to_number(s: str, rx: Optional[re.Pattern]) -> Optional[float]:
    if not s:
        return None
    t = s.strip()
    if not t:
        return None
    if rx:
        m = rx.search(t)
        if not m:
            # looser pass (digits + separators)
            m = re.search(r"([0-9][0-9,.\s]*)", t)
            if not m:
                return None
        t = m.group(1)
    t = t.replace(",", "").replace(" ", "")
    try:
        return float(t)
    except Exception:
        return None

def _truthy(v) -> bool:
    return str(v).strip().lower() in {"1","true","yes","y"}

class SOParser(BaseParser):
    key = "so"

    def parse(self, pdf_path: str, cfg: dict) -> dict:
        header_rx: Dict[str, str] = cfg.get("header_regex_json") or {}
        hints: Dict = cfg.get("column_hints_json") or {}

        # Hints
        table_header_match: str = (hints.get("table_header_match") or "Color/Size")
        header_aliases = hints.get("header_aliases") or []
        if isinstance(header_aliases, str):
            header_aliases = [t.strip() for t in header_aliases.split(",") if t.strip()]

        prefer_text_fallback = _truthy(hints.get("prefer_text_fallback"))  # << NEW

        in_fmt: str = hints.get("input_date_format") or "%d/%m/%Y"
        out_fmt: str = hints.get("output_date_format") or "%Y-%m-%d"
        ignored_labels = set([x.lower() for x in (hints.get("ignored_labels") or [])])

        # Output keys
        out_keys = hints.get("output_keys") or {}
        key_color = out_keys.get("color", "color")
        key_size  = out_keys.get("size",  "Size")   # we emit Size
        key_qty   = out_keys.get("qty",   "Line Item Quantity")

        # Regex hints / style extraction
        row_rx = hints.get("regex") or {}
        if not row_rx and "regex_style_no" in hints:
            row_rx = {"style_no": hints["regex_style_no"]}

        # Row split regex from config (STYLE - COLOR - TAIL)
        row_split_pat = None
        if isinstance(hints.get("regex"), dict):
            row_split_pat = hints["regex"].get("row_split")
        if not row_split_pat:
            row_split_pat = hints.get("row_split_regex")
        ROW_SPLIT_RX = re.compile(row_split_pat, flags=re.I) if row_split_pat else None

        # Matrix / table hints
        matrix = hints.get("matrix") or {}
        row_id_col_hint = (matrix.get("row_id_col") or "color").lower()
        size_col_regex = matrix.get("size_col_regex") or r"^(?:\d{1,3}|XS|S|M|L|XL|XXL|3XL|2-3|3/4yrs|\d+/\d+YRS)$"
        size_col_aliases: List[str] = matrix.get("size_col_aliases") or []
        qty_clean_rx = re.compile(matrix.get("qty_clean_regex") or r"([0-9.,]+)")

        try:
            import pdfplumber
        except ImportError:
            raise

        full_text_parts: List[str] = []
        tables_all: List[List[List[str]]] = []

        def _extract_tables(page):
            t1 = page.extract_tables(table_settings={
                "vertical_strategy": "lines",
                "horizontal_strategy": "lines",
                "intersection_x_tolerance": 5,
                "intersection_y_tolerance": 5,
                "snap_tolerance": 3,
                "min_words_vertical": 1,
                "min_words_horizontal": 1,
            }) or []
            t2 = page.extract_tables(table_settings={
                "vertical_strategy": "text",
                "horizontal_strategy": "text",
                "text_x_tolerance": 2,
                "text_y_tolerance": 2,
                "intersection_x_tolerance": 5,
                "intersection_y_tolerance": 5,
            }) or []
            return t1 + t2

        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                txt = page.extract_text() or ""
                full_text_parts.append(txt)

                if not prefer_text_fallback:  # only bother if we intend to try table mode
                    markers = [m for m in [table_header_match, *header_aliases] if m]
                    words = page.extract_words() or []
                    header_tops = [w["top"] for w in words if any(m.lower() in (w.get("text") or "").lower() for m in markers)]

                    if header_tops:
                        top_y = max(min(header_tops) - 8, 0)
                        band = page.crop((0, top_y, page.width, page.height - 8))
                        tables = _extract_tables(band)
                    else:
                        tables = _extract_tables(page)

                    for tbl in (tables or []):
                        clean = [[(c or "").strip() for c in (row or [])] for row in (tbl or [])]
                        if clean and any(any(cell for cell in row) for row in clean):
                            tables_all.append(clean)

        full_text = "\n".join(full_text_parts)

        # -------- Header extraction --------
        meta: Dict[str, Optional[str]] = {}
        for key, pat in (header_rx or {}).items():
            if not pat:
                meta[key] = None
                continue
            m = re.search(pat, full_text, flags=re.I)
            if not m:
                meta[key] = None
                continue
            val = m.group(1) if m.lastindex else m.group(0)
            meta[key] = _norm_date(val, in_fmt, out_fmt) if key in {"transaction_date","posting_date","delivery_date","shipment_date"} else val.strip()

        # -------- Matrix extraction (tables) --------
        rows: List[Dict] = []
        size_header_rx = re.compile(size_col_regex, flags=re.I)

        def push(color: str, size: str, qty_val: Optional[float], style: str = "", desc: str = ""):
            if qty_val is None:
                return
            out = {
                "item_code": style or "",
                "desc": desc or style or "",
                "qty": qty_val,
                "rate": None,
                "warehouse": None,
                "delivery_date": meta.get("delivery_date"),
                key_color: color,
                key_size: size,
                key_qty: qty_val
            }
            rows.append(out)

        def parse_matrix(table: List[List[str]]):
            if not table or not table[0]:
                return

            # choose header row by scoring
            hdr_idx, best = None, -1
            for i, r in enumerate(table[:10]):
                joined = " ".join(r).lower()
                marker = (table_header_match and table_header_match.lower() in joined) or any(a.lower() in joined for a in header_aliases)
                size_hits = sum(1 for h in r if size_header_rx.search(h or "") or (h or "").strip() in size_col_aliases)
                score = (100 if marker else 0) + size_hits
                if score > best:
                    best, hdr_idx = score, i
            if hdr_idx is None:
                return

            headers = [h.strip() for h in table[hdr_idx]]
            idx_row_id = _find_idx(headers, ["color", "colour"]) if row_id_col_hint == "color" else _find_idx(headers, [row_id_col_hint])
            if idx_row_id is None:
                idx_row_id = 0

            # size columns
            size_cols = []
            if size_col_aliases:
                labset = set(a.strip() for a in size_col_aliases)
                for i, h in enumerate(headers):
                    if h.strip() in labset:
                        size_cols.append(i)
            else:
                for i, h in enumerate(headers):
                    if size_header_rx.search(h or ""):
                        size_cols.append(i)
            if not size_cols:
                return

            # optional style col
            idx_style = _find_idx(headers, ["style", "item", "sku", "code"])

            # NEW: detect a per-row Total column (to validate sum of sizes)
            idx_total = _find_idx(headers, ["total", "total qty", "total quantity"])

            for r in table[hdr_idx + 1:]:
                if not any(r):
                    continue
                first = (r[0] or "").strip().lower()
                if first in ignored_labels:
                    continue
                if any(tok in first for tok in ["total", "prepared by", "verified by", "approved by", "forwared by", "will conform"]):
                    continue

                def at(i: Optional[int]) -> str:
                    return (r[i].strip() if (i is not None and i < len(r) and r[i] is not None) else "")

                row_id_val = at(idx_row_id)
                if not row_id_val:
                    continue

                # Style/Color from row id split
                style_val = at(idx_style) if idx_style is not None else ""
                color_from_rowid = None
                if ROW_SPLIT_RX:
                    msplit = ROW_SPLIT_RX.match(row_id_val)
                    if msplit:
                        if not style_val:
                            style_val = (msplit.group("style") or "").strip()
                        color_from_rowid = (msplit.group("color") or "").strip()

                # collect qtys for size columns
                qtys: List[Optional[float]] = []
                labels: List[str] = []
                for ci in size_cols:
                    size_lbl = headers[ci] if ci < len(headers) else ""
                    qtys.append(_to_number(at(ci), qty_clean_rx))
                    labels.append(size_lbl)

                # HARD GUARD A: ignore row if all qtys are 0/None
                if not any(q for q in qtys if q is not None and q > 0):
                    continue

                # HARD GUARD B: if we have a Total cell, require sum(sizes) == total (±0.5)
                if idx_total is not None:
                    row_total = _to_number(at(idx_total), qty_clean_rx)
                    if row_total is not None:
                        sum_sizes = sum(q for q in qtys if q is not None)
                        if abs(sum_sizes - row_total) > 0.5:
                            # table extraction for this row is unreliable; skip it
                            continue

                # push only qty > 0
                for size_lbl, q in zip(labels, qtys):
                    if q is not None and q > 0:
                        push(
                            color=color_from_rowid or row_id_val,
                            size=size_lbl,
                            qty_val=q,
                            style=style_val
                        )

        # only attempt table parsing if not forcing text fallback
        if not prefer_text_fallback:
            for t in tables_all:
                try:
                    parse_matrix(t)
                except Exception:
                    continue

        # -------- Accurate text-based fallback --------
        if not rows:
            lines = full_text.splitlines()

            # 1) locate header line (contains table_header_match and 'Total')
            hdr_idx = None
            for i, ln in enumerate(lines):
                if table_header_match.lower() in ln.lower() and "total" in ln.lower():
                    hdr_idx = i
                    break

            if hdr_idx is not None:
                # 2) 4 size labels right before 'Total'
                parts = lines[hdr_idx].split()
                if "Total" in parts:
                    tpos = parts.index("Total")
                    size_labels = parts[tpos-4:tpos] if tpos >= 4 else []
                else:
                    size_labels = parts[-4:]

                # 3) strict row regex: rowid + 4 sizes + total (all numeric)
                row_re = re.compile(
                    r"^(?P<rowid>.+?)\s+"
                    r"(?P<q1>\d[\d,]*)\s+(?P<q2>\d[\d,]*)\s+(?P<q3>\d[\d,]*)\s+(?P<q4>\d[\d,]*)\s+(?P<tot>\d[\d,]*)\s*$"
                )

                for ln in lines[hdr_idx+1:]:
                    low = ln.lower().strip()
                    if not ln.strip():
                        continue
                    if low.startswith("total"):
                        break
                    if any(k in low for k in ["prepared by", "verified by", "approved by", "forwared by", "will conform"]):
                        continue

                    m = row_re.match(ln.strip())
                    if not m:
                        continue

                    gd = m.groupdict()
                    q1 = float(gd["q1"].replace(",", ""))
                    q2 = float(gd["q2"].replace(",", ""))
                    q3 = float(gd["q3"].replace(",", ""))
                    q4 = float(gd["q4"].replace(",", ""))
                    tot = float(gd["tot"].replace(",", ""))
                    if (q1 + q2 + q3 + q4) <= 0:
                        continue  # ignore all-zero row
                    if abs((q1 + q2 + q3 + q4) - tot) > 0.5:
                        continue  # mismatch -> ignore noisy line

                    rowid = gd["rowid"].strip()
                    style_val = ""
                    color_val = rowid
                    if ROW_SPLIT_RX:
                        ms = ROW_SPLIT_RX.match(rowid)
                        if ms:
                            style_val = (ms.group("style") or "").strip()
                            color_val = (ms.group("color") or "").strip()

                    vals = [q1, q2, q3, q4]
                    for lbl, q in zip(size_labels, vals):
                        if q > 0:
                            push(color=color_val, size=lbl, qty_val=q, style=style_val)

        # -------- last-resort line-patterns --------
        line_rx = (row_rx.get("line") or hints.get("regex_line"))
        if not rows and line_rx:
            rx = re.compile(line_rx, flags=re.I)
            for ln in full_text.splitlines():
                low = ln.lower()
                if any(w in low for w in ["total", "prepared by", "verified by", "approved by", "will conform"]):
                    continue
                m = rx.search(ln)
                if not m:
                    continue
                gd = m.groupdict()
                qty_val = _to_number(gd.get("qty", ""), qty_clean_rx)
                if qty_val is not None and qty_val > 0:
                    push(
                        color=(gd.get("color") or "").strip(),
                        size=(gd.get("size") or "").strip(),
                        qty_val=qty_val,
                        style=(gd.get("style") or gd.get("item") or "").strip()
                    )

        if not rows:
            rows = [{
                "item_code": "",
                "desc": "No matrix parsed. Enable prefer_text_fallback=1 or tune headers.",
                "qty": "",
                key_color: "",
                key_size: "",
                key_qty: ""
            }]

        return {"meta": meta, "rows": rows}
