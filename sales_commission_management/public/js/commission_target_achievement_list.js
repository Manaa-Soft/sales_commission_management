frappe.listview_settings["Commission Target Achievement"] = {
	onload(listview) {
		if (listview.view !== "List") return;

		listview.page.add_inner_button(__("Rebuild Achievements"), () => {
			show_rebuild_dialog(listview);
		});

		listview.page.add_inner_button(__("Check Rebuild Status"), () => {
			show_rebuild_status_dialog();
		});
	},
};

function show_rebuild_dialog(listview) {
	const default_company = frappe.defaults.get_user_default("Company") || "";

	const dialog = new frappe.ui.Dialog({
		title: __("Rebuild Target Achievements"),
		fields: [
			{
				fieldname: "company",
				label: __("Company"),
				fieldtype: "Link",
				options: "Company",
				reqd: 1,
				default: default_company,
				description: __("Required scope. Rebuild runs in the background for the selected company."),
			},
			{
				fieldname: "commission_plan",
				label: __("Commission Plan"),
				fieldtype: "Link",
				options: "Commission Plan",
				get_query() {
					const company = dialog.get_value("company");
					return company ? { filters: { company } } : {};
				},
			},
			{
				fieldname: "fiscal_year",
				label: __("Fiscal Year"),
				fieldtype: "Link",
				options: "Fiscal Year",
			},
		],
		primary_action_label: __("Rebuild"),
		primary_action(values) {
			dialog.hide();
			frappe.call({
				method: "sales_commission_management.sales_commission_management.target_performance.rebuild_target_achievements",
				args: {
					filters: {
						company: values.company || null,
						commission_plan: values.commission_plan || null,
						fiscal_year: values.fiscal_year || null,
					},
					run_in_background: 1,
				},
				freeze: true,
				freeze_message: __("Queuing target achievement rebuild..."),
				callback(r) {
					const msg = r.message || {};
					if (!msg.queued) {
						frappe.msgprint({
							title: __("Rebuild Complete"),
							indicator: "green",
							message: __("Created/Updated: {0}", [Number.parseInt(msg.created_or_updated || 0, 10) || 0]),
						});
						listview.refresh();
						return;
					}

					const job_id = frappe.utils.escape_html(msg.job_id || "");
					frappe.msgprint({
						title: __("Rebuild Queued"),
						indicator: "blue",
						message:
							__("Target achievement rebuild was queued.") +
							"<br><br>" +
							__("Job ID: {0}", ["<code>" + job_id + "</code>"]) +
							"<br><br>" +
							__("Use <b>Check Rebuild Status</b> to monitor progress."),
					});
				},
			});
		},
	});

	dialog.show();
}

function show_rebuild_status_dialog() {
	const dialog = new frappe.ui.Dialog({
		title: __("Check Rebuild Status"),
		fields: [
			{
				fieldname: "job_id",
				label: __("Job ID"),
				fieldtype: "Data",
				reqd: 1,
				onchange() {
					dialog.fields_dict.status_html.$wrapper.empty();
				},
			},
			{
				fieldname: "status_html",
				fieldtype: "HTML",
			},
		],
		primary_action_label: __("Check Status"),
		primary_action(values) {
			frappe.call({
				method: "sales_commission_management.sales_commission_management.target_performance.get_target_achievement_rebuild_job_status",
				args: { job_id: values.job_id },
				freeze: true,
				callback(r) {
					const msg = r.message || {};
					const raw_status = String(msg.status || "unknown").toLowerCase();
					const status = frappe.utils.escape_html(raw_status);
					const started = frappe.utils.escape_html(msg.started_at || "-");
					const ended = frappe.utils.escape_html(msg.ended_at || "-");
					const error = msg.error ? "<p><b>" + __("Error") + ":</b> " + frappe.utils.escape_html(msg.error) + "</p>" : "";
					let note = "";
					if (raw_status === "not_found") {
						note =
							"<p class='text-muted'>" +
							__("Job not found. It may have expired, or the Job ID is invalid. RQ job status is retained for a limited time.") +
							"</p>";
					} else if (raw_status === "failed") {
						note =
							"<p class='text-muted'>" +
							__("The background job failed. Check Error Log for the server-side traceback.") +
							"</p>";
					}
					dialog.fields_dict.status_html.$wrapper.html(
						"<div class='frappe-control'>" +
							"<p><b>" + __("Status") + ":</b> " + status + "</p>" +
							"<p><b>" + __("Started At") + ":</b> " + started + "</p>" +
							"<p><b>" + __("Ended At") + ":</b> " + ended + "</p>" +
							error +
							note +
						"</div>"
					);
				},
			});
		},
	});

	dialog.show();
}
