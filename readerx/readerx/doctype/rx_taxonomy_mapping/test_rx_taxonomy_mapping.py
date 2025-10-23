# Copyright (c) 2025, CognitionX Logic India Privte Limited and Contributors
# See license.txt

import frappe
from frappe.model.document import Document

class RXTaxonomyMapping(Document):
    # Back-compat shim: legacy code may try to read these JSON fields.
    @property
    def header_regex_json(self):
        return None

    @property
    def parent_field_map_json(self):
        return None

    @property
    def child_field_map_json(self):
        return None

    @property
    def manual_parent_defaults_json(self):
        return None

    @property
    def manual_child_defaults_json(self):
        return None

    def validate(self):
        pass
