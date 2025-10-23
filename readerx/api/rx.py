# readerx/api/rx.py
import json
import frappe
from typing import Optional

from readerx.readerx.doctype.rx_parsing_config.loader import load_config_by_name, load_best_configs
from readerx.parsers.registry import get_parser_for
from readerx.utils.jsonutil import parse_json_relaxed
from readerx.utils.enrich import extract_manuals, merge_parent, merge_child
from readerx.utils.excel_writer import render_frappe_import


@frappe.whitelist(methods=["POST"])
def parse_document(
    company: str,
    doc_kind_code: str,
    docname: str,
    filedoc: Optional[str] = None,
    file_url: Optional[str] = None,
    parsing_config: Optional[str] = None,
    enqueue: int = 0,
):
    """Parse an uploaded PDF using the selected Format (Parsing Config).
    - Pulls the linked Taxonomy via the loader (row-driven).
    - Merges Taxonomy defaults -> per-doc overrides -> parsed values (parsed wins).
    - Persists parsed rows and attaches an XLSX (flattened if export headers specified).
    """
    parent = frappe.get_doc("RX Parsed Document", docname)

    # Resolve the File from the attach URL
    if not filedoc and file_url:
        filedoc = frappe.db.get_value("File", {"file_url": file_url}, "name")
    if not filedoc:
        frappe.throw("Could not resolve uploaded PDF (need file_url or filedoc).")

    pdf_path = frappe.get_doc("File", filedoc).get_full_path()

    def _run():
        try:
            parent.status = "Processing"
            parent.save(ignore_permissions=True)

            # Load config (Format) + linked Taxonomy
            if parsing_config:
                cfg_row = load_config_by_name(parsing_config, doc_kind_code)
                if not cfg_row:
                    frappe.throw(f"Parsing Config '{parsing_config}' not found or inactive.")
                configs = [cfg_row]
            else:
                configs = load_best_configs(company, doc_kind_code)
                if not configs:
                    frappe.throw("No active Parsing Config for this Company + Doc Kind.")

            cfg = configs[0]["cfg"]
            parser = get_parser_for(doc_kind_code)

            # Parse PDF
            parsed = parser.parse(pdf_path, cfg)

            # Merge defaults (taxonomy) + per-doc overrides + parsed values
            tax_parent_defaults = parse_json_relaxed(cfg.get("manual_parent_defaults"), {})
            tax_child_defaults = parse_json_relaxed(cfg.get("manual_child_defaults"), {})
            doc_parent_over, doc_child_over = extract_manuals(parent)

            merged_meta = merge_parent(parsed.get("meta") or {}, tax_parent_defaults, doc_parent_over)
            merged_rows = [merge_child(r, tax_child_defaults, doc_child_over) for r in (parsed.get("rows") or [])]
            parsed["meta"], parsed["rows"] = merged_meta, merged_rows

            # Persist outcome
            parent.parser_used = parser.key
            parent.raw_json = json.dumps({"meta": merged_meta, "rows_count": len(merged_rows)}, ensure_ascii=False)
            parent.set("rows", [])
            for i, r in enumerate(merged_rows, start=1):
                parent.append("rows", {"row_idx": i, "row_json": json.dumps(r, ensure_ascii=False)})

            # Attach Excel
            xlsx_path, file_url_out, file_name = render_frappe_import(parent.name, parsed, cfg)
            with open(xlsx_path, "rb") as fh:
                f = frappe.get_doc({
                    "doctype": "File",
                    "file_name": file_name,
                    "is_private": 1,
                    "content": fh.read(),
                    "attached_to_doctype": "RX Parsed Document",
                    "attached_to_name": parent.name
                }).insert(ignore_permissions=True)

            parent.generated_excel = f.file_url
            parent.status = "Complete"
            parent.save(ignore_permissions=True)
            return {"name": parent.name, "download_url": file_url_out}
        except Exception:
            parent.status = "Failed"
            parent.log = frappe.get_traceback()
            parent.save(ignore_permissions=True)
            frappe.log_error(parent.log, "ReaderX parse failure")
            raise

    return frappe.enqueue(_run, queue="long", timeout=1200) if int(enqueue) else _run()
