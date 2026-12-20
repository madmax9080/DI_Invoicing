import { apiFetch } from "../api.js";
import { showToast } from "../toast.js";

let pendingInvoices = [];
let selectedPendingInvoiceIds = new Set();
let pendingSubmissionRows = new Map();
let pendingDeletionRows = new Map();
let activeSubmissionIds = new Set();
let activeDeletionIds = new Set();
let isBulkOperationRunning = false;

const PENDING_BULK_CONCURRENCY = 2;
const invoiceNumberCollator = new Intl.Collator(undefined, {
    numeric: true,
    sensitivity: "base",
});

function formatDate(value) {
    if (!value) return "-";
    return new Date(value).toLocaleDateString();
}

function downloadFile(blob, filename) {
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => window.URL.revokeObjectURL(url), 1000);
}

async function loadPendingInvoices() {
    try {
        const limit = 100;
        const invoices = [];
        let skip = 0;
        let page;
        do {
            page = await apiFetch(
                `/invoices/?status=pending&skip=${skip}&limit=${limit}`
            );
            if (!Array.isArray(page)) {
                throw new Error("Unexpected response while loading pending invoices");
            }
            invoices.push(...page);
            skip += page.length;
        } while (page.length === limit);
        invoices.sort((left, right) => {
            const leftNumber = String(left.internal_invoice_no || "").trim();
            const rightNumber = String(right.internal_invoice_no || "").trim();
            if (!leftNumber && rightNumber) return 1;
            if (leftNumber && !rightNumber) return -1;
            return invoiceNumberCollator.compare(leftNumber, rightNumber)
                || Number(left.id) - Number(right.id);
        });
        pendingInvoices = invoices;
        const pendingIds = new Set(
            invoices.map(invoice => String(invoice.id))
        );
        selectedPendingInvoiceIds.forEach(id => {
            if (!pendingIds.has(id)) {
                selectedPendingInvoiceIds.delete(id);
            }
        });
        renderTable();
    } catch (err) {
        console.error("Failed to load pending invoices", err);
    }
}

async function downloadDraft(invoiceId, buyerBusinessName) {
    try {
        const blob = await apiFetch(
            `/reports/pdf/${invoiceId}`,
            { responseType: "blob" }
        );
        downloadFile(blob, `${buyerBusinessName || "invoice"}.pdf`);
    } catch (err) {
    }
}

function buildPendingInvoicePayload(invoice) {
    return {
        internalInvoiceNo: invoice.internal_invoice_no,
        invoiceType: invoice.invoiceType,
        invoiceDate: invoice.invoiceDate,
        invoiceRefNo: invoice.invoiceRefNo || "",
        sellerNTNCNIC: invoice.sellerNTNCNIC,
        sellerSTRN: invoice.sellerSTRN,
        sellerBusinessName: invoice.sellerBusinessName,
        sellerProvince: invoice.sellerProvince,
        sellerAddress: invoice.sellerAddress,
        buyerNTNCNIC: invoice.buyerNTNCNIC,
        buyerSTRN: invoice.buyerSTRN,
        buyerBusinessName: invoice.buyerBusinessName,
        buyerProvince: invoice.buyerProvince,
        buyerAddress: invoice.buyerAddress,
        buyerRegistrationType: invoice.buyerRegistrationType,
        items: (invoice.items || []).map(item => ({
            hsCode: item.hsCode,
            productDescription: item.productDescription,
            rate: item.rate,
            itemRate: Number(item.itemRate) || 0,
            uoM: item.uom,
            quantity: item.quantity,
            valueSalesExcludingST: item.valueSalesExcludingST,
            salesTaxApplicable: item.salesTaxApplicable,
            totalValues: item.totalValues,
            fixedNotifiedValueOrRetailPrice: item.fixedNotifiedValueOrRetailPrice,
            salesTaxWithheldAtSource: item.salesTaxWithheldAtSource,
            furtherTax: item.furtherTax,
            extraTax: item.extraTax,
            fedPayable: item.fedPayable,
            discount: item.discount,
            tax236HRate: item.tax236HRate,
            tax236H: item.tax236H,
            saleType: item.saleType,
            sroScheduleNo: item.sroScheduleNo,
            sroItemSerialNo: item.sroItemSerialNo
        }))
    };
}

