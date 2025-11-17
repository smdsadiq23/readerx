# Copyright (c) 2025, CognitionX Logic India Privte Limited and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class RXParsedDocument(Document):
    def validate(self):
        if not self.parsing_config:
            return

        # Step 1: Get RX Parsing Config
        try:
            parsing_config_doc = frappe.get_doc("RX Parsing Config", self.parsing_config)
        except frappe.DoesNotExistError:
            frappe.throw(f"Parsing Config '{self.parsing_config}' not found.")

        # Step 2: Get linked Taxonomy Mapping name
        taxonomy = getattr(parsing_config_doc, "taxonomy", None)
        if not taxonomy:
            frappe.throw(f"Field 'taxonomy' is not set in Parsing Config '{self.parsing_config}'.")

        # Step 3: Fetch valid fieldnames using taxonomy (NOT parsing_config)
        valid_parent_fields = set(
            frappe.get_all(
                "RX Manual Parent Default Row",
                filters={"parent": taxonomy},
                pluck="fieldname"
            )
        )
        valid_child_fields = set(
            frappe.get_all(
                "RX Manual Child Default Row",
                filters={"parent": taxonomy},
                pluck="fieldname"
            )
        )

        # Step 4: Validate parent values
        for row in self.manual_parent_values:
            if row.fieldname and row.fieldname not in valid_parent_fields:
                frappe.throw(
                    f"Invalid fieldname '{row.fieldname}' in Parent Values. "
                    f"Allowed: {sorted(valid_parent_fields)}"
                )

        # Step 5: Validate child values
        for row in self.manual_child_values:
            if row.fieldname and row.fieldname not in valid_child_fields:
                frappe.throw(
                    f"Invalid fieldname '{row.fieldname}' in Child Values. "
                    f"Allowed: {sorted(valid_child_fields)}"
                )


@frappe.whitelist()
def get_parsing_config_field_options(parsing_config, table_type):
    """
    Returns fieldname options.
    table_type: 'parent' → RX Parent Manual Value
                'child'  → RX Child Manual Value
    """
    if not parsing_config:
        return []

    # Fetch RX Parsing Config → get .taxonomy
    try:
        parsing_doc = frappe.get_doc("RX Parsing Config", parsing_config)
        taxonomy = parsing_doc.taxonomy
        if not taxonomy:
            return []
    except Exception:
        return []

    # Map table_type to the correct Default Row doctype
    if table_type == "parent":
        default_row_doctype = "RX Manual Parent Default Row"
    elif table_type == "child":
        default_row_doctype = "RX Manual Child Default Row"
    else:
        return []

    return frappe.get_all(
        default_row_doctype,
        filters={"parent": taxonomy},
        pluck="fieldname"
    )