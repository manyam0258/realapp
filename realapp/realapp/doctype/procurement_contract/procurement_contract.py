# Copyright (c) 2026, surendhranath and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.utils import flt, fmt_money, getdate, nowdate

PERCENTAGE_TOLERANCE = 0.05
AMOUNT_TOLERANCE = 0.05


class ProcurementContract(Document):
    def validate(self):
        self.validate_dates()
        self.sync_vendor_allocation()
        self.calculate_deviation_and_schedule()

    def sync_vendor_allocation(self):
        if self.vendor_allocation == "Single":
            if not self.supplier:
                frappe.throw(
                    _("Supplier is mandatory when Vendor Allocation is Single."), title=_("Supplier Required")
                )
            for row in self.schedules or []:
                row.supplier = self.supplier
        elif self.vendor_allocation == "Multiple":
            # Suppliers live on the schedule rows
            self.supplier = None

    def validate_dates(self):
        if self.start_date and self.end_date and getdate(self.end_date) < getdate(self.start_date):
            frappe.throw(_("End Date cannot be before Start Date."), title=_("Invalid Dates"))

    def before_update_after_submit(self):
        # Runs before the DB write on "Update" of a submitted doc (validate is not
        # called in that flow, and on_update_after_submit runs after the write).
        self.sync_vendor_allocation()
        self.calculate_deviation_and_schedule()

    def calculate_extensions(self):
        self.total_extension_value = flt(sum(flt(row.additional_value) for row in self.get("extensions") or []), 2)

        dates = [getdate(row.extended_end_date) for row in self.get("extensions") or [] if row.extended_end_date]
        if self.start_date:
            for d in dates:
                if d < getdate(self.start_date):
                    frappe.throw(
                        _("Extended End Date {0} cannot be before the contract Start Date {1}.").format(
                            frappe.format(d, "Date"), frappe.format(self.start_date, "Date")
                        ),
                        title=_("Invalid Extension"),
                    )
        self.extended_end_date = max(dates) if dates else None

    def calculate_deviation_and_schedule(self):
        self.calculate_extensions()
        base = flt(self.total_contract_value)
        self.deviation_amount = flt(self.deviation_amount)
        self.deviation_percentage = (self.deviation_amount / base * 100) if base else 0
        self.revised_contract_value = flt(base + self.deviation_amount + flt(self.total_extension_value))

        if self.revised_contract_value < 0:
            frappe.throw(
                _("Revised Contract Value cannot be negative (currently {0}). Check the deviation and extensions.").format(
                    self.revised_contract_value
                ),
                title=_("Invalid Contract Value"),
            )

        if not self.schedules:
            return

        if self.distribution_method == "Equal":
            self.distribute_equally()
        elif self.distribution_method == "Percentage":
            self.validate_schedule_percentages()
            self.distribute_by_percentage()
        elif self.distribution_method == "Fixed Amount":
            self.sync_fixed_amounts()
            self.validate_fixed_amount_total()

    def distribute_equally(self):
        # Mirrors the JS split: last row absorbs rounding so totals are exact
        revised = flt(self.revised_contract_value)
        count = len(self.schedules)
        per_row_amount = flt(revised / count, 2)
        equal_pct = flt(100 / count, 2)
        for idx, row in enumerate(self.schedules):
            is_last = idx == count - 1
            qty = flt(row.qty) or 1
            row.qty = qty
            row.amount = flt(revised - per_row_amount * (count - 1), 2) if is_last else per_row_amount
            row.percentage = flt(100 - equal_pct * (count - 1), 2) if is_last else equal_pct
            row.rate = flt(row.amount / qty, 2)

    def sync_fixed_amounts(self):
        # Amount is the source of truth; rate and percentage are derived from it
        revised = flt(self.revised_contract_value)
        for row in self.schedules:
            qty = flt(row.qty) or 1
            row.qty = qty
            amount = flt(row.amount)
            if not amount and flt(row.rate) > 0:
                row.amount = flt(qty * flt(row.rate), 2)
            elif amount and amount != flt(qty * flt(row.rate), 2):
                row.rate = flt(amount / qty, 2)
            row.percentage = flt(flt(row.amount) / revised * 100, 2) if revised > 0 else 0

    def validate_fixed_amount_total(self):
        schedule_total = flt(sum(flt(row.amount) for row in self.schedules), 2)
        revised = flt(self.revised_contract_value, 2)
        difference = flt(schedule_total - revised, 2)
        if abs(difference) > AMOUNT_TOLERANCE:
            frappe.throw(
                _(
                    "Total of schedule amounts ({0}) must equal the Revised Contract Value ({1}). Difference: {2}."
                ).format(schedule_total, revised, difference),
                title=_("Invalid Schedule Distribution"),
            )

    def validate_schedule_percentages(self):
        total_pct = sum(flt(row.percentage) for row in self.schedules)
        if abs(total_pct - 100) > PERCENTAGE_TOLERANCE:
            frappe.throw(
                _("Total of schedule percentages must be 100%. Current total is {0}%.").format(
                    flt(total_pct, 2)
                ),
                title=_("Invalid Schedule Distribution"),
            )

    def distribute_by_percentage(self):
        revised = flt(self.revised_contract_value)
        for row in self.schedules:
            qty = flt(row.qty) if flt(row.qty) > 0 else 1
            row.qty = qty
            row.amount = flt(revised * flt(row.percentage) / 100, row.precision("amount"))
            row.rate = flt(row.amount / qty, row.precision("rate"))


