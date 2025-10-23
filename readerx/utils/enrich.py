from typing import Dict, Tuple

def _kv_to_dict(table) -> Dict[str, str]:
    d = {}
    for r in (table or []):
        key = (getattr(r, "fieldname", None) or r.get("fieldname") or "").strip()
        if key:
            d[key] = getattr(r, "value", None) if hasattr(r, "value") else r.get("value")
    return d

def extract_manuals(parsed_doc) -> Tuple[Dict[str, str], Dict[str, str]]:
    parent = _kv_to_dict(getattr(parsed_doc, "manual_parent_values", []))
    child = _kv_to_dict(getattr(parsed_doc, "manual_child_values", []))
    return parent, child

def merge_parent(meta_pdf: dict, tax_defaults: Dict[str, str], doc_overrides: Dict[str, str]) -> dict:
    out = dict(tax_defaults or {})
    for k, v in (doc_overrides or {}).items():
        if v not in (None, ""):
            out[k] = v
    for k, v in (meta_pdf or {}).items():
        if v not in (None, ""):
            out[k] = v
    return out

def merge_child(row_pdf: dict, tax_defaults: Dict[str, str], doc_overrides: Dict[str, str]) -> dict:
    out = dict(tax_defaults or {})
    for k, v in (doc_overrides or {}).items():
        if v not in (None, ""):
            out[k] = v
    for k, v in (row_pdf or {}).items():
        if v not in (None, ""):
            out[k] = v
    return out

    return out