async function postPendingInvoice(invoice) {
    return apiFetch("/invoices/post", {
        method: "POST",
        body: buildPendingInvoicePayload(invoice)
    });
}

async function submitDraft(invoiceId) {
    const activeId = String(invoiceId);
    if (
        isBulkOperationRunning
        || activeDeletionIds.size > 0
        || activeSubmissionIds.size > 0
    ) {
        return;
    }
    const invoice = pendingInvoices.find(item => item.id === invoiceId);
    if (!invoice) {
        return;
    }
    activeSubmissionIds.add(activeId);
    updatePendingBulkControls();
    try {
        const response = await postPendingInvoice(invoice);
        if (response?.status === "success") {
            showToast(`Invoice submitted successfully. FBR No: ${response.fbrInvoiceNumber}`, "success", "Invoice Submitted");
            await loadPendingInvoices();
            return;
        }
        if (response?.status === "invalid") {
            const validation = response?.fbr_response?.validationResponse || {};
            showToast(validation.error || "Invoice rejected by FBR", "danger", "Submission Failed");
            return;
        }
        if (response?.status === "already_posted") {
            showToast(`Invoice already posted with FBR No: ${response.fbrInvoiceNumber}`, "warning", "Duplicate");
            await loadPendingInvoices();
        }
    } catch (err) {
        showToast(err.message || "Submission failed", "danger", "Submission Failed");
    } finally {
        activeSubmissionIds.delete(activeId);
        updatePendingBulkControls();
    }
}

function getPendingSubmissionOutcome(response, error) {
    if (error) {
        return {
            status: "Failed",
            fbrInvoiceNumber: "-",
            details: error.message || "Submission failed",
            kind: "failed",
        };
    }
    if (response?.status === "success") {
        return {
            status: "Submitted",
            fbrInvoiceNumber: response.fbrInvoiceNumber || "-",
            details: "Invoice submitted successfully.",
            kind: "success",
        };
    }
    if (response?.status === "invalid") {
        const validation = response?.fbr_response?.validationResponse || {};
        const itemStatuses = Array.isArray(validation.invoiceStatuses)
            ? validation.invoiceStatuses
            : [];
        const itemErrors = itemStatuses
            .filter(item => item.status === "Invalid")
            .map(item => `Item ${item.itemSNo}: ${item.error}`)
            .join("; ");
        return {
            status: "Invalid",
            fbrInvoiceNumber: "-",
            details: validation.error || itemErrors || "Invoice rejected by FBR",
            kind: "invalid",
        };
    }
    if (response?.status === "already_posted") {
        return {
            status: "Already posted",
            fbrInvoiceNumber: response.fbrInvoiceNumber || "-",
            details: "Invoice was already submitted.",
            kind: "alreadyPosted",
        };
    }
    return {
        status: "Failed",
        fbrInvoiceNumber: "-",
        details: response?.message || response?.error || "Unexpected submission response",
        kind: "failed",
    };
}

function renderPendingSubmissionResults(invoices) {
    const section = document.getElementById("pendingSubmissionResults");
    const tbody = document.getElementById("pendingSubmissionResultsBody");
    pendingSubmissionRows = new Map();
    tbody.replaceChildren();
    invoices.forEach(invoice => {
        const row = document.createElement("tr");
        const invoiceCell = document.createElement("td");
        invoiceCell.textContent =
            invoice.internal_invoice_no || String(invoice.id);
        const statusCell = document.createElement("td");
        statusCell.textContent = "Queued";
        const fbrNumberCell = document.createElement("td");
        fbrNumberCell.textContent = "-";
        const detailsCell = document.createElement("td");
        detailsCell.textContent = "Waiting to submit.";
        row.append(invoiceCell, statusCell, fbrNumberCell, detailsCell);
        tbody.appendChild(row);
        pendingSubmissionRows.set(String(invoice.id), {
            statusCell,
            fbrNumberCell,
            detailsCell,
        });
    });
    section.style.display = "block";
}