@frappe.whitelist()
def make_purchase_order(source_name, target_doc=None, supplier=None):
    return make_purchase_document(source_name, "Purchase Order", target_doc, supplier)


@frappe.whitelist()
def make_purchase_receipt(source_name, target_doc=None, supplier=None):
    return make_purchase_document(source_name, "Purchase Receipt", target_doc, supplier)


@frappe.whitelist()
def make_material_request(source_name, target_doc=None, supplier=None):
    return make_purchase_document(source_name, "Material Request", target_doc, supplier)


# Which fulfillment_type values allow each document
ALLOWED_FULFILLMENT = {
    "Purchase Order": ["Purchase Order", "Both", "All"],
    "Purchase Receipt": ["Purchase Receipt", "Both", "All"],
    "Material Request": ["Material Request", "All"],
}

ITEM_FIELD_MAPS = {
    "Purchase Order": {
        "item_code": "item_code",
        "qty": "qty",
        "uom": "uom",
        "rate": "rate",
        "to_date": "schedule_date",
    },
    "Purchase Receipt": {
        "item_code": "item_code",
        "qty": "qty",
        "uom": "uom",
        "rate": "rate",
    },
    "Material Request": {
        "item_code": "item_code",
        "qty": "qty",
        "uom": "uom",
        "rate": "rate",
        "to_date": "schedule_date",
    },
}


def get_contract_suppliers(contract):
    """Distinct non-empty suppliers across schedule rows, in row order."""
    suppliers = []
    for row in contract.schedules or []:
        s = row.get("supplier")
        if s and s not in suppliers:
            suppliers.append(s)
    return suppliers


def make_purchase_document(source_name, target_doctype, target_doc=None, supplier=None):
    contract = frappe.get_doc("Procurement Contract", source_name)

    # Validate that this contract allows this document type
    # Blank (legacy contracts) behaves like "All", matching the form's Create menu
    if (contract.fulfillment_type or "All") not in ALLOWED_FULFILLMENT[target_doctype]:
        frappe.throw(_("This contract is not configured to create {0}s.").format(_(target_doctype)))

    is_material_request = target_doctype == "Material Request"

    # From the Create button, the chosen supplier arrives via open_mapped_doc args;
    # Single-vendor contracts fall back to the header supplier
    supplier = supplier or (frappe.flags.args or {}).get("supplier")
    if not supplier and contract.get("vendor_allocation") == "Single" and not is_material_request:
        supplier = contract.get("supplier")
    suppliers = get_contract_suppliers(contract)
    if is_material_request:
        # MR has no supplier: blank supplier = all rows, otherwise only that supplier's rows
        if supplier and supplier not in suppliers:
            frappe.throw(_("Supplier {0} is not part of this contract.").format(frappe.bold(supplier)))
    else:
        # PO / PR: a supplier is mandatory (inferred only when the schedule has exactly one)
        if not suppliers:
            frappe.throw(
                _("Please select a Supplier on at least one Contract Schedule row first."),
                title=_("Supplier Required"),
            )
        if not supplier:
            if len(suppliers) > 1:
                frappe.throw(
                    _("This contract has multiple suppliers ({0}). Please select one.").format(", ".join(suppliers))
                )
            supplier = suppliers[0]
        elif supplier not in suppliers:
            frappe.throw(_("Supplier {0} is not part of this contract.").format(frappe.bold(supplier)))

    util = check_contract_not_fully_used(source_name, target_doctype)
    if not is_material_request:
        check_supplier_not_fully_used(contract, target_doctype, supplier)

    # Some value already used (e.g. an extension added more): tell the user the cap up front
    if util.existing_docs:
        frappe.msgprint(
            _("Remaining Contract Balance available for this {0}: {1} (Contract Limit {2}, already used {3}).").format(
                _(target_doctype),
                frappe.bold(fmt_money(util.remaining_amount)),
                fmt_money(util.contract_limit),
                fmt_money(util.used_amount),
            ),
            title=_("Contract Balance"),
            indicator="blue",
        )

    def set_missing_values(source, target):
        if is_material_request:
            target.material_request_type = "Purchase"
        else:
            target.supplier = supplier
        target.custom_procurement_contract = source.name
        fill_item_defaults(target, source, target_doctype)

    def row_condition(row):
        # Only rows with an item; PO/PR strictly that supplier's rows, MR optionally filtered
        if not row.item_code:
            return False
        if is_material_request and not supplier:
            return True
        return row.get("supplier") == supplier

    return get_mapped_doc(
        "Procurement Contract",
        source_name,
        {
            "Procurement Contract": {
                "doctype": target_doctype,
                "validation": {"docstatus": ["=", 1]},
            },
            "Procurement Contract Schedule Item": {
                "doctype": f"{target_doctype} Item",
                "field_map": ITEM_FIELD_MAPS[target_doctype],
                "condition": row_condition,
            },
        },
        target_doc,
        set_missing_values,
    )


