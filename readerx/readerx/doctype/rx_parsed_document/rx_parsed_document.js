// Copyright (c) 2025, CognitionX Logic India Privte Limited and contributors
// For license information, please see license.txt

frappe.ui.form.on('RX Parsed Document', {
  onload(frm) {
    // Filter Format by Company + Document Kind
    frm.set_query('parsing_config', () => ({
      filters: {
        company: frm.doc.company || "",
        doc_kind: frm.doc.doc_kind || "",
        is_active: 1
      }
    }));
  },
  refresh(frm) {
    frm.clear_custom_buttons();
    frm.add_custom_button('Parse', () => run_parse_with_prompts(frm));
  },
  parsing_config: function(frm) {
      // Step 1: Clear both child tables
      frm.clear_table("manual_parent_values");
      frm.clear_table("manual_child_values");
      frm.refresh_field("manual_parent_values");
      frm.refresh_field("manual_child_values");

      if (!frm.doc.parsing_config) {
          // No config? Nothing more to do.
          return;
      }

      // Step 2: Update options for fieldname in both tables
      update_fieldname_options(frm, "manual_parent_values", "parent");
      update_fieldname_options(frm, "manual_child_values", "child");
  }
});

function update_fieldname_options(frm, child_table_fieldname, table_type) {
    frappe.call({
        method: "readerx.readerx.doctype.rx_parsed_document.rx_parsed_document.get_parsing_config_field_options",
        args: {
            parsing_config: frm.doc.parsing_config,
            table_type: table_type
        },
        callback: function(r) {
            if (!r.message || !Array.isArray(r.message)) return;

            const options = r.message.join("\n");
            console.log(options)

            // This now works safely — grids no longer share metadata!
            frm.fields_dict[child_table_fieldname].grid.update_docfield_property(
                "fieldname",
                "options",
                options
            );

            frm.refresh_field(child_table_fieldname);
        }
    });
}

async function run_parse_with_prompts(frm) {
  if (!frm.doc.company || !frm.doc.doc_kind || !frm.doc.parsing_config || !frm.doc.source_pdf) {
    frappe.msgprint('Please set Company, Document Kind, Format, and attach Source PDF.');
    return;
  }

  // Save before server call
  if (frm.is_new() || frm.is_dirty()) { await frm.save(); }

  frappe.call({
    method: 'readerx.api.rx.parse_document',
    type: 'POST',
    freeze: true,
    freeze_message: 'Parsing PDF…',
    args: {
      docname: frm.doc.name,
      company: frm.doc.company,
      doc_kind_code: frm.doc.doc_kind_code,
      parsing_config: frm.doc.parsing_config,
      file_url: frm.doc.source_pdf,
      enqueue: 0
    },
    callback: () => {
      frm.reload_doc();
      frappe.show_alert({ message: 'Parsing complete', indicator: 'green' });
    }
  });
}
