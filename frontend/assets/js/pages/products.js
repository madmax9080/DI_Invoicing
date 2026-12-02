import { apiFetch } from "../api.js";
import { showToast } from "../toast.js";

const EVENTS_NS = ".products";
let products = [];
let editingProductId = null;

export async function initProducts() {
    bindEvents();
    await loadProducts();
}

export function destroyProducts() {
    $("#productForm, #productSearchInput, #downloadStockPositionBtn").off(EVENTS_NS);
    $(document).off(EVENTS_NS);
    products = [];
    editingProductId = null;
}

function bindEvents() {
    $("#productForm")
        .off(EVENTS_NS)
        .on(`submit${EVENTS_NS}`, saveProduct);
    $("#productSearchInput")
        .off(EVENTS_NS)
        .on(`input${EVENTS_NS}`, renderProducts);
    $("#downloadStockPositionBtn")
        .off(EVENTS_NS)
        .on(`click${EVENTS_NS}`, downloadStockPositionPdf);
    $("#cancelProductEditBtn")
        .off(EVENTS_NS)
        .on(`click${EVENTS_NS}`, resetProductForm);
    $(document)
        .off(`click${EVENTS_NS}`, ".edit-product-btn")
        .on(`click${EVENTS_NS}`, ".edit-product-btn", function () {
            editProduct(Number($(this).data("id")));
        });
    $(document)
        .off(`click${EVENTS_NS}`, ".delete-product-btn")
        .on(`click${EVENTS_NS}`, ".delete-product-btn", async function () {
            const product = products.find(
                item => item.id === Number($(this).data("id"))
            );
            if (!product || !window.confirm(`Delete "${product.name}"?`)) {
                return;
            }
            try {
                await apiFetch(
                    `/products/${product.id}`,
                    { method: "DELETE" }
                );
                showToast("Product deleted.", "success");
                await loadProducts();
            } catch (error) {
                console.error("Product deletion failed:", error);
            }
        });
}

async function downloadStockPositionPdf() {
    const button = $("#downloadStockPositionBtn");
    if (button.prop("disabled")) return;
    button.prop("disabled", true);
    try {
        const blob = await apiFetch(
            "/products/stock-position/pdf",
            { responseType: "blob" }
        );
        downloadFile(
            blob,
            `Stock_Position_${new Date().toISOString().slice(0, 10)}.pdf`
        );
    } catch (error) {
        console.error("Stock position PDF download failed:", error);
    } finally {
        button.prop("disabled", false);
    }
}

async function loadProducts() {
    try {
        products = await apiFetch("/products/");
        renderProducts();
    } catch (error) {
        console.error("Failed to load products:", error);
        $("#productsTableBody").html(
            '<tr><td colspan="7" class="text-center text-danger">Unable to load products.</td></tr>'
        );
    }
}

async function saveProduct(event) {
    event.preventDefault();
    const form = event.currentTarget;
    if (!form.reportValidity()) {
        return;
    }
    const payload = {
        name: getInputValue("#productNameInput").trim(),
        hs_code: getInputValue("#productHsCodeInput").trim() || null,
        product_type: $("#productTypeInput").val(),
        uom: getInputValue("#productUomInput").trim(),
        stock_quantity: Number($("#productStockInput").val())
    };
    const $button = $("#saveProductBtn");
    $button.prop("disabled", true);
    try {
        const endpoint = editingProductId
            ? `/products/${editingProductId}`
            : "/products/";
        await apiFetch(endpoint, {
            method: editingProductId ? "PUT" : "POST",
            body: payload
        });
        showToast(
            editingProductId
                ? "Product updated."
                : "Product added.",
            "success"
        );
        resetProductForm();
        await loadProducts();
    } catch (error) {
        console.error("Product save failed:", error);
    } finally {
        $button.prop("disabled", false);
    }
}

function editProduct(productId) {
    const product = products.find(item => item.id === productId);
    if (!product) {
        return;
    }
    editingProductId = product.id;
    $("#productFormTitle").text("Edit product");
    $("#productStockLabel").text("Current stock");
    $("#productNameInput").val(product.name);
    $("#productHsCodeInput").val(product.hs_code || "");
    $("#productTypeInput").val(product.product_type || "finished_good");
    $("#productUomInput").val(product.uom || "unit");
    $("#productStockInput").val(product.stock_quantity);
    $("#saveProductBtn").text("Update product");
    $("#cancelProductEditBtn").removeClass("d-none");
    window.scrollTo({ top: 0, behavior: "smooth" });
}

function resetProductForm() {
    editingProductId = null;
    $("#productForm")[0].reset();
    $("#productFormTitle").text("Add product");
    $("#productStockLabel").text("Opening stock");
    $("#saveProductBtn").text("Save product");
    $("#cancelProductEditBtn").addClass("d-none");
}

function renderProducts() {
    const search = getInputValue("#productSearchInput").trim().toLowerCase();
    const filtered = products.filter(product =>
        `${product.name} ${product.hs_code || ""} ${product.product_type || ""}`
            .toLowerCase()
            .includes(search)
    );
    if (!filtered.length) {
        $("#productsTableBody").html(
            '<tr><td colspan="7" class="text-center text-muted">No products found.</td></tr>'
        );
        return;
    }
    $("#productsTableBody").html(filtered.map(product => `
        <tr>
            <td class="fw-semibold">${escapeHtml(product.name)}</td>
            <td>${escapeHtml(product.hs_code || "-")}</td>
            <td>${escapeHtml(formatProductType(product.product_type))}</td>
            <td>${escapeHtml(product.uom || "unit")}</td>
            <td class="text-end">${formatNumber(product.opening_stock_quantity)}</td>
            <td class="text-end">${formatNumber(product.stock_quantity)}</td>
            <td>
                <div class="d-flex gap-1">
                    <button class="btn btn-sm btn-donezo-secondary compact-table-action edit-product-btn" data-id="${product.id}" type="button" aria-label="Edit product and stock" title="Edit product and stock">
                        <i class="bi bi-pencil" aria-hidden="true"></i>
                    </button>
                    <button class="btn btn-sm btn-donezo-secondary compact-table-action delete-product-btn" data-id="${product.id}" type="button" aria-label="Delete product" title="Delete product">
                        <i class="bi bi-trash" aria-hidden="true"></i>
                    </button>
                </div>
            </td>
        </tr>
    `).join(""));
}

function formatProductType(type) {
    return {
        raw_material: "Raw material",
        finished_good: "Finished good"
    }[type] || "Finished good";
}

function getInputValue(selector) {
    const value = $(selector).val();
    return typeof value === "string" ? value : "";
}

function escapeHtml(value) {
    return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function formatNumber(value) {
    return Number(value || 0).toLocaleString(undefined, {
        maximumFractionDigits: 4
    });
}

function downloadFile(blob, filename) {
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => window.URL.revokeObjectURL(url), 1000);
}