def fill_item_defaults(target, source, target_doctype):
    """Populate mandatory item fields on a mapped PO/PR/MR so it can be saved directly."""
    from erpnext.stock.get_item_details import get_conversion_factor

    default_schedule_date = source.start_date or nowdate()
    needs_schedule_date = target_doctype in ("Purchase Order", "Material Request")

    for item in target.get("items"):
        if not item.item_code:
            continue

        item_master = frappe.get_cached_value(
            "Item", item.item_code, ["item_name", "stock_uom", "purchase_uom"], as_dict=True
        )
        if not item_master:
            continue

        item.item_name = item.item_name or item_master.item_name
        item.stock_uom = item.stock_uom or item_master.stock_uom
        item.uom = item.uom or item_master.purchase_uom or item_master.stock_uom

        if not flt(item.conversion_factor):
            item.conversion_factor = (
                flt(get_conversion_factor(item.item_code, item.uom).get("conversion_factor")) or 1
            )

        if needs_schedule_date and not item.schedule_date:
            item.schedule_date = default_schedule_date

        if target_doctype == "Material Request":
            # ERPNext only computes MR item amount client-side
            item.amount = flt(flt(item.qty) * flt(item.rate), 2)

    if needs_schedule_date and not target.get("schedule_date"):
        dates = [getdate(d.schedule_date) for d in target.get("items") if d.schedule_date]
        if dates:
            target.schedule_date = min(dates)

    if target_doctype == "Material Request":
        if not target.get("company"):
            target.company = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value(
                "Global Defaults", "default_company"
            )
        return

    target.run_method("set_missing_values")
    target.run_method("calculate_taxes_and_totals")


def get_contract_utilization(contract_name, target_doctype, exclude_docname=None, supplier=None):
    """How much of a contract's value is already covered by Draft/Submitted POs, PRs or MRs."""
    contract = frappe.db.get_value(
        "Procurement Contract",
        contract_name,
        ["total_contract_value", "deviation_amount", "total_extension_value", "revised_contract_value"],
        as_dict=True,
    ) or frappe._dict()

    contract_limit = flt(contract.revised_contract_value) or flt(
        flt(contract.total_contract_value) + flt(contract.deviation_amount) + flt(contract.total_extension_value)
    )

    filters = {
        "custom_procurement_contract": contract_name,
        "docstatus": ["in", [0, 1]],
    }
    if exclude_docname:
        filters["name"] = ["!=", exclude_docname]
    if supplier:
        filters["supplier"] = supplier

    if target_doctype == "Material Request":
        # MR has no header total: sum item amounts (qty * rate when amount is blank)
        docs = frappe.get_all(target_doctype, filters=filters, pluck="name", order_by="creation asc")
        items = (
            frappe.get_all(
                "Material Request Item",
                filters={"parent": ["in", docs], "parenttype": "Material Request"},
                fields=["qty", "rate", "amount"],
            )
            if docs
            else []
        )
        used_amount = flt(sum(get_item_amount(d) for d in items), 2)
        existing_docs = docs
    else:
        # Use pre-tax `total` so taxes/GST don't count against the contract value
        docs = frappe.get_all(target_doctype, filters=filters, fields=["name", "total"], order_by="creation asc")
        used_amount = flt(sum(flt(d.total) for d in docs), 2)
        existing_docs = [d.name for d in docs]

    return frappe._dict(
        contract_limit=contract_limit,
        used_amount=used_amount,
        remaining_amount=flt(contract_limit - used_amount, 2),
        existing_docs=existing_docs,
    )


def get_item_amount(item):
    return flt(item.amount) or flt(flt(item.qty) * flt(item.rate))


