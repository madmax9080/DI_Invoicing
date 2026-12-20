// import { apiFetch } from "../api.js";
// import { API_BASE } from "../config.js";

// let excelFile = null;
// let excelInvoices = [];
// let initialized = false;
// const EVENTS_NS = ".excelImport";

// export function initExcelImport() {
//     const importBtn = document.getElementById("importExcelBtn");
//     const validateBtn = document.getElementById("validateExcelBtn");
//     const submitBtn = document.getElementById("submitInvoicesBtn");
//     const fileInput = document.getElementById("excelFile");
//     importBtn?.addEventListener("click", uploadExcel);
//     validateBtn?.addEventListener("click", validateInvoices);
//     submitBtn?.addEventListener("click", submitInvoices);
//     fileInput?.addEventListener("change", () => {
//         excelFile = fileInput.files?.[0] || null;
//         const fileNameEl = document.getElementById("selectedFileName");
//         if (fileNameEl) {
//             fileNameEl.innerText = excelFile ? excelFile.name : "";
//         }
//         if (excelFile) {
//             excelInvoices = [];
//             resetValidationState();
//             const previewSection = document.getElementById("invoicePreviewSection");
//             if (previewSection) previewSection.style.display = "none";
//             if (validateBtn) validateBtn.disabled = true;
//             if (submitBtn) submitBtn.disabled = true;
//         }
//     });
//     const previewSection = document.getElementById("invoicePreviewSection");
//     if (previewSection) previewSection.style.display = "none";
//     if (validateBtn) validateBtn.disabled = true;
//     if (submitBtn) submitBtn.disabled = true;
// }

// export function destroyExcelImport() {
//     $(document).off(".excel");
// }

// function setButtonLoading(btn, text) {
//     btn.disabled = true;
//     btn.innerHTML = `<i class="bi bi-arrow-repeat spin"></i> ${text}`;
// }

// function resetButton(btn, text, icon = "bi-upload") {
//     btn.disabled = false;
//     btn.innerHTML = `<i class="bi ${icon}"></i> ${text}`;
// }

// function showError(err, fallback = "Something went wrong") {
//     console.error(err);
//     alert(err?.response?.detail || err.message || fallback);
// }

// async function uploadExcel() {
//     if (!excelFile) {
//         alert("Please choose an Excel file first");
//         return;
//     }
//     const btn = document.getElementById("importExcelBtn");
//     const previewSection = document.getElementById("invoicePreviewSection");
//     const validateBtn = document.getElementById("validateExcelBtn");
//     setButtonLoading(btn, "Importing...");
//     try {
//         const formData = new FormData();
//         formData.append("file", excelFile);
//         const data = await apiFetch("/invoices/preview-excel", {
//             method: "POST",
//             body: formData,
//         });
//         if (!data?.invoices || !Array.isArray(data.invoices)) {
//             throw new Error("Invalid preview response");
//         }
//         excelInvoices = data.invoices;
//         resetValidationState();
//         renderPreviewTable();
//         previewSection.style.display = "block";
//         validateBtn.disabled = false;
//     } catch (err) {
//         showError(err, "Excel import failed");
//     } finally {
//         resetButton(btn, "Import Excel");
//     }
// }

// function renderPreviewTable() {
//     const tbody = document.getElementById("invoicePreviewBody");
//     if (!tbody) return;
//     tbody.innerHTML = "";
//     excelInvoices.forEach((inv, index) => {
//         const rowId = `items-${index}`;
//         const tr = document.createElement("tr");
//         tr.innerHTML = `
//             <td>
//                 <button class="btn btn-sm btn-light toggle-btn">▶</button>
//             </td>
//             <td>${inv.excelInvoiceId}</td>
//             <td>${inv.internalInvoiceNo}</td>
//             <td class="validation-status" data-id="${inv.excelInvoiceId}">
//                 🔴 Not validated
//             </td>
//             <td class="submission-status" data-id="${inv.excelInvoiceId}">
//                 —
//             </td>
//             <td>${inv.invoiceType}</td>
//             <td>${inv.invoiceDate}</td>
//             <td>${inv.sellerNTNCNIC}</td>
//             <td>${inv.sellerBusinessName}</td>
//             <td>${inv.sellerProvince}</td>
//             <td>${inv.sellerAddress}</td>
//             <td>${inv.buyerNTNCNIC}</td>
//             <td>${inv.buyerBusinessName}</td>
//             <td>${inv.buyerProvince}</td>
//             <td>${inv.buyerAddress}</td>
//             <td>${inv.buyerRegistrationType}</td>
//             <td>${inv.invoiceRefNo}</td>
//             <td>
//                 <span class="badge bg-info">
//                     ${(inv.items || []).length} items
//                 </span>
//             </td>
//         `;
//         const itemRow = document.createElement("tr");
//         itemRow.style.display = "none";
//         itemRow.innerHTML = `
//             <td colspan="18">
//                 ${renderItemsTable(inv.items || [])}
//             </td>
//         `;
//         tr.querySelector(".toggle-btn").onclick = () => {
//             const isHidden = itemRow.style.display === "none";
//             itemRow.style.display = isHidden ? "table-row" : "none";
//         };
//         tbody.appendChild(tr);
//         tbody.appendChild(itemRow);
//     });
//     const count = document.getElementById("invoiceCount");
//     if (count) count.innerText = excelInvoices.length;
// }

