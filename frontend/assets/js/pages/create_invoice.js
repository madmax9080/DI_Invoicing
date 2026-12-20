import { showToast } from "../toast.js";
import { apiFetch } from "../api.js";
import { loadProvinces, loadDocumentTypes, loadSaleTypes, loadHSCodes } from "../reference.js"
import { resetSelect, disableSelect, enableSelect } from "../utils.js?v=11";
import { initDynamicBindings } from "../utils.js?v=11";
import { getItemInputValues } from "../utils.js?v=11";
import { syncInvoiceMeta } from "../utils.js?v=11";
import { computeItemTotals } from "../utils.js?v=11";
import { normalizeItem } from "../utils.js?v=11";
import { validateItem } from "../utils.js?v=11";
import { formatAmount } from "../utils.js?v=11";
import { syncItemRateAndValue } from "../utils.js?v=11";
import { getProvinceTextById } from "../provinces.js";
import { buyerTaxState } from "../utils.js?v=11";
import { applyAutoFurtherTax } from "../utils.js?v=11";
import { BuyerService } from "../services/buyer_service.js";

let currentItems = [];
let editingIndex = null;
let currentClient = null;
let productCatalog = [];
let productSuggestions = [];
let buyerSuggestions = [];
let buyerSuggestionTimer = null;
let buyerSuggestionRequestId = 0;
const activeSuggestionIndices = { product: -1, buyer: -1 };
let selectedProductId = null;
let initialized = false;
const EVENTS_NS = ".createInvoice";
let editingInvoiceId = null;

function getClientId() {
    const id = localStorage.getItem("client_id");
    if (!id || id === "null" || id === "undefined") return null;
    return id;
}

async function loadProductCatalog() {
    try {
        productCatalog = (await apiFetch("/products/"))
            .filter(product => product.product_type === "finished_good");
    } catch (error) {
        console.error("Product catalog load failed:", error);
    }
}

function getSuggestionConfig(type) {
    return type === "buyer"
        ? {
            input: "#buyerNTNCNIC",
            list: "#buyerNtnSuggestions",
            suggestions: buyerSuggestions
        }
        : {
            input: "#productDescription",
            list: "#productDescriptionSuggestions",
            suggestions: productSuggestions
        };
}

function showSuggestionList(type, content) {
    const config = getSuggestionConfig(type);
    $(config.list)
        .html(content)
        .removeClass("d-none");
    $(config.input)
        .attr("aria-expanded", "true")
        .removeAttr("aria-activedescendant");
    activeSuggestionIndices[type] = -1;
}

function hideSuggestionList(type) {
    const config = getSuggestionConfig(type);
    $(config.list).addClass("d-none").empty();
    $(config.input)
        .attr("aria-expanded", "false")
        .removeAttr("aria-activedescendant");
    activeSuggestionIndices[type] = -1;
}

function renderProductSuggestions(value) {
    const query = String(value || "").trim().toLowerCase();
    if (!query) {
        productSuggestions = [];
        hideSuggestionList("product");
        return;
    }

    productSuggestions = productCatalog
        .filter(product => String(product.name || "").toLowerCase().includes(query))
        .slice(0, 8);
    if (!productSuggestions.length) {
        showSuggestionList(
            "product",
            '<div class="invoice-suggestion-empty">No saved products match this description.</div>'
        );
        return;
    }

    showSuggestionList("product", productSuggestions.map((product, index) => {
        const details = [
            product.hs_code ? `HS ${product.hs_code}` : "",
            `Available: ${formatAvailableStock(product.stock_quantity)} ${product.uom || ""}`.trim()
        ].filter(Boolean).join(" | ");
        return `
            <button id="product-suggestion-${index}" class="invoice-suggestion-option" type="button"
                    role="option" tabindex="-1" aria-selected="false" data-suggestion-kind="product"
                    data-suggestion-index="${index}">
                <span class="invoice-suggestion-title">${escapeHtml(product.name)}</span>
                <span class="invoice-suggestion-detail">${escapeHtml(details)}</span>
            </button>`;
    }).join(""));
}

function renderBuyerSuggestions() {
    if (!buyerSuggestions.length) {
        showSuggestionList(
            "buyer",
            '<div class="invoice-suggestion-empty">No matching saved buyers.</div>'
        );
        return;
    }

    showSuggestionList("buyer", buyerSuggestions.map((buyer, index) => `
        <button id="buyer-suggestion-${index}" class="invoice-suggestion-option" type="button"
                role="option" tabindex="-1" aria-selected="false" data-suggestion-kind="buyer"
                data-suggestion-index="${index}">
            <span class="invoice-suggestion-title">${escapeHtml(buyer.ntn_cnic || "No NTN/CNIC")}</span>
            <span class="invoice-suggestion-detail">${escapeHtml(buyer.name || "Unnamed buyer")}${buyer.province ? ` - ${escapeHtml(buyer.province)}` : ""}</span>
        </button>
    `).join(""));
}

function cancelBuyerSuggestionSearch() {
    if (buyerSuggestionTimer) {
        clearTimeout(buyerSuggestionTimer);
        buyerSuggestionTimer = null;
    }
    buyerSuggestionRequestId += 1;
}

