# Copyright (c) 2025, CognitionX Logic India Privte Limited and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

class RXParsingConfig(Document):
    # Back-compat shim: legacy code may try to read these JSON fields.
    # We migrated to child tables, so just return None (loader builds hints dict).
    @property
    def column_hints_json(self):
        return None

    @property
    def keywords_any(self):
        return None

    @property
    def keywords_all(self):
        return None

    # If you had previous validate() logic that referenced those fields,
    # make sure it doesn't assume they exist anymore.
    def validate(self):
        pass