def get_document_amount(doc):
    """Pre-tax value of a PO / PR / MR."""
    if doc.doctype == "Material Request":
        return flt(sum(get_item_amount(d) for d in (doc.get("items") or [])), 2)
    return flt(doc.get("total")) or flt(sum(flt(d.amount) for d in (doc.get("items") or [])), 2)


def check_contract_not_fully_used(contract_name, target_doctype):
    """Block mapping a new PO/PR/MR when the contract value is already fully covered; returns utilization."""
    util = get_contract_utilization(contract_name, target_doctype)
    if util.remaining_amount <= AMOUNT_TOLERANCE:
        frappe.throw(
            _(
                "Cannot create {0}. Full contract value ({1}) is already covered by existing {0}(s): {2} "
                "(total {3})."
            ).format(
                _(target_doctype),
                fmt_money(util.contract_limit),
                ", ".join(util.existing_docs) or "-",
                fmt_money(util.used_amount),
            ),
            title=_("Contract Value Exhausted"),
        )
    return util


def has_row_suppliers(contract):
    return any(row.get("supplier") for row in contract.schedules or [])


def get_supplier_allocation(contract, supplier):
    """Total schedule amount allocated to a supplier on the contract."""
    return flt(
        sum(flt(row.amount) for row in contract.schedules or [] if row.get("supplier") == supplier), 2
    )


def check_supplier_not_fully_used(contract, target_doctype, supplier):
    allocated = get_supplier_allocation(contract, supplier)
    util = get_contract_utilization(contract.name, target_doctype, supplier=supplier)
    if flt(allocated - util.used_amount, 2) <= AMOUNT_TOLERANCE:
        frappe.throw(
            _(
                "Cannot create {0} for {1}. Their allocated amount ({2}) is already covered by: {3} (total {4})."
            ).format(
                _(target_doctype),
                frappe.bold(supplier),
                fmt_money(allocated),
                ", ".join(util.existing_docs) or "-",
                fmt_money(util.used_amount),
            ),
            title=_("Supplier Allocation Exhausted"),
        )


def validate_procurement_contract_limit(doc, method=None):
    """doc_events hook (PO / PR / MR validate): total linked value must not exceed the contract limit."""
    if not doc.get("custom_procurement_contract"):
        return

    util = get_contract_utilization(doc.custom_procurement_contract, doc.doctype, exclude_docname=doc.name)
    current_total = get_document_amount(doc)

    if flt(util.used_amount + current_total, 2) > flt(util.contract_limit + AMOUNT_TOLERANCE, 2):
        used_in = ", ".join(util.existing_docs) if util.existing_docs else _("none")
        frappe.throw(
            _(
                "This {0} exceeds the value of Procurement Contract {1}.<br><br>"
                "Contract Limit: {2}<br>"
                "Already Used: {3} ({4})<br>"
                "Current Document: {5}<br>"
                "Remaining Balance: {6}"
            ).format(
                _(doc.doctype),
                frappe.bold(doc.custom_procurement_contract),
                fmt_money(util.contract_limit),
                fmt_money(util.used_amount),
                used_in,
                fmt_money(current_total),
                fmt_money(max(util.remaining_amount, 0)),
            ),
            title=_("Contract Limit Exceeded"),
        )

    # Per-supplier check: this supplier must also stay within their own schedule allocation.
    # (Skipped only for legacy contracts with no row-level suppliers at all.)
    if not doc.get("supplier"):
        return
    contract = frappe.get_doc("Procurement Contract", doc.custom_procurement_contract)
    if not has_row_suppliers(contract):
        return

    allocated = get_supplier_allocation(contract, doc.supplier)
    supplier_util = get_contract_utilization(
        contract.name, doc.doctype, exclude_docname=doc.name, supplier=doc.supplier
    )
    if flt(supplier_util.used_amount + current_total, 2) > flt(allocated + AMOUNT_TOLERANCE, 2):
        frappe.throw(
            _(
                "This {0} exceeds the amount allocated to supplier {1} on Procurement Contract {2}.<br><br>"
                "Supplier Allocation: {3}<br>"
                "Already Used: {4} ({5})<br>"
                "Current Document: {6}<br>"
                "Remaining Balance: {7}"
            ).format(
                _(doc.doctype),
                frappe.bold(doc.supplier),
                frappe.bold(contract.name),
                fmt_money(allocated),
                fmt_money(supplier_util.used_amount),
                ", ".join(supplier_util.existing_docs) or _("none"),
                fmt_money(current_total),
                fmt_money(max(flt(allocated - supplier_util.used_amount, 2), 0)),
            ),
            title=_("Supplier Allocation Exceeded"),
        )