function updatePendingSubmissionResult(invoice, outcome) {
    const cells = pendingSubmissionRows.get(String(invoice.id));
    if (!cells) {
        return;
    }
    cells.statusCell.textContent = outcome.status;
    cells.fbrNumberCell.textContent = outcome.fbrInvoiceNumber;
    cells.detailsCell.textContent = outcome.details;
}

async function submitPendingInvoices(invoices, selectionLabel) {
    if (
        isBulkOperationRunning
        || activeSubmissionIds.size > 0
        || activeDeletionIds.size > 0
        || !invoices.length
    ) {
        return;
    }
    const invoiceLabel = invoices.length === 1 ? "invoice" : "invoices";
    const confirmed = window.confirm(
        `Submit ${invoices.length} ${selectionLabel} ${invoiceLabel} to FBR?`
    );
    if (!confirmed) {
        return;
    }

    isBulkOperationRunning = true;
    const progress = document.getElementById("pendingBulkProgress");
    const counts = {
        success: 0,
        invalid: 0,
        alreadyPosted: 0,
        failed: 0,
    };
    let completed = 0;
    let nextIndex = 0;
    progress.hidden = false;
    progress.textContent = `Submitting 0 of ${invoices.length} invoices...`;
    renderPendingSubmissionResults(invoices);
    updatePendingBulkControls();

    async function submitNext() {
        while (nextIndex < invoices.length) {
            const invoice = invoices[nextIndex++];
            const cells = pendingSubmissionRows.get(String(invoice.id));
            if (cells) {
                cells.statusCell.textContent = "Submitting";
                cells.detailsCell.textContent = "Sending invoice to FBR.";
            }
            try {
                const response = await postPendingInvoice(invoice);
                const outcome = getPendingSubmissionOutcome(response);
                counts[outcome.kind]++;
                updatePendingSubmissionResult(invoice, outcome);
            } catch (error) {
                const outcome = getPendingSubmissionOutcome(null, error);
                counts[outcome.kind]++;
                updatePendingSubmissionResult(invoice, outcome);
            }
            completed++;
            progress.textContent =
                `Submitting ${completed} of ${invoices.length} invoices...`;
        }
    }

    try {
        const workerCount = Math.min(
            PENDING_BULK_CONCURRENCY,
            invoices.length
        );
        await Promise.all(
            Array.from({ length: workerCount }, () => submitNext())
        );
        progress.textContent =
            `Complete: ${counts.success} submitted, `
            + `${counts.invalid} invalid, `
            + `${counts.alreadyPosted} already posted, `
            + `${counts.failed} failed.`;
        const hasErrors = counts.invalid > 0 || counts.failed > 0;
        showToast(
            progress.textContent,
            hasErrors ? "warning" : "success",
            "Bulk Submission Complete"
        );
        await loadPendingInvoices();
    } catch (error) {
        progress.textContent =
            "Bulk submission stopped unexpectedly. Review the results below before retrying.";
        showToast(
            error.message || "Bulk submission failed",
            "danger",
            "Bulk Submission Failed"
        );
    } finally {
        isBulkOperationRunning = false;
        updatePendingBulkControls();
    }
}

async function editDraft(invoiceId) {
    const invoice = pendingInvoices.find(i => i.id === invoiceId);
    if (!invoice) {
        showToast("Invoice not found", "warning");
        return;
    }
    console.log("Invoice object:", invoice);
    sessionStorage.setItem(
        "editingInvoice",
        JSON.stringify(invoice)
    );
    window.location.hash = "#create-invoice";
}