function handleBuyerSuggestionInput() {
    const query = String($(this).val() || "").trim();
    if (buyerSuggestionTimer) {
        clearTimeout(buyerSuggestionTimer);
        buyerSuggestionTimer = null;
    }
    buyerSuggestions = [];
    const requestId = ++buyerSuggestionRequestId;
    if (query.length < 2) {
        hideSuggestionList("buyer");
        return;
    }

    showSuggestionList(
        "buyer",
        '<div class="invoice-suggestion-empty">Searching saved buyers...</div>'
    );
    buyerSuggestionTimer = setTimeout(async () => {
        try {
            const result = await BuyerService.getBuyers({
                limit: 8,
                search: query
            });
            if (
                requestId !== buyerSuggestionRequestId
                || String($("#buyerNTNCNIC").val() || "").trim() !== query
            ) {
                return;
            }
            buyerSuggestions = Array.isArray(result.items) ? result.items : [];
            renderBuyerSuggestions();
        } catch (error) {
            if (requestId === buyerSuggestionRequestId) {
                hideSuggestionList("buyer");
                console.error("Buyer suggestions load failed:", error);
            }
        } finally {
            if (requestId === buyerSuggestionRequestId) {
                buyerSuggestionTimer = null;
            }
        }
    }, 220);
}

function updateActiveSuggestion(type, index) {
    const config = getSuggestionConfig(type);
    if (!config.suggestions.length) return;
    const nextIndex = (index + config.suggestions.length) % config.suggestions.length;
    activeSuggestionIndices[type] = nextIndex;
    $(config.list)
        .find(".invoice-suggestion-option")
        .removeClass("is-active")
        .attr("aria-selected", "false");
    const optionId = `${type}-suggestion-${nextIndex}`;
    $(`#${optionId}`)
        .addClass("is-active")
        .attr("aria-selected", "true");
    $(config.input).attr("aria-activedescendant", optionId);
}

function handleSuggestionKeydown(type, event) {
    const config = getSuggestionConfig(type);
    const isOpen = !$(config.list).hasClass("d-none");
    if (event.key === "Escape" && isOpen) {
        event.preventDefault();
        hideSuggestionList(type);
    } else if (
        isOpen
        && (event.key === "ArrowDown" || event.key === "ArrowUp")
        && config.suggestions.length
    ) {
        event.preventDefault();
        const direction = event.key === "ArrowDown" ? 1 : -1;
        const currentIndex = activeSuggestionIndices[type];
        const nextIndex = currentIndex < 0
            ? (direction > 0 ? 0 : config.suggestions.length - 1)
            : currentIndex + direction;
        updateActiveSuggestion(type, nextIndex);
    } else if (
        isOpen
        && event.key === "Enter"
        && activeSuggestionIndices[type] >= 0
    ) {
        event.preventDefault();
        selectSuggestion(type, activeSuggestionIndices[type]);
    }
}

function selectSuggestion(type, index) {
    if (type === "product") {
        const product = productSuggestions[index];
        if (!product) return;
        $("#productDescription")
            .val(product.name)
            .trigger("change");
        hideSuggestionList("product");
        return;
    }

    const buyer = buyerSuggestions[index];
    if (!buyer) return;
    if (buyerSuggestionTimer) {
        clearTimeout(buyerSuggestionTimer);
        buyerSuggestionTimer = null;
    }
    buyerSuggestionRequestId += 1;
    $("#buyerNTNCNIC").val(buyer.ntn_cnic || "");
    applyBuyerDetails(buyer);
    $("#buyerNTNCNIC").trigger("change");
    hideSuggestionList("buyer");
}

async function handleProductDescriptionInput() {
    const name = $(this).val().trim();
    const selectedProduct = productCatalog.find(
        product => product.name.toLowerCase() === name.toLowerCase()
    );
    if (!selectedProduct) {
        selectedProductId = null;
        $("#productStockHint").text("");
        return;
    }
    if (selectedProductId === selectedProduct.id) {
        return;
    }
    selectedProductId = selectedProduct.id;
    $("#productStockHint").text(
        `Available stock: ${formatAvailableStock(selectedProduct.stock_quantity)}`
    );
    if (selectedProduct.hs_code) {
        const hsOption = $("#hsCode option").filter(function () {
            return String(this.value) === String(selectedProduct.hs_code);
        }).first();
        if (hsOption.length) {
            $("#hsCode")
                .val(hsOption.val())
                .trigger("change.select2");
            await handleHSCodeChange.call($("#hsCode")[0]);
        }
    }
}

async function loadClientDetails(forceReload = false) {
    try {
        if (!currentClient || forceReload) {
            const clientId = getClientId();
            if (!clientId) {
                showToast(
                    "No client selected. Redirecting...",
                    "warning"
                );
                window.location.href = "/clients";
                return null;
            }
            const client = await apiFetch(
                `/clients/${clientId}`
            );
            if (!client) {
                throw new Error("Empty client response");
            }
            currentClient = client;
        }
        $("#clientNameDisplay").text(
            currentClient.sellerBusinessName || "—"
        );
        $("#clientBusiness").text(
            currentClient.sellerNTNCNIC || "—"
        );
        $("#sellerNTNCNIC").val(
            currentClient.sellerNTNCNIC
        );
        $("#sellerSTRN").val(
            currentClient.sellerSTRN || ""
        );
        $("#sellerBusinessName").val(
            currentClient.sellerBusinessName
        );
        $("#sellerProvince").val(
            getProvinceTextById(
                currentClient.sellerProvince
            )
        );
        $("#sellerAddress").val(
            currentClient.sellerAddress
        );
        $("#sellerNTNCNIC, #sellerSTRN, #sellerBusinessName, #sellerProvince, #sellerAddress")
            .prop("readonly", true)
            .addClass("bg-light text-muted");
        return currentClient;
    } catch (err) {
        showToast(
            "Client not found. Please reselect.",
            "error"
        );
        localStorage.removeItem("client_id");
        localStorage.removeItem("client_name");
        currentClient = null;
        setTimeout(() => {
            window.location.href = "/clients";
        }, 1200);
        return null;
    }
}

