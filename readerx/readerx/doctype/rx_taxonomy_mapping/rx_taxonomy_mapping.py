# Copyright (c) 2025, CognitionX Logic India Privte Limited and contributors
# For license information, please see license.txt

import json, frappe
from frappe.model.document import Document

class RXTaxonomyMapping(Document):
    def validate(self):
        for f in ("header_regex_json","parent_field_map_json","child_field_map_json"):
            val = (self.get(f) or "").strip()
            if not val: continue
            try: json.loads(val)
            except Exception as e:
                frappe.throw(f"{f} is not valid JSON. Escape backslashes as \\\\.\n{e}")