// function renderItemsTable(items) {
//     return `
//         <table class="table table-sm table-bordered">
//             <thead>
//                 <tr>
//                     <th>HS Code</th>
//                     <th>Description</th>
//                     <th>UOM</th>
//                     <th>Qty</th>
//                     <th>Sale Type</th>
//                     <th>Sales Excl ST</th>
//                     <th>Fixed Retail Price</th>
//                     <th>Rate</th>
//                     <th>Sales Tax</th>
//                     <th>STWH</th>
//                     <th>Extra Tax</th>
//                     <th>F.Tax</th>
//                     <th>FED Payable</th>
//                     <th>Discount</th>
//                     <th>SRO Schedule</th>
//                     <th>SRO Item No.</th>
//                     <th>Total</th>
//                 </tr>
//             </thead>
//             <tbody>
//                 ${items.map(i => `
//                     <tr>
//                         <td>${i.hsCode}</td>
//                         <td>${i.productDescription}</td>
//                         <td>${i.uoM}</td>
//                         <td>${i.quantity}</td>
//                         <td>${i.saleType}</td>
//                         <td>${i.valueSalesExcludingST}</td>
//                         <td>${i.fixedNotifiedValueOrRetailPrice}</td>
//                         <td>${i.rate}</td>
//                         <td>${i.salesTaxApplicable}</td>
//                         <td>${i.salesTaxWithheldAtSource}</td>
//                         <td>${i.extraTax}</td>
//                         <td>${i.furtherTax}</td>
//                         <td>${i.fedPayable}</td>
//                         <td>${i.discount}</td>
//                         <td>${i.sroScheduleNo}</td>
//                         <td>${i.sroItemSerialNo}</td>    
//                         <td>${i.totalValues}</td>
//                     </tr>
//                 `).join("")}
//             </tbody>
//         </table>
//     `;
// }

// async function validateInvoices() {
//     if (!excelInvoices.length) {``
//         alert("Import Excel first")//;
//         return;
//     }
//     const btn = document.getElementById("validateExcelBtn");
//     const submitBtn = document.getElementById("submitInvoicesBtn");
//     setButtonLoading(btn, "Validating...");
//     try {
//         const result = await apiFetch("/invoices/validate-excel", {
//             method: "POST",
//             body: excelInvoices,
//         });
//         const results = result?.results || [];
//         updateValidationStatus(results);
//         const hasBlocking = results.some(r => r.status !== "valid");
//         if (submitBtn) submitBtn.disabled = hasBlocking;
//     } catch (err) {
//         showError(err, "Validation failed");
//         resetButton(btn, "Validate", "bi-check-circle");
//         return;
//     }
//     btn.innerHTML = `<i class="bi bi-check-circle"></i> Validated`;
// }

// function updateValidationStatus(results) {
//     results.forEach(res => {
//         const cell = document.querySelector(
//             `.validation-status[data-id="${res.excelInvoiceId}"]`
//         );
//         if (!cell) return;
//         if (res.status === "valid") {
//             cell.innerHTML = "🟢 Valid";
//         } else if (res.status === "pending") {
//             cell.innerHTML = "🟡 Pending";
//         } else {
//             cell.innerHTML = "🔴 Invalid";
//             showValidationErrors(res);
//         }
//         const inv = excelInvoices.find(i => i.excelInvoiceId === res.excelInvoiceId);
//         if (inv) inv.validationStatus = res.status;
//     });
// }

// function showValidationErrors(res) {
//     const invoiceId = res.excelInvoiceId;    
//     const cell = document.querySelector(
//         `.validation-status[data-id="${invoiceId}"]`
//     );
//     if (!cell) return;
//     const row = cell.closest("tr");
//     if (!row) return;
//     const tbody = row.parentNode;
//     let next = row.nextElementSibling;
//     while (next && next.classList.contains("error-row")) {
//         const temp = next.nextElementSibling;
//         next.remove();
//         next = temp;
//     }
//     const validation = res.response?.validationResponse;
//     let errorHTML = "";
//     if (validation) {
//         if (validation.error) {
//             errorHTML += `
//                 <div>
//                     <strong>FBR Error:</strong> ${validation.error}
//                 </div>
//                 <div style="font-size:12px;color:#666;">
//                     Code: ${validation.errorCode || "-"} |
//                     Status: ${validation.status || "-"}
//                 </div>
//             `;
//         }
//         const statuses = validation.invoiceStatuses || [];
//         if (statuses.length > 0) {
//             errorHTML += `<div><strong>Item Errors:</strong></div>`;
//             statuses.forEach(s => {
//                 if (s.status === "Invalid") {
//                     errorHTML += `
//                         <div>Item ${s.itemSNo}: ${s.error}</div>
//                     `;
//                 }
//             });
//         }
//     }
//     if (!errorHTML && res.error) {
//         errorHTML = `<div>${res.error}</div>`;
//     }
//     if (!errorHTML) {
//         errorHTML = `<div>Unknown validation error</div>`;
//     }
//     const errorRow = document.createElement("tr");
//     errorRow.classList.add("error-row");
//     errorRow.innerHTML = `
//         <td colspan="9" style="color:red;padding:10px;">
//             ${errorHTML}
//         </td>
//     `;
//     tbody.insertBefore(errorRow, row.nextSibling);
// }