async function loadReferences() {
    const client = currentClient || await loadClientDetails();
    if (!client) {
        console.warn("Skipping references: no client");
        return;
    }
    await Promise.all([
        loadProvinces($("#buyerProvince")),
        loadDocumentTypes($("#invoiceType")),
        loadSaleTypes($("#saleType")),
        loadHSCodes($("#hsCode")),
    ]);
}

// use to find if the buyer is active or not and if further tax is applicable or not and the rate of further tax if applicable
async function handleBuyerValidation() {
    const ntn = $(this).val().trim();
    if (!ntn) return;
    const result = await validateBuyer(ntn);
    if (!result) return;
    buyerTaxState.isActive = result.is_active;
    buyerTaxState.applyFurtherTax = result.apply_further_tax;
    buyerTaxState.furtherTaxRate = result.further_tax_rate;
    buyerTaxState.autoMode = true;
    applyAutoFurtherTax();
};
//Allowed UOMs i.e KG
let uomRequestId = 0;
async function handleHSCodeChange() {
    const hsCode = $(this).val();
    const $uom = $("#uoM");
    disableSelect($uom, "Select UOM");
    if (!hsCode) return;
    const reqId = ++uomRequestId;
    try {
        const uoms = await apiFetch(
            `/dynamic/hs_uoms?hs_code=${encodeURIComponent(hsCode)}&annexure_id=3`
        );
        if (reqId !== uomRequestId) return;
        uoms.forEach(u => {
            $uom.append(
                new Option(u.description, u.uoM_ID, false, false)
            );
        });
        enableSelect($uom);
    } catch (err) {
        // console.error("UOM load failed:", err);
        resetSelect($uom, "Failed to load UOMs");
    }
};
//Sales Type i.e. goods at standard rate
let rateRequestId = 0;
async function handleSaleTypeChange() {
    const transTypeId = $(this).val();
    const $rate = $("#rate");
    disableSelect($rate, "Select Rate");
    disableSelect($("#sroSchedule"), "Select SRO");
    disableSelect($("#sroItem"), "Select SRO Item");
    if (!transTypeId) return;
    const invoiceDate =
        $("#invoiceDate").val() || new Date().toISOString().slice(0, 10);
    const reqId = ++rateRequestId;
    try {
        const sellerProvinceId = (currentClient && currentClient.sellerProvince) ? currentClient.sellerProvince : ( $("#sellerProvince").val() || "" );
        const rates = await apiFetch(
            `/dynamic/sale_type_rates?date=${invoiceDate}&trans_type_id=${transTypeId}${sellerProvinceId ? `&origination_supplier=${encodeURIComponent(sellerProvinceId)}` : ""}`
        );
        if (reqId !== rateRequestId) return;
        rates.forEach(r => {
            const rateValue = Number(r.ratE_VALUE) || 0;
            const label = r.ratE_DESC || `${rateValue}%`;
            const opt = new Option(label, r.ratE_ID, false, false);
            opt.dataset.rateValue = rateValue;
            $rate.append(opt);
        });
        enableSelect($rate);
    } catch (err) {
        resetSelect($rate, "Failed to load rates");
    }
};
//SRO Schedule i.e. 1125(1)
let sroRequestId = 0;
async function handleRateChange() {
    const rateId = $(this).val();
    const $sro = $("#sroSchedule");
    disableSelect($sro, "Select SRO");
    disableSelect($("#sroItem"), "Select SRO Item");
    if (!rateId) return;
    const invoiceDate =
        $("#invoiceDate").val() || new Date().toISOString().slice(0, 10);
    const reqId = ++sroRequestId;
    try {
        const sellerProvinceId = (currentClient && currentClient.sellerProvince) ? currentClient.sellerProvince : ( $("#sellerProvince").val() || "" );
        const sros = await apiFetch(
            `/dynamic/sro_schedules?rate_id=${rateId}&date=${invoiceDate}&origination_supplier_csv=${sellerProvinceId}`
        );
        if (reqId !== sroRequestId) return;
        if (!sros.length) {
            resetSelect($sro, "No SRO Found");
            return;
        }
        sros.forEach(s => {
            if (s.srO_ID) {
                $sro.append(
                    new Option(s.srO_DESC, s.srO_ID, false, false)
                );
            }
        });
        enableSelect($sro);
    } catch (err) {
        resetSelect($sro, "Failed to load SRO");
    }
};
// SRO Item i.e. 1
let sroItemRequestId = 0;
async function handleSROScheduleChange() {
    const sroId = $(this).val();
    const $sroItem = $("#sroItem");
    disableSelect($sroItem, "Select SRO Item");
    if (!sroId) return;
    const invoiceDate =
        $("#invoiceDate").val() || new Date().toISOString().slice(0, 10);
    const reqId = ++sroItemRequestId;
    try {
        const items = await apiFetch(
            `/dynamic/sro_items?date=${invoiceDate}&sro_id=${sroId}`
        );
        if (reqId !== sroItemRequestId) return;
        if (!items.length) {
            resetSelect($sroItem, "No SRO Items");
            return;
        }
        items.forEach(item => {
            if (item.srO_ITEM_ID) {
                $sroItem.append(
                    new Option(item.srO_ITEM_DESC, item.srO_ITEM_ID, false, false)
                );
            }
        });
        enableSelect($sroItem);
    } catch (err) {
        resetSelect($sroItem, "Failed to load SRO Items");
    }
};
// Add item to table
async function handleAddItem() {
    const raw = getItemInputValues();
    const normalized = normalizeItem({
        ...raw,
        productId: selectedProductId
    });
    const error = validateItem(normalized);
    if (error) {
        showToast(error, "warning");
        return;
    }
    const finalItem = computeItemTotals(normalized);
    if (editingIndex !== null) {
        currentItems[editingIndex] = finalItem;
        editingIndex = null;
        $("#addItemBtn")
            .text("Add Item")
            .removeClass("btn-success")
            .addClass("btn-primary");
    } else {
        currentItems.push(finalItem);
        console.log(currentItems);
    }
    renderItemsTable();
    clearItemInputs();
};