async function deleteDraft(invoiceId) {
    const activeId = String(invoiceId);
    if (
        isBulkOperationRunning
        || activeSubmissionIds.size > 0
        || activeDeletionIds.size > 0
    ) {
        return;
    }
    if (!confirm("Delete this draft invoice?")) {
        return;
    }
    activeDeletionIds.add(activeId);
    updatePendingBulkControls();
    try {
        await apiFetch(`/invoices/${invoiceId}`, {
            method: "DELETE"
        });
        showToast("Draft invoice deleted", "success");
        await loadPendingInvoices();
    } catch (err) {
        showToast(err.message || "Delete failed", "danger");
    } finally {
        activeDeletionIds.delete(activeId);
        updatePendingBulkControls();
    }
}

function renderPendingDeletionResults(invoices) {
    const section = document.getElementById("pendingDeletionResults");
    const tbody = document.getElementById("pendingDeletionResultsBody");
    pendingDeletionRows = new Map();
    tbody.replaceChildren();
    invoices.forEach(invoice => {
        const row = document.createElement("tr");
        const invoiceCell = document.createElement("td");
        invoiceCell.textContent =
            invoice.internal_invoice_no || String(invoice.id);
        const statusCell = document.createElement("td");
        statusCell.textContent = "Queued";
        const detailsCell = document.createElement("td");
        detailsCell.textContent = "Waiting to delete.";
        row.append(invoiceCell, statusCell, detailsCell);
        tbody.appendChild(row);
        pendingDeletionRows.set(String(invoice.id), {
            statusCell,
            detailsCell,
        });
    });
    section.style.display = "block";
}

async function deletePendingInvoices(invoices, selectionLabel) {
    if (
        isBulkOperationRunning
        || activeSubmissionIds.size > 0
        || activeDeletionIds.size > 0
        || !invoices.length
    ) {
        return;
    }
    const invoiceLabel = invoices.length === 1 ? "invoice" : "invoices";
    const confirmed = window.confirm(
        `Delete ${invoices.length} ${selectionLabel} ${invoiceLabel}? This cannot be undone.`
    );
    if (!confirmed) {
        return;
    }

    isBulkOperationRunning = true;
    const progress = document.getElementById("pendingBulkProgress");
    const counts = { deleted: 0, failed: 0 };
    let completed = 0;
    let nextIndex = 0;
    progress.hidden = false;
    progress.textContent = `Deleting 0 of ${invoices.length} invoices...`;
    renderPendingDeletionResults(invoices);
    updatePendingBulkControls();

    async function deleteNext() {
        while (nextIndex < invoices.length) {
            const invoice = invoices[nextIndex++];
            const cells = pendingDeletionRows.get(String(invoice.id));
            if (cells) {
                cells.statusCell.textContent = "Deleting";
                cells.detailsCell.textContent = "Deleting draft invoice.";
            }
            try {
                const response = await apiFetch(`/invoices/${invoice.id}`, {
                    method: "DELETE",
                });
                if (!response?.success) {
                    throw new Error(
                        response?.message || "The server did not confirm deletion"
                    );
                }
                counts.deleted++;
                if (cells) {
                    cells.statusCell.textContent = "Deleted";
                    cells.detailsCell.textContent = "Draft invoice deleted.";
                }
            } catch (error) {
                counts.failed++;
                if (cells) {
                    cells.statusCell.textContent = "Failed";
                    cells.detailsCell.textContent =
                        error.message || "Delete failed";
                }
            }
            completed++;
            progress.textContent =
                `Deleting ${completed} of ${invoices.length} invoices...`;
        }
    }

    try {
        const workerCount = Math.min(
            PENDING_BULK_CONCURRENCY,
            invoices.length
        );
        await Promise.all(
            Array.from({ length: workerCount }, () => deleteNext())
        );
        progress.textContent =
            `Complete: ${counts.deleted} deleted, ${counts.failed} failed.`;
        showToast(
            progress.textContent,
            counts.failed ? "warning" : "success",
            "Bulk Delete Complete"
        );
        await loadPendingInvoices();
    } catch (error) {
        progress.textContent =
            "Bulk deletion stopped unexpectedly. Review the results below.";
        showToast(
            error.message || "Bulk delete failed",
            "danger",
            "Bulk Delete Failed"
        );
    } finally {
        isBulkOperationRunning = false;
        updatePendingBulkControls();
    }
}