// function resetValidationState() {
//     document.querySelectorAll(".error-row").forEach(e => e.remove());
//     excelInvoices.forEach(inv => {
//         delete inv.validationStatus;
//         delete inv.submissionStatus;
//     });
//     const submitBtn = document.getElementById("submitInvoicesBtn");
//     if (submitBtn) submitBtn.disabled = true;
// }

// async function submitInvoices() {
//     const btn = document.getElementById("submitInvoicesBtn");
//     if (!excelInvoices.length) {
//         alert("Import Excel first");
//         return;
//     }
//     const validInvoices = excelInvoices.filter(i => i.validationStatus === "valid");
//     if (!validInvoices.length) {
//         alert("No valid invoices to submit");
//         return;
//     }
//     setButtonLoading(btn, "Submitting...");
//     try {
//         const result = await apiFetch("/invoices/submit-excel", {
//             method: "POST",
//             body: validInvoices,
//         });
//         updateSubmissionStatus(result?.results || []);
//     } catch (err) {
//         showError(err, "Submission failed");
//         resetButton(btn, "Submit to FBR");
//         return;
//     }
//     btn.innerText = "Submitted";
// }

// function updateSubmissionStatus(results) {
//     results.forEach(res => {
//         const cell = document.querySelector(
//             `.submission-status[data-id="${res.excelInvoiceId}"]`
//         );
//         if (!cell) return;
//         if (res.status === "success") {
//             cell.innerHTML = `✅ ${res.irn || "Done"}`;
//         } else if (res.status === "pending") {
//             cell.innerHTML = `⏳ Pending`;
//         } else {
//             cell.innerHTML = `❌ Failed`;
//             showSubmissionError(res);
//         }
//     });
// }

// function showSubmissionError(res) {
//     const row = document.querySelector(
//         `.submission-status[data-id="${res.excelInvoiceId}"]`
//     )?.closest("tr");
//     if (!row) return;
//     const errorRow = document.createElement("tr");
//     errorRow.innerHTML = `
//         <td colspan="9" style="color:red;">
//             ${res.error || "Submission failed"}
//         </td>
//     `;
//     row.parentNode.insertBefore(errorRow, row.nextSibling);
// }

// document.getElementById("downloadTemplateBtn")?.addEventListener("click", () => {
//     window.location.href = `${API_BASE}/static/excel/invoice_template.xlsx`;
// });

import { apiFetch } from "../api.js?v=10.93";
import { API_BASE } from "../config.js";

const EVENTS_NS = ".excelImport";

let initialized = false; 
let excelFile = null;
let excelInvoices = [];

export function initExcelImport() {
    if (initialized) {
        destroyExcelImport();
    }
    initialized = true;
    resetPageState();
    bindEvents();
}

export function destroyExcelImport() {
    if (!initialized) {
        return;
    }
    $(document).off(EVENTS_NS);
    initialized = false;
    excelFile = null;
    excelInvoices = [];
}

function bindEvents() {
    $(document)
        .off(`click${EVENTS_NS}`, "#downloadTemplateBtn")
        .on(`click${EVENTS_NS}`, "#downloadTemplateBtn", downloadTemplate)
        .off(`click${EVENTS_NS}`, "#importExcelBtn")
        .on(`click${EVENTS_NS}`, "#importExcelBtn", uploadExcel)
        .off(`click${EVENTS_NS}`, "#validateExcelBtn")
        .on(`click${EVENTS_NS}`, "#validateExcelBtn", validateInvoices)
        .off(`click${EVENTS_NS}`, "#submitInvoicesBtn")
        .on(`click${EVENTS_NS}`, "#submitInvoicesBtn", submitInvoices)
        .off(`click${EVENTS_NS}`, "#saveDraftInvoicesBtn")
        .on(`click${EVENTS_NS}`, "#saveDraftInvoicesBtn", saveDraftInvoices)
        .off(`change${EVENTS_NS}`, "#excelFile")
        .on(`change${EVENTS_NS}`, "#excelFile", handleFileChange)
        .off(`click${EVENTS_NS}`, ".toggle-btn")
        .on(`click${EVENTS_NS}`, ".toggle-btn", function () {
            const target = $(this).data("target");
            const $row = $(`#${target}`);
            const isHidden = $row.is(":hidden");
            $row.toggle(isHidden);
            $(this).text(isHidden ? "▼" : "▶");
        });
}

function resetPageState() {
    const previewSection = document.getElementById("invoicePreviewSection");
    const validateBtn =
        document.getElementById("validateExcelBtn");
    const submitBtn =
        document.getElementById("submitInvoicesBtn");
    const saveDraftBtn =
        document.getElementById("saveDraftInvoicesBtn");
    if (previewSection) {
        previewSection.style.display = "none";
    }
    if (validateBtn) {
        validateBtn.disabled = true;
    }
    if (submitBtn) {
        submitBtn.disabled = true;
    }
    if (saveDraftBtn) {
        saveDraftBtn.disabled = true;
    }
    const saveDraftMessage =
        document.getElementById("saveDraftMessage");
    if (saveDraftMessage) {
        saveDraftMessage.hidden = true;
    }
}