async function validateBuyer(registrationNo) {
    try {
        return await apiFetch("/dynamic/validate_buyer", {
            method: "POST",
            body: {
                registration_no: registrationNo
            }
        });
    } catch (err) {
        return null;
    }
}

function renderItemsTable() {
    const tbody = $("#itemsTable");
    tbody.empty();
    let subtotal = 0;
    let taxTotal = 0;
    let grandTotal = 0;
    currentItems.forEach((item, index) => {
        const valueExcl = Number(item.valueSalesExcludingST) || 0;
        const salesTax = Number(item.salesTaxApplicable) || 0;
        const totalVal = Number(item.totalValues) || 0;
        subtotal += valueExcl;
        taxTotal += salesTax;
        grandTotal += totalVal;
        tbody.append(buildItemRow(item, index));
    });
    $("#subtotalCell").text(formatAmount(subtotal));
    $("#taxTotalCell").text(formatAmount(taxTotal));
    $("#grandTotalCell").text(formatAmount(grandTotal));
    const tax236H = calculate236HTax();
    $("#grandTotalCell").text(
        formatAmount(grandTotal + tax236H)
    );
}

function calculateInvoiceTotals() {
    let subtotal = 0;
    let salesTax = 0;
    let grandTotal = 0;
    currentItems.forEach(item => {
        subtotal += Number(item.valueSalesExcludingST) || 0;
        salesTax += Number(item.salesTaxApplicable) || 0;
        grandTotal += Number(item.totalValues) || 0;
    });
    const tax236H = calculate236HTax(grandTotal);
    return {
        subtotal,
        salesTax,
        grandTotal,
        tax236H,
        finalTotal: grandTotal + tax236H
    };
}

function buildItemRow(item, index) {
    return `
        <tr data-index="${index}">
            <td>${index + 1}</td>
            <td class="text-center text-nowrap">
                <div class="d-inline-flex align-items-center gap-1">
                    <button
                        type="button"
                        class="btn btn-sm btn-donezo-secondary invoice-item-action edit-item"
                        title="Edit item"
                        aria-label="Edit invoice item">
                        <i class="bi bi-pencil"></i>
                    </button>
                    <button
                        type="button"
                        class="btn btn-sm btn-donezo-secondary invoice-item-action remove-item"
                        title="Delete item"
                        aria-label="Delete invoice item">
                        <i class="bi bi-trash"></i>
                    </button>
                </div>
            </td>
            <td class="fw-semibold">${escapeHtml(item.hsCode)}</td>
            <td class="fw-medium">${escapeHtml(item.productDescription)}</td>
            <td>${escapeHtml(item.saleTypeLabel)}</td>
            <td class="text-end">${formatQty(item.quantity)}</td>
            <td>${escapeHtml(item.uomText)}</td>
            <td class="text-end">
                ${formatRate(item.rateLabel, item.rateValue)}
            </td>
            <td class="text-end">
                ${formatAmount(item.itemRate)}
            </td>
            <td class="text-end">${formatAmount(item.valueSalesExcludingST)}</td>
            <td class="text-end">${formatAmount(item.fixedNotifiedValueOrRetailPrice)}</td>
            <td class="text-end">${formatAmount(item.salesTaxApplicable)}</td>
            <td class="text-end">${formatAmount(item.furtherTax)}</td>
            <td class="text-end">${formatAmount(item.fedPayable)}</td>
            <td class="text-end">${formatAmount(item.salesTaxWithheldAtSource)}</td>
            <td class="text-end">${formatOptional(item.extraTax)}</td>
            <td class="text-end">${item.tax236HRate > 0
                ? `${item.tax236HRate}%<br><small>${formatAmount(item.tax236H)}</small>`
                : "-"}
            </td>
            <td class="text-end">${formatAmount(item.discount)}</td>
            <td class="text-end fw-semibold">${formatAmount(item.totalValues)}</td>
            <td><small>${escapeHtml(item.sroText || "-")}</small></td>
            <td><small>${escapeHtml(item.sroItemText || "-")}</small></td>
        </tr>
    `;
}

function calculate236HTax() {
    const rate = Number($("#tax236HPercentage").val()) || 0;
    let taxableAmount = 0;
    currentItems.forEach(item => {
        taxableAmount +=
            Number(item.valueSalesExcludingST || 0) +
            Number(item.salesTaxApplicable || 0) +
            Number(item.furtherTax || 0) +
            Number(item.extraTax || 0) +
            Number(item.fedPayable || 0) +
            Number(item.salesTaxWithheldAtSource || 0);
        // Notice:
        // Discount is intentionally NOT subtracted.
    });
    const tax236H = taxableAmount * rate / 100;
    $("#tax236H").val(tax236H.toFixed(2));
    return tax236H;
}

function formatQty(val) {
    const n = Number(val);
    return Number.isFinite(n) ? n.toFixed(2) : "0.00";
}

function formatOptional(val) {
    const n = Number(val);
    return n > 0 ? n.toFixed(2) : "-";
}

function formatRate(rateLabel, rateValue) {
    if (!rateLabel) return "-";
    if (/[/%]|rs|per|\/|kg|mt|bill|sqm/i.test(rateLabel)) {
        return escapeHtml(rateLabel);
    }
    return Number.isFinite(rateValue)
        ? rateValue.toString()
        : escapeHtml(rateLabel);
}

