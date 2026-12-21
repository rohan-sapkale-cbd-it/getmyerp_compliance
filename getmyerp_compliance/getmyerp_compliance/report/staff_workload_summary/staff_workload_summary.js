frappe.query_reports["Staff Workload Summary"] = {
    filters: [
        { fieldname: "period", label: __("Wage Period (YYYY-MM)"), fieldtype: "Data" },
        { fieldname: "service_type", label: __("Service Type"), fieldtype: "Link", options: "Compliance Service Type" },
    ],
};
