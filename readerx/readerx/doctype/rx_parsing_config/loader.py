import json
import frappe

def _doc_kind_name(code: str) -> str:
    name = frappe.get_value("RX Document Kind", {"doc_kind_code": (code or "").upper()}, "name")
    if not name:
        frappe.throw(f"RX Document Kind with code '{code}' not found")
    return name

def _tax_to_dicts(tax):
    header = {r.key: r.pattern for r in (tax.header_regex_rows or []) if r.key and r.pattern}
    parent_map = {r.source_key: r.target_label for r in (tax.parent_map_rows or []) if r.source_key and r.target_label}
    child_map  = {r.source_key: r.target_label for r in (tax.child_map_rows or []) if r.source_key and r.target_label}
    parent_defaults = {r.fieldname: r.value for r in (tax.manual_parent_default_rows or []) if r.fieldname}
    child_defaults  = {r.fieldname: r.value for r in (tax.manual_child_default_rows or []) if r.fieldname}
    return header, parent_map, child_map, parent_defaults, child_defaults

def _maybe_json(val):
    if not isinstance(val, str):
        return val
    s = val.strip()
    if not s:
        return s
    if s[0] in "[{":
        try:
            return json.loads(s)
        except Exception:
            return val
    return val

def _set_nested(d, dotted_key, value):
    """Allow hint keys like 'output_keys.color' to become {'output_keys': {'color': value}}"""
    parts = dotted_key.split(".")
    cur = d
    for p in parts[:-1]:
        if p not in cur or not isinstance(cur[p], dict):
            cur[p] = {}
        cur = cur[p]
    cur[parts[-1]] = value

def _pc_to_hints(pc):
    # Keywords
    any_tokens = [r.token for r in (pc.keyword_rows or []) if (r.group or "").lower() == "any" and r.token]
    all_tokens = [r.token for r in (pc.keyword_rows or []) if (r.group or "").lower() == "all" and r.token]

    # Column hints (flat KV, but we’ll coerce JSON-looking strings and dotted keys)
    hints = {}
    for r in (pc.column_hint_rows or []):
        if not r.hint_key:
            continue
        val = _maybe_json(r.hint_value)
        if "." in (r.hint_key or ""):
            _set_nested(hints, r.hint_key, val)
        else:
            hints[r.hint_key] = val

    # Matrix hints
    matrix = {}
    aliases = []
    for r in (pc.matrix_hint_rows or []):
        p = (r.param or "").strip()
        if not p:
            continue
        if p == "size_col_alias":
            aliases.append(r.value)
        else:
            matrix[p] = r.value
    if aliases:
        matrix["size_col_aliases"] = aliases
    if matrix:
        hints["matrix"] = matrix

    # Export headers (ordering)
    ordered = sorted(
        [(r.position or 0, r.header_label) for r in (pc.export_header_rows or []) if r.header_label],
        key=lambda x: x[0]
    )
    if ordered:
        hints["target_flat_headers"] = [lab for _, lab in ordered]

    # Optional: surface keywords
    if any_tokens:
        hints["keywords_any"] = any_tokens
    if all_tokens:
        hints["keywords_all"] = all_tokens

    # Coerce some common list-ish strings if they slipped through
    for lk in ("header_aliases", "ignored_labels"):
        if lk in hints and isinstance(hints[lk], str):
            hints[lk] = [t.strip() for t in hints[lk].split(",") if t.strip()]

    return hints

def _merge_row(doc_kind_code: str, doc_kind_name: str, pc, tax):
    header, parent_map, child_map, pdef, cdef = _tax_to_dicts(tax)
    hints = _pc_to_hints(pc)
    return {
        "name": pc.name,
        "doc_kind_code": doc_kind_code.lower(),
        "doc_kind_name": doc_kind_name,
        "cfg": {
            "header_regex_json": header,
            "parent_field_map_json": parent_map,
            "child_field_map_json": child_map,
            "manual_parent_defaults": pdef,
            "manual_child_defaults": cdef,
            "layout_type": pc.layout_type,
            "column_hints_json": hints,
            # "template_name": pc.template_name,
            # "template_file": pc.template_file
        }
    }

def load_config_by_name(parsing_config_name: str, doc_kind_code: str):
    doc_kind_name = _doc_kind_name(doc_kind_code)
    pc = frappe.get_doc("RX Parsing Config", parsing_config_name)
    if pc.doc_kind != doc_kind_name or not pc.is_active:
        return None
    tax = frappe.get_doc("RX Taxonomy Mapping", pc.taxonomy)
    return _merge_row(doc_kind_code, doc_kind_name, pc, tax)

def load_best_configs(company: str, doc_kind_code: str):
    doc_kind_name = _doc_kind_name(doc_kind_code)
    pcs = frappe.get_all(
        "RX Parsing Config",
        filters={"company": company, "doc_kind": doc_kind_name, "is_active": 1},
        fields=["name"],
        order_by="modified desc"
    )
    out = []
    for r in pcs:
        pc = frappe.get_doc("RX Parsing Config", r["name"])
        tax = frappe.get_doc("RX Taxonomy Mapping", pc.taxonomy)
        out.append(_merge_row(doc_kind_code, doc_kind_name, pc, tax))
    return out