function escapeHtml(text) {
    return String(text ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;");
}

function clearItemInputs() {
    const TEXT_FIELDS = [
        "#productDescription",
        "#quantity",
        "#itemRate",
        "#valueSalesExcludingST",
        "#salesTaxApplicable",
        "#totalValues",
        "#discount",
        "#salesTaxWithheldAtSource",
        "#furtherTax",
        "#extraTax",
        "#tax236H",
        "#fedPayable",
        "#fixedNotifiedValueOrRetailPrice"
    ];
    const SELECT_FIELDS = [
        "#hsCode",
        "#uoM",
        "#saleType",
        "#rate",
        "#tax236HRate",
        "#sroSchedule",
        "#sroItem"
    ];
    TEXT_FIELDS.forEach(sel => {
        $(sel).val("");
    });
    hideSuggestionList("product");
    selectedProductId = null;
    $("#productStockHint").text("");
    SELECT_FIELDS.forEach(sel => {
        $(sel).val("").trigger("change");
    });
    editingIndex = null;
    $("#addItemBtn")
        .text("Add Item")
        .removeClass("btn-success")
        .addClass("btn-primary");
    $("#cancelEditBtn").addClass("d-none");
}

function resetInvoiceForm() {
    editingInvoiceId = null;
    editingIndex = null;
    currentItems = [];
    selectedProductId = null;
    $("#internalInvoiceNo").val("");
    $("#invoiceRefNo").val("");
    cancelBuyerSuggestionSearch();
    buyerSuggestions = [];
    hideSuggestionList("buyer");
    $("#buyerNTNCNIC").val("");
    $("#buyerSTRN").val("");
    $("#buyerBusinessName").val("");
    $("#buyerAddress").val("");
    $("#buyerProvince")
        .val("")
        .trigger("change");
    $("#buyerRegistrationType")
        .val("")
        .trigger("change");
    clearItemInputs();
    renderItemsTable();
    syncInvoiceMeta();
}

function formatAvailableStock(quantity) {
    return Number(quantity).toFixed(2);
}

function normalizeOptionText(value) {
    return String(value ?? "")
        .trim()
        .replace(/\s+/g, " ")
        .toLowerCase();
}

function selectOptionByText(selector, text) {
    const $select = $(selector);
    const label = String(text ?? "").trim();
    if (!label) {
        $select.val("").trigger("change.select2");
        return false;
    }
    const normalizedLabel = normalizeOptionText(label);
    let $option = $select.find("option").filter(function () {
        return normalizeOptionText(this.textContent) === normalizedLabel;
    }).first();
    if ($option.length) {
        $select.val($option.val()).trigger("change.select2");
        return $option[0].dataset.savedInvoiceFallback !== "true";
    }
    const fallbackOption = new Option(label, label, true, true);
    fallbackOption.dataset.savedInvoiceFallback = "true";
    if (selector === "#rate") {
        const rateMatch = label.match(/[-+]?(?:\d+(?:\.\d*)?|\.\d+)/);
        const parsedRate = rateMatch ? Number(rateMatch[0]) : 0;
        fallbackOption.dataset.rateValue = String(
            Number.isFinite(parsedRate) ? parsedRate : 0
        );
    }
    $select.append(fallbackOption).val(label).trigger("change.select2");
    return false;
}

function selectOptionByValue(selector, value) {
    const $select = $(selector);
    const optionValue = String(value ?? "").trim();
    let $option = $select.find("option").filter(function () {
        return String(this.value).trim() === optionValue;
    }).first();
    if (!$option.length && optionValue) {
        const fallbackOption = new Option(
            optionValue,
            optionValue,
            true,
            true
        );
        fallbackOption.dataset.savedInvoiceFallback = "true";
        $select.append(fallbackOption);
        $option = $(fallbackOption);
    }
    $select.val(optionValue).trigger("change.select2");
}

function editItem(index) {
    const item = currentItems[index];
    if (!item) {
        return;
    }
    editingIndex = index;   
    selectedProductId = item.productId || null;
    const savedProduct = productCatalog.find(
        product => product.id === selectedProductId
    );
    $("#productStockHint").text(
        savedProduct
            ? `Available stock: ${formatAvailableStock(savedProduct.stock_quantity)}`
            : ""
    );
    selectOptionByValue("#hsCode", item.hsCode);
    selectOptionByText("#uoM", item.uomText);
    selectOptionByText("#saleType", item.saleTypeLabel);
    selectOptionByText("#rate", item.rateLabel);
    selectOptionByText("#sroSchedule", item.sroText);
    selectOptionByText("#sroItem", item.sroItemText);

    $("#productDescription").val(item.productDescription);
    $("#quantity").val(item.quantity);
    $("#itemRate").val(
        Number.isFinite(Number(item.itemRate))
            ? Number(item.itemRate).toFixed(2)
            : ""
    );
    $("#valueSalesExcludingST").val(item.valueSalesExcludingST);
    $("#discount").val(item.discount);
    $("#salesTaxWithheldAtSource").val(item.salesTaxWithheldAtSource);
    $("#furtherTax").val(item.furtherTax);
    $("#extraTax").val(item.extraTax);
    $("#fedPayable").val(item.fedPayable);
    $("#tax236HRate").val(String(item.tax236HRate)).trigger("change");
    $("#tax236H").val(Number(item.tax236H).toFixed(2));
    $("#fixedNotifiedValueOrRetailPrice").val(item.fixedNotifiedValueOrRetailPrice);
    $("#salesTaxApplicable").val(Number(item.salesTaxApplicable).toFixed(2));
    $("#totalValues").val(Number(item.totalValues).toFixed(2));
    if (String(item.saleTypeLabel || "").toLowerCase().includes("3rd schedule")) {
        syncItemRateAndValue("saleType");
    }
    $("#addItemBtn")
        .text("Update Item")
        .removeClass("btn-primary")
        .addClass("btn-success");
    $("#cancelEditBtn").removeClass("d-none");  
    window.scrollTo({ top: 0, behavior: "smooth" });
}

function removeItem(index) {
    if (index === undefined || index === null) return;
    if (!currentItems[index]) return;
    currentItems.splice(index, 1);
    if (editingIndex === index) {
        editingIndex = null;
        $("#addItemBtn")
            .text("Add Item")
            .removeClass("btn-success")
            .addClass("btn-primary");
        clearItemInputs();
    }
    if (editingIndex !== null && index < editingIndex) {
        editingIndex--;
    }
    renderItemsTable();
}

function bindItemTableHandlers() {  
    const $table = $("#itemsTable");
    $table.off(EVENTS_NS);
    $table.on(`click${EVENTS_NS}`, ".edit-item", function () {
        const index = $(this)
            .closest("tr")
            .data("index");
        if (index !== undefined) {
            editItem(index);
        }
    });
    $table.on(`click${EVENTS_NS}`, ".remove-item", function () {
        const index = $(this)
            .closest("tr")
            .data("index");
        if (index !== undefined) {
            removeItem(index);
        }
    });
}

function applyBuyerDetails(buyer) {
    $("#buyerBusinessName").val(buyer.name || "");
    $("#buyerSTRN").val(buyer.strn || "");
    const provinceOption = $("#buyerProvince option")
        .filter(function () {
            return (
                $(this).text().trim().toLowerCase()
                === String(buyer.province || "").trim().toLowerCase()
            );
        })
        .first();
    if (provinceOption.length) {
        $("#buyerProvince").val(provinceOption.val()).trigger("change");
    }
    $("#buyerAddress").val(buyer.address || "");
    $("#buyerRegistrationType").val(buyer.buyer_registration_type || "");
}

async function loadBuyerByNTN(ntn) {
    try {
        if (!ntn?.trim()) {
            return;
        }
        const buyer = await BuyerService.getBuyerByNTN(ntn.trim());
        if (buyer) {
            applyBuyerDetails(buyer);
        }
    } catch (error) {
        if (error.status !== 404) {
            console.error("Buyer lookup failed:", error);
        }
    }
}

async function handleSubmitInvoice() {
    const $btn = $(this);
    if ($btn.prop("disabled")) return;
    const originalText = $btn.data("originalText") || $btn.html();
    $btn.data("originalText", originalText);
    $btn.prop("disabled", true)
        .html('<i class="bi bi-arrow-repeat spin"></i> <span>Submitting...</span>');
    try {
        const payload = buildInvoicePayload();
        const response = await apiFetch("/invoices/post", {
            method: "POST",
            body: payload
        });
        if (response?.status === "success") {
            showToast(
                `Invoice Posted. FBR No: ${response.fbrInvoiceNumber}`,
                "success",
                "Success"
            );
            $("#internalInvoiceNo").val("");
            currentItems = [];
            renderItemsTable();
            return;
        }
        if (response?.status === "invalid") {
            const fbr = response?.fbr_response;
            const validation = fbr?.validationResponse;
            const statuses = validation?.invoiceStatuses || [];
            if (!statuses.length) {
                showToast(
                    `${validation.error}`,
                    "error",
                    `Error Code ${validation.errorCode}`
                );
                return;
            }
            statuses.forEach(item => {
                if (item.status === "Invalid") {
                    showToast(
                        `Item ${item.itemSNo}: ${item.error}`,
                        "error",
                        `Error Code ${item.errorCode}`
                    );
                }
            });
            return;
        }
        if (response?.status === "already_posted") {
            showToast(
                `Invoice No. ${payload.internalInvoiceNo} already posted with FBR No: ${response.fbrInvoiceNumber}`,
                "warning",
                "Duplicate"
            );
            return;
        }
    } catch (err) {
        if (err.isValidation) {
            showToast(err.message, "warning");
        }
    } finally {
        $btn.prop("disabled", false)
            .html($btn.data("originalText") || '<i class="bi bi-send"></i> <span>Submit Invoice to FBR</span>');
    }
};

function buildInvoicePayload() {
    if (!currentItems.length) {
        const err = new Error("Please add at least one item");
        err.isValidation = true;
        throw err;
    }
    const invoiceDate = $("#invoiceDate").val();
    if (!invoiceDate) {
        const err = new Error("Invoice Date is required");
        err.isValidation = true;
        throw err;
    }
    //new lines
    const buyerNTNCNIC = $("#buyerNTNCNIC").val().trim();
    if (
        buyerNTNCNIC &&
        buyerNTNCNIC.length !== 7 &&
        buyerNTNCNIC.length !== 13
    ) {
        const err = new Error(
            "Enter a valid registration number with 7 or 13 characters"
        );
        err.isValidation = true;
        throw err;
    }
    //upto here
    const buyerBusinessName = $("#buyerBusinessName").val().trim();
    if (!buyerBusinessName) {
        const err = new Error("Buyer Business Name is required");
        err.isValidation = true;
        throw err;
    }
    const internalInvoiceNo = $("#internalInvoiceNo").val().trim();
    if (!internalInvoiceNo) {
        const err = new Error("Invoice Number is required");
        err.isValidation = true;
        throw err;
    }
    const client = currentClient;
    if (!client) {
        const err = new Error("Client details not available");
        err.isValidation = true;
        throw err;
    }
    return {
        internalInvoiceNo,
        invoiceType: $("#invoiceType option:selected").text(),
        invoiceDate,
        invoiceRefNo: $("#invoiceRefNo").val() || "",
        sellerNTNCNIC: client.sellerNTNCNIC,
        sellerSTRN: client.sellerSTRN || "",
        sellerBusinessName: client.sellerBusinessName,
        sellerProvince: getProvinceTextById(client.sellerProvince),
        sellerAddress: client.sellerAddress,
        buyerNTNCNIC,
        buyerSTRN: $("#buyerSTRN").val().trim(),
        buyerBusinessName,
        buyerProvince: $("#buyerProvince option:selected").text(),
        buyerAddress: $("#buyerAddress").val(),
        buyerRegistrationType: $("#buyerRegistrationType").val(),
        items: currentItems.map(item => ({
            productId: item.productId || null,
            hsCode: item.hsCode,
            productDescription: item.productDescription,
            rate: item.rateLabel,
            itemRate: Number(item.itemRate) || 0,
            uoM: item.uomText,
            quantity: Number(item.quantity) || 0,
            valueSalesExcludingST: Number(item.valueSalesExcludingST) || 0,
            salesTaxApplicable: Number(item.salesTaxApplicable) || 0,
            totalValues: Number(item.totalValues) || 0,
            fixedNotifiedValueOrRetailPrice: Number(item.fixedNotifiedValueOrRetailPrice) || 0,
            salesTaxWithheldAtSource: Number(item.salesTaxWithheldAtSource) || 0,
            furtherTax: Number(item.furtherTax) || 0,
            extraTax: normalizeExtraTax(item.extraTax, item.saleTypeLabel),
            fedPayable: Number(item.fedPayable) || 0,
            discount: Number(item.discount) || 0,
            tax236HRate: Number(item.tax236HRate) || 0,
            tax236H: Number(item.tax236H) || 0,
            saleType: item.saleTypeLabel,
            sroScheduleNo: item.sroText || "",
            sroItemSerialNo: item.sroItemText || ""
        }))
    };
}

async function handleSaveDraft() {
    const $btn = $(this);
    if ($btn.prop("disabled")) return;
    const originalText = $btn.data("originalText") || $btn.html();
    $btn.data("originalText", originalText);
    $btn.prop("disabled", true)
        .html('<i class="bi bi-arrow-repeat spin"></i> <span>Saving...</span>');
    try {
        const payload = buildInvoicePayload();
        const isEditing = editingInvoiceId !== null;
        const endpoint = isEditing
            ? `/invoices/draft/${editingInvoiceId}`
            : "/invoices/draft";

        const method = isEditing ? "PUT" : "POST";
        const response = await apiFetch(endpoint, {
            method,
            body: payload
        });
        showToast(
            isEditing
                ? "Draft updated successfully."
                : `Draft saved as invoice ${response.internalInvoiceNo}`,
            "success",
            isEditing ? "Draft Updated" : "Draft Saved"
        );
        if (isEditing) {
            editingInvoiceId = null;
        }
        resetInvoiceForm();
        return response;
    } catch (err) {
        if (err.isValidation) {
            showToast(err.message, "warning");
        }
    } finally {
        $btn.prop("disabled", false)
            .html($btn.data("originalText") || '<i class="bi bi-save"></i> <span>Save Draft</span>');
    }
}

const SALE_TYPES_WITH_EMPTY_EXTRA_TAX = new Set([
    "Goods at Reduced Rate", "Exempt goods"
]);

function normalizeExtraTax(extraTax, saleTypeLabel) {
    if (SALE_TYPES_WITH_EMPTY_EXTRA_TAX.has(saleTypeLabel)) {
        return "";
    }
    if (extraTax === "" || extraTax === null || extraTax === undefined) {
        return 0;
    }
    return Number(extraTax);
}

function loadDraftForEditing() {
    const json = sessionStorage.getItem("editingInvoice");
    if (!json) {
        return;
    }
    const invoice = JSON.parse(json);
    editingInvoiceId = invoice.id;
    // Header
    $("#internalInvoiceNo").val(invoice.internal_invoice_no);
    selectOptionByText("#invoiceType", invoice.invoiceType);
    $("#invoiceDate").val(invoice.invoiceDate.substring(0, 10));
    $("#invoiceRefNo").val(invoice.invoiceRefNo || "");
    $("#scenarioId").val(invoice.scenarioId || "");
    // Buyer
    $("#buyerNTNCNIC").val(invoice.buyerNTNCNIC || "");
    $("#buyerSTRN").val(invoice.buyerSTRN || "");
    $("#buyerBusinessName").val(invoice.buyerBusinessName || "");
    $("#buyerAddress").val(invoice.buyerAddress || "");
    $("#buyerRegistrationType")
        .val(invoice.buyerRegistrationType)
        .trigger("change");
    $("#buyerProvince option").each(function () {
        if ($(this).text().trim() === invoice.buyerProvince) {
            $("#buyerProvince")
                .val($(this).val())
                .trigger("change");
        }
    });
    currentItems = (invoice.items || []).map(item => ({
        productId: item.product_id || null,
        hsCode: item.hsCode,
        productDescription: item.productDescription,
        quantity: Number(item.quantity),
        valueSalesExcludingST: Number(item.valueSalesExcludingST),
        itemRate: Number(item.itemRate) || 0,
        salesTaxApplicable: Number(item.salesTaxApplicable),
        totalValues: Number(item.totalValues),
        fixedNotifiedValueOrRetailPrice:
            Number(item.fixedNotifiedValueOrRetailPrice),
        salesTaxWithheldAtSource:
            Number(item.salesTaxWithheldAtSource),
        furtherTax: Number(item.furtherTax),
        extraTax: Number(item.extraTax),
        fedPayable: Number(item.fedPayable),
        discount: Number(item.discount),
        tax236HRate: Number(item.tax236HRate) || 0,
        tax236H: Number(item.tax236H) || 0,
        rateLabel: item.rate,
        rateValue: 0,
        uomText: item.uom,
        saleTypeLabel: item.saleType,
        sroText: item.sroScheduleNo,
        sroItemText: item.sroItemSerialNo
    }));
    renderItemsTable();
    syncInvoiceMeta();
    sessionStorage.removeItem("editingInvoice");
}

export async function initCreateInvoice() {
    if (initialized) {
        destroyCreateInvoice();
    }
    initialized = true;
    const client = await loadClientDetails();
    if (!client) {
        return;
    }
    await loadReferences();
    await loadProductCatalog();
    initDynamicBindings();
    bindItemTableHandlers();
    bindStaticEvents();
    syncInvoiceMeta();
    $("#invoiceDate, #buyerNTNCNIC, #buyerBusinessName, #buyerRegistrationType")
        .off(`change${EVENTS_NS} keyup${EVENTS_NS}`)
        .on(
            `change${EVENTS_NS} keyup${EVENTS_NS}`,
            syncInvoiceMeta
        );
    initSelect2();
    $("#salesTaxApplicable")
        .prop("readonly", true)
        .addClass("bg-light text-muted");
    renderItemsTable();
    loadDraftForEditing();
}

function bindStaticEvents() {
    $(document)
    .off(`blur${EVENTS_NS}`, "#buyerNTNCNIC")
    .on(    
        `blur${EVENTS_NS}`,
        "#buyerNTNCNIC",
        async function () {
            cancelBuyerSuggestionSearch();
            buyerSuggestions = [];
            hideSuggestionList("buyer");
            const ntn = $(this)
                .val()
                .trim();
            if (!ntn) {
                return;
            }
            await loadBuyerByNTN(ntn);
            await handleBuyerValidation.call(this);
        }
    );
    $(document)
        .off(`pointerdown${EVENTS_NS}`, ".invoice-suggestion-option")
        .on(`pointerdown${EVENTS_NS}`, ".invoice-suggestion-option", function (event) {
            event.preventDefault();
            const type = this.dataset.suggestionKind;
            const index = Number(this.dataset.suggestionIndex);
            if (type === "product" || type === "buyer") {
                selectSuggestion(type, index);
            }
        });
    $("#buyerNTNCNIC")
        .off(EVENTS_NS)
        .on(`input${EVENTS_NS}`, handleBuyerSuggestionInput)
        .on(`focus${EVENTS_NS}`, handleBuyerSuggestionInput)
        .on(`keydown${EVENTS_NS}`, event => handleSuggestionKeydown("buyer", event));
    $("#hsCode")
        .off(`change${EVENTS_NS}`)
        .on(`change${EVENTS_NS}`, handleHSCodeChange);
    $("#productDescription")
        .off(EVENTS_NS)
        .on(`input${EVENTS_NS}`, function () {
            renderProductSuggestions($(this).val());
            handleProductDescriptionInput.call(this);
        })
        .on(`change${EVENTS_NS}`, handleProductDescriptionInput)
        .on(`focus${EVENTS_NS}`, function () {
            renderProductSuggestions($(this).val());
        })
        .on(`keydown${EVENTS_NS}`, event => handleSuggestionKeydown("product", event))
        .on(`blur${EVENTS_NS}`, () => hideSuggestionList("product"));
    $("#saleType")
        .off(`change${EVENTS_NS}`)
        .on(`change${EVENTS_NS}`, handleSaleTypeChange);
    $("#rate")
        .off(`change${EVENTS_NS}`)
        .on(`change${EVENTS_NS}`, handleRateChange);
    $("#sroSchedule")
        .off(`change${EVENTS_NS}`)
        .on(`change${EVENTS_NS}`, handleSROScheduleChange);
    $("#addItemBtn")
        .off(`click${EVENTS_NS}`)
        .on(`click${EVENTS_NS}`, handleAddItem);
    $("#saveDraftBtn")
        .off(`click${EVENTS_NS}`)
        .on(`click${EVENTS_NS}`, function (e) {
        handleSaveDraft.call(this, e);
    });
    $("#submitInvoiceBtn")
        .off(`click${EVENTS_NS}`)
        .on(`click${EVENTS_NS}`, handleSubmitInvoice);
    $("#cancelEditBtn")
        .off(`click${EVENTS_NS}`)
        .on(`click${EVENTS_NS}`, () => {
            editingIndex = null;
            clearItemInputs();
        });
}

function initSelect2() {
    const selectors = [
        "#rate",
        "#uoM",
        "#sroSchedule",
        "#sroItem"
    ];
    selectors.forEach(selector => {
        const $el = $(selector);
        if ($el.hasClass("select2-hidden-accessible")) {
            $el.select2("destroy");
        }
        $el.select2({
            placeholder: "Select option",
            allowClear: true,
            width: "100%"
        });
    });
}

export function destroyCreateInvoice() {
    $(document).off(EVENTS_NS);
    $("#itemsTable").off(EVENTS_NS);
    cancelBuyerSuggestionSearch();
    productSuggestions = [];
    buyerSuggestions = [];
    hideSuggestionList("product");
    hideSuggestionList("buyer");
    [
        "#buyerNTNCNIC",
        "#productDescription",
        "#hsCode",
        "#saleType",
        "#rate",
        "#sroSchedule",
        "#addItemBtn",
        "#saveDraftBtn",
        "#downloadDraftBtn",
        "#submitInvoiceBtn",
        "#cancelEditBtn",
        "#invoiceDate",
        "#buyerBusinessName",
        "#buyerRegistrationType"
    ].forEach(selector => {
        $(selector).off(EVENTS_NS);
    });
    [
        "#rate",
        "#uoM",
        "#sroSchedule",
        "#sroItem"
    ].forEach(selector => {
        const $el = $(selector);
        if ($el.hasClass("select2-hidden-accessible")) {
            $el.select2("destroy");
        }
    });
    initialized = false;
    productCatalog = [];
    selectedProductId = null;
}