function getTotalQuantity(invoice) {
    return (invoice.items || []).reduce(
        (sum, item) => sum + Number(item.quantity || 0),
        0
    );
}

function getTaxableValue(invoice) {
    return (invoice.items || []).reduce(
        (sum, item) => sum + Number(item.valueSalesExcludingST || 0),
        0
    ).toFixed(2);
}

function getSalesTax(invoice) {
    return (invoice.items || []).reduce(
        (sum, item) => sum + Number(item.salesTaxApplicable || 0),
        0
    ).toFixed(2);
}

function getGrandTotal(invoice) {
    return (invoice.items || []).reduce(
        (sum, item) => sum + Number(item.totalValues || 0),
        0
    ).toFixed(2);
}

const totalAmountFormatter = new Intl.NumberFormat("en-PK", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
});

function formatTotalAmount(value) {
    const number = Number(value);
    return Number.isFinite(number)
        ? totalAmountFormatter.format(number)
        : "0.00";
}

function getPendingInvoiceTotals() {
    return pendingInvoices.reduce((totals, invoice) => {
        (invoice.items || []).forEach(item => {
            totals.quantity += Number(item.quantity || 0);
            totals.valueSalesExcludingST += Number(item.valueSalesExcludingST || 0);
            totals.salesTaxApplicable += Number(item.salesTaxApplicable || 0);
            totals.totalValues += Number(item.totalValues || 0);
        });
        return totals;
    }, {
        quantity: 0,
        valueSalesExcludingST: 0,
        salesTaxApplicable: 0,
        totalValues: 0,
    });
}

