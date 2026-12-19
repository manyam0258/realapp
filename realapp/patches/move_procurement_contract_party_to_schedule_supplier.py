import frappe


def execute():
	# Header party_type / party_name were removed in favour of line-item suppliers.
	# Frappe keeps the old DB columns, so copy the header Supplier into any schedule
	# row that has no supplier yet, so existing contracts keep working.
	if not frappe.db.has_column("Procurement Contract", "party_name"):
		return
	if not frappe.db.has_column("Procurement Contract Schedule Item", "supplier"):
		return

	frappe.db.sql(
		"""
		update `tabProcurement Contract Schedule Item` row
		inner join `tabProcurement Contract` pc on pc.name = row.parent
		set row.supplier = pc.party_name
		where row.parenttype = 'Procurement Contract'
			and pc.party_type = 'Supplier'
			and ifnull(pc.party_name, '') != ''
			and ifnull(row.supplier, '') = ''
		"""
	)