function handleFileChange() {
    const fileInput =
        document.getElementById("excelFile");
    excelFile =
        fileInput?.files?.[0] || null;
    const fileNameEl =
        document.getElementById("selectedFileName");
    if (fileNameEl) {
        fileNameEl.innerText =
            excelFile ? excelFile.name : "";
    }
    if (!excelFile) {
        return;
    }
    excelInvoices = [];
    resetValidationState();
    const previewSection =
        document.getElementById("invoicePreviewSection");
    const validateBtn =
        document.getElementById("validateExcelBtn");
    const submitBtn =
        document.getElementById("submitInvoicesBtn");
    const saveDraftBtn =
        document.getElementById("saveDraftInvoicesBtn");
    if (previewSection) {
        previewSection.style.display = "none";
    }
    if (validateBtn) {
        validateBtn.disabled = true;
    }
    if (submitBtn) {
        submitBtn.disabled = true;
    }
    if (saveDraftBtn) {
        saveDraftBtn.disabled = true;
    }
}

function downloadTemplate() {
    window.location.assign(
        `${API_BASE}/static/excel/invoice_template.xlsx`
    );
}

function setButtonLoading(btn, text) {
    btn.disabled = true;
    btn.innerHTML =
        `<i class="bi bi-arrow-repeat spin"></i> ${text}`;
}

function resetButton(
    btn,
    text,
    icon = "bi-upload"
) {
    btn.disabled = false;
    btn.innerHTML =
        `<i class="bi ${icon}"></i> ${text}`;
}

function showError(
    err,
    fallback = "Something went wrong"
) {
    console.error(err);
    alert(
        err?.response?.detail
        || err.message
        || fallback
    );
}

async function uploadExcel() {
    if (!excelFile) {
        alert("Please choose an Excel file first");
        return;
    }
    const btn =
        document.getElementById("importExcelBtn");
    const previewSection =
        document.getElementById("invoicePreviewSection");
    const validateBtn =
        document.getElementById("validateExcelBtn");
    const saveDraftBtn =
        document.getElementById("saveDraftInvoicesBtn");
    setButtonLoading(btn, "Importing...");
    try {
        const formData = new FormData();
        formData.append("file", excelFile);
        const data = await apiFetch(
            "/invoices/preview-excel",
            {
                method: "POST",
                body: formData,
            }
        );
        const totalFields = [
            "quantity",
            "valueSalesExcludingST",
            "salesTaxApplicable",
            "totalValues",
        ];
        if (
            !data?.invoices
            || !Array.isArray(data.invoices)
            || !data.totals
            || totalFields.some(
                field => data.totals[field] === null
                    || data.totals[field] === undefined
                    || !Number.isFinite(Number(data.totals[field]))
            )
        ) {
            throw new Error(
                "Invalid preview response"
            );
        }
        excelInvoices = data.invoices;
        resetValidationState();
        renderPreviewTable(data.totals);
        if (previewSection) {
            previewSection.style.display = "block";
        }
        if (validateBtn) {
            validateBtn.disabled = false;
        }
        updateDraftSaveState();
    } catch (err) {
        showError(
            err,
            "Excel import failed"
        );
    } finally {
        resetButton(
            btn,
            "Import Excel"
        );
    }
}

function renderPreviewTable(totals) {
    const tbody =
        document.getElementById(
            "invoicePreviewBody"
        );
    if (!tbody) {
        return;
    }
    tbody.innerHTML = "";
    excelInvoices.forEach((inv, index) => {
        const rowId = `items-${index}`;
        const tr =
            document.createElement("tr");
        tr.innerHTML = `
            <td>
                <button
                    class="btn btn-sm btn-light toggle-btn"
                    data-target="${rowId}">
                    ▶
                </button>
            </td>
            <td>${inv.excelInvoiceId}</td>
            <td>${inv.internalInvoiceNo}</td>
            <td
                class="validation-status nowrap"
                data-id="${inv.excelInvoiceId}">
                🔴 Not validated
            </td>
            <td
                class="submission-status"
                data-id="${inv.excelInvoiceId}">
                —
            </td>
            <td class="nowrap">${inv.invoiceType}</td>
            <td class="nowrap">${inv.invoiceDate}</td>
            <td>${inv.sellerNTNCNIC}</td>
            <td class="nowrap">${inv.sellerBusinessName}</td>
            <td>${inv.sellerProvince}</td>
            <td>${inv.sellerAddress}</td>
            <td>${inv.buyerNTNCNIC}</td>
            <td>${inv.buyerBusinessName}</td>
            <td>${inv.buyerProvince}</td>
            <td>${inv.buyerAddress}</td>
            <td>${inv.buyerRegistrationType}</td>
            <td>${inv.invoiceRefNo}</td>
            <td>
                <span class="badge bg-info">
                    ${(inv.items || []).length} items
                </span>
            </td>
        `;
        const itemRow =
            document.createElement("tr");
        itemRow.id = rowId;
        itemRow.style.display = "none";
        itemRow.innerHTML = `
            <td colspan="18">
                ${renderItemsTable(inv.items || [])}
            </td>
        `;
        tbody.appendChild(tr);
        tbody.appendChild(itemRow);
    });
    const count =
        document.getElementById("invoiceCount");
    if (count) {
        count.innerText =
            excelInvoices.length;
    }
    renderImportedTotals(totals);
}