function renderTable() {
    const tbody = document.getElementById("pendingInvoicesTableBody");
    const countEl = document.getElementById("pendingInvoiceCount");
    tbody.innerHTML = "";
    const totalItems = pendingInvoices.reduce(
        (sum, invoice) => sum + (invoice.items?.length || 0),
        0
    );
    countEl.textContent = `${pendingInvoices.length} drafts (${totalItems} items)`;
    const totals = getPendingInvoiceTotals();
    document.getElementById("pendingQuantityTotal").textContent =
        formatTotalAmount(totals.quantity);
    document.getElementById("pendingSalesExcludingTaxTotal").textContent =
        formatTotalAmount(totals.valueSalesExcludingST);
    document.getElementById("pendingSalesTaxTotal").textContent =
        formatTotalAmount(totals.salesTaxApplicable);
    document.getElementById("pendingTotalValuesTotal").textContent =
        formatTotalAmount(totals.totalValues);
    if (!pendingInvoices.length) {
        tbody.innerHTML = `
            <tr>
                <td colspan="25" class="text-center text-muted py-4">
                    No pending invoices found.
                </td>
            </tr>
        `;
        updatePendingBulkControls();
        return;
    }
    let rowNo = 1;
    pendingInvoices.forEach(invoice => {
        if (!invoice.items || invoice.items.length === 0) {
            tbody.innerHTML += `
                <tr>
                    <td>
                        <input
                            type="checkbox"
                            class="pending-invoice-select"
                            data-id="${invoice.id}"
                            ${selectedPendingInvoiceIds.has(String(invoice.id)) ? "checked" : ""}
                            aria-label="Select pending invoice">
                    </td>
                    <td>${rowNo++}</td>
                    <td class="text-nowrap">
                      <div class="d-inline-flex align-items-center gap-1">
                        <button
                            type="button"
                            class="btn btn-sm btn-donezo-secondary pending-invoice-action edit-draft"
                            data-id="${invoice.id}"
                            title="Edit"
                            aria-label="Edit draft invoice">
                            <i class="bi bi-pencil"></i>
                        </button>
                        <button
                            type="button"
                            class="btn btn-sm btn-donezo-secondary pending-invoice-action submit-draft"
                            data-id="${invoice.id}"
                            title="Submit"
                            aria-label="Submit draft invoice">
                            <i class="bi bi-send"></i>
                        </button>
                        <button
                            type="button"
                            class="btn btn-sm btn-donezo-secondary pending-invoice-action download-draft"
                            data-id="${invoice.id}"
                            data-name="${invoice.buyerBusinessName || "draft"}"
                            title="Download PDF"
                            aria-label="Download draft invoice PDF">
                            <i class="bi bi-file-earmark-pdf"></i>
                        </button>
                        <button
                            type="button"
                            class="btn btn-sm btn-donezo-secondary pending-invoice-action delete-draft"
                            data-id="${invoice.id}"
                            title="Delete"
                            aria-label="Delete draft invoice">
                            <i class="bi bi-trash"></i>
                        </button>
                      </div>
                    </td>
                    <td>${formatDate(invoice.invoiceDate)}</td>
                    <td>${invoice.internal_invoice_no || "-"}</td>
                    <td>${invoice.buyerBusinessName || "-"}</td>
                    <td colspan="19" class="text-center text-muted">
                        No Items
                    </td>
                </tr>
            `;
            return;
        }
        invoice.items.forEach((item, itemIndex) => {
            tbody.innerHTML += `
                <tr>
                    <td>
                        ${
                            itemIndex === 0
                                ? `
                        <input
                            type="checkbox"
                            class="pending-invoice-select"
                            data-id="${invoice.id}"
                            ${selectedPendingInvoiceIds.has(String(invoice.id)) ? "checked" : ""}
                            aria-label="Select pending invoice">
                        `
                                : ""
                        }
                    </td>
                    <td>${rowNo++}</td>
                    <td class="text-nowrap">
                        ${
                            itemIndex === 0
                                ? `
                        <div class="d-inline-flex align-items-center gap-1">
                        <button
                            type="button"
                            class="btn btn-sm btn-donezo-secondary pending-invoice-action edit-draft"
                            data-id="${invoice.id}"
                            title="Edit"
                            aria-label="Edit draft invoice">
                            <i class="bi bi-pencil"></i>
                        </button>
                        <button
                            type="button"
                            class="btn btn-sm btn-donezo-secondary pending-invoice-action submit-draft"
                            data-id="${invoice.id}"
                            title="Submit"
                            aria-label="Submit draft invoice">
                            <i class="bi bi-send"></i>
                        </button>
                        <button
                            type="button"
                            class="btn btn-sm btn-donezo-secondary pending-invoice-action download-draft"
                            data-id="${invoice.id}"
                            data-name="${invoice.buyerBusinessName || "draft"}"
                            title="Download PDF"
                            aria-label="Download draft invoice PDF">
                            <i class="bi bi-file-earmark-pdf"></i>
                        </button>
                        <button
                            type="button"
                            class="btn btn-sm btn-donezo-secondary pending-invoice-action delete-draft"
                            data-id="${invoice.id}"
                            title="Delete"
                            aria-label="Delete draft invoice">
                            <i class="bi bi-trash"></i>
                        </button>
                        </div>
                        `
                                : ""
                        }
                    </td>
                    <td>${formatDate(invoice.invoiceDate)}</td>
                    <td>${invoice.internal_invoice_no || "-"}</td>
                    <td>${invoice.buyerBusinessName || "-"}</td>
                    <td>${item.hsCode || "-"}</td>
                    <td>${item.productDescription || "-"}</td>
                    <td>${item.saleType || "-"}</td>
                    <td class="text-end">${Number(item.quantity || 0).toFixed(2)}</td>
                    <td>${item.uom || "-"}</td>
                    <td class="text-end">${item.rate || "-"}</td>
                    <td class="text-end">
                        ${Number(item.itemRate).toFixed(2)}
                    </td>
                    <td class="text-end">${Number(item.valueSalesExcludingST || 0).toFixed(2)}</td>
                    <td class="text-end">${Number(item.fixedNotifiedValueOrRetailPrice || 0).toFixed(2)}</td>
                    <td class="text-end">${Number(item.salesTaxApplicable || 0).toFixed(2)}</td>
                    <td class="text-end">${Number(item.furtherTax || 0).toFixed(2)}</td>
                    <td class="text-end">${Number(item.fedPayable || 0).toFixed(2)}</td>
                    <td class="text-end">${Number(item.salesTaxWithheldAtSource || 0).toFixed(2)}</td>
                    <td class="text-end">
                        ${
                            item.extraTax === "" ||
                            item.extraTax === null ||
                            item.extraTax === undefined
                                ? "-"
                                : Number(item.extraTax).toFixed(2)
                        }
                    </td>
                    <td>
                        ${
                            Number(item.tax236HRate || 0) > 0
                                ? `${Number(item.tax236HRate).toFixed(2)}%<br><small>${Number(item.tax236H || 0).toFixed(2)}</small>`
                                : "-"
                        }
                    </td>
                    <td class="text-end">${Number(item.discount || 0).toFixed(2)}</td>
                    <td class="text-end fw-semibold">${Number(item.totalValues || 0).toFixed(2)}</td>
                    <td>${item.sroScheduleNo || "-"}</td>
                    <td>${item.sroItemSerialNo || "-"}</td>
                </tr>
            `;
        });
    });
    updatePendingBulkControls();
}

