// Copyright (c) 2026, Manaa-Soft and contributors
// Commission Target Performance — UI only (no metric math; engine is Python).

frappe.query_reports["Commission Target Performance"] = {
	onload(report) {
		// Clear incompatible beneficiary dimension when type changes.
		const typeFilter = report.get_filter("beneficiary_type");
		if (typeFilter) {
			const prevOnChange = typeFilter.df.onchange;
			typeFilter.df.onchange = () => {
				if (typeof prevOnChange === "function") {
					prevOnChange.call(typeFilter);
				}
				const bt = report.get_filter_value("beneficiary_type");
				if (bt !== "Sales Person" && report.get_filter_value("sales_person")) {
					report.set_filter_value("sales_person", "");
				}
				if (bt !== "Sales Partner" && report.get_filter_value("sales_partner")) {
					report.set_filter_value("sales_partner", "");
				}
			};
		}

		report.page.add_inner_button(__("Open Reconciliation (Dry Run)"), () => {
			const filters = report.get_values() || {};
			frappe.call({
				method: "sales_commission_management.sales_commission_management.target_performance.get_target_progress_reconciliation",
				args: { filters },
				freeze: true,
				callback(r) {
					const msg = r.message || {};
					const rows = msg.rows || [];
					const mismatches = rows.filter((x) => x.status === "mismatch" || x.status === "missing");
					const missingSources = msg.missing_sources || {};
					const missingList = Array.isArray(missingSources.missing) ? missingSources.missing : (Array.isArray(missingSources) ? missingSources : []);
					const scanLimitReached = Boolean(missingSources.scan_limit_reached);
					const resultLimitReached = Boolean(missingSources.result_limit_reached);
					const coverageLimited = scanLimitReached || resultLimitReached;
					let missingHtml = "";
					if (coverageLimited) {
						const limitLabel = scanLimitReached ? __("scan limit") : __("result limit");
						missingHtml += `<p class="text-warning">${__("Coverage limited by {0}; not all invoices/allocations were scanned.", [frappe.utils.escape_html(limitLabel)])}</p>`;
					}
					if (missingList.length) {
						missingHtml += `
							<h5>${__("Missing / Unverifiable Sources")}</h5>
							<div style='overflow:auto;max-height:240px'>
							<table class='table table-bordered table-sm'>
								<thead><tr>
									<th>${__("Source Type")}</th>
									<th>${__("Source")}</th>
									<th>${__("Reason")}</th>
									<th>${__("Details")}</th>
									<th>${__("Remediation")}</th>
								</tr></thead><tbody>
									${missingList.map((m) => `<tr>
										<td>${frappe.utils.escape_html(m.source_type || "")}</td>
										<td>${frappe.utils.escape_html(m.source_name || "")}</td>
										<td>${frappe.utils.escape_html(m.reason || "")}</td>
										<td>${frappe.utils.escape_html(m.details || m.diagnostic_reason || "")}</td>
										<td>${frappe.utils.escape_html(m.remediation || m.guidance || m.remediation_guidance || "")}</td>
									</tr>`).join("")}
								</tbody></table></div>`;
					} else {
						const emptyMsg = coverageLimited
							? __("No missing or unverifiable sources detected in the scanned range.")
							: __("No missing or unverifiable sources detected.");
						missingHtml += `<p class="text-muted">${emptyMsg}</p>`;
					}
					const html = `
						<div>
							<p><b>${__("Scope")}:</b> ${frappe.utils.escape_html(msg.comparison_scope || "")}</p>
							<p><b>${__("Cutover")}:</b> ${frappe.utils.escape_html(msg.cutover_date || __("Not configured"))}</p>
							<p><b>${__("Compared rows")}:</b> ${rows.length} &nbsp; <b>${__("Mismatches/Missing")}:</b> ${mismatches.length}</p>
							<p class="text-muted">${__("Read-only diagnostic. No data was written.")}</p>
							${missingHtml}
						</div>`;
					const d = new frappe.ui.Dialog({
						title: __("Target Progress Reconciliation (Dry Run)"),
						size: "large",
						fields: [{ fieldtype: "HTML", fieldname: "summary", options: html }],
					});
					d.show();
				},
			});
		});
	},

	formatter(value, row, column, data, default_formatter) {
		let out = default_formatter(value, row, column, data);
		if (!data || !column) {
			return out;
		}

		if (column.fieldname === "status") {
			const color = {
				"Achieved": "green",
				"On Pace": "blue",
				"At Risk": "orange",
				"Not Started": "gray",
				"Incomplete": "red",
			}[value] || "gray";
			out = `<span class="indicator-pill ${color}">${frappe.utils.escape_html(value || "")}</span>`;
		}

		if (column.fieldname === "variance" || column.fieldname === "pacing_variance_pct") {
			const num = parseFloat(value);
			if (!Number.isNaN(num)) {
				const color = num < 0 ? "red" : (num > 0 ? "green" : "gray");
				out = `<span style="color: var(--${color === "gray" ? "text-muted" : color}-500); font-weight: 600;">${out}</span>`;
			}
		}

		if (column.fieldname === "achievement_pct") {
			const num = parseFloat(value);
			if (!Number.isNaN(num)) {
				const color = num >= 100 ? "green" : (num >= 70 ? "orange" : "red");
				out = `<span style="color: var(--${color}-500); font-weight: 600;">${out}</span>`;
			}
		}

		if (column.fieldname === "incomplete") {
			const incomplete = value === 1 || value === "1" || value === true || value === "True";
			out = incomplete ? `<span class="indicator-pill red">${__("Incomplete")}</span>` : `<span class="text-muted">-</span>`;
		}

		// Drill-down: clicking beneficiary opens details dialog (engine-sourced).
		if (column.fieldname === "beneficiary" && data.commission_target) {
			const label = frappe.utils.escape_html(value || "");
			out = `<a href="#" class="ctp-drilldown">${label}</a>`;
		}

		return out;
	},
};

