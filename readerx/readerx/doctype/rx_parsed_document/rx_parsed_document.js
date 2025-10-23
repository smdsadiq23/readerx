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
  }
});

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
