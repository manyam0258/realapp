// Copyright (c) 2026, surendhranath and contributors
// For license information, please see license.txt

// Re-entrancy guard: prevents parent <-> child handlers from triggering each other in a loop
let is_updating = false;

frappe.ui.form.on("Procurement Contract", {
    setup(frm) {
        // Restrict schedule items by Contract Type
        frm.set_query("item_code", "schedules", function () {
            const filters_by_type = {
                "Inventory": { is_stock_item: 1, is_fixed_asset: 0 },
                "Asset": { is_fixed_asset: 1 },
                "Service": { is_stock_item: 0, is_fixed_asset: 0 },
                "Non-Inventory": { is_stock_item: 0, is_fixed_asset: 0 },
            };
            return { filters: filters_by_type[frm.doc.contract_type] || {} };
        });
    },

    refresh(frm) {
        // Show create options when document is submitted
        if (!frm.is_new() && frm.doc.docstatus === 1) {
            const fulfillment = (frm.doc.fulfillment_type || frm.doc.fulfillmant_type || "All").trim();

            if (fulfillment === "Material Request" || fulfillment === "All") {
                frm.add_custom_button(__("Material Request"), () => {
                    open_material_request(frm);
                }, __("Create"));
            }

            if (fulfillment === "Purchase Order" || fulfillment === "Both" || fulfillment === "All") {
                frm.add_custom_button(__("Purchase Order"), () => {
                    open_mapped_doc_for_supplier(frm,
                        "realapp.realapp.doctype.procurement_contract.procurement_contract.make_purchase_order");
                }, __("Create"));
            }

            if (fulfillment === "Purchase Receipt" || fulfillment === "Both" || fulfillment === "All") {
                frm.add_custom_button(__("Purchase Receipt"), () => {
                    open_mapped_doc_for_supplier(frm,
                        "realapp.realapp.doctype.procurement_contract.procurement_contract.make_purchase_receipt");
                }, __("Create"));
            }
        }
    },

    // Trigger schedule generation on frequency or date changes
    contract_frequency(frm) {
        frm.trigger("generate_schedule");
    },
    frequency(frm) {
        frm.trigger("generate_schedule");
    },
    start_date(frm) {
        frm.trigger("generate_schedule");
    },
    end_date(frm) {
        frm.trigger("generate_schedule");
    },

    generate_schedule(frm) {
        const freq = frm.doc.contract_frequency || frm.doc.frequency;
        if (!frm.doc.start_date || !frm.doc.end_date || !freq || freq === "One-time") {
            return;
        }

        let start = moment(frm.doc.start_date);
        let end = moment(frm.doc.end_date);

        if (end.isBefore(start)) {
            return;
        }

        // If every existing row had the same supplier, carry it over to the rebuilt rows
        const previous_suppliers = get_contract_suppliers(frm);
        const carry_supplier = get_single_supplier(frm)
            || (previous_suppliers.length === 1 ? previous_suppliers[0] : null);

        // Clear existing rows to rebuild fresh milestone periods
        frm.clear_table("schedules");

        let cur = start.clone();

        while (cur.isBefore(end) || cur.isSame(end, "day")) {
            let period_start = cur.clone();
            let period_end;
            let label = "";

            if (freq === "Monthly") {
                period_end = cur.clone().endOf("month");
                if (period_end.isAfter(end)) period_end = end.clone();
                label = period_start.format("MMM YYYY");
                cur.add(1, "month").startOf("month");
            } else if (freq === "Quarterly") {
                period_end = cur.clone().add(3, "months").subtract(1, "day");
                if (period_end.isAfter(end)) period_end = end.clone();
                label = `Q${period_start.quarter()} ${period_start.format("YYYY")}`;
                cur.add(3, "months");
            } else if (freq === "Half-Yearly") {
                period_end = cur.clone().add(6, "months").subtract(1, "day");
                if (period_end.isAfter(end)) period_end = end.clone();
                label = `H${period_start.month() < 6 ? 1 : 2} ${period_start.format("YYYY")}`;
                cur.add(6, "months");
            } else if (freq === "Yearly") {
                period_end = cur.clone().add(1, "year").subtract(1, "day");
                if (period_end.isAfter(end)) period_end = end.clone();
                label = `Year ${period_start.format("YYYY")}`;
                cur.add(1, "year");
            }

            let row = frm.add_child("schedules");
            row.period_label = label;
            row.from_date = period_start.format("YYYY-MM-DD");
            row.to_date = period_end.format("YYYY-MM-DD");
            row.qty = 1; // Default to 1 so math works
            row.rate = 0;
            row.amount = 0;
            row.percentage = 0;
            row.status = "Pending";
            if (carry_supplier) row.supplier = carry_supplier;
        }

        // New schedule: start with an even percentage split (sums to exactly 100)
        init_even_percentages(frm);
        update_revised_value(frm);
        distribute_contract_value(frm);
    },

    // Base value changed -> keep deviation % fixed, recompute amount & revised value
    total_contract_value(frm) {
        if (is_updating) return;
        is_updating = true;
        const base = flt(frm.doc.total_contract_value);
        frm.doc.deviation_amount = flt(base * flt(frm.doc.deviation_percentage) / 100, 2);
        frm.refresh_field("deviation_amount");
        update_revised_value(frm);
        is_updating = false;
        distribute_contract_value(frm);
    },

    // Deviation % changed -> recompute deviation amount & revised value
    deviation_percentage(frm) {
        if (is_updating) return;
        is_updating = true;
        const base = flt(frm.doc.total_contract_value);
        frm.doc.deviation_amount = flt(base * flt(frm.doc.deviation_percentage) / 100, 2);
        frm.refresh_field("deviation_amount");
        update_revised_value(frm);
        is_updating = false;
        distribute_contract_value(frm);
    },

    // Deviation amount changed -> recompute deviation % & revised value
    deviation_amount(frm) {
        if (is_updating) return;
        is_updating = true;
        const base = flt(frm.doc.total_contract_value);
        frm.doc.deviation_percentage = base ? flt(flt(frm.doc.deviation_amount) / base * 100, 6) : 0;
        frm.refresh_field("deviation_percentage");
        update_revised_value(frm);
        is_updating = false;
        distribute_contract_value(frm);
    },

    vendor_allocation(frm) {
        if (frm.doc.vendor_allocation === "Single") {
            apply_single_supplier(frm);
        } else if (frm.doc.vendor_allocation === "Multiple") {
            // Suppliers are entered per schedule row
            frm.set_value("supplier", "");
        }
    },

    supplier(frm) {
        apply_single_supplier(frm);
    },

    distribution_method(frm) {
        distribute_contract_value(frm);
    },

});

