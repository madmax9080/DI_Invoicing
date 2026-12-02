import { apiFetch } from "../api.js";
import { showToast } from "../toast.js";

const EVENTS_NS = ".supplierLedger";
let suppliers = [];
let currentLedger = null;
let editingPaymentId = null;
let editingPaymentMetadata = null;

export async function initSupplierLedger() {
    bindEvents();
    $("#supplierPaymentDate").val(localDateString(new Date()));
    await loadSuppliers();
}

export function destroySupplierLedger() {
    [
        "#supplierAddBtn",
        "#supplierPaymentBtn",
        "#supplierLedgerExportBtn",
        "#supplierLedgerPdfExportBtn",
        "#supplierLedgerApplyBtn",
        "#supplierOpeningBalanceBtn",
        "#supplierForm",
        "#supplierPaymentForm",
        "#supplierOpeningForm",
        "#supplierLedgerSelect",
        "#supplierLedgerDateFrom",
        "#supplierLedgerDateTo",
        "#supplierLedgerTableBody"
    ].forEach(selector => $(selector).off(EVENTS_NS));
    [
        "#supplierModal",
        "#supplierPaymentModal",
        "#supplierOpeningModal"
    ].forEach(selector => {
        const element = document.querySelector(selector);
        const modal = element ? bootstrap.Modal.getInstance(element) : null;
        if (modal) modal.hide();
    });
    suppliers = [];
    currentLedger = null;
    editingPaymentId = null;
    editingPaymentMetadata = null;
}

function bindEvents() {
    $("#supplierAddBtn").off(EVENTS_NS).on(`click${EVENTS_NS}`, openSupplierForm);
    $("#supplierPaymentBtn").off(EVENTS_NS).on(`click${EVENTS_NS}`, openPaymentForm);
    $("#supplierLedgerExportBtn")
        .off(EVENTS_NS)
        .on(`click${EVENTS_NS}`, () => exportSupplierLedger("excel"));
    $("#supplierLedgerPdfExportBtn")
        .off(EVENTS_NS)
        .on(`click${EVENTS_NS}`, () => exportSupplierLedger("pdf"));
    $("#supplierLedgerApplyBtn").off(EVENTS_NS).on(`click${EVENTS_NS}`, loadSupplierLedger);
    $("#supplierOpeningBalanceBtn").off(EVENTS_NS).on(`click${EVENTS_NS}`, openOpeningBalanceForm);
    $("#supplierForm").off(EVENTS_NS).on(`submit${EVENTS_NS}`, saveSupplier);
    $("#supplierPaymentForm").off(EVENTS_NS).on(`submit${EVENTS_NS}`, saveSupplierPayment);
    $("#supplierOpeningForm").off(EVENTS_NS).on(`submit${EVENTS_NS}`, saveOpeningBalance);
    $("#supplierLedgerSelect, #supplierLedgerDateFrom, #supplierLedgerDateTo")
        .off(EVENTS_NS)
        .on(`change${EVENTS_NS}`, invalidateLedger);
    $("#supplierLedgerTableBody")
        .off(EVENTS_NS)
        .on(`click${EVENTS_NS}`, "[data-edit-supplier-payment]", openPaymentEdit)
        .on(`click${EVENTS_NS}`, "[data-delete-supplier-payment]", deleteSupplierPayment);
}

function invalidateLedger() {
    currentLedger = null;
    const hasSupplier = Boolean($("#supplierLedgerSelect").val());
    $("#supplierPaymentBtn, #supplierOpeningBalanceBtn").prop("disabled", !hasSupplier);
    $("#supplierLedgerExportBtn, #supplierLedgerPdfExportBtn").prop("disabled", true);
    $("#supplierLedgerOpeningBalance, #supplierLedgerClosingBalance").text("Rs. 0.00");
    $("#supplierLedgerTotals").prop("hidden", true);
    $("#supplierLedgerTableBody").html(
        '<tr><td colspan="7" class="text-center text-muted py-4">Load a supplier ledger to view transactions.</td></tr>'
    );
}