function formatNumericValue(value) {
    const number = Number(value);
    return Number.isFinite(number) ? number.toFixed(2) : "0.00";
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

function renderImportedTotals(totals) {
    document.getElementById("importedQuantityTotal").textContent =
        formatTotalAmount(totals.quantity);
    document.getElementById("importedSalesExcludingTaxTotal").textContent =
        formatTotalAmount(totals.valueSalesExcludingST);
    document.getElementById("importedSalesTaxTotal").textContent =
        formatTotalAmount(totals.salesTaxApplicable);
    document.getElementById("importedTotalValuesTotal").textContent =
        formatTotalAmount(totals.totalValues);
}

async function validateInvoices() {
    if (!excelInvoices.length) {
        alert("Import Excel first");
        return;
    }
    const btn = document.getElementById("validateExcelBtn");
    const progress = document.getElementById("validationProgress");
    resetValidationState();
    const invoiceCount = excelInvoices.length;
    const expectedIds = new Set(
        excelInvoices.map(invoice => String(invoice.excelInvoiceId))
    );
    const receivedIds = new Set();
    const counts = { valid: 0, invalid: 0, pending: 0 };

    progress.hidden = false;
    progress.textContent = `Validating 0 of ${invoiceCount} invoices...`;
    setButtonLoading(btn, `Validating 0/${invoiceCount}...`);
    try {
        const stream = await apiFetch("/invoices/validate-excel", {
            method: "POST",
            body: excelInvoices,
            responseType: "stream",
            headers: { Accept: "application/x-ndjson" },
        });
        await readValidationStream(stream, result => {
            const invoiceId = String(result.excelInvoiceId);
            if (!expectedIds.has(invoiceId)) {
                throw new Error("Validation returned an unknown invoice ID");
            }
            if (receivedIds.has(invoiceId)) {
                throw new Error("Validation returned a duplicate invoice result");
            }
            receivedIds.add(invoiceId);
            updateValidationStatus([result]);
            if (result.status === "valid") {
                counts.valid++;
            } else if (result.status === "pending") {
                counts.pending++;
            } else {
                counts.invalid++;
            }
            progress.textContent =
                `Validated ${receivedIds.size} of ${invoiceCount}: `
                + `${counts.valid} valid, ${counts.invalid} invalid, `
                + `${counts.pending} pending.`;
            btn.innerHTML =
                `<i class="bi bi-arrow-repeat spin"></i> `
                + `Validating ${receivedIds.size}/${invoiceCount}...`;
        });
        if (receivedIds.size !== invoiceCount) {
            throw new Error(
                `Validation ended after ${receivedIds.size} of ${invoiceCount} invoices`
            );
        }
        updateSubmitButtonState();
        updateDraftSaveState();
    } catch (err) {
        progress.textContent =
            `Validation stopped after ${receivedIds.size} of ${invoiceCount} invoices. `
            + "Completed invoice results remain shown in the table.";
        showError(err, "Validation failed");
        resetButton(btn, "Validate", "bi-check-circle");
        return;
    }
    const skippedCount = counts.invalid + counts.pending;
    const skippedStatusSummary = [
        counts.invalid ? `${counts.invalid} invalid` : "",
        counts.pending ? `${counts.pending} pending` : "",
    ].filter(Boolean).join(" and ");
    const skippedInvoiceLabel =
        skippedCount === 1 ? "invoice" : "invoices";
    const skippedMessage = skippedCount
        ? `${skippedCount} ${skippedInvoiceLabel} (${skippedStatusSummary}) will be skipped if you submit now.`
        : "All invoices are valid and ready to submit.";
    progress.textContent =
        `Validation complete: ${counts.valid} valid, `
        + `${counts.invalid} invalid, ${counts.pending} pending. `
        + skippedMessage;
    btn.innerHTML = `<i class="bi bi-check-circle"></i> Validated`;
}

async function readValidationStream(stream, onResult) {
    const reader = stream.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    function processLine(line) {
        if (line.trim()) {
            onResult(JSON.parse(line));
        }
    }

    try {
        while (true) {
            const { value, done } = await reader.read();
            buffer += decoder.decode(value, { stream: !done });
            let newlineIndex = buffer.indexOf("\n");
            while (newlineIndex !== -1) {
                processLine(buffer.slice(0, newlineIndex));
                buffer = buffer.slice(newlineIndex + 1);
                newlineIndex = buffer.indexOf("\n");
            }
            if (done) break;
        }
        processLine(buffer);
    } catch (error) {
        await reader.cancel(error);
        throw error;
    } finally {
        reader.releaseLock();
    }
}

function updateValidationStatus(results) {
    results.forEach(res => {
        const cell = document.querySelector(
            `.validation-status[data-id="${res.excelInvoiceId}"]`
        );
        if (!cell) return;
        if (res.status === "valid") {
            cell.innerHTML = "🟢 Valid";
        } else if (res.status === "pending") {
            cell.innerHTML = "🟡 Pending";
        } else {
            cell.innerHTML = "🔴 Invalid";
            showValidationErrors(res);
        }
        const inv = excelInvoices.find(i => i.excelInvoiceId === res.excelInvoiceId);
        if (inv) inv.validationStatus = res.status;
    });
}

function updateSubmissionStatus(results) {
    results.forEach(res => {
        const cell = document.querySelector(
            `.submission-status[data-id="${res.excelInvoiceId}"]`
        );  
        if (!cell) {
            return;
        }
        if (res.status === "success") {
            cell.innerHTML = `
                <span class="text-success fw-semibold">
                    ✅ ${res.irn || "Posted"}
                </span>
            `;
            return;
        }
        if (res.status === "draft_saved") {
            cell.innerHTML = `
                <span class="text-success fw-semibold">
                    Draft Saved
                </span>
            `;
            return;
        }
        if (res.status === "already_posted") {
            cell.innerHTML = `
                <span class="text-warning fw-semibold">
                    ⚠️ Already Posted
                    <br>
                    IRN: ${res.irn || "-"}
                </span>
            `;
            return;
        }
        if (res.status === "processing") {
            cell.innerHTML = `
                <span class="text-info fw-semibold">
                    ⏳ Processing
                </span>
            `;
            return;
        }
        if (res.status === "invalid") {
            cell.innerHTML = `
                <span class="text-danger fw-semibold">
                    ❌ Invalid
                </span>
            `;
            showSubmissionError(res);
            return;
        }
        if (["failed", "error"].includes(res.status)) {
            cell.innerHTML = `
                <span class="text-danger fw-semibold">
                    ❌ Failed
                </span>
            `;
            showSubmissionError(res);
            return;
        }
        cell.innerHTML = `
            <span class="text-secondary">
                Unknown Status
            </span>
        `;
    });
}

function getSubmissionError(result) {
    const validation = result?.response?.validationResponse;
    const itemErrors = (validation?.invoiceStatuses || [])
        .filter(item => item.status === "Invalid")
        .map(item => `Item ${item.itemSNo}: ${item.error}`)
        .join("; ");
    return result?.error
        || result?.message
        || validation?.error
        || itemErrors
        || "";
}

function renderSubmissionReport(invoices, results) {
    const resultByInvoiceId = new Map(
        results.map(result => [
            String(result.excelInvoiceId),
            result,
        ])
    );
    const rows = invoices.map(invoice => {
        const result = resultByInvoiceId.get(
            String(invoice.excelInvoiceId)
        );
        return {
            invoice,
            result,
            status: result?.status || "no_response",
        };
    });

    const counts = {
        success: 0,
        invalid: 0,
        failed: 0,
        other: 0,
    };
    const tbody = document.getElementById("submissionReportBody");
    tbody.replaceChildren();

    rows.forEach(({ invoice, result, status }) => {
        let label;
        let badgeClass;
        if (status === "success") {
            counts.success++;
            label = "Submitted";
            badgeClass = "bg-success";
        } else if (status === "invalid") {
            counts.invalid++;
            label = "Invalid";
            badgeClass = "bg-warning text-dark";
        } else if (["failed", "error", "no_response"].includes(status)) {
            counts.failed++;
            label = status === "no_response" ? "No result" : "Failed";
            badgeClass = "bg-danger";
        } else {
            counts.other++;
            label = status === "already_posted"
                ? "Already posted"
                : status === "processing"
                    ? "Processing"
                    : status.replace(/_/g, " ");
            badgeClass = "bg-secondary";
        }

        const row = document.createElement("tr");
        const invoiceCell = document.createElement("td");
        invoiceCell.textContent =
            invoice.internalInvoiceNo || invoice.excelInvoiceId || "-";

        const statusCell = document.createElement("td");
        const badge = document.createElement("span");
        badge.className = `badge ${badgeClass}`;
        badge.textContent = label;
        statusCell.appendChild(badge);

        const fbrNumberCell = document.createElement("td");
        fbrNumberCell.textContent =
            result?.irn || result?.response?.invoiceNumber || "-";

        const detailsCell = document.createElement("td");
        const error = getSubmissionError(result);
        detailsCell.textContent = error
            || ({
                success: "Submitted successfully.",
                no_response: "No result was returned for this invoice.",
                already_posted: "Invoice was already submitted.",
                processing: "Submission is still processing.",
            }[status] || "-");

        row.append(invoiceCell, statusCell, fbrNumberCell, detailsCell);
        tbody.appendChild(row);
    });

    document.getElementById("totalCount").textContent = rows.length;
    document.getElementById("successCount").textContent = counts.success;
    document.getElementById("invalidCount").textContent = counts.invalid;
    document.getElementById("failedCount").textContent = counts.failed;

    const otherSummary = document.getElementById("otherOutcomeSummary");
    otherSummary.hidden = counts.other === 0;
    otherSummary.textContent = counts.other
        ? `${counts.other} invoice(s) were already posted, are still processing, or returned another status.`
        : "";
    document.getElementById("resultSection").style.display = "block";
}

async function submitInvoices() {
    const btn = document.getElementById("submitInvoicesBtn");
    if (!excelInvoices.length) {
        alert("Import Excel first");
        return;
    }
    if (!areAllInvoicesValidated()) {
        alert("Validate all invoices first");
        return;
    }
    const validInvoices = excelInvoices.filter(i => i.validationStatus === "valid");
    if (!validInvoices.length) {
        alert("No valid invoices to submit");
        return;
    }
    document.getElementById("resultSection").style.display = "none";
    setButtonLoading(btn, "Submitting...");
    try {
        const result = await apiFetch("/invoices/submit-excel", {
            method: "POST",
            body: validInvoices,
        });
        const results = Array.isArray(result?.results)
            ? result.results
            : [];
        updateSubmissionStatus(results);
        renderSubmissionReport(validInvoices, results);
    } catch (err) {
        showError(err, "Submission failed");
        updateSubmitButtonState();
        return;
    }
    btn.innerText = "Submitted";
}

function areAllInvoicesValidated() {
    const completedStatuses = ["valid", "invalid", "pending"];
    return excelInvoices.length > 0
        && excelInvoices.every(invoice =>
            completedStatuses.includes(invoice.validationStatus)
        );
}

function updateSubmitButtonState() {
    const button = document.getElementById("submitInvoicesBtn");
    if (!button) {
        return;
    }
    const validCount = excelInvoices.filter(
        invoice => invoice.validationStatus === "valid"
    ).length;
    const validationComplete = areAllInvoicesValidated();
    button.disabled = !validationComplete || validCount === 0;
    if (!validationComplete) {
        button.innerHTML =
            `<i class="bi bi-cloud-upload me-1"></i> Submit to FBR`;
    } else if (validCount === 0) {
        button.innerHTML =
            `<i class="bi bi-cloud-upload me-1"></i> No valid invoices`;
    } else {
        button.innerHTML =
            `<i class="bi bi-cloud-upload me-1"></i> `
            + `Submit ${validCount} valid invoice${validCount === 1 ? "" : "s"}`;
    }
}

function updateDraftSaveState() {
    const button = document.getElementById("saveDraftInvoicesBtn");
    const message = document.getElementById("saveDraftMessage");
    const validCount = excelInvoices.filter(
        invoice => invoice.validationStatus === "valid"
    ).length;
    const allValidated = areAllInvoicesValidated();

    if (button) {
        button.disabled = !allValidated || validCount === 0;
    }
    if (message) {
        message.hidden = excelInvoices.length === 0;
        if (!allValidated) {
            message.textContent =
                "Validate all invoices first to save as draft.";
        } else if (validCount === 0) {
            message.textContent =
                "No invoices passed validation, so there are no drafts to save.";
        } else {
            message.textContent =
                `Only invoices that passed validation (${validCount}) will be saved as drafts.`;
        }
    }
}

async function saveDraftInvoices() {
    const btn = document.getElementById("saveDraftInvoicesBtn");
    if (!excelInvoices.length) {
        alert("Import Excel first");
        return;
    }
    if (!areAllInvoicesValidated()) {
        alert("Validate all invoices first to save as draft.");
        return;
    }
    const validInvoices = excelInvoices.filter(
        invoice => invoice.validationStatus === "valid"
    );
    if (!validInvoices.length) {
        alert("No invoices passed validation, so there are no drafts to save.");
        return;
    }
    setButtonLoading(btn, "Saving Drafts...");
    try {
        const result = await apiFetch("/invoices/draft-excel", {
            method: "POST",
            body: validInvoices,
        });
        const results = result?.results || [];
        updateSubmissionStatus(results);
        const allSaved = results.length === validInvoices.length
            && results.every(item => item.status === "draft_saved");
        if (allSaved) {
            btn.innerText = "Drafts Saved";
            document.getElementById("saveDraftMessage").textContent =
                "Validated invoices saved as drafts.";
        } else {
            resetButton(btn, "Save as Draft", "bi-save");
        }
    } catch (err) {
        showError(err, "Saving drafts failed");
        resetButton(btn, "Save as Draft", "bi-save");
    }
}

function resetValidationState() {
    document.querySelectorAll(".error-row").forEach(e => e.remove());
    document.querySelectorAll(".submission-error-row").forEach(e => e.remove());
    document.querySelectorAll(".validation-status").forEach(cell => {
        cell.textContent = "🔴 Not validated";
    });
    document.querySelectorAll(".submission-status").forEach(cell => {
        cell.textContent = "—";
    });
    const progress = document.getElementById("validationProgress");
    if (progress) {
        progress.hidden = true;
        progress.textContent = "";
    }
    const resultSection = document.getElementById("resultSection");
    if (resultSection) {
        resultSection.style.display = "none";
    }
    const reportBody = document.getElementById("submissionReportBody");
    if (reportBody) {
        reportBody.replaceChildren();
    }
    ["totalCount", "successCount", "invalidCount", "failedCount"]
        .forEach(id => {
            const count = document.getElementById(id);
            if (count) count.textContent = "0";
        });
    const otherSummary =
        document.getElementById("otherOutcomeSummary");
    if (otherSummary) {
        otherSummary.hidden = true;
        otherSummary.textContent = "";
    }
    excelInvoices.forEach(inv => {
        delete inv.validationStatus;
        delete inv.submissionStatus;
    });
    updateSubmitButtonState();
    updateDraftSaveState();
}

function renderItemsTable(items) {
    return `
        <table class="table table-sm table-bordered invoice-items-table">
            <thead>
                <tr>
                    <th>HS Code</th>
                    <th>Description</th>
                    <th>UOM</th>
                    <th>Qty</th>
                    <th>Sale Type</th>
                    <th>Sales Excl ST</th>
                    <th>Fixed Retail Price</th>
                    <th>Rate</th>
                    <th>Sales Tax</th>
                    <th>STWH</th>
                    <th>Extra Tax</th>
                    <th>F.Tax</th>
                    <th>FED Payable</th>
                    <th>Discount</th>
                    <th>SRO Schedule</th>
                    <th>SRO Item No.</th>
                    <th>Total</th>
                </tr>
            </thead>
            <tbody>
                ${items.map(i => `
                    <tr>
                        <td>${i.hsCode}</td>
                        <td>${i.productDescription}</td>
                        <td>${i.uoM}</td>
                        <td>${formatNumericValue(i.quantity)}</td>
                        <td>${i.saleType}</td>
                        <td>${formatNumericValue(i.valueSalesExcludingST)}</td>
                        <td>${formatNumericValue(i.fixedNotifiedValueOrRetailPrice)}</td>
                        <td>${i.rate}</td>
                        <td>${formatNumericValue(i.salesTaxApplicable)}</td>
                        <td>${formatNumericValue(i.salesTaxWithheldAtSource)}</td>
                        <td>${formatNumericValue(i.extraTax)}</td>
                        <td>${formatNumericValue(i.furtherTax)}</td>
                        <td>${formatNumericValue(i.fedPayable)}</td>
                        <td>${formatNumericValue(i.discount)}</td>
                        <td>${i.sroScheduleNo}</td>
                        <td>${i.sroItemSerialNo}</td>    
                        <td>${formatNumericValue(i.totalValues)}</td>
                    </tr>
                `).join("")}
            </tbody>
        </table>
    `;
}

function showValidationErrors(res) {
    const invoiceId = res.excelInvoiceId;    
    const cell = document.querySelector(
        `.validation-status[data-id="${invoiceId}"]`
    );
    if (!cell) return;
    const row = cell.closest("tr");
    if (!row) return;
    const tbody = row.parentNode;
    let next = row.nextElementSibling;
    while (next && next.classList.contains("error-row")) {
        const temp = next.nextElementSibling;
        next.remove();
        next = temp;
    }
    const validation = res.response?.validationResponse;
    let errorHTML = "";
    if (validation) {
        if (validation.error) {
            errorHTML += `
                <div>
                    <strong>FBR Error:</strong> ${validation.error}
                </div>
                <div style="font-size:12px;color:#666;">
                    Code: ${validation.errorCode || "-"} |
                    Status: ${validation.status || "-"}
                </div>
            `;
        }
        const statuses = validation.invoiceStatuses || [];
        if (statuses.length > 0) {
            errorHTML += `<div><strong>Item Errors:</strong></div>`;
            statuses.forEach(s => {
                if (s.status === "Invalid") {
                    errorHTML += `
                        <div>Item ${s.itemSNo}: ${s.error}</div>
                    `;
                }
            });
        }
    }
    if (!errorHTML && res.error) {
        errorHTML = `<div>${res.error}</div>`;
    }
    if (!errorHTML) {
        errorHTML = `<div>Unknown validation error</div>`;
    }
    const errorRow = document.createElement("tr");
    errorRow.classList.add("error-row");
    errorRow.innerHTML = `
        <td colspan="9" style="color:red;padding:10px;">
            ${errorHTML}
        </td>
    `;
    tbody.insertBefore(errorRow, row.nextSibling);
}

function showSubmissionError(res) {
    const row = document.querySelector(
        `.submission-status[data-id="${res.excelInvoiceId}"]`
    )?.closest("tr");
    if (!row) {
        return;
    }
    let next = row.nextElementSibling;
    while (
        next &&
        next.classList.contains("submission-error-row")
    ) {
        const temp = next.nextElementSibling;
        next.remove();
        next = temp;
    }
    let errorHTML = "";
    const validation =
        res.response?.validationResponse;
    if (validation?.error) {
        errorHTML += `
            <div>
                <strong>FBR Error:</strong>
                ${validation.error}
            </div>
            <div
                style="
                    font-size:12px;
                    color:#666;
                "
            >
                Code:
                ${validation.errorCode || "-"}
            </div>
        `;
    }
    const statuses =
        validation?.invoiceStatuses || [];
    statuses.forEach(item => {
        if (item.status === "Invalid") {
            errorHTML += `
                <div>
                    Item ${item.itemSNo}:
                    ${item.error}
                </div>
            `;
        }
    });
    if (!errorHTML) {
        errorHTML = `
            <div>
                ${res.error || "Submission failed"}
            </div>
        `;
    }
    const errorRow =
        document.createElement("tr");
    errorRow.classList.add(
        "submission-error-row"
    );
    errorRow.innerHTML = `
        <td
            colspan="18"
            style="
                color:red;
                background:#fff5f5;
                padding:10px;
            "
        >
            ${errorHTML}
        </td>
    `;
    row.parentNode.insertBefore(
        errorRow,
        row.nextSibling
    );
}