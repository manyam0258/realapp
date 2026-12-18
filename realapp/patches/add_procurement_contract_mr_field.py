from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	# Separate patch so sites that already ran add_procurement_contract_custom_fields
	# still get the field on Material Request.
	create_custom_fields(
		{
			"Material Request": [
				{
					"fieldname": "custom_procurement_contract",
					"label": "Procurement Contract",
					"fieldtype": "Link",
					"options": "Procurement Contract",
					"insert_after": "material_request_type",
				}
			],
		},
		update=True,
	)