function updatePendingBulkControls() {
    const pendingIds = pendingInvoices.map(
        invoice => String(invoice.id)
    );
    const selectedCount = pendingIds.filter(
        id => selectedPendingInvoiceIds.has(id)
    ).length;
    const selectAll = document.getElementById("selectAllPendingInvoices");
    const submitSelected =
        document.getElementById("submitSelectedPendingInvoices");
    const submitAll =
        document.getElementById("submitAllPendingInvoices");
    const deleteSelected =
        document.getElementById("deleteSelectedPendingInvoices");
    const deleteAll =
        document.getElementById("deleteAllPendingInvoices");
    const controlsDisabled =
        isBulkOperationRunning
        || activeSubmissionIds.size > 0
        || activeDeletionIds.size > 0;

    if (selectAll) {
        selectAll.checked =
            pendingIds.length > 0 && selectedCount === pendingIds.length;
        selectAll.indeterminate =
            selectedCount > 0 && selectedCount < pendingIds.length;
        selectAll.disabled = pendingIds.length === 0 || controlsDisabled;
    }
    if (submitSelected) {
        submitSelected.disabled =
            selectedCount === 0 || controlsDisabled;
        submitSelected.textContent =
            `Submit selected (${selectedCount})`;
    }
    if (submitAll) {
        submitAll.disabled =
            pendingIds.length === 0 || controlsDisabled;
        submitAll.textContent =
            `Submit all (${pendingIds.length})`;
    }
    if (deleteSelected) {
        deleteSelected.disabled =
            selectedCount === 0 || controlsDisabled;
        deleteSelected.textContent =
            `Delete selected (${selectedCount})`;
    }
    if (deleteAll) {
        deleteAll.disabled =
            pendingIds.length === 0 || controlsDisabled;
        deleteAll.textContent =
            `Delete all (${pendingIds.length})`;
    }
    document.querySelectorAll(".pending-invoice-select").forEach(input => {
        input.disabled = controlsDisabled;
    });
    document.querySelectorAll(".pending-invoice-action").forEach(button => {
        button.disabled = controlsDisabled;
    });
}

function handlePendingInvoiceSelectionChange(event) {
    const checkbox = event.target.closest(".pending-invoice-select");
    if (!checkbox) {
        return;
    }
    const invoiceId = String(checkbox.dataset.id);
    if (checkbox.checked) {
        selectedPendingInvoiceIds.add(invoiceId);
    } else {
        selectedPendingInvoiceIds.delete(invoiceId);
    }
    updatePendingBulkControls();
}

