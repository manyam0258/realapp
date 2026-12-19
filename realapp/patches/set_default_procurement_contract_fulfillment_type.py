import frappe


def execute():
	# fulfillment_type is now mandatory (default "All"); backfill legacy blanks so
	# "Update" on already-submitted contracts doesn't fail the mandatory check.
	frappe.db.sql(
		"""
		update `tabProcurement Contract`
		set fulfillment_type = 'All'
		where ifnull(fulfillment_type, '') = ''
		"""
	)
