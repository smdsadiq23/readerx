import os
import tempfile
from openpyxl import Workbook
from readerx.utils.jsonutil import parse_json_relaxed

FLAT_ID_COL = "ID"
FLAT_ID_CHILD_COL = "ID (Items)"

def render_frappe_import(docname: str, parsed: dict, cfg: dict):
    parent_map = parse_json_relaxed(cfg.get("parent_field_map_json"), {})
    child_map = parse_json_relaxed(cfg.get("child_field_map_json"), {})
    meta = parsed.get("meta") or {}
    rows = parsed.get("rows") or []
    hints = parse_json_relaxed(cfg.get("column_hints_json"), {})

    flat_headers = hints.get("target_flat_headers")

    wb = Workbook()

    if flat_headers:
        ws = wb.active
        ws.title = "Import"
        ws.append(flat_headers)

        parent_id = meta.get("order_no") or docname
        parent_vals = {target: meta.get(src) for src, target in parent_map.items()}

        for idx, r in enumerate(rows, start=1):
            line = {h: "" for h in flat_headers}
            line[FLAT_ID_COL] = parent_id
            line[FLAT_ID_CHILD_COL] = f"{parent_id}-{idx}"

            for src, target in parent_map.items():
                if target in line:
                    line[target] = parent_vals.get(target, "")

            for src, target in child_map.items():
                if target in line:
                    line[target] = r.get(src, "")

            ws.append([line.get(h, "") for h in flat_headers])

        file_name = f"ReaderX-{docname}-flat.xlsx"

    else:
        ws_parent = wb.active
        ws_parent.title = "Sales Order"
        ws_child = wb.create_sheet("Sales Order Item")

        p_headers = list(parent_map.values()) or ["company", "customer", "transaction_date"]
        ws_parent.append(p_headers)
        ws_parent.append([meta.get(k) for k in parent_map.keys()] if parent_map else
                         [meta.get("company"), meta.get("customer"), meta.get("transaction_date")])

        c_headers = list(child_map.values()) or ["item_code", "description", "qty"]
        ws_child.append(c_headers)
        for r in rows:
            ws_child.append([r.get(k) for k in child_map.keys()] if child_map else
                            [r.get("item_code"), r.get("desc"), r.get("qty")])

        file_name = f"ReaderX-{docname}.xlsx"

    tmp = tempfile.gettempdir()
    xlsx_path = os.path.join(tmp, file_name)
    wb.save(xlsx_path)
    return xlsx_path, None, file_name