function handleSelectAllPendingInvoicesChange(event) {
    if (event.target.checked) {
        pendingInvoices.forEach(invoice => {
            selectedPendingInvoiceIds.add(String(invoice.id));
        });
    } else {
        selectedPendingInvoiceIds.clear();
    }
    document.querySelectorAll(".pending-invoice-select").forEach(input => {
        input.checked = event.target.checked;
    });
    updatePendingBulkControls();
}

function submitSelectedPendingInvoices() {
    const selected = pendingInvoices.filter(invoice =>
        selectedPendingInvoiceIds.has(String(invoice.id))
    );
    submitPendingInvoices(selected, "selected");
}

function submitAllPendingInvoices() {
    submitPendingInvoices(pendingInvoices, "pending");
}

function deleteSelectedPendingInvoices() {
    const selected = pendingInvoices.filter(invoice =>
        selectedPendingInvoiceIds.has(String(invoice.id))
    );
    deletePendingInvoices(selected, "selected");
}

function deleteAllPendingInvoices() {
    deletePendingInvoices(pendingInvoices, "pending");
}

function renderItemsTable(invoice) {
    const tbody = document.getElementById("pendingInvoiceItemsBody");
    tbody.innerHTML = "";
    if (!invoice.items?.length) {
        tbody.innerHTML = `
            <tr>
                <td colspan="18" class="text-center text-muted">
                    No items found.
                </td>
            </tr>
        `;
        return;
    }
    invoice.items.forEach((item, index) => {
        tbody.insertAdjacentHTML(
            "beforeend",
            buildPendingItemRow(item, index)
        );
    });
}

export async function initPendingInvoices() {
    await loadPendingInvoices();
    const tbody = document.getElementById("pendingInvoicesTableBody");
    tbody.addEventListener("change", handlePendingInvoiceSelectionChange);
    tbody.addEventListener("click", async (event) => {
        const button = event.target.closest("button");
        if (!button) return;
        const id = Number(button.dataset.id);
        if (button.classList.contains("download-draft")) {
            await downloadDraft(id, button.dataset.name);
            return;
        }
        if (button.classList.contains("submit-draft")) {
            await submitDraft(id);
            return;
        }
        if (button.classList.contains("edit-draft")) {
            await editDraft(id);
            return;
        }
        if (button.classList.contains("delete-draft")) {
            await deleteDraft(id);
            return;
        }
    });
    document
        .getElementById("selectAllPendingInvoices")
        .addEventListener("change", handleSelectAllPendingInvoicesChange);
    document
        .getElementById("submitSelectedPendingInvoices")
        .addEventListener("click", submitSelectedPendingInvoices);
    document
        .getElementById("submitAllPendingInvoices")
        .addEventListener("click", submitAllPendingInvoices);
    document
        .getElementById("deleteSelectedPendingInvoices")
        .addEventListener("click", deleteSelectedPendingInvoices);
    document
        .getElementById("deleteAllPendingInvoices")
        .addEventListener("click", deleteAllPendingInvoices);
}

export function destroyPendingInvoices() {
    const tbody = document.getElementById("pendingInvoicesTableBody");
    if (tbody) {
        tbody.replaceWith(tbody.cloneNode(false));
    }
    document
        .getElementById("selectAllPendingInvoices")
        ?.removeEventListener("change", handleSelectAllPendingInvoicesChange);
    document
        .getElementById("submitSelectedPendingInvoices")
        ?.removeEventListener("click", submitSelectedPendingInvoices);
    document
        .getElementById("submitAllPendingInvoices")
        ?.removeEventListener("click", submitAllPendingInvoices);
    document
        .getElementById("deleteSelectedPendingInvoices")
        ?.removeEventListener("click", deleteSelectedPendingInvoices);
    document
        .getElementById("deleteAllPendingInvoices")
        ?.removeEventListener("click", deleteAllPendingInvoices);
    pendingInvoices = [];
    selectedPendingInvoiceIds.clear();
    pendingSubmissionRows.clear();
    pendingDeletionRows.clear();
    activeSubmissionIds.clear();
    activeDeletionIds.clear();
}