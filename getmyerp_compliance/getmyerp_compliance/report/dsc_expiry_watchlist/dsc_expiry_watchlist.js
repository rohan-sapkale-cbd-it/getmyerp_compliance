frappe.query_reports["DSC Expiry Watchlist"] = {
    filters: [
        {
            fieldname: "window_days",
            label: __("Expiry Window"),
            fieldtype: "Select",
            options: "\n7\n15\n30\n60\n90",
            default: "30",
        },
        {
            fieldname: "establishment",
            label: __("Establishment"),
            fieldtype: "Link",
            options: "Compliance Establishment",
        },
        {
            fieldname: "renewal_owner",
            label: __("Renewal Owner"),
            fieldtype: "Link",
            options: "User",
        },
    ],
    formatter(value, row, column, data, default_formatter) {
        value = default_formatter(value, row, column, data);
        if (column.fieldname === "window_bucket" && data) {
            const colors = { Expired: "red", "0-7 Days": "red", "8-15 Days": "orange", "16-30 Days": "blue", ">30 Days": "green" };
            const c = colors[data.window_bucket] || "grey";
            return `<span class="indicator-pill ${c}">${value}</span>`;
        }
        return value;
    },
};