async function loadSuppliers(selectId = null) {
    invalidateLedger();
    const selectedId = selectId || $("#supplierLedgerSelect").val();
    const result = await apiFetch("/supplier-ledger/suppliers");
    suppliers = result.items;
    const select = $("#supplierLedgerSelect").empty()
        .append($("<option>", { value: "", text: "Select a supplier" }));
    suppliers.forEach(supplier => {
        select.append(
            $("<option>", { value: supplier.id, text: supplier.name })
                .data("openingBalance", supplier.opening_balance)
        );
    });
    if (selectedId && suppliers.some(supplier => String(supplier.id) === String(selectedId))) {
        select.val(String(selectedId));
    }
    invalidateLedger();
    $("#supplierLedgerStatus").text(
        `${suppliers.length} supplier${suppliers.length === 1 ? "" : "s"} found.`
    );
}

async function loadSupplierLedger() {
    invalidateLedger();
    const supplierId = $("#supplierLedgerSelect").val();
    if (!supplierId) {
        $("#supplierLedgerStatus").text("Select a supplier before loading the ledger.");
        return;
    }
    const fromDate = $("#supplierLedgerDateFrom").val();
    const toDate = $("#supplierLedgerDateTo").val();
    if (fromDate && toDate && fromDate > toDate) {
        $("#supplierLedgerStatus").text("From date must be on or before to date.");
        return;
    }

    const params = new URLSearchParams();
    if (fromDate) params.set("from_date", fromDate);
    if (toDate) params.set("to_date", toDate);
    const query = params.toString();
    const result = await apiFetch(
        `/supplier-ledger/${supplierId}${query ? `?${query}` : ""}`
    );
    currentLedger = { supplierId, fromDate, toDate };
    $("#supplierLedgerOpeningBalance").text(formatBalance(result.opening_balance, true));
    $("#supplierLedgerClosingBalance").text(formatBalance(result.closing_balance, true));
    $("#supplierLedgerSelect option:selected").data(
        "openingBalance",
        result.supplier.opening_balance
    );
    renderLedgerRows(result.transactions);
    $("#supplierLedgerStatus").text(
        `${result.supplier.name}: ${result.transactions.length} transaction${result.transactions.length === 1 ? "" : "s"}.`
    );
    $("#supplierLedgerExportBtn, #supplierLedgerPdfExportBtn").prop("disabled", false);
}

async function exportSupplierLedger(format) {
    const ledger = currentLedger;
    if (!ledger) return;
    const params = new URLSearchParams();
    if (ledger.fromDate) params.set("from_date", ledger.fromDate);
    if (ledger.toDate) params.set("to_date", ledger.toDate);
    const query = params.toString();
    const extension = format === "pdf" ? "pdf" : "xlsx";
    try {
        const blob = await apiFetch(
            `/supplier-ledger/${ledger.supplierId}/export/${format}${query ? `?${query}` : ""}`,
            { responseType: "blob" }
        );
        downloadFile(blob, `Supplier_Ledger_${ledger.supplierId}.${extension}`);
    } catch (error) {
        $("#supplierLedgerStatus").text(
            error.message || `Could not export the supplier ledger as ${format.toUpperCase()}.`
        );
    }
}

function openSupplierForm() {
    $("#supplierForm")[0].reset();
    $("#supplierOpeningInput").val("0");
    bootstrap.Modal.getOrCreateInstance(
        document.getElementById("supplierModal")
    ).show();
}

async function saveSupplier(event) {
    event.preventDefault();
    const name = $("#supplierNameInput").val().trim();
    const openingBalance = $("#supplierOpeningInput").val();
    if (!name || openingBalance === "" || !Number.isFinite(Number(openingBalance))) {
        $("#supplierLedgerStatus").text("Enter a supplier name and valid opening balance.");
        return;
    }
    await withDisabledButton("#supplierSaveBtn", async () => {
        const supplier = await apiFetch("/supplier-ledger/suppliers", {
            method: "POST",
            body: { name, opening_balance: openingBalance }
        });
        bootstrap.Modal.getOrCreateInstance(
            document.getElementById("supplierModal")
        ).hide();
        await loadSuppliers(supplier.id);
        await loadSupplierLedger();
        showToast("Supplier added.", "success");
    });
}

