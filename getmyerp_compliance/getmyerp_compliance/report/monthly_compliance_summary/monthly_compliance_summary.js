frappe.query_reports["Monthly Compliance Summary"] = {
    filters: [
        { fieldname: "period", label: __("Wage Period (YYYY-MM)"), fieldtype: "Data" },
        { fieldname: "service_type", label: __("Service Type"), fieldtype: "Link", options: "Compliance Service Type" },
        { fieldname: "assigned_to", label: __("Assigned Processor"), fieldtype: "Link", options: "User" },
    ],
};
