from frappe import _

def get_data(doc=None):
    items = []
    if doc:
        if doc.fulfillment_type in ["Material Request", "All"]:
            items.append("Material Request")
        if doc.fulfillment_type in ["Purchase Order", "Both", "All"]:
            items.append("Purchase Order")
        if doc.fulfillment_type in ["Purchase Receipt", "Both", "All"]:
            items.append("Purchase Receipt")
    else:
        items = ["Material Request", "Purchase Order", "Purchase Receipt"]

    return {
        "fieldname": "custom_procurement_contract",
        "transactions": [
            {
                "label": _("Fulfillment"),
                "items": items,
            }
        ],
    }