// Extension rows: any change recalculates totals, revised value and distribution
frappe.ui.form.on("Procurement Contract Extension", {
    additional_value(frm) {
        recalculate_extensions(frm);
    },
    extended_end_date(frm) {
        recalculate_extensions(frm);
    },
    extensions_add(frm) {
        recalculate_extensions(frm);
    },
    extensions_remove(frm) {
        recalculate_extensions(frm);
    }
});

// Handling events on the Child Table: Procurement Contract Schedule Item
frappe.ui.form.on("Procurement Contract Schedule Item", {
    // Auto-fetch item details when item_code is picked
    item_code(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        if (row.item_code) {
            frappe.db.get_value("Item", row.item_code, ["item_name", "purchase_uom", "stock_uom", "description"])
                .then(r => {
                    if (r && r.message) {
                        frappe.model.set_value(cdt, cdn, "item_name", r.message.item_name);
                        frappe.model.set_value(cdt, cdn, "uom", r.message.purchase_uom || r.message.stock_uom);
                    }
                });
        }
    },

    // Percentage edited -> derive amount & rate from revised value
    percentage(frm, cdt, cdn) {
        if (is_updating) return;
        is_updating = true;
        let row = locals[cdt][cdn];
        const qty = flt(row.qty) > 0 ? flt(row.qty) : 1;
        row.qty = qty;
        row.amount = flt(get_revised_value(frm) * flt(row.percentage) / 100, 2);
        row.rate = flt(row.amount / qty, 2);
        frm.refresh_field("schedules");
        is_updating = false;
    },

    // Amount edited directly (Fixed Amount mode) -> derive rate & percentage
    amount(frm, cdt, cdn) {
        if (is_updating) return;
        is_updating = true;
        let row = locals[cdt][cdn];
        const qty = flt(row.qty) > 0 ? flt(row.qty) : 1;
        const effective_total = get_revised_value(frm);
        row.qty = qty;
        row.rate = flt(flt(row.amount) / qty, 2);
        row.percentage = effective_total > 0 ? flt((flt(row.amount) / effective_total) * 100, 2) : 0;
        frm.refresh_field("schedules");
        is_updating = false;
    },

    qty(frm, cdt, cdn) {
        recalculate_child_row(frm, cdt, cdn);
    },

    rate(frm, cdt, cdn) {
        recalculate_child_row(frm, cdt, cdn);
    },

    schedules_add(frm, cdt, cdn) {
        const supplier = get_single_supplier(frm);
        if (supplier) {
            frappe.model.set_value(cdt, cdn, "supplier", supplier);
        }
    },

    schedules_remove(frm) {
        // In Equal mode, re-spread the value over the remaining rows.
        // In Percentage / Fixed Amount mode, leave rows as-is; server validation enforces the totals.
        if (frm.doc.distribution_method === "Equal") {
            distribute_contract_value(frm);
        }
    }
});

