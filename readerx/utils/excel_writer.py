import os
import tempfile
from openpyxl import Workbook
from readerx.utils.jsonutil import parse_json_relaxed

def _stable_union_keys(rows):
    """Collect a deterministic (sorted) union of keys across child rows."""
    keys = set()
    for r in rows or []:
        if isinstance(r, dict):
            keys.update(r.keys())
    return sorted(keys)

def render_frappe_import(docname: str, parsed: dict, cfg: dict):
    """
    Generic Excel writer for any doc kind (Item, SO, WO, PO, ...).

    Config (from cfg and cfg.column_hints_json):
      - parent_field_map_json: { meta_key -> target_header }           (optional)
      - child_field_map_json:  { row_key  -> target_header }           (optional)
      - column_hints_json:
          # FLAT (one-sheet) mode
          - target_flat_headers: [..]                                  (required for flat mode)
          - flat.sparse_parent: "true"/"false"                         (default: true)
          - flat.id_col: "<header name>"                               (optional)
          - flat.child_id_col: "<header name>"                         (optional)
          - flat.parent_id_source: "<meta key>"                        (optional; if absent -> docname)

          # Two-sheet mode
          - sheet.parent_title: "..."                                  (optional)
          - sheet.child_title: "..."                                   (optional)
          - parent.headers: [explicit header list]                     (optional, used only if no map)
          - child.headers: [explicit header list]                      (optional, used only if no map)
    """
    # Parse config blocks
    parent_map = parse_json_relaxed(cfg.get("parent_field_map_json"), {})  # {meta_key: target_header}
    child_map  = parse_json_relaxed(cfg.get("child_field_map_json"), {})   # {row_key:  target_header}
    hints      = parse_json_relaxed(cfg.get("column_hints_json"), {})

    meta = parsed.get("meta") or {}
    rows = parsed.get("rows") or []

    # Flat (one-sheet) mode trigger
    flat_headers = hints.get("target_flat_headers")
    flat_sparse_parent = str(hints.get("flat.sparse_parent", "true")).strip().lower() in {"true", "1", "yes", "y"}

    # Optional ID columns (only populated if present in headers)
    id_col        = hints.get("flat.id_col")         # None means: do nothing unless header is present
    child_id_col  = hints.get("flat.child_id_col")

    # Parent id source (meta key). If not set or not found in meta, fallback to docname.
    parent_id_source = hints.get("flat.parent_id_source")

    # Titles for two-sheet mode
    doc_kind = (cfg.get("doc_kind") or cfg.get("doctype") or "").strip()
    parent_sheet_title = hints.get("sheet.parent_title") or (doc_kind if doc_kind else "Parent")
    child_sheet_title  = hints.get("sheet.child_title")  or (f"{doc_kind} Item" if doc_kind else "Child")

    wb = Workbook()

    # -------------------------
    # FLAT ONE-SHEET EXPORT
    # -------------------------
    if flat_headers:
        ws = wb.active
        ws.title = hints.get("sheet.flat_title") or "Import"
        ws.append(flat_headers)

        # Build static parent values (once)
        parent_vals_by_target = {target: meta.get(src, "") for src, target in parent_map.items()}

        # Parent ID value
        if parent_id_source:
            parent_id_value = meta.get(parent_id_source, "") or docname
        else:
            parent_id_value = docname

        for idx, r in enumerate(rows, start=1):
            line = {h: "" for h in flat_headers}

            # Fill ID columns if present in headers AND configured
            if id_col and (id_col in line):
                line[id_col] = parent_id_value
            if child_id_col and (child_id_col in line):
                line[child_id_col] = f"{parent_id_value}-{idx}"

            # Parent fields: only first row gets values when sparse
            if parent_map:
                for src, target in parent_map.items():
                    if target in line:
                        if flat_sparse_parent:
                            line[target] = parent_vals_by_target.get(target, "") if idx == 1 else ""
                        else:
                            line[target] = parent_vals_by_target.get(target, "")

            # Child fields (direct mapping)
            if child_map:
                for src, target in child_map.items():
                    if target in line:
                        v = r.get(src, "")
                        line[target] = "" if v is None else v
            else:
                # If no child_map, and your flat_headers include row keys directly, copy by header name
                for h in flat_headers:
                    if h not in line or (h in (id_col, child_id_col)):
                        continue
                    # don’t overwrite parent-mapped columns; only fill if empty
                    if line.get(h, "") == "" and isinstance(r, dict) and (h in r):
                        v = r.get(h, "")
                        line[h] = "" if v is None else v

            ws.append([line.get(h, "") for h in flat_headers])

        file_name = f"ReaderX-{docname}-flat.xlsx"

    # -------------------------
    # TWO-SHEET EXPORT
    # -------------------------
    else:
        # Sheet 1: Parent
        ws_parent = wb.active
        ws_parent.title = parent_sheet_title

        # Parent headers:
        #   1) If parent_map exists -> target order
        #   2) Else if hints.parent.headers exists -> use it
        #   3) Else derive from meta keys (sorted for determinism)
        if parent_map:
            parent_headers = list(parent_map.values())
            parent_src_keys = list(parent_map.keys())
            parent_values_row = [meta.get(src, "") for src in parent_src_keys]
        else:
            parent_headers = hints.get("parent.headers")
            if not parent_headers:
                parent_headers = sorted(meta.keys())
            parent_values_row = [meta.get(k, "") for k in parent_headers]

        # Write parent sheet
        ws_parent.append(parent_headers)
        ws_parent.append(parent_values_row)

        # Sheet 2: Child
        ws_child = wb.create_sheet(child_sheet_title)

        # Child headers:
        #   1) If child_map exists -> target order
        #   2) Else if hints.child.headers exists -> use it
        #   3) Else derive union of row keys (sorted)
        if child_map:
            child_headers = list(child_map.values())
            child_src_keys = list(child_map.keys())
            ws_child.append(child_headers)
            for r in rows:
                ws_child.append([r.get(src, "") for src in child_src_keys])
        else:
            child_headers = hints.get("child.headers")
            if not child_headers:
                child_headers = _stable_union_keys(rows)
            ws_child.append(child_headers)
            for r in rows:
                ws_child.append([r.get(h, "") for h in child_headers])

        file_name = f"ReaderX-{docname}.xlsx"

    # Save
    tmp = tempfile.gettempdir()
    xlsx_path = os.path.join(tmp, file_name)
    wb.save(xlsx_path)
    return xlsx_path, None, file_name
