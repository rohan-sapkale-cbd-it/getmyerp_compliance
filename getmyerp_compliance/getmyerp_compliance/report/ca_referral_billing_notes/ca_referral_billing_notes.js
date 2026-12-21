frappe.query_reports["CA Referral Billing Notes"] = {
    filters: [
        {
            fieldname: "client_category",
            label: __("Client Category"),
            fieldtype: "Select",
            options: "\nDirect\nCA Referred\nGroup Branch\nConsultant\nOther",
        },
        {
            fieldname: "invoice_bill_to",
            label: __("Invoice Bill To"),
            fieldtype: "Select",
            options: "\nClient\nCA\nGroup Parent\nOther",
        },
    ],
};
