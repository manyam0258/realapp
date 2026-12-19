from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	field = {
		"fieldname": "custom_procurement_contract",
		"label": "Procurement Contract",
		"fieldtype": "Link",
		"options": "Procurement Contract",
		"insert_after": "supplier",
	}
	create_custom_fields(
		{
			"Purchase Order": [dict(field)],
			"Purchase Receipt": [dict(field)],
		},
		update=True,
	)
