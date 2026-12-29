// Performance Target Achievement — UI only (no metric math; engine is Python).

frappe.query_reports["Performance Target Achievement"] = {
	formatter(value, row, column, data, default_formatter) {
		let out = default_formatter(value, row, column, data);
		if (!data || !column) {
			return out;
		}

		if (column.fieldname === "attainment_pct") {
			const num = parseFloat(value);
			if (!Number.isNaN(num)) {
				const color = num >= 100 ? "green" : (num >= 70 ? "orange" : "red");
				out = `<span style="color: var(--${color}-500); font-weight: 600;">${out}</span>`;
			}
		}

		if (column.fieldname === "measurement_status") {
			const color = {
				"Complete": "green",
				"Incomplete": "red",
				"No Evidence": "gray",
			}[value] || "gray";
			out = `<span class="indicator-pill ${color}">${frappe.utils.escape_html(value || "")}</span>`;
		}

		return out;
	},
};