// qty / rate edited -> amount = qty * rate, percentage derived from revised value
function recalculate_child_row(frm, cdt, cdn) {
    if (is_updating) return;
    is_updating = true;
    let row = locals[cdt][cdn];
    row.amount = flt(flt(row.qty) * flt(row.rate), 2);
    const revised = get_revised_value(frm);
    row.percentage = revised ? flt(row.amount / revised * 100, 6) : 0;
    frm.refresh_field("schedules");
    is_updating = false;
}

function get_revised_value(frm) {
    return flt(frm.doc.total_contract_value) + flt(frm.doc.deviation_amount) + flt(frm.doc.total_extension_value);
}

// Sum extension values, find latest extended end date, then re-spread the contract value
function recalculate_extensions(frm) {
    let total = 0;
    let latest = null;
    (frm.doc.extensions || []).forEach((row) => {
        total += flt(row.additional_value);
        if (row.extended_end_date && (!latest || row.extended_end_date > latest)) {
            latest = row.extended_end_date;
        }
    });
    frm.doc.total_extension_value = flt(total, 2);
    frm.doc.extended_end_date = latest;
    frm.refresh_fields(["total_extension_value", "extended_end_date"]);
    update_revised_value(frm);
    distribute_contract_value(frm);
}

// Distinct non-empty suppliers across schedule rows, in row order
// Header supplier when Vendor Allocation is Single, else null
function get_single_supplier(frm) {
    return frm.doc.vendor_allocation === "Single" && frm.doc.supplier ? frm.doc.supplier : null;
}

// Single vendor: copy the header supplier onto every schedule row
function apply_single_supplier(frm) {
    const supplier = get_single_supplier(frm);
    if (!supplier) return;
    (frm.doc.schedules || []).forEach((row) => {
        row.supplier = supplier;
    });
    frm.refresh_field("schedules");
}

function get_contract_suppliers(frm) {
    const suppliers = new Set();
    (frm.doc.schedules || []).forEach((row) => {
        if (row.supplier) suppliers.add(row.supplier);
    });
    return [...suppliers];
}