function openOpeningBalanceForm() {
    const supplierId = $("#supplierLedgerSelect").val();
    if (!supplierId) return;
    const supplier = suppliers.find(item => String(item.id) === supplierId);
    if (!supplier) return;
    $("#supplierOpeningName").text(supplier.name);
    $("#supplierOpeningBalanceInput").val(
        Number(supplier.opening_balance || 0).toFixed(2)
    );
    bootstrap.Modal.getOrCreateInstance(
        document.getElementById("supplierOpeningModal")
    ).show();
}

async function saveOpeningBalance(event) {
    event.preventDefault();
    const supplierId = $("#supplierLedgerSelect").val();
    const openingBalance = $("#supplierOpeningBalanceInput").val();
    if (!supplierId || openingBalance === "" || !Number.isFinite(Number(openingBalance))) {
        $("#supplierLedgerStatus").text("Enter a valid opening balance.");
        return;
    }
    await withDisabledButton("#supplierOpeningSaveBtn", async () => {
        const result = await apiFetch(
            `/supplier-ledger/${supplierId}/opening-balance`,
            { method: "PUT", body: { opening_balance: openingBalance } }
        );
        const supplier = suppliers.find(item => String(item.id) === supplierId);
        if (supplier) supplier.opening_balance = result.opening_balance;
        bootstrap.Modal.getOrCreateInstance(
            document.getElementById("supplierOpeningModal")
        ).hide();
        await loadSupplierLedger();
        showToast("Opening balance updated.", "success");
    });
}

function openPaymentForm() {
    const supplierId = $("#supplierLedgerSelect").val();
    if (!supplierId) {
        $("#supplierLedgerStatus").text("Select a supplier before recording a payment.");
        return;
    }
    editingPaymentId = null;
    editingPaymentMetadata = null;
    $("#supplierPaymentForm")[0].reset();
    $("#supplierPaymentTitle").text("Record supplier payment");
    $("#supplierPaymentSaveBtn").html('<i class="bi bi-check2"></i> Save Payment');
    $("#supplierPaymentName").text($("#supplierLedgerSelect option:selected").text());
    $("#supplierPaymentDate").val(localDateString(new Date()));
    bootstrap.Modal.getOrCreateInstance(
        document.getElementById("supplierPaymentModal")
    ).show();
}

function openPaymentEdit(event) {
    const transaction = $(event.currentTarget).data("transaction");
    if (!transaction) return;
    editingPaymentId = transaction.payment_id;
    editingPaymentMetadata = {
        payment_method: transaction.payment_method,
        reference_number: transaction.reference
    };
    $("#supplierPaymentTitle").text("Edit supplier payment");
    $("#supplierPaymentSaveBtn").html('<i class="bi bi-check2"></i> Update Payment');
    $("#supplierPaymentName").text($("#supplierLedgerSelect option:selected").text());
    $("#supplierPaymentDate").val(transaction.date);
    $("#supplierPaymentAmount").val(Number(transaction.debit).toFixed(2));
    $("#supplierPaymentNotes").val(transaction.notes || "");
    bootstrap.Modal.getOrCreateInstance(
        document.getElementById("supplierPaymentModal")
    ).show();
}

async function saveSupplierPayment(event) {
    event.preventDefault();
    const supplierId = $("#supplierLedgerSelect").val();
    const paidDate = $("#supplierPaymentDate").val();
    const amount = $("#supplierPaymentAmount").val();
    if (!supplierId || !paidDate || !amount || Number(amount) <= 0) {
        $("#supplierLedgerStatus").text("Choose a date and enter a positive payment amount.");
        return;
    }
    await withDisabledButton("#supplierPaymentSaveBtn", async () => {
        await apiFetch(
            editingPaymentId
                ? `/supplier-ledger/${supplierId}/payments/${editingPaymentId}`
                : `/supplier-ledger/${supplierId}/payments`,
            {
                method: editingPaymentId ? "PUT" : "POST",
                body: {
                    paid_date: paidDate,
                    amount,
                    payment_method: editingPaymentMetadata?.payment_method || null,
                    reference_number: editingPaymentMetadata?.reference_number || null,
                    notes: $("#supplierPaymentNotes").val().trim() || null
                }
            }
        );
        bootstrap.Modal.getOrCreateInstance(
            document.getElementById("supplierPaymentModal")
        ).hide();
        editingPaymentId = null;
        editingPaymentMetadata = null;
        await loadSupplierLedger();
        showToast("Supplier payment saved.", "success");
    });
}