$(document).on("click", ".ctp-drilldown", function (e) {
	e.preventDefault();
	const report = frappe.query_report;
	if (!report) return;
	const filters = report.get_values() || {};
	const idx = $(this).closest(".dt-row").attr("data-row-index");
	const data = (report.data || [])[parseInt(idx, 10)] || null;
	const row_key = data ? {
		commission_plan: data.commission_plan,
		commission_target: data.commission_target,
		beneficiary_type: data.beneficiary_type,
		beneficiary: data.beneficiary,
		target_metric: data.target_metric,
		period_from: data.period_from,
		period_to: data.period_to,
		target_scope: data.target_scope,
		credit_method: data.credit_method,
		currency_or_uom: data.currency_or_uom,
	} : {};

	frappe.call({
		method: "sales_commission_management.sales_commission_management.target_performance.get_target_performance_details",
		args: { filters, row_key, limit_start: 0, limit_page_length: 100 },
		freeze: true,
		callback(r) {
			const res = r.message || {};
			const rows = res.rows || [];
			const fields = [
				{ label: __("Posting Date"), fieldname: "posting_date", fieldtype: "Date" },
				{ label: __("Event Type"), fieldname: "event_type", fieldtype: "Data" },
				{ label: __("Status"), fieldname: "calculation_status", fieldtype: "Data" },
				{ label: __("Source Document"), fieldname: "source_document", fieldtype: "Dynamic Link", options: "source_doctype" },
				{ label: __("Source Type"), fieldname: "source_doctype", fieldtype: "Data" },
				{ label: __("Credited Amount"), fieldname: "credited_amount", fieldtype: "Currency" },
				{ label: __("Credited Qty"), fieldname: "credited_quantity", fieldtype: "Float" },
				{ label: __("Reversal"), fieldname: "is_reversal", fieldtype: "Check" },
				{ label: __("Reverses Event"), fieldname: "reverses_event", fieldtype: "Link", options: "Commission Target Progress Event" },
			];
			let html = `<p class="text-muted">${__("Showing up to 100 source progress events for the selected target bucket. Values are engine-sourced.")}</p>`;
			if (!rows.length) {
				html += `<p>${__("No progress events found for this bucket.")}</p>`;
			} else {
				html += "<div style='overflow:auto'><table class='table table-bordered table-sm'><thead><tr>";
				fields.forEach((f) => { html += `<th>${frappe.utils.escape_html(__(f.label))}</th>`; });
				html += "</tr></thead><tbody>";
				rows.forEach((ev) => {
					html += "<tr>";
					fields.forEach((f) => {
						let v = ev[f.fieldname];
						const hasPermInfo = ev.can_read_source !== undefined || ev.source_readable !== undefined
							|| ev.source_document_readable !== undefined || ev.show_source_link !== undefined
							|| ev.source_link_visible !== undefined || ev.has_source_read_permission !== undefined
							|| ev.can_read !== undefined || ev.has_read_permission !== undefined
							|| ev.source_document_visible !== undefined || ev.show_source_document_link !== undefined
							|| ev.source_link_allowed !== undefined;
						const canReadSource = hasPermInfo
							? (ev.can_read_source === true || ev.source_readable === true
								|| ev.source_document_readable === true || ev.show_source_link === true
								|| ev.source_link_visible === true || ev.has_source_read_permission === true
								|| ev.can_read === true || ev.has_read_permission === true
								|| ev.source_document_visible === true || ev.show_source_document_link === true
								|| ev.source_link_allowed === true)
							: true;
						if (f.fieldtype === "Dynamic Link" && v && ev.source_doctype) {
							if (canReadSource) {
								const link = frappe.utils.get_form_link(ev.source_doctype, v);
								v = `<a href="${link}" target="_blank">${frappe.utils.escape_html(v)}</a>`;
							} else {
								v = frappe.utils.escape_html(v == null ? "" : String(v));
							}
						} else if (f.fieldtype === "Link" && v) {
							v = `<a href="${frappe.utils.get_form_link(f.options, v)}" target="_blank">${frappe.utils.escape_html(v)}</a>`;
						} else {
							v = frappe.utils.escape_html(v == null ? "" : String(v));
						}
						html += `<td>${v}</td>`;
					});
					html += "</tr>";
				});
				html += "</tbody></table></div>";
			}
			const d = new frappe.ui.Dialog({
				title: __("Target Progress Details"),
				size: "extra-large",
				fields: [{ fieldtype: "HTML", fieldname: "details", options: html }],
			});
			d.show();
		},
	});
});