// Always ask which supplier the PO / PR is for
function open_mapped_doc_for_supplier(frm, method) {
    // Single vendor: no picker needed
    const single = get_single_supplier(frm);
    if (single) {
        frappe.model.open_mapped_doc({ method, frm, args: { supplier: single } });
        return;
    }

    // Multiple (or legacy blank): pick one of the suppliers on the schedule rows
    const suppliers = get_contract_suppliers(frm);
    if (!suppliers.length) {
        frappe.msgprint({
            title: __("Supplier Required"),
            message: __("Please select a Supplier on at least one Contract Schedule row first."),
            indicator: "orange",
        });
        return;
    }
    frappe.prompt(
        {
            fieldname: "supplier",
            fieldtype: "Select",
            label: __("Supplier"),
            options: suppliers.join("\n"),
            default: suppliers[0],
            reqd: 1,
        },
        (values) => frappe.model.open_mapped_doc({ method, frm, args: { supplier: values.supplier } }),
        __("Select Supplier"),
        __("Create")
    );
}

function update_revised_value(frm) {
    frm.doc.revised_contract_value = flt(get_revised_value(frm), 2);
    frm.refresh_field("revised_contract_value");
}

// Even split of 100% across all rows; last row absorbs the rounding remainder
function init_even_percentages(frm) {
    const rows = frm.doc.schedules || [];
    if (!rows.length) return;
    const each = flt(100 / rows.length, 2);
    rows.forEach((row, idx) => {
        row.percentage = idx === rows.length - 1 ? flt(100 - each * (rows.length - 1), 2) : each;
    });
}

// Distribute revised_contract_value across schedule rows per distribution_method
function distribute_contract_value(frm) {
    if (is_updating) return;
    const rows = frm.doc.schedules || [];
    if (!rows.length) return;

    is_updating = true;
    const revised = get_revised_value(frm);

    if (frm.doc.distribution_method === "Equal") {
        const n = rows.length;
        const each_amount = flt(revised / n, 2);
        const each_pct = flt(100 / n, 2);
        rows.forEach((row, idx) => {
            const is_last = idx === n - 1;
            const qty = flt(row.qty) > 0 ? flt(row.qty) : 1;
            row.qty = qty;
            row.amount = is_last ? flt(revised - each_amount * (n - 1), 2) : each_amount;
            row.percentage = is_last ? flt(100 - each_pct * (n - 1), 2) : each_pct;
            row.rate = flt(row.amount / qty, 2);
        });
    } else if (frm.doc.distribution_method === "Fixed Amount") {
        // Keep user-entered amounts/rates; only sync each row's share of the total
        rows.forEach((row) => {
            row.percentage = revised > 0 ? flt((flt(row.amount) / revised) * 100, 2) : 0;
        });
    } else {
        // Percentage (default)
        rows.forEach((row) => {
            const qty = flt(row.qty) > 0 ? flt(row.qty) : 1;
            row.qty = qty;
            row.amount = flt(revised * flt(row.percentage) / 100, 2);
            row.rate = flt(row.amount / qty, 2);
        });
    }

    frm.refresh_field("schedules");
    is_updating = false;
}

// MR has no supplier: with several suppliers, allow one supplier's rows or all rows
function open_material_request(frm) {
    const method = "realapp.realapp.doctype.procurement_contract.procurement_contract.make_material_request";
    const suppliers = get_contract_suppliers(frm);
    if (suppliers.length <= 1) {
        frappe.model.open_mapped_doc({ method, frm });
        return;
    }
    const ALL = __("All Suppliers");
    frappe.prompt(
        {
            fieldname: "supplier",
            fieldtype: "Select",
            label: __("Supplier"),
            options: [ALL, ...suppliers].join("\n"),
            default: ALL,
            reqd: 1,
        },
        (values) => frappe.model.open_mapped_doc({
            method,
            frm,
            args: { supplier: values.supplier === ALL ? null : values.supplier },
        }),
        __("Create Material Request For"),
        __("Create")
    );
}