async function deleteSupplierPayment(event) {
    const paymentId = $(event.currentTarget).data("deleteSupplierPayment");
    const supplierId = $("#supplierLedgerSelect").val();
    if (!supplierId || !window.confirm("Delete this supplier payment? The ledger balance will be recalculated.")) {
        return;
    }
    await withDisabledButton(event.currentTarget, async () => {
        await apiFetch(
            `/supplier-ledger/${supplierId}/payments/${paymentId}`,
            { method: "DELETE" }
        );
        await loadSupplierLedger();
        showToast("Supplier payment deleted.", "success");
    });
}

function renderLedgerRows(transactions) {
    const body = $("#supplierLedgerTableBody").empty();
    const totals = transactions.reduce((sum, transaction) => ({
        debit: sum.debit + Number(transaction.debit || 0),
        credit: sum.credit + Number(transaction.credit || 0)
    }), { debit: 0, credit: 0 });
    $("#supplierLedgerDebitTotal").text(formatNumber(totals.debit));
    $("#supplierLedgerCreditTotal").text(formatNumber(totals.credit));
    $("#supplierLedgerTotals").prop("hidden", false);

    if (!transactions.length) {
        body.append(`
            <tr>
                <td colspan="7" class="text-center text-muted py-4">
                    No transactions found for this supplier and date range.
                </td>
            </tr>
        `);
        return;
    }

    transactions.forEach(transaction => {
        const row = $("<tr>");
        [
            transaction.date,
            transaction.transaction_type,
            getDescription(transaction)
        ].forEach(value => row.append($("<td>").text(value)));
        row.append($("<td>", { class: "text-end" }).text(
            transaction.debit ? formatNumber(transaction.debit) : "—"
        ));
        row.append($("<td>", { class: "text-end" }).text(
            transaction.credit ? formatNumber(transaction.credit) : "—"
        ));
        row.append($("<td>", { class: "text-end fw-semibold" }).text(
            formatBalance(transaction.balance)
        ));
        const actions = $("<td>", { class: "text-end text-nowrap" });
        if (transaction.payment_id) {
            const buttonGroup = $("<div>", { class: "d-inline-flex align-items-center gap-1" });
            buttonGroup.append(
                $("<button>", {
                    type: "button",
                    class: "btn btn-sm btn-donezo-secondary supplier-payment-action",
                    title: "Edit payment",
                    "aria-label": "Edit payment",
                    "data-edit-supplier-payment": ""
                }).append($("<i>", { class: "bi bi-pencil" }))
                    .data("transaction", transaction),
                $("<button>", {
                    type: "button",
                    class: "btn btn-sm btn-donezo-secondary supplier-payment-action",
                    title: "Delete payment",
                    "aria-label": "Delete payment",
                    "data-delete-supplier-payment": transaction.payment_id
                }).append($("<i>", { class: "bi bi-trash" }))
            );
            actions.append(buttonGroup);
        }
        row.append(actions);
        body.append(row);
    });
}

function getDescription(transaction) {
    return transaction.notes || "—";
}

async function withDisabledButton(element, action) {
    const button = $(element);
    const wasDisabled = button.prop("disabled");
    button.prop("disabled", true);
    try {
        await action();
    } catch (error) {
        $("#supplierLedgerStatus").text(error.message || "Supplier ledger operation failed.");
    } finally {
        button.prop("disabled", wasDisabled);
    }
}

function formatBalance(value, includeCurrency = false) {
    const balance = Number(value) || 0;
    const direction = balance > 0 ? "Cr" : balance < 0 ? "Dr" : "";
    const currency = includeCurrency ? "Rs. " : "";
    return `${currency}${formatNumber(Math.abs(balance))}${direction ? ` ${direction}` : ""}`;
}

function formatNumber(value) {
    return new Intl.NumberFormat("en-PK", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    }).format(Number(value) || 0);
}

function localDateString(value) {
    const year = value.getFullYear();
    const month = String(value.getMonth() + 1).padStart(2, "0");
    const day = String(value.getDate()).padStart(2, "0");
    return `${year}-${month}-${day}`;
}

function downloadFile(blob, filename) {
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
}
