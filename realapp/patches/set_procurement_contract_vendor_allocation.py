import frappe


def execute():
	# vendor_allocation is now mandatory. Backfill legacy contracts:
	#   exactly one distinct row supplier -> Single (header supplier = that supplier)
	#   otherwise                         -> Multiple
	# Runs after move_procurement_contract_party_to_schedule_supplier.
	if not frappe.db.has_column("Procurement Contract", "vendor_allocation"):
		return

	contracts = frappe.get_all(
		"Procurement Contract",
		filters={"vendor_allocation": ["in", ["", None]]},
		pluck="name",
	)
	for name in contracts:
		suppliers = frappe.get_all(
			"Procurement Contract Schedule Item",
			filters={"parent": name, "parenttype": "Procurement Contract", "supplier": ["is", "set"]},
			pluck="supplier",
			distinct=True,
		)
		if len(suppliers) == 1:
			values = {"vendor_allocation": "Single", "supplier": suppliers[0]}
		else:
			values = {"vendor_allocation": "Multiple", "supplier": None}
		frappe.db.set_value("Procurement Contract", name, values, update_modified=False)
