(function () {
    "use strict";

    function initFactory3D() {
        const canvas = document.getElementById("factory3d-canvas");
        const workspaceEl = document.getElementById("f3d-workspace-panel");
        const dataEl = document.getElementById("freezer-3d-data");
        if ((!canvas && !workspaceEl) || !dataEl) return;
        const hasCanvas = Boolean(canvas);

        function readJsonScript(id, fallback) {
            const el = document.getElementById(id);
            if (!el) return fallback;
            try {
                return JSON.parse(el.textContent || "");
            } catch (_e) {
                return fallback;
            }
        }

        let treeData = readJsonScript("freezer-3d-data", {});
        let hudData = readJsonScript("factory-hud-data", {});
        let receivingTrucks = readJsonScript("receiving-trucks-data", []);
        let receivingBatches = readJsonScript("receiving-batches-data", []);
        let receivingInvoices = readJsonScript("receiving-invoices-data", []);
        let receivingStats = readJsonScript("receiving-stats-data", {});
        let rcvSubTab = "new";
        let rcvStatsPeriod = "month";
        let rcvSupFilter = "all";
        let rcvPickQuery = "";
        let rcvStatsQuery = "";
        let rcvStatsFrom = "";
        let rcvStatsTo = "";
        let rcvStatsPage = 1;
        let rcvStatsCustomData = null;
        let rcvDraftItems = [];
        let recentTransfers = readJsonScript("recent-transfers-data", []);
        let recentDispatches = readJsonScript("recent-dispatches-data", []);
        let activeSuppliers = readJsonScript("active-suppliers-data", []);
        let activeSpecies = readJsonScript("active-species-data", []);
        let activeUsers = readJsonScript("active-users-data", []);
        let eligibleInputs = readJsonScript("eligible-inputs-data", []);
        let productionBatches = readJsonScript("production-batches-data", []);
        let freezerLocations = readJsonScript("freezer-locations-data", []);
        let activeProducts = readJsonScript("active-products-data", []);
        let productAvailability = readJsonScript("product-availability-data", {});
        let activeCustomers = readJsonScript("active-customers-data", []);
        let currencies = readJsonScript("currencies-data", []);
        let deliveryTerms = readJsonScript("delivery-terms-data", []);
        let expenseTypes = readJsonScript("expense-types-data", []);
        let salesInvoices = readJsonScript("sales-invoices-data", []);
        let accountingInvoices = readJsonScript("accounting-invoices-data", []);
        let customerAccounts = readJsonScript("customer-accounts-data", []);
        let periodStats = readJsonScript("period-stats-data", {});
        let scheduledReports = readJsonScript("scheduled-reports-data", []);
        let reportNotifications = readJsonScript("report-notifications-data", []);
        const initialNewlyTriggered = readJsonScript("newly-triggered-reports-data", []);
        let transferLocations = readJsonScript("transfer-locations-data", []);

        const cfg = readJsonScript("cold3d-config", {});
        const csrfInput = document.getElementById("f3d-csrf-token");
        const csrfToken = csrfInput ? csrfInput.value : "";

        let freezers = treeData.freezers || [];
        let nodeById = {};
        let allFreezerLots = [];

        function rebuildIndexes() {
            freezers = treeData.freezers || [];
            nodeById = {};
            allFreezerLots = [];
            function walk(list, rootFreezerId) {
                (list || []).forEach(function (n) {
                    const rootId = rootFreezerId || n.id;
                    n._rootFreezerId = rootId;
                    nodeById[n.id] = n;
                    (n.direct_lots || []).forEach(function (lot) {
                        allFreezerLots.push({
                            lot: lot,
                            locationId: n.id,
                            locationCode: n.code,
                            locationName: n.name,
                            rootFreezerId: rootId,
                        });
                    });
                    walk(n.children, rootId);
                });
            }
            walk(freezers, null);
        }
        rebuildIndexes();

        // DOM Elements
        const ctx = hasCanvas ? canvas.getContext("2d", { alpha: false }) : null;
        const canvasWrap = hasCanvas ? canvas.parentElement : null;
        const crumbsEl = document.getElementById("f3d-breadcrumbs");
        const backBtn = document.getElementById("f3d-back-btn");
        const allProductsBtn = document.getElementById("f3d-all-products-btn");
        const stationButtons = Array.prototype.slice.call(document.querySelectorAll(".f3d-station-btn"));
        const camCycleBtn = document.getElementById("f3d-cam-cycle-btn");
        const camModeLabelEl = document.getElementById("f3d-cam-mode-label");
        const camZoomInBtn = document.getElementById("f3d-cam-zoom-in");
        const camZoomOutBtn = document.getElementById("f3d-cam-zoom-out");
        const camResetBtn = document.getElementById("f3d-cam-reset-btn");
        const hoverTipEl = document.getElementById("f3d-hover-tip");
        const liveToastEl = document.getElementById("f3d-live-toast");
        const unreadBadgeEl = document.getElementById("f3d-unread-badge");
        const notifQuickBtn = document.getElementById("f3d-notif-quick-btn");
        const notifPopupStackEl = document.getElementById("f3d-notif-popup-stack");
        const clockEl = document.getElementById("f3d-live-clock");
        const addChildBtn = document.getElementById("f3d-add-child-btn");
        const viewBalancesBtn = document.getElementById("f3d-balances-btn");
        const footerUsedEl = document.getElementById("f3d-footer-used");
        const footerCapEl = document.getElementById("f3d-footer-cap");

        const drawerEl = document.getElementById("f3d-drawer");
        const drawerToggleBtn = document.getElementById("f3d-drawer-toggle");
        const drawerCloseBtn = document.getElementById("f3d-drawer-close");
        const insTitle = document.getElementById("ins-title");
        const insBadge = document.getElementById("ins-badge");
        const insSummary = document.getElementById("ins-summary");
        const insTree = document.getElementById("ins-tree");
        const insTreeCol = document.getElementById("f3d-tree-col");

        // Cached viewport size (eliminates layout thrashing during render loop!)
        let cachedW = (canvasWrap ? canvasWrap.clientWidth : (workspaceEl ? workspaceEl.clientWidth : 0)) || window.innerWidth || 1024;
        let cachedH = (canvasWrap ? canvasWrap.clientHeight : 0) || window.innerHeight || 700;
        let isCoarseMobile = false;
        function syncCanvasResolution() {
            if (!hasCanvas || !canvasWrap || !ctx) {
                cachedW = (workspaceEl ? workspaceEl.clientWidth : 0) || window.innerWidth || 1024;
                cachedH = window.innerHeight || 700;
                return;
            }
            const rect = canvasWrap.getBoundingClientRect();
            cachedW = Math.max(300, Math.round(rect.width || window.innerWidth || 1024));
            cachedH = Math.max(240, Math.round(rect.height || window.innerHeight || 700));
            isCoarseMobile = cachedW < 900 || (window.matchMedia && window.matchMedia("(pointer: coarse)").matches);
            const rawDpr = window.devicePixelRatio || 1;
            const dpr = isCoarseMobile ? Math.min(rawDpr, 1.0) : Math.min(rawDpr, 1.6);
            const targetW = Math.round(cachedW * dpr);
            const targetH = Math.round(cachedH * dpr);
            if (canvas.width !== targetW || canvas.height !== targetH) {
                canvas.width = targetW;
                canvas.height = targetH;
            }
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        }
        syncCanvasResolution();
        if (hasCanvas && canvasWrap) {
            if (window.ResizeObserver) {
                new ResizeObserver(syncCanvasResolution).observe(canvasWrap);
            } else {
                window.addEventListener("resize", syncCanvasResolution);
            }
        }

        // State
        let currentNodeId = null;
        let selectedBatchInNode = null; // { nodeId, batchId, batchCode }
        let showAllProducts = false;
        let activeStation = "overview"; // "overview"|"receiving"|"qc"|"production"|"freezers"|"sales"|"analytics"|"accounts"
        let drawerMode = "default"; // "default"|"receiving"|"qc"|"production"|"sales"|"analytics"|"accounts"|"lot"
        let selectedLot = null;
        let selectedSupplierId = activeSuppliers.length ? activeSuppliers[0].id : null;
        let selectedReceivingBatchId = receivingBatches.length ? receivingBatches[0].id : null;
        let selectedProdBatchId = productionBatches.length ? productionBatches[0].id : null;
        let prodSubTab = productionBatches.some(function (b) { return b.status === "IN_PROGRESS"; }) ? "pack" : "new";
        let selectedInvoiceId = salesInvoices.length ? salesInvoices[0].id : null;
        let lockedDraftInvoiceId = null;
        let salesWizardStep = (salesInvoices.length && salesInvoices[0].status === "APPROVED") ? 4 : (salesInvoices.length ? 2 : 1);
        let salesCreatingNew = !salesInvoices.length;
        let salesSubTab = "wizard"; // "wizard"|"pending_dispatch"|"drafts"|"dispatches"
        const dismissedWarningKeys = {};
        let accountsSubTab = "customers"; // "customers"|"foreign"|"base_invoices"
        let selectedAccountCustomerId = null;
        let accountsCustFilter = "all"; // "all"|"owing"|"settled"
        let accountsInvFilter = "all"; // "all"|"credit_owing"|"credit_paid"|"paid_full"|"draft"
        let accountsForeignCurFilter = "all";
        let analyticsSubTab = "stats"; // "stats"|"reports"
        let selectedReportNotificationId = null;
        let analyticsPeriodMode = "day"; // "day"|"month"|"year"|"all"
        let analyticsCustomDate = "";
        let analyticsActiveStats = null;
        let prefillSaleContext = null;
        let freezerSaleCart = []; // [{ balance_id, lot_id, lot_code, product_id, product_name, storage_location_id, location_name, max_qty_num, qty, unit_price, discount_amount }]

        // Overhead Camera + Smooth Inertia
        const cam = { x: 0, y: 29, z: -12, yaw: 0, pitch: -1.04 };
        let camPanOffset = { x: 0, z: 0, zoom: 1 };
        let camVel = { x: 0, z: 0, zoom: 0 };
        let targetGlide = null;

        // Live Animations
        let fanAngle = 0;
        let timeSec = 0;
        let conveyorOffset = 0;
        let supplierDriveAnim = null;
        let activeForkliftAnim = null;
        const freezerCenterMap = {};

        let hitRegions = [];
        let toastTimer = null;

        const shadeCache = new Map();
        function shadeHex(color, factor) {
            if (!color || color.charAt(0) !== "#" || (color.length !== 7 && color.length !== 4)) return color;
            const key = color + "|" + factor;
            const cached = shadeCache.get(key);
            if (cached) return cached;
            let hex = color.slice(1);
            if (hex.length === 3) hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];
            const num = parseInt(hex, 16);
            if (isNaN(num)) return color;
            const r = Math.min(255, Math.max(0, Math.round(((num >> 16) & 255) * factor)));
            const g = Math.min(255, Math.max(0, Math.round(((num >> 8) & 255) * factor)));
            const b = Math.min(255, Math.max(0, Math.round((num & 255) * factor)));
            const out = "rgb(" + r + "," + g + "," + b + ")";
            if (shadeCache.size > 800) shadeCache.clear();
            shadeCache.set(key, out);
            return out;
        }

        function fmtNum(val) {
            if (val == null || val === "") return "0";
            const s = String(val).trim();
            if (!/^-?\d+(\.\d+)?$/.test(s)) return s;
            if (s.indexOf(".") === -1) return s;
            return s.replace(/\.0+$/, "").replace(/(\.\d*[1-9])0+$/, "$1");
        }

        function stripIntZerosText(txt) {
            if (txt == null) return "";
            return String(txt)
                .replace(/(^|[^\d.])(\d+)\.0+(?=[^\d.]|$)/g, "$1$2")
                .replace(/(^|[^\d.])(\d+\.\d*[1-9])0+(?=[^\d.]|$)/g, "$1$2")
                .replace(/(^|[^\d,])(\d+),0+(?=[^\d,]|$)/g, "$1$2")
                .replace(/(^|[^\d,])(\d+,\d*[1-9])0+(?=[^\d,]|$)/g, "$1$2");
        }

        function stripIntegerZerosInContainer(root) {
            if (!root || typeof document === "undefined" || !document.createTreeWalker) return;
            if (root.querySelectorAll) {
                root.querySelectorAll('input[type="number"]').forEach(function (inp) {
                    if (inp.value && /^-?\d+(?:[.,]\d+)?$/.test(inp.value.trim())) {
                        const norm = inp.value.trim().replace(",", ".");
                        if (/^-?\d+\.0+$/.test(norm) || /^-?\d+\.\d*[1-9]0+$/.test(norm)) {
                            inp.value = fmtNum(norm);
                        }
                    }
                });
                root.querySelectorAll("option").forEach(function (opt) {
                    if (opt.text && (opt.text.indexOf(".") !== -1 || opt.text.indexOf(",") !== -1)) {
                        const updatedOpt = stripIntZerosText(opt.text);
                        if (updatedOpt !== opt.text) opt.text = updatedOpt;
                    }
                });
            }
            const skipTags = { INPUT: 1, TEXTAREA: 1, SELECT: 1, OPTION: 1, SCRIPT: 1, STYLE: 1 };
            const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
            let node;
            while ((node = walker.nextNode())) {
                const parent = node.parentElement;
                if (!parent || skipTags[parent.tagName] || parent.closest("[data-preserve-decimals]")) continue;
                const val = node.nodeValue;
                if (val && (val.indexOf(".") !== -1 || val.indexOf(",") !== -1)) {
                    const updated = stripIntZerosText(val);
                    if (updated !== val) node.nodeValue = updated;
                }
            }
        }

        function esc(val) {
            const d = document.createElement("div");
            d.textContent = val == null ? "" : String(val);
            return d.innerHTML;
        }

        function nowInputValue(offsetHours) {
            const d = new Date(Date.now() + (offsetHours || 0) * 3600000);
            const pad = function (n) { return (n < 10 ? "0" : "") + n; };
            return (
                d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
                "T" + pad(d.getHours()) + ":" + pad(d.getMinutes())
            );
        }

        function nowInputMinutes(offsetMinutes) {
            const d = new Date(Date.now() + (offsetMinutes || 0) * 60000);
            const pad = function (n) { return (n < 10 ? "0" : "") + n; };
            return (
                d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
                "T" + pad(d.getHours()) + ":" + pad(d.getMinutes())
            );
        }

        function suggestedArabicCode(arPrefix) {
            const d = new Date();
            const pad = function (n) { return (n < 10 ? "0" : "") + n; };
            return arPrefix + "-" + d.getFullYear().toString().slice(-2) + pad(d.getMonth() + 1) + pad(d.getDate()) + "-" + pad(d.getHours()) + pad(d.getMinutes()) + pad(d.getSeconds());
        }

        function showToast(msg, levelOrIsErr) {
            if (!msg) return;
            const level = (levelOrIsErr === true || levelOrIsErr === "error")
                ? "error"
                : (levelOrIsErr === "warning" ? "warning" : "success");
            const cleanMsg = level === "error" ? translateErrorText(msg) : stripIntZerosText(msg);

            if (liveToastEl) {
                liveToastEl.textContent = cleanMsg;
                liveToastEl.style.display = "block";
                liveToastEl.style.borderColor = level === "error" ? "#f87171" : (level === "warning" ? "#f59e0b" : "rgba(45, 212, 191, 0.7)");
                if (toastTimer) window.clearTimeout(toastTimer);
                toastTimer = window.setTimeout(function () {
                    liveToastEl.style.display = "none";
                }, 5200);
            }

            if (notifPopupStackEl && !hasCanvas) {
                const bubble = document.createElement("div");
                const cls = level === "error" ? "is-danger" : (level === "warning" ? "is-warn" : "is-success");
                const icon = level === "error" ? "❌ خطأ" : (level === "warning" ? "⚠️ تحذير" : "✅ تم التسجيل");
                bubble.className = "f3d-bubble-alert " + cls;
                bubble.innerHTML =
                    '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.45rem;">' +
                        '<div style="font-size:0.81rem;line-height:1.4;"><strong>' + icon + ':</strong> ' + esc(cleanMsg) + '</div>' +
                        '<button type="button" class="btn btn-sm btn-secondary f3d-toast-close" style="padding:0.05rem 0.38rem;font-size:0.74rem;min-height:24px;">×</button>' +
                    '</div>';
                bubble.querySelector(".f3d-toast-close").addEventListener("click", function () { bubble.remove(); });
                notifPopupStackEl.prepend(bubble);
                while (notifPopupStackEl.children.length > 4) {
                    notifPopupStackEl.lastElementChild.remove();
                }
                window.setTimeout(function () {
                    if (bubble.parentNode) bubble.remove();
                }, 10000);
            }
        }

        const FIELD_AR_MAP = {
            "__all__": "__all__",
            supplier: "المورد",
            batch_code: "كود الدفعة",
            received_at: "تاريخ ووقت الاستلام",
            vehicle_number: "رقم المركبة",
            delivery_note_no: "رقم سند التسليم",
            trip_reference: "مرجع الرحلة",
            notes: "ملاحظات",
            receiving_batch: "دفعة الاستلام",
            inspected_by: "القائم بالفحص",
            inspection_date: "تاريخ الفحص",
            quality_inspection: "فحص الجودة",
            fish_species: "نوع السمك",
            received_quantity: "الكمية المستلمة",
            accepted_quantity: "الكمية المقبولة",
            rejected_quantity: "الكمية المرفوضة",
            waste_quantity: "كمية الهالك",
            freezing_location: "الفريزر",
            started_at: "وقت البدء",
            ended_at: "وقت الانتهاء",
            expected_freezing_ended_at: "انتهاء التجميد المتوقع",
            quality_inspection_item: "بند فحص الجودة",
            quantity_used: "الكمية المستخدمة",
            lot_code: "كود البالتة",
            product: "المنتج",
            storage_location: "مكان التخزين",
            box_count: "عدد الصناديق",
            total_quantity: "الوزن الإجمالي",
            freezing_started_at: "بداية التجميد",
            freezing_ended_at: "انتهاء التجميد الفعلي",
            produced_at: "تاريخ الإنتاج",
            expiry_date: "تاريخ الصلاحية",
            status: "الحالة",
            stock_lot: "البالتة",
            from_location: "موقع المصدر",
            to_location: "موقع الوجهة",
            quantity: "الكمية",
            occurred_at: "وقت الحدوث",
            reason: "السبب",
            invoice_number: "رقم الفاتورة",
            customer: "العميل",
            sale_type: "نوع البيع",
            currency: "العملة",
            exchange_rate: "سعر الصرف",
            invoice_date: "تاريخ الفاتورة",
            payment_type: "نوع السداد",
            paid_amount: "المبلغ المسدد",
            delivery_terms: "شروط التسليم",
            unit_price: "سعر الوحدة",
            discount: "الخصم",
            expense_type: "نوع المصروف",
            amount: "المبلغ",
            description: "الوصف",
            title: "العنوان",
            report_scope: "نطاق التقرير",
            report_category: "فئة التقرير",
            next_run_at: "موعد الإرسال",
            target_users: "المستلمون",
        };

        function translateErrorText(raw) {
            if (raw == null) return "حدث خطأ غير متوقع.";
            let txt = stripIntZerosText(String(raw).trim());
            if (!txt) return "تعذر إتمام العملية.";
            const lower = txt.toLowerCase();
            if (lower.indexOf("failed to fetch") !== -1 || lower.indexOf("networkerror") !== -1 || lower.indexOf("load failed") !== -1) {
                return "تعذر الاتصال بالخادم حالياً. تأكد من الاتصال بالإنترنت وحاول مرة أخرى.";
            }
            if (lower.indexOf("unexpected token") !== -1 || lower.indexOf("json.parse") !== -1 || lower.indexOf("not valid json") !== -1) {
                return "استجابة غير متوقعة من الخادم. يرجى تحديث الصفحة والمحاولة مرة أخرى.";
            }
            if (lower.indexOf("this field is required") !== -1) return "هذا الحقل مطلوب.";
            if (lower.indexOf("enter a valid number") !== -1 || lower.indexOf("enter a whole number") !== -1) return "أدخل رقماً صحيحاً.";
            if (lower.indexOf("enter a valid date") !== -1) return "أدخل تاريخاً أو وقتاً صحيحاً.";
            if (lower.indexOf("select a valid choice") !== -1) return "اختر قيمة صحيحة من القائمة.";
            if (lower.indexOf("ensure this value is greater than or equal to") !== -1) return "يجب أن تكون القيمة مساوية أو أكبر من الحد الأدنى المسموح.";
            if (lower.indexOf("ensure this value is less than or equal to") !== -1) return "يجب أن لا تتجاوز القيمة الحد الأقصى المسموح.";
            if (lower.indexOf("forbidden") !== -1 || lower.indexOf("permission denied") !== -1 || lower.indexOf("csrf") !== -1) {
                return "انتهت صلاحية الجلسة أو ليس لديك صلاحية تنفيذ هذا الإجراء. حدّث الصفحة وأعد المحاولة.";
            }
            if (lower.indexOf("not found") !== -1) return "العنصر أو المسار المطلوب غير موجود.";
            if (lower.indexOf("internal server error") !== -1 || lower.indexOf("bad gateway") !== -1) {
                return "حدث خطأ مؤقت في الخادم. يرجى المحاولة مرة أخرى.";
            }
            if (/[A-Za-z]/.test(txt) && !/[\u0600-\u06FF]/.test(txt)) {
                return "تعذر إتمام العملية: يرجى التحقق من البيانات المدخلة والمحاولة مرة أخرى.";
            }
            return txt;
        }

        function formatErrors(errors) {
            if (!errors) return "حدث خطأ غير متوقع.";
            if (typeof errors === "string") return translateErrorText(errors);
            const out = [];
            Object.keys(errors).forEach(function (k) {
                const arKey = FIELD_AR_MAP[k] || k;
                const msgs = Array.isArray(errors[k]) ? errors[k] : [errors[k]];
                msgs.forEach(function (m) {
                    const msgAr = translateErrorText(m);
                    out.push(arKey === "__all__" ? msgAr : (arKey + ": " + msgAr));
                });
            });
            return out.join("\n") || "تعذر إتمام العملية.";
        }

        function applyServerState(state) {
            if (!state) return;
            if (state.freezer_tree) treeData = state.freezer_tree;
            if (state.factory_hud) hudData = state.factory_hud;
            if (state.receiving_trucks) receivingTrucks = state.receiving_trucks;
            if (state.receiving_batches) receivingBatches = state.receiving_batches;
            if (state.recent_transfers) recentTransfers = state.recent_transfers;
            if (state.recent_dispatches) recentDispatches = state.recent_dispatches;
            if (state.active_suppliers) activeSuppliers = state.active_suppliers;
            if (state.active_species) activeSpecies = state.active_species;
            if (state.active_users) activeUsers = state.active_users;
            if (state.eligible_production_inputs) eligibleInputs = state.eligible_production_inputs;
            if (state.production_batches) productionBatches = state.production_batches;
            if (state.freezer_locations) freezerLocations = state.freezer_locations;
            if (state.active_products) activeProducts = state.active_products;
            if (state.product_availability) productAvailability = state.product_availability;
            if (state.active_customers) activeCustomers = state.active_customers;
            if (state.currencies) currencies = state.currencies;
            if (state.delivery_terms) deliveryTerms = state.delivery_terms;
            if (state.expense_types) expenseTypes = state.expense_types;
            if (state.sales_invoices) salesInvoices = state.sales_invoices;
            if (state.accounting_invoices) accountingInvoices = state.accounting_invoices;
            if (state.customer_accounts) customerAccounts = state.customer_accounts;
            if (state.period_stats) {
                periodStats = state.period_stats;
                if (!analyticsCustomDate && periodStats[analyticsPeriodMode]) {
                    analyticsActiveStats = periodStats[analyticsPeriodMode];
                }
            }
            if (state.scheduled_reports) scheduledReports = state.scheduled_reports;
            if (state.report_notifications) reportNotifications = state.report_notifications;
            if (state.receiving_invoices) receivingInvoices = state.receiving_invoices;
            if (state.receiving_stats) receivingStats = state.receiving_stats;
            if (state.transfer_locations) transferLocations = state.transfer_locations;

            if (state.newly_triggered_reports && state.newly_triggered_reports.length) {
                notifyDeliveredReports(state.newly_triggered_reports);
            }

            rebuildIndexes();

            if (freezerSaleCart.length) {
                freezerSaleCart = freezerSaleCart.map(function (cItem) {
                    const hit = allFreezerLots.find(function (e) { return e.lot.balance_id === cItem.balance_id; });
                    if (!hit || hit.lot.status !== "AVAILABLE" || hit.lot.net_available_num <= 0.0005) return null;
                    cItem.max_qty_num = hit.lot.net_available_num;
                    if (parseFloat(cItem.qty || "0") > hit.lot.net_available_num) {
                        cItem.qty = fmtNum(hit.lot.net_available_kg);
                    }
                    return cItem;
                }).filter(Boolean);
            }

            if (footerUsedEl) footerUsedEl.textContent = fmtNum(treeData.total_used_kg || "0");
            if (footerCapEl) {
                footerCapEl.textContent = treeData.total_capacity_kg ? (fmtNum(treeData.total_capacity_kg) + " كجم") : "مفتوحة";
            }
            if (currentNodeId !== null && !nodeById[currentNodeId]) {
                currentNodeId = null;
                selectedBatchInNode = null;
            }
            if (selectedBatchInNode) {
                const bNode = nodeById[selectedBatchInNode.nodeId];
                if (!getRoomActiveBatchGroup(bNode)) {
                    selectedBatchInNode = null;
                }
            }
            if (selectedLot) {
                const updated = allFreezerLots.find(function (e) {
                    return e.lot.balance_id === selectedLot.balance_id;
                });
                selectedLot = updated ? updated.lot : null;
                if (!selectedLot && drawerMode === "lot") drawerMode = "default";
            }
            if (selectedReceivingBatchId && !receivingBatches.some(function (b) { return b.id === selectedReceivingBatchId; })) {
                selectedReceivingBatchId = receivingBatches.length ? receivingBatches[0].id : null;
            } else if (!selectedReceivingBatchId && receivingBatches.length) {
                selectedReceivingBatchId = receivingBatches[0].id;
            }
            if (selectedProdBatchId && !productionBatches.some(function (b) { return b.id === selectedProdBatchId; })) {
                selectedProdBatchId = productionBatches.length ? productionBatches[0].id : null;
            } else if (!selectedProdBatchId && productionBatches.length) {
                selectedProdBatchId = productionBatches[0].id;
            }
            if (selectedInvoiceId && !salesInvoices.some(function (inv) { return inv.id === selectedInvoiceId; })) {
                selectedInvoiceId = salesInvoices.length ? salesInvoices[0].id : null;
            } else if (!selectedInvoiceId && salesInvoices.length) {
                selectedInvoiceId = salesInvoices[0].id;
            }

            syncUI();
        }

        async function postAction(url, formDataOrParams) {
            const body = formDataOrParams instanceof FormData ? formDataOrParams : new FormData();
            if (!(formDataOrParams instanceof FormData) && formDataOrParams) {
                Object.keys(formDataOrParams).forEach(function (k) {
                    const v = formDataOrParams[k];
                    if (Array.isArray(v)) {
                        v.forEach(function (item) { body.append(k, item); });
                    } else if (v != null) {
                        body.append(k, v);
                    }
                });
            }
            let resp;
            try {
                resp = await fetch(url, {
                    method: "POST",
                    headers: { "X-CSRFToken": csrfToken },
                    body: body,
                });
            } catch (_netErr) {
                throw new Error("تعذر الاتصال بالخادم حالياً. تأكد من الاتصال بالإنترنت وحاول مرة أخرى.");
            }
            const rawText = await resp.text();
            let data = null;
            try {
                data = rawText ? JSON.parse(rawText) : {};
            } catch (_parseErr) {
                if (resp.status === 403) {
                    throw new Error("انتهت صلاحية الجلسة أو ليس لديك صلاحية تنفيذ هذا الإجراء. حدّث الصفحة وأعد المحاولة.");
                }
                if (resp.status === 404) {
                    throw new Error("السجل أو الصفحة المطلوبة غير موجودة.");
                }
                throw new Error("حدث خطأ غير متوقع في الخادم. يرجى المحاولة مرة أخرى.");
            }
            if (!resp.ok || !data || !data.ok) {
                const err = new Error(formatErrors((data && (data.errors || data.message)) || null));
                err.serverErrors = data ? data.errors : null;
                throw err;
            }
            return data;
        }

        function getAncestors(nodeId) {
            const trail = [];
            let curr = nodeId ? nodeById[nodeId] : null;
            while (curr) {
                trail.unshift(curr);
                curr = curr.parent_id ? nodeById[curr.parent_id] : null;
            }
            return trail;
        }

        function getViewportMode() {
            return {
                cssW: cachedW,
                cssH: cachedH,
                isPhone: cachedW < 640,
                isTablet: cachedW >= 640 && cachedW < 1050,
            };
        }

        function groupLotsByBatch(lots) {
            const groups = [];
            const byKey = {};
            (lots || []).forEach(function (lot) {
                const bKey = lot.batch_id ? ("id:" + lot.batch_id) : ("code:" + (lot.batch_code || "other"));
                if (!byKey[bKey]) {
                    byKey[bKey] = {
                        key: bKey,
                        batch_id: lot.batch_id || null,
                        batch_code: lot.batch_code || "دفعة عامة",
                        lots: [],
                        total_num: 0,
                        reserved_num: 0,
                        free_num: 0,
                        box_count: 0,
                        species_names: [],
                    };
                    groups.push(byKey[bKey]);
                }
                const g = byKey[bKey];
                g.lots.push(lot);
                g.total_num += Number(lot.quantity_num || lot.quantity_kg || 0);
                g.reserved_num += Number(lot.reserved_num || lot.reserved_kg || 0);
                g.free_num += Number(lot.net_available_num != null ? lot.net_available_num : (lot.net_available_kg || 0));
                g.box_count += Number(lot.box_count || 0);
                if (lot.species_name && g.species_names.indexOf(lot.species_name) === -1) {
                    g.species_names.push(lot.species_name);
                }
            });
            groups.forEach(function (g) {
                g.total_kg = g.total_num.toFixed(3);
                g.reserved_kg = g.reserved_num.toFixed(3);
                g.free_kg = g.free_num.toFixed(3);
                g.has_reserved = g.reserved_num > 0.0005;
            });
            return groups;
        }

        function getRoomActiveBatchGroup(node) {
            if (!node || !selectedBatchInNode || selectedBatchInNode.nodeId !== node.id) return null;
            const groups = groupLotsByBatch(node.direct_lots || []);
            return groups.find(function (g) {
                return (selectedBatchInNode.batchId != null && g.batch_id === selectedBatchInNode.batchId) ||
                    g.batch_code === selectedBatchInNode.batchCode;
            }) || null;
        }

        function computeRoomBounds(node) {
            const vm = getViewportMode();
            const children = node ? (node.children || []) : [];
            const activeBg = getRoomActiveBatchGroup(node);
            const items = activeBg ? activeBg.lots : groupLotsByBatch(node ? (node.direct_lots || []) : []);

            const roomW = vm.isPhone ? 10.8 : (vm.isTablet ? 16.0 : 19.2);
            const wallPadX = 1.95;
            const innerW = Math.max(4.5, roomW - wallPadX * 2);

            const hasChildren = !activeBg && children.length > 0;
            const childCols = children.length === 1 ? 1 : 2;
            const childRows = hasChildren ? Math.ceil(children.length / childCols) : 0;
            const childW = childCols === 1 ? Math.min(6.4, innerW) : Math.min(6.2, (innerW - 1.2) / 2);
            const childD = 3.1;
            const childStepZ = 4.0;
            const frontPadZ = 2.6;
            const backPadZ = 2.9;
            const childrenStartZ = frontPadZ + childD * 0.5;
            const childrenBlockH = childRows ? (childRows * childStepZ + 0.6) : 0;

            const maxItemCols = vm.isPhone ? 2 : (vm.isTablet ? 3 : 4);
            const lotCols = items.length ? Math.min(items.length, maxItemCols) : 1;
            const lotRows = items.length ? Math.ceil(items.length / lotCols) : 0;
            const stepX = lotCols > 1 ? Math.min(4.0, innerW / lotCols) : 0;
            const stepZ = 3.55;
            const itemsStartZ = frontPadZ + childrenBlockH + 0.9;
            const itemsBlockH = lotRows ? ((lotRows - 1) * stepZ + 1.9) : 0;

            const roomLen = Math.max(12.6, frontPadZ + childrenBlockH + itemsBlockH + backPadZ);
            const maxRows = childRows + lotRows;
            return {
                roomW: roomW,
                roomLen: roomLen,
                innerW: innerW,
                childCols: childCols,
                childW: childW,
                childD: childD,
                childStepZ: childStepZ,
                childrenStartZ: childrenStartZ,
                lotCols: lotCols,
                stepX: stepX,
                stepZ: stepZ,
                itemsStartZ: itemsStartZ,
                maxRows: maxRows,
                vm: vm,
            };
        }

        function computeAllProductsBounds() {
            const vm = getViewportMode();
            const maxCols = vm.isPhone ? 2 : (vm.isTablet ? 3 : 4);
            const cols = Math.min(Math.max(allFreezerLots.length, 1), maxCols);
            const rows = Math.max(1, Math.ceil(allFreezerLots.length / cols));
            const roomW = vm.isPhone ? 9.2 : (vm.isTablet ? 14.5 : 18.2);
            const roomLen = Math.max(12.0, 4.4 + rows * 3.2);
            const stepX = vm.isPhone ? 3.3 : (vm.isTablet ? 3.5 : 3.8);
            return { roomW: roomW, roomLen: roomLen, cols: cols, stepX: stepX, vm: vm };
        }

        const CAMERA_PRESETS = [
            { label: "متوازن", yaw: 0, pitch: -1.04, hMul: 1.0 },
            { label: "منخفض", yaw: 0, pitch: -0.62, hMul: 0.72 },
            { label: "يمين 3/4", yaw: 0.45, pitch: -0.88, hMul: 0.96 },
            { label: "يسار 3/4", yaw: -0.45, pitch: -0.88, hMul: 0.96 },
            { label: "عمودي", yaw: 0, pitch: -1.36, hMul: 1.12 },
        ];
        let camPresetIdx = 0;

        function cameraPoseForState() {
            const vm = getViewportMode();
            const preset = CAMERA_PRESETS[camPresetIdx] || CAMERA_PRESETS[0];
            if (showAllProducts) {
                const b = computeAllProductsBounds();
                const midZ = b.roomLen * 0.5;
                const h = ((vm.isPhone ? 15.5 : 13.5) + Math.max(0, b.roomLen - 12) * 0.45) * preset.hMul;
                const pitch = preset.pitch;
                const dist = (h / Math.tan(-pitch)) * 0.95;
                return {
                    x: Math.sin(preset.yaw) * dist,
                    y: h * camPanOffset.zoom,
                    z: midZ - Math.cos(preset.yaw) * dist,
                    yaw: preset.yaw,
                    pitch: pitch,
                };
            }
            if (currentNodeId !== null) {
                const node = nodeById[currentNodeId];
                const b = computeRoomBounds(node);
                const midZ = b.roomLen * 0.52;
                const h = ((vm.isPhone ? 16.5 : 13.0) + Math.max(0, b.maxRows - 2) * 1.4) * preset.hMul;
                const pitch = preset.pitch;
                const dist = (h / Math.tan(-pitch)) * 0.95;
                return {
                    x: camPanOffset.x + Math.sin(preset.yaw) * dist,
                    y: h * camPanOffset.zoom,
                    z: midZ + camPanOffset.z - Math.cos(preset.yaw) * dist,
                    yaw: preset.yaw,
                    pitch: pitch,
                };
            }
            const baseScale = vm.isPhone ? 1.24 : (vm.isTablet ? 1.12 : 1.0);
            let focusX = 4.6;
            let focusZ = 13.5;
            let height = 33.4 * baseScale;
            if (activeStation === "receiving") {
                focusX = -12.5; focusZ = 7.2; height = 17.5 * baseScale;
            } else if (activeStation === "qc") {
                focusX = -12.5; focusZ = 21.5; height = 16.2 * baseScale;
            } else if (activeStation === "production") {
                focusX = 0; focusZ = 21.5; height = 16.2 * baseScale;
            } else if (activeStation === "freezers") {
                focusX = 0; focusZ = 7.5; height = 17.8 * baseScale;
            } else if (activeStation === "sales") {
                focusX = 12.8; focusZ = 7.2; height = 17.8 * baseScale;
            } else if (activeStation === "analytics") {
                focusX = 12.8; focusZ = 21.5; height = 16.2 * baseScale;
            } else if (activeStation === "accounts") {
                focusX = 25.8; focusZ = 14.5; height = 17.2 * baseScale;
            }
            const adjH = height * preset.hMul * camPanOffset.zoom;
            const pitch = preset.pitch;
            const dist = (adjH / Math.tan(-pitch)) * 0.95;
            return {
                x: focusX + camPanOffset.x + Math.sin(preset.yaw) * dist,
                y: adjH,
                z: focusZ + camPanOffset.z - Math.cos(preset.yaw) * dist,
                yaw: preset.yaw,
                pitch: pitch,
            };
        }

        function snapCamera() {
            if (!hasCanvas) return;
            const p = cameraPoseForState();
            cam.x = p.x; cam.y = p.y; cam.z = p.z; cam.yaw = p.yaw; cam.pitch = p.pitch;
        }

        function glideToPose(onDone) {
            if (!hasCanvas) {
                if (onDone) onDone();
                return;
            }
            const p = cameraPoseForState();
            targetGlide = { x: p.x, y: p.y, z: p.z, yaw: p.yaw, pitch: p.pitch, onDone: onDone || null };
        }

        function focusStation(station, openDrawerMode) {
            showAllProducts = false;
            currentNodeId = null;
            selectedBatchInNode = null;
            selectedLot = null;
            activeStation = station;
            camPanOffset = { x: 0, z: 0, zoom: 1 };
            camVel = { x: 0, z: 0, zoom: 0 };
            if (openDrawerMode) {
                drawerMode = openDrawerMode;
                if (drawerEl) drawerEl.classList.add("is-open");
            } else {
                drawerMode = "default";
            }
            glideToPose();
            syncUI();
        }

        function enterNode(nodeId) {
            showAllProducts = false;
            selectedLot = null;
            selectedBatchInNode = null;
            activeStation = "freezers";
            camPanOffset = { x: 0, z: 0, zoom: 1 };
            currentNodeId = nodeId;
            drawerMode = "default";
            glideToPose();
            syncUI();
        }

        function enterFreezerBatch(nodeId, batchId, batchCode) {
            showAllProducts = false;
            selectedLot = null;
            activeStation = "freezers";
            currentNodeId = nodeId;
            selectedBatchInNode = { nodeId: nodeId, batchId: batchId, batchCode: batchCode };
            drawerMode = "default";
            camPanOffset = { x: 0, z: 0, zoom: 1 };
            glideToPose();
            syncUI();
        }

        function enterAllProductsOverhead() {
            targetGlide = null;
            currentNodeId = null;
            selectedBatchInNode = null;
            showAllProducts = true;
            selectedLot = null;
            drawerMode = "default";
            camPanOffset = { x: 0, z: 0, zoom: 1 };
            snapCamera();
            syncUI();
        }

        // ------------------------------------------------------------------
        // High-Speed 3D Geometry & Projection Engine
        // ------------------------------------------------------------------
        const Z_NEAR = 0.25;

        function toCamSpace(px, py, pz) {
            const dx = px - cam.x;
            const dy = py - cam.y;
            const dz = pz - cam.z;
            const cy = Math.cos(-cam.yaw);
            const sy = Math.sin(-cam.yaw);
            const x1 = dx * cy - dz * sy;
            const z1 = dx * sy + dz * cy;
            const cp = Math.cos(cam.pitch);
            const sp = Math.sin(cam.pitch);
            const y2 = dy * cp - z1 * sp;
            const z2 = dy * sp + z1 * cp;
            return { x: x1, y: y2, z: z2 };
        }

        function clipPolyNear(pts) {
            const out = [];
            for (let i = 0; i < pts.length; i++) {
                const a = pts[i];
                const b = pts[(i + 1) % pts.length];
                const aIn = a.z >= Z_NEAR;
                const bIn = b.z >= Z_NEAR;
                if (aIn && bIn) {
                    out.push(b);
                } else if (aIn && !bIn) {
                    const t = (Z_NEAR - a.z) / (b.z - a.z);
                    out.push({ x: a.x + t * (b.x - a.x), y: a.y + t * (b.y - a.y), z: Z_NEAR });
                } else if (!aIn && bIn) {
                    const t = (Z_NEAR - a.z) / (b.z - a.z);
                    out.push({ x: a.x + t * (b.x - a.x), y: a.y + t * (b.y - a.y), z: Z_NEAR });
                    out.push(b);
                }
            }
            return out;
        }

        function projectCam(p, w, h, f) {
            const scale = f / p.z;
            return { x: w * 0.5 + p.x * scale, y: h * 0.5 - p.y * scale, z: p.z, scale: scale };
        }

        let framePolys = [];
        let frameSprites = [];

        function pushQuad(v0, v1, v2, v3, fill, stroke, hitTag, depthBias) {
            const c0 = toCamSpace(v0[0], v0[1], v0[2]);
            const c1 = toCamSpace(v1[0], v1[1], v1[2]);
            const c2 = toCamSpace(v2[0], v2[1], v2[2]);
            const c3 = toCamSpace(v3[0], v3[1], v3[2]);
            if (c0.z < Z_NEAR && c1.z < Z_NEAR && c2.z < Z_NEAR && c3.z < Z_NEAR) return;
            const clipped = (c0.z >= Z_NEAR && c1.z >= Z_NEAR && c2.z >= Z_NEAR && c3.z >= Z_NEAR)
                ? [c0, c1, c2, c3]
                : clipPolyNear([c0, c1, c2, c3]);
            if (clipped.length < 3) return;
            let distSum = 0;
            for (let i = 0; i < clipped.length; i++) {
                const p = clipped[i];
                distSum += p.x * p.x + p.y * p.y + p.z * p.z;
            }
            framePolys.push({
                camPts: clipped,
                fill: fill,
                stroke: stroke || null,
                depth: distSum / clipped.length + (depthBias || 0),
                hitTag: hitTag || null,
            });
        }

        function pushGroundShadow(cx, cz, rx, rz) {
            pushQuad(
                [cx - rx * 1.12, 0.011, cz - rz * 1.12],
                [cx + rx * 1.12, 0.011, cz - rz * 1.12],
                [cx + rx * 1.12, 0.011, cz + rz * 1.12],
                [cx - rx * 1.12, 0.011, cz + rz * 1.12],
                "rgba(2, 8, 18, 0.14)",
                null,
                null,
                0.88
            );
            pushQuad(
                [cx - rx * 0.88, 0.015, cz - rz * 0.88],
                [cx + rx * 0.88, 0.015, cz - rz * 0.88],
                [cx + rx * 0.88, 0.015, cz + rz * 0.88],
                [cx - rx * 0.88, 0.015, cz + rz * 0.88],
                "rgba(2, 8, 18, 0.28)",
                null,
                null,
                0.84
            );
        }

        function drawBox3D(cx, y0, cz, sx, sy, sz, colors, hitTag, stroke, depthBias) {
            const hx = sx * 0.5;
            const hz = sz * 0.5;
            const y1 = y0 + sy;
            const xMin = cx - hx, xMax = cx + hx;
            const zMin = cz - hz, zMax = cz + hz;
            const p000 = [xMin, y0, zMin], p100 = [xMax, y0, zMin];
            const p101 = [xMax, y0, zMax], p001 = [xMin, y0, zMax];
            const p010 = [xMin, y1, zMin], p110 = [xMax, y1, zMin];
            const p111 = [xMax, y1, zMax], p011 = [xMin, y1, zMax];
            const st = stroke || "rgba(15, 23, 42, 0.18)";
            const db = depthBias || 0;
            const baseSide = colors.side || colors.front || "#64748b";
            // Directional architectural studio lighting + backface culling
            if (cam.z < zMin) pushQuad(p000, p100, p110, p010, colors.front || shadeHex(baseSide, 1.07), st, hitTag, db);
            if (cam.z > zMax) pushQuad(p101, p001, p011, p111, colors.back || shadeHex(baseSide, 0.68), st, hitTag, db);
            if (cam.x < xMin) pushQuad(p001, p000, p010, p011, colors.left || shadeHex(baseSide, 0.90), st, hitTag, db);
            if (cam.x > xMax) pushQuad(p100, p101, p111, p110, colors.right || shadeHex(baseSide, 0.78), st, hitTag, db);
            if (cam.y > y1) pushQuad(p010, p110, p111, p011, colors.top, st, hitTag, db);
        }

        const textWidthCache = new Map();
        function cachedMeasure(font, text) {
            const key = font + "|" + text;
            let w = textWidthCache.get(key);
            if (w === undefined) {
                ctx.font = font;
                w = ctx.measureText(text).width;
                if (textWidthCache.size > 1200) textWidthCache.clear();
                textWidthCache.set(key, w);
            }
            return w;
        }

        function pushSprite(x, y, z, drawFn, depthBias) {
            const c = toCamSpace(x, y, z);
            if (c.z < Z_NEAR) return;
            frameSprites.push({
                camPt: c,
                depth: c.x * c.x + c.y * c.y + c.z * c.z + (depthBias || 0),
                drawFn: drawFn,
            });
        }

        function drawRoundedRect(x, y, w, h, r) {
            const rad = Math.min(r, w * 0.5, h * 0.5);
            ctx.beginPath();
            ctx.moveTo(x + rad, y);
            ctx.lineTo(x + w - rad, y);
            ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
            ctx.lineTo(x + w, y + h - rad);
            ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
            ctx.lineTo(x + rad, y + h);
            ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
            ctx.lineTo(x, y + rad);
            ctx.quadraticCurveTo(x, y, x + rad, y);
            ctx.closePath();
        }

        // Fast crisp drop-bordered Arabic Department Signboard (No GPU shadowBlur lag!)
        function drawSignboard3D(x, z, title, subtitle, bgColor, accentColor, hitTag) {
            drawBox3D(x - 1.55, 0, z, 0.16, 2.5, 0.16, { side: "#475569", top: "#94a3b8" }, hitTag);
            drawBox3D(x + 1.55, 0, z, 0.16, 2.5, 0.16, { side: "#475569", top: "#94a3b8" }, hitTag);
            drawBox3D(x, 2.05, z, 3.8, 0.85, 0.22, { front: bgColor, back: bgColor, side: "#0f172a", top: accentColor }, hitTag, accentColor);

            pushSprite(x, 2.55, z, function (sp, vm) {
                const padX = vm.isPhone ? 9 : 14;
                const titleFont = vm.isPhone ? "800 11px Cairo, sans-serif" : "800 13px Cairo, sans-serif";
                const subFont = vm.isPhone ? "700 9.5px Cairo, sans-serif" : "700 10.5px Cairo, sans-serif";
                const titleTxt = stripIntZerosText(title);
                const subTxt = subtitle ? stripIntZerosText(subtitle) : "";
                const w1 = cachedMeasure(titleFont, titleTxt);
                const w2 = subTxt ? cachedMeasure(subFont, subTxt) : 0;
                const bw = Math.max(w1, w2) + padX * 2;
                const bh = subTxt ? (vm.isPhone ? 34 : 40) : 24;
                const bx = sp.x - bw * 0.5;
                const by = sp.y - bh * 0.5;

                // Soft crisp offset shadow without slow blur filter
                drawRoundedRect(bx + 2, by + 3, bw, bh, 8);
                ctx.fillStyle = "rgba(2, 6, 23, 0.45)";
                ctx.fill();

                drawRoundedRect(bx, by, bw, bh, 8);
                ctx.fillStyle = bgColor;
                ctx.fill();
                ctx.lineWidth = 2;
                ctx.strokeStyle = accentColor;
                ctx.stroke();

                // Glossy top display highlight + accent header bar
                ctx.fillStyle = "rgba(255, 255, 255, 0.09)";
                ctx.fillRect(bx + 3, by + 2, bw - 6, bh * 0.44);
                ctx.fillStyle = accentColor;
                ctx.fillRect(bx + 6, by + 2, bw - 12, 3);

                ctx.textAlign = "center";
                ctx.fillStyle = "#ffffff";
                ctx.font = titleFont;
                ctx.fillText(titleTxt, sp.x, by + (subTxt ? 17 : 16));
                if (subTxt) {
                    ctx.fillStyle = "#e2e8f0";
                    ctx.font = subFont;
                    ctx.fillText(subTxt, sp.x, by + (vm.isPhone ? 30 : 33));
                }
            }, -6.5);
        }

        // Realistic Food-Safety Articulated Worker (Grounded Stance & Subtle Breathing)
        function drawWorkerHD(x, z, roleConfig, phaseOffset, labelText, hitTag) {
            const ph = phaseOffset || 0;
            const bob = Math.sin(timeSec * 2.2 + ph) * 0.025;
            const swing = Math.sin(timeSec * 2.2 + ph) * 0.04;
            pushGroundShadow(x, z, 0.42, 0.34);

            drawBox3D(x - 0.13, 0.0, z, 0.16, 0.14, 0.24, { side: "#0f172a", top: "#1e293b" }, hitTag);
            drawBox3D(x + 0.13, 0.0, z, 0.16, 0.14, 0.24, { side: "#0f172a", top: "#1e293b" }, hitTag);
            drawBox3D(x - 0.13, 0.14, z, 0.15, 0.50, 0.18, { side: "#1e293b", top: "#334155" }, hitTag);
            drawBox3D(x + 0.13, 0.14, z, 0.15, 0.50, 0.18, { side: "#1e293b", top: "#334155" }, hitTag);

            drawBox3D(x, 0.64 + bob, z, 0.52, 0.62, 0.30, {
                front: roleConfig.jacket, back: roleConfig.jacketDark, side: roleConfig.jacketDark, top: roleConfig.stripe,
            }, hitTag);
            drawBox3D(x, 0.90 + bob, z, 0.55, 0.12, 0.33, { side: roleConfig.stripe, top: roleConfig.stripe }, hitTag);

            drawBox3D(x - 0.35, 0.68 + bob + swing, z, 0.14, 0.50, 0.16, { side: roleConfig.jacketDark, top: roleConfig.jacket }, hitTag);
            drawBox3D(x + 0.35, 0.68 + bob - swing, z, 0.14, 0.50, 0.16, { side: roleConfig.jacketDark, top: roleConfig.jacket }, hitTag);
            drawBox3D(x - 0.35, 0.60 + bob + swing, z, 0.12, 0.11, 0.14, { side: "#f8fafc", top: "#ffffff" }, hitTag);
            drawBox3D(x + 0.35, 0.60 + bob - swing, z, 0.12, 0.11, 0.14, { side: "#f8fafc", top: "#ffffff" }, hitTag);

            drawBox3D(x, 1.28 + bob, z, 0.28, 0.28, 0.28, { side: "#e5b891", top: "#f0c7a2" }, hitTag);
            drawBox3D(x, 1.50 + bob, z, 0.34, 0.15, 0.35, { side: roleConfig.helmet, top: roleConfig.helmetTop }, hitTag);
            drawBox3D(x, 1.48 + bob, z - 0.18, 0.32, 0.04, 0.10, { side: roleConfig.helmet, top: roleConfig.helmetTop }, hitTag);

            if (labelText) {
                pushSprite(x, 1.88 + bob, z, function (sp, vm) {
                    if (vm.isPhone && sp.scale < 16) return;
                    const wf = "700 9.5px Cairo, sans-serif";
                    const tw = cachedMeasure(wf, labelText) + 10;
                    ctx.font = wf;
                    drawRoundedRect(sp.x - tw * 0.5, sp.y - 10, tw, 17, 5);
                    ctx.fillStyle = "rgba(15, 23, 42, 0.88)";
                    ctx.fill();
                    ctx.strokeStyle = roleConfig.stripe;
                    ctx.lineWidth = 1.1;
                    ctx.stroke();
                    ctx.fillStyle = "#f8fafc";
                    ctx.textAlign = "center";
                    ctx.fillText(labelText, sp.x, sp.y + 2);
                }, -2);
            }
        }

        // Stacked Crate of Incomplete Receiving or Production Batch Placed Behind Workers!
        function drawIncompleteBatchStack(x, z, title, sub, boxColors, badgeBorder, hitTag) {
            pushGroundShadow(x, z, 0.95, 0.78);
            // Wooden Pallet
            drawBox3D(x, 0.02, z, 1.65, 0.11, 1.32, { side: "#78350f", top: "#b45309" }, hitTag);
            // Twin Fish Totes / Crates + Top Ice Crate
            drawBox3D(x - 0.36, 0.13, z, 0.70, 0.56, 1.04, boxColors, hitTag, badgeBorder);
            drawBox3D(x + 0.36, 0.13, z, 0.70, 0.56, 1.04, boxColors, hitTag, badgeBorder);
            drawBox3D(x, 0.69, z, 0.92, 0.44, 0.82, boxColors, hitTag, badgeBorder);

            // Blinking Pending Status Lamp
            const pulse = Math.sin(timeSec * 4.5) > 0 ? badgeBorder : "#475569";
            drawBox3D(x, 1.13, z, 0.22, 0.12, 0.22, { side: pulse, top: "#ffffff" }, hitTag);

            pushSprite(x, 1.55, z, function (sp, vm) {
                const f1 = vm.isPhone ? "800 9.5px Cairo, sans-serif" : "800 10.5px Cairo, sans-serif";
                const f2 = "700 9px Cairo, sans-serif";
                const w1 = cachedMeasure(f1, title);
                const w2 = sub ? cachedMeasure(f2, sub) : 0;
                const bw = Math.max(w1, w2) + 16;
                const bh = sub ? 32 : 20;
                const bx = sp.x - bw * 0.5;
                const by = sp.y - bh * 0.5;

                drawRoundedRect(bx, by, bw, bh, 6);
                ctx.fillStyle = "rgba(15, 23, 42, 0.93)";
                ctx.fill();
                ctx.lineWidth = 1.6;
                ctx.strokeStyle = badgeBorder;
                ctx.stroke();

                ctx.textAlign = "center";
                ctx.fillStyle = "#ffffff";
                ctx.font = vm.isPhone ? "800 9.5px Cairo, sans-serif" : "800 10.5px Cairo, sans-serif";
                ctx.fillText(title, sp.x, by + 13);
                if (sub) {
                    ctx.fillStyle = "#fde68a";
                    ctx.font = "700 9px Cairo, sans-serif";
                    ctx.fillText(sub, sp.x, by + 26);
                }
            }, -4.8);
        }

        // High-Detail Refrigerated Delivery / Sales Truck (Spoiler, Exhaust, Chrome Bumper, Seated Driver)
        function drawTruckHD(opts) {
            const x = opts.x;
            const z = opts.z;
            const cabDir = opts.facingSouth ? 1 : -1;
            const hitTag = opts.hitTag;
            const boxColor = opts.boxColor || "#f8fafc";
            const boxTrim = opts.boxTrim || "#0284c7";
            const cabColor = opts.cabColor || "#0f766e";
            const cabLight = opts.cabLight || "#14b8a6";

            pushGroundShadow(x, z, 1.48, 2.40);

            drawBox3D(x, 0.28, z, 1.80, 0.18, 4.20, { side: "#1e293b", top: "#334155" }, hitTag);
            [-1.35, -0.35, 1.25].forEach(function (wz) {
                [-0.94, 0.94].forEach(function (wx) {
                    drawBox3D(x + wx, 0.0, z + wz, 0.25, 0.56, 0.56, { side: "#090d16", top: "#1e293b" }, hitTag);
                    drawBox3D(x + wx + (wx > 0 ? 0.04 : -0.04), 0.14, z + wz, 0.20, 0.26, 0.26, { side: "#cbd5e1", top: "#e2e8f0" }, hitTag);
                });
            });

            const boxZ = z - cabDir * 0.65;
            drawBox3D(x, 0.48, boxZ, 2.22, 1.76, 2.88, {
                front: boxColor, back: "#cbd5e1", left: "#e2e8f0", right: "#cbd5e1", top: "#f8fafc",
            }, hitTag, "rgba(15,23,42,0.22)");
            drawBox3D(x, 1.30, boxZ, 2.24, 0.22, 2.90, { side: boxTrim, top: boxTrim }, hitTag);
            // Insulated rear door frame & Thermo-King roof chiller unit
            drawBox3D(x, 2.24, boxZ - cabDir * 0.72, 1.20, 0.34, 0.70, { side: "#64748b", top: "#cbd5e1" }, hitTag);
            drawBox3D(x - 0.88, 0.26, z + cabDir * 0.35, 0.16, 0.22, 0.62, { side: "#475569", top: "#94a3b8" }, hitTag); // Fuel tank

            const cabZ = z + cabDir * 1.44;
            drawBox3D(x, 0.48, cabZ, 1.96, 1.40, 1.24, {
                front: cabColor, back: cabColor, side: cabColor, top: cabLight,
            }, hitTag, "#0f172a");
            // Front bumper, radiator grille & aerodynamic roof fairing
            drawBox3D(x, 0.72, cabZ + cabDir * 0.63, 1.36, 0.32, 0.06, { side: "#1e293b", top: "#334155" }, hitTag);
            drawBox3D(x, 1.88, cabZ - cabDir * 0.35, 1.82, 0.22, 0.42, { side: cabColor, top: cabLight }, hitTag);
            drawBox3D(x - 0.92, 0.65, cabZ - cabDir * 0.52, 0.10, 1.45, 0.10, { side: "#94a3b8", top: "#f1f5f9" }, hitTag);
            drawBox3D(x + 0.92, 0.65, cabZ - cabDir * 0.52, 0.10, 1.45, 0.10, { side: "#94a3b8", top: "#f1f5f9" }, hitTag);

            // Windshield & Driver
            drawBox3D(x, 1.22, cabZ + cabDir * 0.42, 1.68, 0.52, 0.42, {
                front: "rgba(125, 211, 252, 0.72)", back: "rgba(125, 211, 252, 0.72)", side: "rgba(56, 189, 248, 0.55)", top: "#e0f2fe",
            }, hitTag);
            drawBox3D(x - 0.32, 1.26, cabZ + cabDir * 0.16, 0.32, 0.34, 0.24, { side: "#fef08a", top: "#facc15" }, hitTag);
            drawBox3D(x, 0.40, cabZ + cabDir * 0.65, 1.98, 0.20, 0.14, { side: "#cbd5e1", top: "#f1f5f9" }, hitTag);
            drawBox3D(x - 0.68, 0.68, cabZ + cabDir * 0.64, 0.28, 0.16, 0.08, { side: "#fef08a", top: "#fef9c3" }, hitTag);
            drawBox3D(x + 0.68, 0.68, cabZ + cabDir * 0.64, 0.28, 0.16, 0.08, { side: "#fef08a", top: "#fef9c3" }, hitTag);
            drawBox3D(x - 1.08, 1.26, cabZ + cabDir * 0.20, 0.10, 0.32, 0.14, { side: "#1e293b", top: "#475569" }, hitTag);
            drawBox3D(x + 1.08, 1.26, cabZ + cabDir * 0.20, 0.10, 0.32, 0.14, { side: "#1e293b", top: "#475569" }, hitTag);
            const beaconGlow = (Math.sin(timeSec * 6.5) > 0) ? "#f59e0b" : "#92400e";
            drawBox3D(x, 2.04, cabZ, 0.32, 0.12, 0.20, { side: beaconGlow, top: "#fde68a" }, hitTag);

            pushSprite(x, 2.60, z, function (sp, vm) {
                const t1 = opts.topTitle || "";
                const t2 = opts.subTitle || "";
                const f1 = vm.isPhone ? "800 9.5px Cairo, sans-serif" : "800 10.5px Cairo, sans-serif";
                const f2 = "700 9px Cairo, sans-serif";
                const w1 = cachedMeasure(f1, t1);
                const w2 = t2 ? cachedMeasure(f2, t2) : 0;
                const bw = Math.max(w1, w2) + 16;
                const bh = t2 ? 32 : 20;
                const bx = sp.x - bw * 0.5;
                const by = sp.y - bh * 0.5;
                drawRoundedRect(bx, by, bw, bh, 6);
                ctx.fillStyle = opts.badgeBg || "rgba(11, 37, 56, 0.94)";
                ctx.fill();
                ctx.lineWidth = 1.5;
                ctx.strokeStyle = boxTrim;
                ctx.stroke();

                ctx.textAlign = "center";
                ctx.fillStyle = "#ffffff";
                ctx.font = vm.isPhone ? "800 9.5px Cairo, sans-serif" : "800 10.5px Cairo, sans-serif";
                ctx.fillText(t1, sp.x, by + 13);
                if (t2) {
                    ctx.fillStyle = "#fde68a";
                    ctx.font = "700 9px Cairo, sans-serif";
                    ctx.fillText(t2, sp.x, by + 26);
                }
            }, -4);
        }

        // High-Detail Forklift
        function drawForkliftHD(x, z, carryingLabel, carryingColor) {
            pushGroundShadow(x, z, 0.95, 1.25);
            [-0.55, 0.55].forEach(function (wx) {
                drawBox3D(x + wx, 0.0, z - 0.58, 0.18, 0.36, 0.38, { side: "#0f172a", top: "#1e293b" });
                drawBox3D(x + wx, 0.0, z + 0.56, 0.20, 0.44, 0.44, { side: "#0f172a", top: "#1e293b" });
            });
            drawBox3D(x, 0.24, z - 0.15, 1.12, 0.62, 1.38, { front: "#f59e0b", back: "#b45309", side: "#d97706", top: "#fbbf24" });
            drawBox3D(x, 0.26, z - 0.72, 1.16, 0.52, 0.42, { side: "#334155", top: "#475569" });
            drawBox3D(x - 0.44, 0.86, z - 0.38, 0.08, 0.95, 0.08, { side: "#1e293b", top: "#334155" });
            drawBox3D(x + 0.44, 0.86, z - 0.38, 0.08, 0.95, 0.08, { side: "#1e293b", top: "#334155" });
            drawBox3D(x - 0.44, 0.86, z + 0.26, 0.08, 0.95, 0.08, { side: "#1e293b", top: "#334155" });
            drawBox3D(x + 0.44, 0.86, z + 0.26, 0.08, 0.95, 0.08, { side: "#1e293b", top: "#334155" });
            drawBox3D(x, 1.78, z - 0.06, 0.98, 0.08, 0.78, { side: "#0f172a", top: "#334155" });
            drawBox3D(x, 0.90, z - 0.08, 0.34, 0.45, 0.24, { side: "#06b6d4", top: "#22d3ee" });
            drawBox3D(x, 1.36, z - 0.08, 0.22, 0.22, 0.22, { side: "#f5d0a9", top: "#fde047" });
            const strobe = (Math.sin(timeSec * 8) > 0) ? "#f97316" : "#7c2d12";
            drawBox3D(x, 1.88, z - 0.1, 0.18, 0.12, 0.18, { side: strobe, top: "#fed7aa" });
            drawBox3D(x - 0.32, 0.20, z + 0.70, 0.10, 1.85, 0.12, { side: "#334155", top: "#64748b" });
            drawBox3D(x + 0.32, 0.20, z + 0.70, 0.10, 1.85, 0.12, { side: "#334155", top: "#64748b" });
            drawBox3D(x - 0.26, 0.18, z + 1.15, 0.12, 0.07, 0.85, { side: "#475569", top: "#94a3b8" });
            drawBox3D(x + 0.26, 0.18, z + 1.15, 0.12, 0.07, 0.85, { side: "#475569", top: "#94a3b8" });

            if (carryingLabel) {
                const cMain = carryingColor || "#0284c7";
                drawBox3D(x, 0.28, z + 1.18, 0.85, 0.72, 0.78, { front: cMain, side: "#0369a1", top: "#bae6fd" }, null, "#ffffff");
                pushSprite(x, 1.30, z + 1.18, function (sp) {
                    ctx.font = "800 10px Cairo, sans-serif";
                    const w = ctx.measureText(carryingLabel).width + 14;
                    drawRoundedRect(sp.x - w * 0.5, sp.y - 10, w, 19, 6);
                    ctx.fillStyle = "#0f172a";
                    ctx.fill();
                    ctx.strokeStyle = "#fbbf24";
                    ctx.lineWidth = 1.5;
                    ctx.stroke();
                    ctx.fillStyle = "#fde68a";
                    ctx.textAlign = "center";
                    ctx.fillText(carryingLabel, sp.x, sp.y + 3);
                }, -5);
            }
        }

        // Box Stack with Reserved ("محجوز") Highlight & Arabic Name First
        function drawLotPalletHD(x, yBase, z, lot, hitTag, isSelected) {
            const qty = Math.max(0.1, Number(lot.quantity_num || lot.quantity_kg || 50));
            const stackH = Math.min(1.55, Math.max(0.48, 0.42 + (qty / 600) * 1.1));
            const isReserved = !!lot.is_reserved || Number(lot.reserved_num || 0) > 0;
            const isBlocked = lot.status === "BLOCKED";
            const isQuarantine = lot.status === "QUARANTINE";

            pushGroundShadow(x, z, 0.85, 0.72);
            drawBox3D(x, yBase, z, 1.52, 0.11, 1.24, { side: "#78350f", top: "#b45309" }, hitTag);

            let cartonColors = { front: "#0e7490", back: "#155e75", side: "#0891b2", top: "#67e8f9" };
            let stroke = isSelected ? "#ffffff" : "rgba(15, 23, 42, 0.35)";
            if (isReserved) {
                cartonColors = { front: "#d97706", back: "#b45309", side: "#f59e0b", top: "#fde68a" };
                stroke = "#fbbf24";
            } else if (isBlocked) {
                cartonColors = { front: "#dc2626", back: "#991b1b", side: "#b91c1c", top: "#fecaca" };
            } else if (isQuarantine) {
                cartonColors = { front: "#7c3aed", back: "#5b21b6", side: "#6d28d9", top: "#ddd6fe" };
            }

            drawBox3D(x, yBase + 0.11, z, 1.38, stackH, 1.10, cartonColors, hitTag, stroke);
            if (isReserved) {
                drawBox3D(x, yBase + 0.11 + stackH, z, 1.42, 0.08, 0.28, { side: "#92400e", top: "#f59e0b" }, hitTag, "#111827");
            }

            pushSprite(x, yBase + stackH + 0.48, z, function (sp, vm) {
                const line1 = lot.species_name + " (" + lot.size_name + ") • " + fmtNum(lot.quantity_kg) + " كجم";
                const line2 = isReserved
                    ? ("🔒 محجوز " + fmtNum(lot.reserved_kg) + " | متاح " + fmtNum(lot.net_available_kg))
                    : (lot.lot_code + (lot.has_separate_box ? " • صندوق منفصل" : ""));
                const f1 = vm.isPhone ? "800 9.5px Cairo, sans-serif" : "800 10.5px Cairo, sans-serif";
                const f2 = "700 9px Cairo, sans-serif";
                const w1 = cachedMeasure(f1, line1);
                const w2 = cachedMeasure(f2, line2);
                const bw = Math.max(w1, w2) + 14;
                const bh = 31;
                const bx = sp.x - bw * 0.5;
                const by = sp.y - bh * 0.5;

                drawRoundedRect(bx, by, bw, bh, 6);
                ctx.fillStyle = isReserved ? "rgba(120, 53, 15, 0.96)" : "rgba(11, 37, 56, 0.92)";
                ctx.fill();
                ctx.lineWidth = isSelected ? 2.2 : 1.4;
                ctx.strokeStyle = isReserved ? "#fbbf24" : (isSelected ? "#ffffff" : "#22d3ee");
                ctx.stroke();

                ctx.textAlign = "center";
                ctx.fillStyle = "#ffffff";
                ctx.font = vm.isPhone ? "800 9.5px Cairo, sans-serif" : "800 10.5px Cairo, sans-serif";
                ctx.fillText(line1, sp.x, by + 13);
                ctx.fillStyle = isReserved ? "#fde68a" : "#7dd3fc";
                ctx.font = "700 9px Cairo, sans-serif";
                ctx.fillText(line2, sp.x, by + 26);
            }, -4.5);
        }

        function drawBatchCrateHD(x, yBase, z, bg, hitTag) {
            const stackH = Math.min(1.65, Math.max(0.65, 0.55 + (bg.total_num / 700) * 1.05));
            const isRes = !!bg.has_reserved;
            pushGroundShadow(x, z, 1.08, 0.86);
            drawBox3D(x, yBase, z, 1.88, 0.13, 1.48, { side: "#78350f", top: "#b45309" }, hitTag, "#451a03");

            const tier1Cols = isRes
                ? { front: "#b45309", back: "#92400e", side: "#d97706", top: "#fcd34d" }
                : { front: "#0f766e", back: "#115e59", side: "#0d9488", top: "#5eead4" };
            const tier2Cols = isRes
                ? { front: "#d97706", back: "#b45309", side: "#f59e0b", top: "#fde68a" }
                : { front: "#0369a1", back: "#075985", side: "#0284c7", top: "#7dd3fc" };

            const h1 = stackH * 0.54;
            drawBox3D(x - 0.38, yBase + 0.13, z, 0.82, h1, 1.18, tier1Cols, hitTag, "#0f172a");
            drawBox3D(x + 0.42, yBase + 0.13, z, 0.80, h1, 1.18, tier2Cols, hitTag, "#0f172a");
            if (bg.lots.length > 1) {
                drawBox3D(x, yBase + 0.13 + h1, z, 1.32, stackH * 0.46, 0.96, tier1Cols, hitTag, "#ffffff");
            }

            pushSprite(x, yBase + stackH + 0.56, z, function (sp, vm) {
                const line1 = "📦 دفعة: " + bg.batch_code + " (" + bg.lots.length + " منتج)";
                const line2 = isRes
                    ? ("🔒 محجوز " + fmtNum(bg.reserved_kg) + " | متاح " + fmtNum(bg.free_kg) + " كجم")
                    : (fmtNum(bg.total_kg) + " كجم • " + (bg.species_names.slice(0, 3).join("، ") || "منتجات"));
                const f1 = vm.isPhone ? "800 9.5px Cairo, sans-serif" : "800 10.5px Cairo, sans-serif";
                const f2 = "700 9px Cairo, sans-serif";
                const w1 = cachedMeasure(f1, line1);
                const w2 = cachedMeasure(f2, line2);
                const bw = Math.max(w1, w2) + 18;
                const bh = 33;
                const bx = sp.x - bw * 0.5;
                const by = sp.y - bh * 0.5;

                drawRoundedRect(bx, by, bw, bh, 7);
                ctx.fillStyle = isRes ? "rgba(120, 53, 15, 0.96)" : "rgba(15, 42, 66, 0.95)";
                ctx.fill();
                ctx.lineWidth = 1.8;
                ctx.strokeStyle = isRes ? "#fbbf24" : "#2dd4bf";
                ctx.stroke();

                ctx.textAlign = "center";
                ctx.fillStyle = "#ffffff";
                ctx.font = vm.isPhone ? "800 9.5px Cairo, sans-serif" : "800 10.5px Cairo, sans-serif";
                ctx.fillText(line1, sp.x, by + 13);
                ctx.fillStyle = isRes ? "#fde68a" : "#99f6e4";
                ctx.font = "700 9px Cairo, sans-serif";
                ctx.fillText(line2, sp.x, by + 27);
            }, -4.8);
        }

        // Realistic Insulated Cold-Storage Building (Sandwich Panel Walls, Steel Sliding Door & Condenser)
        function drawFreezerUnitOverhead(node, x, z, w, d) {
            const hitTag = { kind: "node", nodeId: node.id, label: node.name + " — اضغط للدخول", x: x, z: z };
            const stateColor = node.state === "full" ? "#ef4444" : (node.state === "near" ? "#f59e0b" : "#10b981");
            const hasReserved = Number(node.total_reserved_kg || 0) > 0;
            const hasActiveFreeze = (node.active_batches || []).length > 0;

            pushGroundShadow(x, z, w * 0.54, d * 0.54);
            pushQuad(
                [x - w * 0.5, 0.03, z - d * 0.5],
                [x + w * 0.5, 0.03, z - d * 0.5],
                [x + w * 0.5, 0.03, z + d * 0.5],
                [x - w * 0.5, 0.03, z + d * 0.5],
                "#d8e8f2", "#64748b", hitTag
            );

            const wallH = 1.52, wt = 0.24;
            const panelCol = { side: "#cbd5e1", top: "#f1f5f9" };
            drawBox3D(x, 0.03, z + d * 0.5, w, wallH, wt, panelCol, hitTag);
            drawBox3D(x - w * 0.5, 0.03, z, wt, wallH, d, panelCol, hitTag);
            drawBox3D(x + w * 0.5, 0.03, z, wt, wallH, d, panelCol, hitTag);
            drawBox3D(x - w * 0.34, 0.03, z - d * 0.5, w * 0.28, wallH, wt, { side: "#94a3b8", top: "#e2e8f0" }, hitTag);
            drawBox3D(x + w * 0.34, 0.03, z - d * 0.5, w * 0.28, wallH, wt, { side: "#94a3b8", top: "#e2e8f0" }, hitTag);
            // Insulated thermal header strip & digital freezer controller over doorway
            drawBox3D(x, wallH - 0.26, z - d * 0.5, w * 0.42, 0.26, wt + 0.04, { side: "#1e3a8a", top: "#3b82f6" }, hitTag);
            drawBox3D(x, wallH + 0.03, z - d * 0.5, w * 0.28, 0.14, 0.12, { side: "#0f172a", top: "#38bdf8" }, hitTag);

            // Stainless Roof Condenser Housing & Fan Shroud
            drawBox3D(x + w * 0.32, wallH, z + d * 0.34, 0.92, 0.36, 0.78, { side: "#475569", top: "#cbd5e1" }, hitTag);
            pushSprite(x + w * 0.32, wallH + 0.38, z + d * 0.34, function (sp) {
                const r = Math.min(13, Math.max(7, sp.scale * 0.24));
                ctx.save();
                ctx.translate(sp.x, sp.y);
                ctx.rotate(fanAngle);
                ctx.fillStyle = "#94a3b8";
                for (let b = 0; b < 4; b++) {
                    ctx.rotate(Math.PI * 0.5);
                    ctx.fillRect(-1.5, -r * 0.85, 3, r * 0.85);
                }
                ctx.restore();
            }, -2);

            const batches = groupLotsByBatch(node.direct_lots || []);
            if (batches.length) {
                const maxShow = Math.min(batches.length, 4);
                const innerGapX = w * 0.21;
                const innerGapZ = d * 0.17;
                const boxW = Math.min(w * 0.30, 1.45);
                const boxD = Math.min(d * 0.26, 1.15);
                for (let i = 0; i < maxShow; i++) {
                    const col = i % 2, row = Math.floor(i / 2);
                    const lx = maxShow === 1 ? x : x + (col === 0 ? -innerGapX : innerGapX);
                    const lz = maxShow <= 2 ? z : z + (row === 0 ? -innerGapZ : innerGapZ);
                    const bRes = !!batches[i].has_reserved;
                    drawBox3D(lx, 0.04, lz, boxW, 0.85, boxD, {
                        side: bRes ? "#d97706" : "#0f766e", top: bRes ? "#fde047" : "#5eead4",
                    }, hitTag, bRes ? "#92400e" : "#0c4a6e");
                }
            } else if ((node.children || []).length) {
                drawBox3D(x - w * 0.2, 0.04, z, w * 0.30, 0.65, d * 0.42, { side: "#0e7490", top: "#67e8f9" }, hitTag);
                drawBox3D(x + w * 0.2, 0.04, z, w * 0.30, 0.65, d * 0.42, { side: "#0e7490", top: "#67e8f9" }, hitTag);
            }

            pushSprite(x, 1.75, z - d * 0.12, function (sp, vm) {
                const title = node.name + " (" + node.type_label + ") • " + fmtNum(node.total_used_kg) + " كجم";
                const capLine = node.capacity_kg !== null
                    ? ("إشغال " + fmtNum(node.percent) + "% • متبقي " + fmtNum(node.remaining_kg) + " كجم")
                    : "سعة مفتوحة";
                let alertLine = "";
                if (node.state === "full") alertLine = "🚫 تحذير: ممتلئة بالكامل!";
                else if (node.state === "near") alertLine = "⚠️ تحذير: أوشكت على الامتلاء!";
                else if (hasReserved) alertLine = "🔒 محجوز " + fmtNum(node.total_reserved_kg) + " | حر " + fmtNum(node.total_free_kg);
                else if (hasActiveFreeze) alertLine = "❄️ تجميد نشط (+8 ساعات)";

                ctx.font = vm.isPhone ? "800 10px Cairo, sans-serif" : "800 11px Cairo, sans-serif";
                const w1 = ctx.measureText(title).width;
                ctx.font = "700 9px Cairo, sans-serif";
                const w2 = ctx.measureText(capLine).width;
                const w3 = alertLine ? ctx.measureText(alertLine).width : 0;
                const bw = Math.max(w1, w2, w3) + 18;
                const bh = alertLine ? 50 : 38;
                const bx = sp.x - bw * 0.5;
                const by = sp.y - bh * 0.5;

                drawRoundedRect(bx, by, bw, bh, 7);
                ctx.fillStyle = node.state === "full"
                    ? "rgba(69, 10, 10, 0.94)"
                    : (node.state === "near"
                        ? "rgba(69, 26, 3, 0.94)"
                        : (hasReserved ? "rgba(69, 26, 3, 0.94)" : "rgba(8, 28, 46, 0.92)"));
                ctx.fill();
                ctx.lineWidth = 1.6;
                ctx.strokeStyle = stateColor;
                ctx.stroke();

                if (node.percent !== null) {
                    const barPad = 6;
                    const barW = Math.max(20, bw - barPad * 2);
                    ctx.fillStyle = "rgba(255,255,255,0.16)";
                    ctx.fillRect(bx + barPad, by + bh - 5, barW, 3);
                    ctx.fillStyle = stateColor;
                    ctx.fillRect(bx + barPad, by + bh - 5, barW * Math.min(1, Math.max(0, node.percent / 100)), 3);
                }

                ctx.textAlign = "center";
                ctx.fillStyle = "#ffffff";
                ctx.font = vm.isPhone ? "800 10px Cairo, sans-serif" : "800 11px Cairo, sans-serif";
                ctx.fillText(title, sp.x, by + 13);
                ctx.fillStyle = node.state === "full" ? "#fca5a5" : (node.state === "near" ? "#fde68a" : "#bbf7d0");
                ctx.font = "700 9px Cairo, sans-serif";
                ctx.fillText(capLine, sp.x, by + 26);
                if (alertLine) {
                    ctx.fillStyle = node.state === "full" ? "#f87171" : (node.state === "near" ? "#fbbf24" : (hasReserved ? "#fde68a" : "#67e8f9"));
                    ctx.fillText(alertLine, sp.x, by + 39);
                }
            }, -5);
        }

        // Complete 6-Department Overhead Architectural Factory Scene Inside Perimeter Walls
        function buildFactoryOverviewScene() {
            // Exterior Industrial Yard Asphalt + Concrete Factory Floor Slab (expanded right for Accounts Office Wing)
            pushQuad([-24.5, -0.02, -5], [34.5, -0.02, -5], [34.5, -0.02, 31], [-24.5, -0.02, 31], "#111923", null, null, 2);
            pushQuad([-20.2, 0.0, -2.0], [20.2, 0.0, -2.0], [20.2, 0.0, 28.6], [-20.2, 0.0, 28.6], "#273342", "#475569", null, 1.5);
            // Architectural Concrete Floor Expansion Joint Seams
            for (let gx = -16; gx <= 16; gx += 4) {
                pushQuad([gx - 0.03, 0.005, -2.0], [gx + 0.03, 0.005, -2.0], [gx + 0.03, 0.005, 28.6], [gx - 0.03, 0.005, 28.6], "rgba(15, 23, 42, 0.28)", null, null, 1.4);
            }

            // Exterior Factory Perimeter Building Walls + Steel Columns + Loading Dock Bumpers
            const wallCol = { side: "#64748b", front: "#7c8ca1", back: "#475569", top: "#cbd5e1" };
            drawBox3D(-20.2, 0, 13.3, 0.45, 2.35, 30.6, wallCol); // Left wall
            drawBox3D(20.2, 0, 13.3, 0.45, 2.35, 30.6, wallCol);  // Right wall
            drawBox3D(0, 0, 28.6, 40.8, 2.35, 0.45, wallCol);     // Back wall
            drawBox3D(-18.5, 0, -2.0, 3.8, 2.35, 0.45, wallCol);
            drawBox3D(0, 0, -2.0, 18.6, 2.35, 0.45, wallCol);
            drawBox3D(18.5, 0, -2.0, 3.8, 2.35, 0.45, wallCol);
            // Steel Roof Support Columns along interior aisles
            [[-6.0, 6.0], [-6.0, 14.8], [-6.0, 23.0], [6.0, 6.0], [6.0, 14.8], [6.0, 23.0]].forEach(function (colPos) {
                drawBox3D(colPos[0], 0, colPos[1], 0.38, 2.4, 0.38, { side: "#334155", top: "#e2e8f0" });
            });
            // Colored Gate Overhead Lintels + Black Rubber Dock Bumpers
            drawBox3D(-13.0, 2.25, -2.0, 7.6, 0.42, 0.55, { side: "#c2410c", top: "#fb923c" });
            drawBox3D(13.0, 2.25, -2.0, 7.6, 0.42, 0.55, { side: "#047857", top: "#34d399" });
            drawBox3D(-16.0, 0.15, -2.28, 0.45, 0.55, 0.22, { side: "#0f172a", top: "#334155" });
            drawBox3D(-10.0, 0.15, -2.28, 0.45, 0.55, 0.22, { side: "#0f172a", top: "#334155" });
            drawBox3D(10.0, 0.15, -2.28, 0.45, 0.55, 0.22, { side: "#0f172a", top: "#334155" });
            drawBox3D(16.0, 0.15, -2.28, 0.45, 0.55, 0.22, { side: "#0f172a", top: "#334155" });

            // Industrial Floor Walkway Striping + Subtle Cold Air Circulation over Freezer Wing
            for (let d = -18; d <= 18; d += 2.2) {
                pushQuad([d, 0.015, 14.35], [d + 1.1, 0.015, 14.35], [d + 1.1, 0.015, 14.65], [d, 0.015, 14.65], "rgba(250, 204, 21, 0.45)");
            }
            for (let dz = 0; dz <= 26; dz += 2.4) {
                pushQuad([-6.25, 0.015, dz], [-5.95, 0.015, dz], [-5.95, 0.015, dz + 1.2], [-6.25, 0.015, dz + 1.2], "rgba(250, 204, 21, 0.42)");
                pushQuad([6.05, 0.015, dz], [6.35, 0.015, dz], [6.35, 0.015, dz + 1.2], [6.05, 0.015, dz + 1.2], "rgba(250, 204, 21, 0.42)");
            }
            for (let s = 0; s < 5; s++) {
                const offset = (timeSec * 1.1 + s * 1.8) % 9.0;
                pushQuad([-11.7, 0.02, 11.5 + offset], [-11.3, 0.02, 11.5 + offset], [-11.3, 0.02, 12.1 + offset], [-11.7, 0.02, 12.1 + offset], "rgba(245, 158, 11, 0.72)");
                pushQuad([-7.5 + offset, 0.02, 20.8], [-6.9 + offset, 0.02, 20.8], [-6.9 + offset, 0.02, 21.2], [-7.5 + offset, 0.02, 21.2], "rgba(56, 189, 248, 0.72)");
                pushQuad([4.5 + offset * 0.7, 0.02, 12.2], [5.1 + offset * 0.7, 0.02, 12.2], [5.1 + offset * 0.7, 0.02, 12.6], [4.5 + offset * 0.7, 0.02, 12.6], "rgba(16, 185, 129, 0.72)");
            }
            // Subtle Cold Frost Mist Particles over Freezer Wing
            for (let m = 0; m < 6; m++) {
                const mx = -4.2 + ((m * 1.7 + Math.sin(timeSec + m) * 0.45) % 8.4);
                const mz = 1.5 + ((timeSec * 0.55 + m * 2.0) % 10.5);
                pushQuad([mx - 0.35, 1.55, mz - 0.25], [mx + 0.35, 1.55, mz - 0.25], [mx + 0.35, 1.55, mz + 0.25], [mx - 0.35, 1.55, mz + 0.25], "rgba(224, 242, 254, 0.16)", null, null, -3);
            }

            // ==============================================================
            // ZONE 1: بوابة وساحة الاستلام (طابور عربيات الموردين)
            // ==============================================================
            const rcvTag = { kind: "station", station: "receiving", label: "قسم وبوابة الاستلام — اضغط لاختيار مورد" };
            pushQuad([-19.5, 0.01, -1.5], [-6.5, 0.01, -1.5], [-6.5, 0.01, 13.8], [-19.5, 0.01, 13.8], "#273549", "#f59e0b", rcvTag, 1);
            pushQuad([-18.8, 0.02, -1.0], [-7.2, 0.02, -1.0], [-7.2, 0.02, 10.5], [-18.8, 0.02, 10.5], "#1e293b", "#475569", rcvTag, 0.9);
            pushQuad([-11.5, 0.025, 10.7], [-7.2, 0.025, 10.7], [-7.2, 0.025, 13.4], [-11.5, 0.025, 13.4], "#475569", "#fbbf24", rcvTag, 0.8);
            drawBox3D(-13.8, 0, 10.2, 0.30, 1.3, 0.30, { side: "#dc2626", top: "#fca5a5" }, rcvTag);
            drawBox3D(-11.4, 1.05, 10.2, 4.6, 0.14, 0.14, { side: "#ffffff", top: "#ef4444" }, rcvTag);

            drawSignboard3D(-13.0, 13.6, "1. بوابة وساحة الاستلام", "طابور الموردين (" + activeSuppliers.length + " مورّد)", "#7c2d12", "#f97316", rcvTag);

            const maxVisibleQueue = Math.min(activeSuppliers.length, 6);
            for (let i = 0; i < maxVisibleQueue; i++) {
                const sup = activeSuppliers[i];
                const qCol = i % 2, qRow = Math.floor(i / 2);
                let tx = -16.2 + qCol * 3.8;
                let tz = 8.0 - qRow * 4.9;
                if (supplierDriveAnim && supplierDriveAnim.supplierId === sup.id) {
                    const p = Math.min(1, (timeSec - supplierDriveAnim.startTime) / supplierDriveAnim.duration);
                    const ease = 1 - Math.pow(1 - p, 3);
                    tx = tx + (-9.2 - tx) * ease;
                    tz = tz + (11.6 - tz) * ease;
                    if (p >= 1) supplierDriveAnim = null;
                }
                const supHit = { kind: "supplier_truck", supplierId: sup.id, supplier: sup, label: "دخول المورّد: " + sup.name };
                drawTruckHD({
                    x: tx, z: tz, facingSouth: true, hitTag: supHit,
                    boxColor: "#f8fafc", boxTrim: sup.active_batches_count ? "#f97316" : "#0284c7",
                    cabColor: sup.active_batches_count ? "#c2410c" : "#0369a1",
                    cabLight: sup.active_batches_count ? "#fb923c" : "#38bdf8",
                    topTitle: sup.name,
                    subTitle: sup.latest_vehicle_number || sup.code,
                });
            }

            const rcvRole = { jacket: "#ea580c", jacketDark: "#9a3412", stripe: "#fed7aa", helmet: "#f8fafc", helmetTop: "#ffffff" };
            drawWorkerHD(-7.8, 11.4, rcvRole, 0.2, "استلام", rcvTag);
            drawWorkerHD(-9.2, 12.6, rcvRole, 1.8, "وزن", rcvTag);

            // ==============================================================
            // ZONE 2: قسم الفحص والفرز والجودة (+ الدفعات غير المكتملة خلف العمال!)
            // ==============================================================
            const qcTag = { kind: "station", station: "qc", label: "قسم الفحص والفرز والجودة (" + (hudData.receiving_active || 0) + " دفعة قيد الفحص)" };
            pushQuad([-19.5, 0.01, 15.2], [-6.5, 0.01, 15.2], [-6.5, 0.01, 28.0], [-19.5, 0.01, 28.0], "#d1fae5", "#0d9488", qcTag, 1);

            [-15.6, -10.2].forEach(function (tx, idx) {
                pushGroundShadow(tx, 19.6, 1.8, 1.1);
                drawBox3D(tx, 0.02, 19.6, 3.2, 0.85, 1.8, { side: "#64748b", top: "#e2e8f0" }, qcTag);
                // Ice tray + stylized silver fish on sorting table!
                drawBox3D(tx - 0.7, 0.87, 19.6, 1.0, 0.22, 1.0, { side: "#0d9488", top: "#5eead4" }, qcTag);
                drawBox3D(tx - 0.7, 1.09, 19.6, 0.55, 0.10, 0.22, { side: "#38bdf8", top: "#bae6fd" }, qcTag);
                drawBox3D(tx + 0.7, 0.87, 19.6, 1.0, 0.22, 1.0, { side: idx === 0 ? "#0284c7" : "#f59e0b", top: "#bae6fd" }, qcTag);
            });
            drawBox3D(-13.0, 0.02, 17.0, 1.8, 1.25, 1.1, { side: "#0f766e", top: "#2dd4bf" }, qcTag);

            const qcRole = { jacket: "#f8fafc", jacketDark: "#cbd5e1", stripe: "#14b8a6", helmet: "#0d9488", helmetTop: "#2dd4bf" };
            drawWorkerHD(-16.2, 21.2, qcRole, 0.6, "فاحص جودة", qcTag);
            drawWorkerHD(-13.0, 21.4, qcRole, 2.2, "فرز", qcTag);
            drawWorkerHD(-9.8, 21.2, qcRole, 3.4, "جودة", qcTag);

            // Stack IN_PROGRESS Receiving Batches in Separate Framed Bays Behind QC Workers
            const pendingRcvBatches = receivingBatches.filter(function (b) { return b.status === "IN_PROGRESS"; }).slice(0, 4);
            pendingRcvBatches.forEach(function (rb, idx) {
                const col = idx % 2, row = Math.floor(idx / 2);
                const bx = -16.2 + col * 6.0;
                const bz = 23.6 + row * 2.7;
                const bayHit = { kind: "pending_receiving_batch", batchId: rb.id, label: "فتح دفعة قيد الفحص: " + rb.batch_code };
                pushQuad([bx - 2.3, 0.02, bz - 1.05], [bx + 2.3, 0.02, bz - 1.05], [bx + 2.3, 0.02, bz + 1.05], [bx - 2.3, 0.02, bz + 1.05], "#fff7ed", "#f97316", bayHit, 0.9);
                drawIncompleteBatchStack(
                    bx, bz,
                    rb.batch_code + " • " + rb.supplier_name,
                    "قيد الفحص (" + rb.inspections_count + " فحص)",
                    { front: "#f97316", back: "#c2410c", side: "#ea580c", top: "#fed7aa" },
                    "#fb923c",
                    bayHit
                );
            });

            drawSignboard3D(-13.0, 27.6, "2. قسم الفحص والفرز والجودة", "دفعات قيد الفحص: " + (hudData.receiving_active || 0), "#134e4a", "#14b8a6", qcTag);

            // ==============================================================
            // ZONE 3: قسم الإنتاج والتعبئة (محطات منفصلة تماماً لكل دفعة إنتاج!)
            // ==============================================================
            const prodTag = { kind: "station", station: "production", label: "قسم الإنتاج والتعبئة (" + (hudData.production_active || 0) + " دفعة نشطة)" };
            pushQuad([-5.5, 0.01, 15.2], [5.5, 0.01, 15.2], [5.5, 0.01, 28.0], [-5.5, 0.01, 28.0], "#dbeafe", "#2563eb", prodTag, 1);

            const prodRole = { jacket: "#2563eb", jacketDark: "#1d4ed8", stripe: "#93c5fd", helmet: "#1e40af", helmetTop: "#60a5fa" };
            const pendingProdBatches = productionBatches.filter(function (pb) { return pb.status === "IN_PROGRESS"; }).slice(0, 4);

            if (pendingProdBatches.length) {
                // Separate Isolated Workstation Bay for EACH Active Production Batch!
                pendingProdBatches.forEach(function (pb, idx) {
                    const col = idx % 2, row = Math.floor(idx / 2);
                    const px = pendingProdBatches.length === 1 ? 0 : (col === 0 ? -2.75 : 2.75);
                    const pz = pendingProdBatches.length <= 2 ? 20.6 : (row === 0 ? 18.2 : 23.6);
                    const bayW = pendingProdBatches.length === 1 ? 8.8 : 4.9;
                    const bayD = pendingProdBatches.length <= 2 ? 7.6 : 4.6;
                    const isSelBatch = pb.id === selectedProdBatchId;
                    const pbHit = { kind: "pending_production_batch", batchId: pb.id, label: "فتح دفعة الإنتاج: " + pb.batch_code };

                    // Framed Workstation Bay Pad (no overlapping between batches!)
                    pushQuad(
                        [px - bayW * 0.5, 0.02, pz - bayD * 0.5],
                        [px + bayW * 0.5, 0.02, pz - bayD * 0.5],
                        [px + bayW * 0.5, 0.02, pz + bayD * 0.5],
                        [px - bayW * 0.5, 0.02, pz + bayD * 0.5],
                        isSelBatch ? "#eff6ff" : "#e0f2fe",
                        isSelBatch ? "#fbbf24" : "#1d4ed8",
                        pbHit, 0.9
                    );
                    // Mini Conveyor Workbench + Packing Scale + Worker Dedicated to THIS Batch
                    drawBox3D(px, 0.03, pz - 0.95, bayW * 0.72, 0.72, 0.95, { side: "#334155", top: "#64748b" }, pbHit);
                    const cOff = ((idx * 1.1 + conveyorOffset) % (bayW * 0.52)) - bayW * 0.26;
                    drawBox3D(px + cOff, 0.75, pz - 0.95, 0.72, 0.34, 0.62, { side: "#1d4ed8", top: "#93c5fd" }, pbHit);
                    drawWorkerHD(px - bayW * 0.24, pz + 0.15, prodRole, idx * 1.4, "عامل #" + (idx + 1), pbHit);

                    // Batch Pallet Stack Inside This Batch's Own Bay
                    drawIncompleteBatchStack(
                        px + bayW * 0.16, pz + 0.65,
                        pb.batch_code + " • " + pb.total_input_kg + " كجم",
                        (pb.species_names && pb.species_names.length ? pb.species_names.join("، ") + " ← " : "إلى: ") + pb.freezing_location_name,
                        { front: "#2563eb", back: "#1e3a8a", side: "#1d4ed8", top: isSelBatch ? "#fde68a" : "#bfdbfe" },
                        isSelBatch ? "#f59e0b" : "#3b82f6",
                        pbHit
                    );
                });
            } else {
                // Idle Production Line + Conveyor + Workers Ready
                pushGroundShadow(0, 19.8, 4.4, 0.9);
                drawBox3D(0, 0.02, 19.8, 8.2, 0.78, 1.4, { side: "#334155", top: "#475569" }, prodTag);
                for (let c = 0; c < 4; c++) {
                    const cx = -3.4 + ((c * 2.1 + conveyorOffset) % 7.0);
                    drawBox3D(cx, 0.80, 19.8, 0.85, 0.38, 0.78, { side: "#1d4ed8", top: "#93c5fd" }, prodTag);
                }
                drawBox3D(0, 0.02, 16.9, 4.2, 0.65, 1.4, { side: "#1e40af", top: "#bfdbfe" }, prodTag);
                drawWorkerHD(-3.0, 21.6, prodRole, 0.4, "إنتاج", prodTag);
                drawWorkerHD(0.0, 21.8, prodRole, 1.9, "تعبئة", prodTag);
                drawWorkerHD(3.0, 21.6, prodRole, 3.1, "تجهيز", prodTag);
            }

            drawSignboard3D(0, 27.6, "3. قسم الإنتاج والتعبئة", "دفعات نشطة منفصلة: " + (hudData.production_active || 0) + " | جاهز من الجودة: " + (hudData.eligible_inputs_count || 0), "#1e3a8a", "#3b82f6", prodTag);

            // ==============================================================
            // ZONE 4: قسم الفريزرات والتخزين المبرد (مع المحجوز)
            // ==============================================================
            const frzZoneTag = { kind: "station", station: "freezers", label: "قسم الفريزرات والتخزين المبرد" };
            pushQuad([-5.8, 0.01, -1.0], [5.8, 0.01, -1.0], [5.8, 0.01, 14.2], [-5.8, 0.01, 14.2], "#bae6fd", "#0284c7", frzZoneTag, 1);
            drawSignboard3D(0, 14.0, "4. قسم الفريزرات والتخزين المبرد", "محجوز: " + (hudData.total_reserved_kg || "0") + " كجم | متاح: " + (hudData.total_free_kg || "0") + " كجم", "#0c4a6e", "#38bdf8", frzZoneTag);

            const fCols = freezers.length <= 1 ? 1 : (freezers.length <= 4 ? 2 : 3);
            const fRows = Math.max(1, Math.ceil(freezers.length / Math.max(fCols, 1)));
            const zoneInnerW = 10.6;
            const zoneInnerD = 10.8;
            const unitW = fCols === 1 ? 5.2 : Math.min(4.4, (zoneInnerW - (fCols - 1) * 0.65) / fCols);
            const unitD = fRows === 1 ? 4.8 : Math.min(4.0, (zoneInnerD - (fRows - 1) * 0.75) / fRows);
            const gapX = unitW + 0.65;
            const gapZ = unitD + 0.75;
            freezers.forEach(function (frz, idx) {
                const col = idx % fCols, row = Math.floor(idx / fCols);
                const fx = (col - (fCols - 1) * 0.5) * gapX;
                const fz = 1.6 + row * gapZ;
                freezerCenterMap[frz.id] = { x: fx, z: fz };
                drawFreezerUnitOverhead(frz, fx, fz, unitW, unitD);
            });

            const frzRole = { jacket: "#06b6d4", jacketDark: "#0e7490", stripe: "#cffafe", helmet: "#f8fafc", helmetTop: "#ffffff" };
            drawWorkerHD(-4.8, 12.6, frzRole, 1.1, "تبريد", frzZoneTag);

            // ==============================================================
            // ZONE 5 (FRONT-RIGHT): قسم المبيعات ورصيف الصرف (عربية واحدة لكل عميل)
            // ==============================================================
            const salesTag = { kind: "station", station: "sales", label: "قسم المبيعات ورصيف الصرف (" + (hudData.invoices_approved || 0) + " معتمدة)" };
            pushQuad([6.5, 0.01, -1.4], [19.6, 0.01, -1.4], [19.6, 0.01, 14.4], [6.5, 0.01, 14.4], "#d1fae5", "#10b981", salesTag, 1);
            drawSignboard3D(13.0, 14.1, "5. قسم المبيعات ورصيف الصرف", "معتمدة: " + (hudData.invoices_approved || 0) + " | مسودة: " + (hudData.invoices_draft || 0), "#064e3b", "#10b981", salesTag);

            const custTrucks = [];
            const seenCustTruck = {};
            salesInvoices.forEach(function (inv) {
                if (inv.status !== "APPROVED") return;
                if (!seenCustTruck[inv.customer_id]) {
                    seenCustTruck[inv.customer_id] = {
                        customer_id: inv.customer_id,
                        customer_name: inv.customer_name,
                        invoices: [],
                    };
                    custTrucks.push(seenCustTruck[inv.customer_id]);
                }
                seenCustTruck[inv.customer_id].invoices.push(inv);
            });
            const visibleCustTrucks = custTrucks.slice(0, 4);
            if (visibleCustTrucks.length) {
                visibleCustTrucks.forEach(function (ct, idx) {
                    const col = idx % 2, row = Math.floor(idx / 2);
                    const tx = visibleCustTrucks.length === 1 ? 13.0 : (10.2 + col * 5.2);
                    const tz = visibleCustTrucks.length <= 2 ? 4.8 : (2.2 + row * 5.6);
                    const firstInv = ct.invoices[0];
                    const subTxt = ct.invoices.length > 1
                        ? (ct.invoices.length + " فواتير معتمدة • آخرها " + firstInv.invoice_number)
                        : (firstInv.invoice_number + " • " + firstInv.payment_type_label + " (" + firstInv.total_amount + " " + firstInv.currency_code + ")");
                    drawTruckHD({
                        x: tx, z: tz, facingSouth: false,
                        hitTag: {
                            kind: "sales_customer_truck",
                            customerId: ct.customer_id,
                            customerName: ct.customer_name,
                            invoiceId: firstInv.id,
                            label: "عربية العميل: " + ct.customer_name + " (" + ct.invoices.length + " فاتورة)",
                        },
                        boxColor: "#ecfdf5", boxTrim: "#10b981", cabColor: "#047857", cabLight: "#34d399",
                        badgeBg: "rgba(6, 78, 59, 0.95)",
                        topTitle: ct.customer_name,
                        subTitle: subTxt,
                    });
                });
            } else {
                drawTruckHD({
                    x: 12.8, z: 4.5, facingSouth: false, hitTag: salesTag,
                    boxColor: "#ecfdf5", boxTrim: "#10b981", cabColor: "#047857", cabLight: "#34d399",
                    badgeBg: "rgba(6, 78, 59, 0.95)",
                    topTitle: "رصيف الشحن جاهز",
                    subTitle: "اضغط لإنشاء فاتورة بيع",
                });
            }

            const salesRole = { jacket: "#10b981", jacketDark: "#047857", stripe: "#fef08a", helmet: "#facc15", helmetTop: "#fef08a" };
            drawWorkerHD(8.2, 12.0, salesRole, 0.9, "صرف ومبيعات", salesTag);
            drawWorkerHD(16.6, 12.2, salesRole, 2.5, "تحميل", salesTag);

            // ==============================================================
            // ZONE 6 (BACK-RIGHT — INSIDE FACTORY WALL): قسم الإحصاء والبيانات
            // ==============================================================
            const kpiTag = { kind: "station", station: "analytics", label: "6. قسم الإحصاء والبيانات — اضغط لعرض الأرقام" };
            pushQuad([6.5, 0.01, 15.2], [19.6, 0.01, 15.2], [19.6, 0.01, 28.0], [6.5, 0.01, 28.0], "#ede9fe", "#7c3aed", kpiTag, 1);
            // Interior Glass/Steel Partition Wall around Control Room (inside factory building!)
            drawBox3D(6.5, 0.02, 21.6, 0.22, 1.5, 12.4, { side: "#a78bfa", top: "#ddd6fe" }, kpiTag);
            drawBox3D(13.0, 0.02, 15.2, 12.6, 0.65, 0.22, { side: "#7c3aed", top: "#c4b5fd" }, kpiTag);
            // Twin Operator Consoles & Illuminated Factory Statistics Wall Display
            pushGroundShadow(13.0, 21.0, 4.5, 2.2);
            drawBox3D(10.6, 0.02, 20.8, 3.0, 0.85, 1.4, { side: "#312e81", top: "#a5b4fc" }, kpiTag);
            drawBox3D(15.4, 0.02, 20.8, 3.0, 0.85, 1.4, { side: "#312e81", top: "#a5b4fc" }, kpiTag);
            drawBox3D(13.0, 0.02, 24.8, 8.2, 1.85, 0.45, { side: "#1e1b4b", top: "#818cf8" }, kpiTag, "#a78bfa");

            const mgrRole = { jacket: "#6d28d9", jacketDark: "#4c1d95", stripe: "#fde047", helmet: "#f8fafc", helmetTop: "#ffffff" };
            drawWorkerHD(10.8, 18.8, mgrRole, 0.5, "محلل إنتاج", kpiTag);
            drawWorkerHD(15.2, 18.8, mgrRole, 2.1, "مراقب مبيعات", kpiTag);

            drawSignboard3D(
                13.0, 27.2,
                "6. مكتب الإحصاء والتقارير",
                (Number(hudData.unread_reports_count || 0) > 0
                    ? ("🔔 " + hudData.unread_reports_count + " إشعار تقرير جديد | ")
                    : "") + "استلام: " + (hudData.receiving_total || 0) + " | إنتاج: " + (hudData.production_total || 0),
                "#3b0764", Number(hudData.unread_reports_count || 0) > 0 ? "#f59e0b" : "#a855f7", kpiTag
            );

            // ==============================================================
            // ZONE 7 (STANDALONE WING ON RIGHT): مكتب الفواتير والحسابات
            // ==============================================================
            const accTag = {
                kind: "station",
                station: "accounts",
                label: "7. مكتب الفواتير والحسابات — متبقي على العملاء: " + (hudData.total_approved_base_remaining || "0.000"),
            };
            // Paved Executive Office Floor + Connecting Walkway to Sales Dock
            pushQuad([19.8, 0.015, 4.5], [21.2, 0.015, 4.5], [21.2, 0.015, 8.8], [19.8, 0.015, 8.8], "#fef08a", "#ca8a04", accTag, 1);
            pushQuad([20.8, 0.01, -0.6], [30.8, 0.01, -0.6], [30.8, 0.01, 28.0], [20.8, 0.01, 28.0], "#fefce8", "#eab308", accTag, 1.5);
            // Glass & Gold-Trimmed Standalone Office Walls (with doorway at z = 4.6..8.6)
            const offWallCol = { side: "#78350f", front: "#b45309", back: "#451a03", top: "#fde68a" };
            drawBox3D(30.8, 0, 13.7, 0.35, 2.2, 28.8, offWallCol, accTag);
            drawBox3D(25.8, 0, 28.0, 10.3, 2.2, 0.35, offWallCol, accTag);
            drawBox3D(25.8, 0, -0.6, 10.3, 2.2, 0.35, offWallCol, accTag);
            drawBox3D(20.8, 0, 1.9, 0.32, 2.2, 5.2, offWallCol, accTag);
            drawBox3D(20.8, 0, 18.4, 0.32, 2.2, 19.2, offWallCol, accTag);
            // Customer Service / Cashier Desk (Front Half of Office)
            pushGroundShadow(25.6, 8.5, 2.8, 1.5);
            drawBox3D(25.6, 0.02, 8.5, 4.8, 0.92, 1.45, { side: "#0f766e", top: "#99f6e4" }, accTag, "#0f172a");
            drawBox3D(24.0, 0.94, 8.5, 0.85, 0.45, 0.45, { side: "#1e293b", top: "#38bdf8" }, accTag); // Monitor 1
            drawBox3D(27.2, 0.94, 8.5, 0.85, 0.45, 0.45, { side: "#1e293b", top: "#38bdf8" }, accTag); // Monitor 2
            // Chief Accountant Ledger Desk + Treasury Safe Vault (Back Half of Office)
            pushGroundShadow(24.8, 19.2, 2.4, 1.4);
            drawBox3D(24.6, 0.02, 19.2, 4.2, 0.90, 1.4, { side: "#92400e", top: "#fde68a" }, accTag, "#451a03");
            drawBox3D(28.4, 0.02, 22.8, 2.4, 1.75, 2.2, { side: "#064e3b", top: "#10b981" }, accTag, "#fbbf24"); // Treasury Vault
            drawBox3D(28.4, 0.45, 21.65, 0.65, 0.65, 0.14, { side: "#fbbf24", top: "#fef08a" }, accTag); // Vault Wheel/Lock

            const accRole1 = { jacket: "#ca8a04", jacketDark: "#a16207", stripe: "#fef08a", helmet: "#ffffff", helmetTop: "#fef9c3" };
            const accRole2 = { jacket: "#0f766e", jacketDark: "#115e59", stripe: "#fde047", helmet: "#ffffff", helmetTop: "#ccfbf1" };
            drawWorkerHD(25.6, 10.6, accRole2, 0.7, "أمين خزينة", accTag);
            drawWorkerHD(24.6, 17.2, accRole1, 2.0, "محاسب عملاء", accTag);

            drawSignboard3D(
                25.8, 27.0,
                "7. مكتب الفواتير والحسابات",
                "مسدد: " + (hudData.total_approved_base_paid || "0") + " | متبقي: " + (hudData.total_approved_base_remaining || "0"),
                "#78350f", "#f59e0b", accTag
            );

            // ==============================================================
            // ANIMATED FORKLIFT (Parked cleanly until active transfer)
            // ==============================================================
            let fkX = 0.0, fkZ = 15.0, fkLabel = "", fkColor = null;
            if (activeForkliftAnim) {
                const elapsed = timeSec - activeForkliftAnim.startTime;
                if (elapsed <= activeForkliftAnim.duration) {
                    const p = Math.max(0, Math.min(1, elapsed / activeForkliftAnim.duration));
                    const ease = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
                    fkX = activeForkliftAnim.fromX + (activeForkliftAnim.toX - activeForkliftAnim.fromX) * ease;
                    fkZ = activeForkliftAnim.fromZ + (activeForkliftAnim.toZ - activeForkliftAnim.fromZ) * ease;
                    fkLabel = activeForkliftAnim.label;
                    fkColor = activeForkliftAnim.color;
                } else {
                    activeForkliftAnim = null;
                }
            }
            drawForkliftHD(fkX, fkZ, fkLabel, fkColor);
        }

        function buildRoomScene(node) {
            const b = computeRoomBounds(node);
            const roomW = b.roomW, roomLen = b.roomLen, halfW = roomW * 0.5;
            const children = node.children || [];
            const lots = node.direct_lots || [];
            const activeBg = getRoomActiveBatchGroup(node);

            pushQuad([-halfW, 0, 0], [halfW, 0, 0], [halfW, 0, roomLen], [-halfW, 0, roomLen], "#dff3fc", "#0284c7", null, 1.5);
            // Interior frost zone floor frame strictly inside walls
            pushQuad([-halfW + 0.55, 0.01, 0.65], [halfW - 0.55, 0.01, 0.65], [halfW - 0.55, 0.01, roomLen - 0.65], [-halfW + 0.55, 0.01, roomLen - 0.65], "#e8f6fd", "#7dd3fc", null, 1);

            drawBox3D(-halfW, 0, roomLen * 0.5, 0.28, 2.2, roomLen, { side: "#94a3b8", top: "#f8fafc" }, null, "#475569");
            drawBox3D(halfW, 0, roomLen * 0.5, 0.28, 2.2, roomLen, { side: "#94a3b8", top: "#f8fafc" }, null, "#475569");
            drawBox3D(0, 0, roomLen, roomW + 0.28, 2.2, 0.28, { side: "#94a3b8", top: "#f8fafc" }, null, "#475569");
            drawBox3D(-halfW * 0.68, 0, 0, roomW * 0.64, 1.55, 0.24, { side: "#cbd5e1", top: "#e2e8f0" });
            drawBox3D(halfW * 0.68, 0, 0, roomW * 0.64, 1.55, 0.24, { side: "#cbd5e1", top: "#e2e8f0" });

            if (activeBg) {
                drawSignboard3D(
                    0, roomLen - 0.65,
                    node.name + " / دفعة " + activeBg.batch_code,
                    activeBg.lots.length + " بالتة منتج • " + activeBg.total_kg + " كجم" + (activeBg.has_reserved ? (" (محجوز " + activeBg.reserved_kg + ")") : ""),
                    "#0f766e", "#5eead4", null
                );
            } else {
                const batchesCount = groupLotsByBatch(lots).length;
                const capSub = node.capacity_kg !== null
                    ? (" | إشغال " + node.percent + "% • متبقي " + node.remaining_kg + " كجم" + (node.state === "full" ? " (ممتلئة)" : (node.state === "near" ? " (أوشكت على الامتلاء)" : "")))
                    : " | سعة مفتوحة";
                drawSignboard3D(
                    0, roomLen - 0.65,
                    node.name + " (" + node.type_label + ")",
                    "إجمالي: " + node.total_used_kg + " كجم | " + batchesCount + " دفعة" + capSub,
                    node.state === "full" ? "#7f1d1d" : (node.state === "near" ? "#78350f" : "#0c4a6e"),
                    node.state === "full" ? "#ef4444" : (node.state === "near" ? "#f59e0b" : "#38bdf8"),
                    null
                );
            }

            if (children.length && !activeBg) {
                children.forEach(function (child, idx) {
                    const row = Math.floor(idx / b.childCols), col = idx % b.childCols;
                    const cx = b.childCols === 1 ? 0 : (col === 0 ? -(b.childW * 0.5 + 0.55) : (b.childW * 0.5 + 0.55));
                    const cz = b.childrenStartZ + row * b.childStepZ;
                    drawFreezerUnitOverhead(child, cx, cz, b.childW, b.childD);
                });
            }

            if (activeBg) {
                activeBg.lots.forEach(function (lot, idx) {
                    const col = idx % b.lotCols, row = Math.floor(idx / b.lotCols);
                    const lx = (col - (b.lotCols - 1) * 0.5) * b.stepX;
                    const lz = b.itemsStartZ + row * b.stepZ;
                    const isSel = selectedLot && selectedLot.balance_id === lot.balance_id;
                    pushQuad([lx - 1.05, 0.015, lz - 0.85], [lx + 1.05, 0.015, lz - 0.85], [lx + 1.05, 0.015, lz + 0.85], [lx - 1.05, 0.015, lz + 0.85], "#cffafe", "#0891b2");
                    drawLotPalletHD(lx, 0.02, lz, lot, {
                        kind: "lot",
                        lot: lot,
                        locationCode: node.code,
                        label: lot.species_name + " (" + lot.lot_code + ") — " + lot.quantity_kg + " كجم" + (lot.is_reserved ? " [محجوز]" : ""),
                    }, isSel);
                });
            } else if (lots.length) {
                const batches = groupLotsByBatch(lots);
                batches.forEach(function (bg, idx) {
                    const col = idx % b.lotCols, row = Math.floor(idx / b.lotCols);
                    const bx = (col - (b.lotCols - 1) * 0.5) * b.stepX;
                    const bz = b.itemsStartZ + row * b.stepZ;
                    pushQuad([bx - 1.25, 0.015, bz - 0.95], [bx + 1.25, 0.015, bz - 0.95], [bx + 1.25, 0.015, bz + 0.95], [bx - 1.25, 0.015, bz + 0.95], bg.has_reserved ? "#fef3c7" : "#ccfbf1", bg.has_reserved ? "#f59e0b" : "#0d9488");
                    drawBatchCrateHD(bx, 0.02, bz, bg, {
                        kind: "freezer_batch",
                        nodeId: node.id,
                        batchId: bg.batch_id,
                        batchCode: bg.batch_code,
                        label: "دفعة " + bg.batch_code + " (" + bg.lots.length + " منتج • " + bg.total_kg + " كجم) — اضغط لفتح المنتجات",
                    });
                });
            }
        }

        function buildAllProductsOverheadScene() {
            const b = computeAllProductsBounds();
            const halfW = b.roomW * 0.5;
            pushQuad([-halfW, 0, 0], [halfW, 0, 0], [halfW, 0, b.roomLen], [-halfW, 0, b.roomLen], "#d8effa", "#0284c7", null, 1.5);
            drawSignboard3D(0, b.roomLen - 0.6, "كل المنتجات داخل الفريزرات", allFreezerLots.length + " بالتة نشط", "#0c4a6e", "#38bdf8", null);
            allFreezerLots.forEach(function (entry, idx) {
                const col = idx % b.cols, row = Math.floor(idx / b.cols);
                const lx = (col - (b.cols - 1) * 0.5) * b.stepX;
                const lz = 2.6 + row * 3.2;
                const isSel = selectedLot && selectedLot.balance_id === entry.lot.balance_id;
                drawLotPalletHD(lx, 0.02, lz, entry.lot, {
                    kind: "lot",
                    lot: entry.lot,
                    locationCode: entry.locationCode,
                    label: entry.locationName + " • " + entry.lot.species_name + " (" + entry.lot.quantity_kg + " كجم)",
                }, isSel);
            });
        }

        // Framerate-Independent Render Loop (Cached Gradients, Backface Culled, Tab-Idle Safe)
        let lastTs = performance.now();
        let cachedBgGrad = null;
        let cachedGradH = -1;
        let lastDrawTs = 0;
        let activeInteractUntil = 0;
        function markCanvasActive(ms) {
            const until = performance.now() + (ms || 450);
            if (until > activeInteractUntil) activeInteractUntil = until;
        }
        function renderFrame(nowTs) {
            if (document.hidden) {
                lastTs = nowTs;
                window.requestAnimationFrame(renderFrame);
                return;
            }
            const isInteracting = Boolean(
                targetGlide
                || pointerMap.size > 0
                || supplierDriveAnim
                || activeForkliftAnim
                || Math.abs(camVel.x) > 0.008
                || Math.abs(camVel.z) > 0.008
                || nowTs < activeInteractUntil
            );
            if (isCoarseMobile && !isInteracting) {
                const minInterval = (drawerEl && drawerEl.classList.contains("is-open")) ? 110 : 48;
                if (nowTs - lastDrawTs < minInterval) {
                    window.requestAnimationFrame(renderFrame);
                    return;
                }
            }
            lastDrawTs = nowTs;
            const dt = Math.min(0.06, Math.max(0.001, (nowTs - lastTs) / 1000));
            lastTs = nowTs;
            timeSec += dt;
            fanAngle += dt * 4.5;
            conveyorOffset += dt * 0.85;

            if (targetGlide) {
                const k = 1 - Math.exp(-8.5 * dt);
                cam.x += (targetGlide.x - cam.x) * k;
                cam.y += (targetGlide.y - cam.y) * k;
                cam.z += (targetGlide.z - cam.z) * k;
                cam.yaw += (targetGlide.yaw - cam.yaw) * k;
                cam.pitch += (targetGlide.pitch - cam.pitch) * k;
                if (
                    Math.abs(targetGlide.x - cam.x) < 0.04 &&
                    Math.abs(targetGlide.y - cam.y) < 0.04 &&
                    Math.abs(targetGlide.z - cam.z) < 0.04 &&
                    Math.abs(targetGlide.yaw - cam.yaw) < 0.005 &&
                    Math.abs(targetGlide.pitch - cam.pitch) < 0.005
                ) {
                    const done = targetGlide.onDone;
                    cam.x = targetGlide.x; cam.y = targetGlide.y; cam.z = targetGlide.z;
                    cam.yaw = targetGlide.yaw; cam.pitch = targetGlide.pitch;
                    targetGlide = null;
                    if (done) done();
                }
            } else if (Math.abs(camVel.x) > 0.001 || Math.abs(camVel.z) > 0.001) {
                const damp = Math.exp(-9 * dt);
                camPanOffset.x = Math.max(-18, Math.min(18, camPanOffset.x + camVel.x * dt * 20));
                camPanOffset.z = Math.max(-18, Math.min(18, camPanOffset.z + camVel.z * dt * 20));
                cam.x += camVel.x * dt * 20;
                cam.z += camVel.z * dt * 20;
                camVel.x *= damp;
                camVel.z *= damp;
            }

            const w = cachedW, h = cachedH;
            if (!cachedBgGrad || cachedGradH !== h) {
                cachedBgGrad = ctx.createLinearGradient(0, 0, 0, h);
                cachedBgGrad.addColorStop(0, "#05192b");
                cachedBgGrad.addColorStop(0.55, "#0a2740");
                cachedBgGrad.addColorStop(1, "#0f3452");
                cachedGradH = h;
            }
            ctx.fillStyle = cachedBgGrad;
            ctx.fillRect(0, 0, w, h);

            framePolys = [];
            frameSprites = [];

            if (showAllProducts) {
                buildAllProductsOverheadScene();
            } else if (currentNodeId !== null && nodeById[currentNodeId]) {
                buildRoomScene(nodeById[currentNodeId]);
            } else {
                buildFactoryOverviewScene();
            }

            const f = Math.min(w, h) * 0.92;
            const vm = getViewportMode();

            framePolys.sort(function (a, b) { return b.depth - a.depth; });
            hitRegions = [];
            ctx.lineWidth = 1;
            for (let i = 0; i < framePolys.length; i++) {
                const poly = framePolys[i];
                const cpts = poly.camPts;
                const n = cpts.length;
                const scr = new Array(n);
                let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
                ctx.beginPath();
                for (let j = 0; j < n; j++) {
                    const sp = projectCam(cpts[j], w, h, f);
                    scr[j] = sp;
                    if (sp.x < minX) minX = sp.x;
                    if (sp.x > maxX) maxX = sp.x;
                    if (sp.y < minY) minY = sp.y;
                    if (sp.y > maxY) maxY = sp.y;
                    if (j === 0) ctx.moveTo(sp.x, sp.y);
                    else ctx.lineTo(sp.x, sp.y);
                }
                ctx.closePath();
                ctx.fillStyle = poly.fill;
                ctx.fill();
                if (poly.stroke) {
                    ctx.strokeStyle = poly.stroke;
                    ctx.stroke();
                }
                if (poly.hitTag) {
                    hitRegions.push({ pts: scr, tag: poly.hitTag, minX: minX, maxX: maxX, minY: minY, maxY: maxY });
                }
            }

            frameSprites.sort(function (a, b) { return b.depth - a.depth; });
            for (let i = 0; i < frameSprites.length; i++) {
                const sp = frameSprites[i];
                sp.drawFn(projectCam(sp.camPt, w, h, f), vm);
            }

            window.requestAnimationFrame(renderFrame);
        }

        // ------------------------------------------------------------------
        // Pointer Drag (Pan with Inertia), Wheel Zoom & Click Hit Testing
        // ------------------------------------------------------------------
        function pointInPoly(px, py, pts) {
            let inside = false;
            for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
                const xi = pts[i].x, yi = pts[i].y;
                const xj = pts[j].x, yj = pts[j].y;
                const intersect = ((yi > py) !== (yj > py)) && (px < ((xj - xi) * (py - yi)) / ((yj - yi) || 1e-9) + xi);
                if (intersect) inside = !inside;
            }
            return inside;
        }

        function findHit(x, y) {
            for (let i = hitRegions.length - 1; i >= 0; i--) {
                const hr = hitRegions[i];
                if (x < hr.minX || x > hr.maxX || y < hr.minY || y > hr.maxY) continue;
                if (pointInPoly(x, y, hr.pts)) return hr.tag;
            }
            return null;
        }

        const MIN_CAM_ZOOM = 0.30;
        const MAX_CAM_ZOOM = 2.15;
        function clampZoom(z) {
            return Math.max(MIN_CAM_ZOOM, Math.min(MAX_CAM_ZOOM, z));
        }

        const pointerMap = new Map();
        let dragState = null;
        let pinchState = null;

        function getCanvasLocalPoint(ev) {
            const rect = canvas.getBoundingClientRect();
            return { x: ev.clientX - rect.left, y: ev.clientY - rect.top };
        }

        function getTwoPointerMetrics() {
            const pts = Array.from(pointerMap.values());
            if (pts.length < 2) return null;
            const a = pts[0], b = pts[1];
            return {
                dist: Math.max(12, Math.hypot(b.x - a.x, b.y - a.y)),
                cx: (a.x + b.x) * 0.5,
                cy: (a.y + b.y) * 0.5,
            };
        }

        if (hasCanvas) {
            canvas.addEventListener("pointerdown", function (ev) {
            const pt = getCanvasLocalPoint(ev);
            pointerMap.set(ev.pointerId, pt);
            try {
                if (canvas.setPointerCapture) canvas.setPointerCapture(ev.pointerId);
            } catch (_e) { /* ignore unsupported capture */ }
            camVel.x = 0; camVel.z = 0;
            markCanvasActive(600);
            if (pointerMap.size >= 2) {
                pinchState = getTwoPointerMetrics();
                if (dragState) dragState.moved = true;
                targetGlide = null;
            } else {
                pinchState = null;
                dragState = { pointerId: ev.pointerId, x: pt.x, y: pt.y, moved: false, multi: false };
            }
        });

        canvas.addEventListener("pointermove", function (ev) {
            const pt = getCanvasLocalPoint(ev);
            if (pointerMap.has(ev.pointerId)) {
                pointerMap.set(ev.pointerId, pt);
            }
            if (pointerMap.size >= 2) {
                const m = getTwoPointerMetrics();
                if (m && pinchState) {
                    targetGlide = null;
                    markCanvasActive(600);
                    const ratio = pinchState.dist / m.dist;
                    if (isFinite(ratio) && ratio > 0) {
                        camPanOffset.zoom = clampZoom(camPanOffset.zoom * ratio);
                        const pose = cameraPoseForState();
                        cam.y = pose.y;
                        cam.z = pose.z;
                    }
                    const dx = m.cx - pinchState.cx;
                    const dy = m.cy - pinchState.cy;
                    const cy = Math.cos(cam.yaw);
                    const sy = Math.sin(cam.yaw);
                    const rawX = -dx * 0.032;
                    const rawZ = dy * 0.032;
                    const stepX = rawX * cy - rawZ * sy;
                    const stepZ = rawX * sy + rawZ * cy;
                    camPanOffset.x = Math.max(-22, Math.min(22, camPanOffset.x + stepX));
                    camPanOffset.z = Math.max(-22, Math.min(22, camPanOffset.z + stepZ));
                    cam.x += stepX;
                    cam.z += stepZ;
                    pinchState = m;
                    if (dragState) {
                        dragState.moved = true;
                        dragState.multi = true;
                    }
                } else if (m) {
                    pinchState = m;
                }
                return;
            }
            if (dragState && dragState.pointerId === ev.pointerId) {
                const dx = pt.x - dragState.x;
                const dy = pt.y - dragState.y;
                if (dragState.moved || Math.hypot(dx, dy) > 6) {
                    dragState.moved = true;
                    targetGlide = null;
                    markCanvasActive(500);
                    const panScale = 0.034 * Math.max(0.55, camPanOffset.zoom);
                    const rawX = -dx * panScale;
                    const rawZ = dy * panScale;
                    const cy = Math.cos(cam.yaw);
                    const sy = Math.sin(cam.yaw);
                    const stepX = rawX * cy - rawZ * sy;
                    const stepZ = rawX * sy + rawZ * cy;
                    camPanOffset.x = Math.max(-22, Math.min(22, camPanOffset.x + stepX));
                    camPanOffset.z = Math.max(-22, Math.min(22, camPanOffset.z + stepZ));
                    cam.x += stepX;
                    cam.z += stepZ;
                    camVel.x = stepX;
                    camVel.z = stepZ;
                    dragState.x = pt.x;
                    dragState.y = pt.y;
                    return;
                }
            }
            if (ev.pointerType === "touch") return;
            const hit = findHit(pt.x, pt.y);
            canvas.style.cursor = hit ? "pointer" : "grab";
            if (hoverTipEl) {
                if (hit && hit.label) {
                    hoverTipEl.textContent = hit.label;
                    hoverTipEl.style.display = "block";
                } else {
                    hoverTipEl.style.display = "none";
                }
            }
        });

        function releasePointer(ev) {
            pointerMap.delete(ev.pointerId);
            if (pointerMap.size < 2) pinchState = null;
            if (pointerMap.size === 1) {
                const entry = pointerMap.entries().next().value;
                if (entry) {
                    dragState = { pointerId: entry[0], x: entry[1].x, y: entry[1].y, moved: true, multi: true };
                }
            }
        }

        canvas.addEventListener("pointercancel", function (ev) {
            releasePointer(ev);
            if (pointerMap.size === 0) dragState = null;
        });

        canvas.addEventListener("pointerup", function (ev) {
            const pt = getCanvasLocalPoint(ev);
            const wasDrag = dragState && (dragState.moved || dragState.multi);
            releasePointer(ev);
            if (pointerMap.size === 0) dragState = null;
            if (wasDrag) return;
            const hit = findHit(pt.x, pt.y);
            if (!hit) return;

            if (hit.kind === "supplier_truck") {
                selectedSupplierId = hit.supplierId;
                supplierDriveAnim = { supplierId: hit.supplierId, startTime: timeSec, duration: 1.25 };
                focusStation("receiving", "receiving");
                showToast("دخلت شاحنة المورّد '" + hit.supplier.name + "' وتم قفل اسم المورد لمنع التغيير بالخطأ.");
            } else if (hit.kind === "pending_receiving_batch") {
                selectedReceivingBatchId = hit.batchId;
                focusStation("qc", "qc");
            } else if (hit.kind === "pending_production_batch") {
                selectedProdBatchId = hit.batchId;
                prodSubTab = "pack";
                focusStation("production", "production");
            } else if (hit.kind === "station") {
                if (hit.station === "freezers") focusStation("freezers", "default");
                else focusStation(hit.station, hit.station);
            } else if (hit.kind === "node") {
                enterNode(hit.nodeId);
            } else if (hit.kind === "freezer_batch") {
                enterFreezerBatch(hit.nodeId, hit.batchId, hit.batchCode);
                if (drawerEl) drawerEl.classList.add("is-open");
            } else if (hit.kind === "lot") {
                selectedLot = hit.lot;
                drawerMode = "lot";
                syncUI();
                if (drawerEl) drawerEl.classList.add("is-open");
            } else if (hit.kind === "sales_customer_truck" || hit.kind === "sales_invoice_truck") {
                selectedInvoiceId = hit.invoiceId;
                salesCreatingNew = false;
                const hitInv = salesInvoices.find(function (x) { return x.id === hit.invoiceId; });
                salesWizardStep = (hitInv && hitInv.status === "APPROVED") ? 4 : 2;
                focusStation("sales", "sales");
                if (hit.customerName) {
                    showToast("عربية العميل '" + hit.customerName + "' — تم فتح فواتيره.");
                }
            }
        });

            canvas.addEventListener("wheel", function (ev) {
                ev.preventDefault();
                targetGlide = null;
                markCanvasActive(450);
                const delta = ev.deltaY > 0 ? 0.09 : -0.09;
                camPanOffset.zoom = clampZoom(camPanOffset.zoom + delta);
                const p = cameraPoseForState();
                cam.y = p.y;
                cam.z = p.z;
            }, { passive: false });
        }

        // ------------------------------------------------------------------
        // Drawer Helpers & Locked Forms
        // ------------------------------------------------------------------
        function lockedBoxHtml(label, valueText) {
            return '<div class="form-group" style="grid-column:1/-1;">' +
                '<label class="form-label">' + esc(label) + '</label>' +
                '<div class="f3d-locked-field">' +
                    '<span>' + esc(valueText) + '</span>' +
                    '<span class="f3d-locked-pill">🔒 مقفول تلقائياً</span>' +
                '</div>' +
            '</div>';
        }

        function setButtonLoading(btn, loading, normalLabel) {
            if (!btn) return;
            btn.disabled = !!loading;
            btn.textContent = loading ? "جاري التنفيذ..." : normalLabel;
        }

        function attachAjaxForm(formId, buildUrl, afterSuccess, errorBoxId) {
            const form = document.getElementById(formId);
            if (!form) return;
            form.addEventListener("submit", async function (ev) {
                ev.preventDefault();
                const errBox = document.getElementById(errorBoxId || (formId + "-err"));
                if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
                const submitBtn = form.querySelector("button[type='submit']");
                const origTxt = submitBtn ? submitBtn.textContent : "حفظ";
                setButtonLoading(submitBtn, true, origTxt);
                try {
                    const url = typeof buildUrl === "function" ? buildUrl(form) : buildUrl;
                    const res = await postAction(url, new FormData(form));
                    if (afterSuccess) await afterSuccess(res, form);
                    applyServerState(res.state);
                    showToast(res.message || "تم التسجيل بنجاح.", "success");
                    if (res.warning) showToast(res.warning, "warning");
                    if (Array.isArray(res.warnings)) {
                        res.warnings.forEach(function (w) { if (w) showToast(w, "warning"); });
                    }
                } catch (err) {
                    if (errBox) {
                        errBox.textContent = err.message;
                        errBox.style.display = "block";
                    }
                    showToast(err.message, "error");
                } finally {
                    setButtonLoading(submitBtn, false, origTxt);
                }
            });
        }

        // 1) RECEIVING WORKFLOW (Locked Supplier!)
        function renderSitemapPanel() {
            insTitle.textContent = "🗺️ خريطة الموقع الشاملة (Sitemap)";
            insBadge.textContent = "جميع أقسام النظام";
            insBadge.className = "badge badge-primary";

            const sitemapGroups = [
                {
                    title: "1. قسم الاستلام والتوريدات",
                    color: "#0f766e",
                    links: [
                        { label: "📥 تسجيل كمية مستلمة وفاتورة", action: function () { rcvSubTab = "new"; focusStation("receiving", "receiving"); } },
                        { label: "🧾 فواتير الاستلام", action: function () { rcvSubTab = "invoices"; focusStation("receiving", "receiving"); } },
                        { label: "📊 إحصائيات الاستلام والموردين", action: function () { rcvSubTab = "stats"; focusStation("receiving", "receiving"); } },
                        { label: "👥 إدارة الموردين", href: "/parties/suppliers/" }
                    ]
                },
                {
                    title: "2. قسم الجودة والفرز (منفصل تمامًا)",
                    color: "#0284c7",
                    links: [
                        { label: "🧪 فحوصات الجودة والفرز (2D)", action: function () { focusStation("qc", "qc"); } },
                        { label: "📋 قائمة فحوصات الجودة", href: "/receiving/inspections/" },
                        { label: "⚖️ بنود الفرز والكميات", href: "/receiving/items/" }
                    ]
                },
                {
                    title: "3. الإنتاج والتبريد والمخزون",
                    color: "#7c3aed",
                    links: [
                        { label: "🏭 الإنتاج والتعبئة والبالتات", action: function () { focusStation("production", "production"); } },
                        { label: "❄️ الثلاجات والرفوف", action: function () { focusStation("freezers", "overview"); } },
                        { label: "📦 كل المنتجات بالثلاجات", action: function () { showAllProducts = true; activeStation = "overview"; drawerMode = "overview"; syncUI(); } },
                        { label: "🔄 التحويل بين الثلاجات", href: "/inventory/transfer/" },
                        { label: "📊 أرصدة المستودعات", href: "/inventory/balances/" }
                    ]
                },
                {
                    title: "4. المبيعات والحسابات والتقارير",
                    color: "#ca8a04",
                    links: [
                        { label: "🧾 المبيعات وفواتير البيع", action: function () { focusStation("sales", "sales"); } },
                        { label: "📒 مكتب الفواتير والحسابات", action: function () { focusStation("accounts", "accounts"); } },
                        { label: "👥 دليل العملاء", href: "/parties/customers/" },
                        { label: "📊 الإحصاء والتقارير والإشعارات", action: function () { focusStation("analytics", "analytics"); } },
                        { label: "🌍 تقرير المنتجات والدول", href: "/reports/products/" }
                    ]
                },
                {
                    title: "5. البيانات والتصدير والإعدادات",
                    color: "#334155",
                    links: [
                        { label: "📤 مركز التصدير والاستيراد (XLSX / PDF)", href: "/data-exchange/" },
                        { label: "⚙️ الإعدادات والبيانات الأساسية", href: "/settings/" },
                        { label: "💲 سجل أسعار البيع والشراء", href: "/catalog/products/prices/" },
                        { label: "💱 أسعار الصرف", href: "/catalog/exchange-rates/" }
                    ]
                }
            ];

            insSummary.innerHTML =
                '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:0.75rem;">' +
                sitemapGroups.map(function (grp, gIdx) {
                    return '<div class="f3d-op-section" style="border-top:3px solid ' + grp.color + ';">' +
                        '<div class="f3d-op-section-title"><span>' + esc(grp.title) + '</span></div>' +
                        '<div style="display:flex;flex-direction:column;gap:0.35rem;">' +
                        grp.links.map(function (lk, lIdx) {
                            if (lk.href) {
                                return '<a href="' + esc(lk.href) + '" class="btn btn-sm btn-secondary" style="justify-content:flex-start;text-align:right;">' + esc(lk.label) + ' &larr;</a>';
                            }
                            return '<button type="button" class="btn btn-sm btn-teal f3d-sitemap-btn" data-g="' + gIdx + '" data-l="' + lIdx + '" style="justify-content:flex-start;text-align:right;">' + esc(lk.label) + '</button>';
                        }).join("") +
                        '</div>' +
                    '</div>';
                }).join("") +
                '</div>';

            insTree.innerHTML =
                '<div class="f3d-op-section">' +
                    '<div class="f3d-op-section-title"><span>تدفق العمل بالنظام</span></div>' +
                    '<div class="muted" style="font-size:0.82rem;line-height:1.7;">' +
                        '1) <strong>الاستلام والتوريدات</strong> (مستقل عن الجودة + فواتير وإحصائيات الموردين)<br>' +
                        '2) <strong>الجودة والفرز</strong> (فحص الكميات المستلمة)<br>' +
                        '3) <strong>الإنتاج والتعبئة</strong> (توزيع البالتات)<br>' +
                        '4) <strong>الثلاجات والمخزون</strong> (غرف ورفوف التبريد)<br>' +
                        '5) <strong>المبيعات والحسابات</strong> (فواتير محلية وتصدير)' +
                    '</div>' +
                '</div>';

            insSummary.querySelectorAll(".f3d-sitemap-btn").forEach(function (btn) {
                btn.addEventListener("click", function () {
                    const g = Number(btn.getAttribute("data-g"));
                    const l = Number(btn.getAttribute("data-l"));
                    const item = sitemapGroups[g] && sitemapGroups[g].links[l];
                    if (item && typeof item.action === "function") item.action();
                });
            });
        }

        function renderAdvancedChartBlock(title, bars, donutSegments) {
            const maxVal = Math.max.apply(null, [1].concat((bars || []).map(function (b) { return Number(b.value) || 0; })));
            const barsHtml = (bars || []).map(function (b) {
                const v = Number(b.value) || 0;
                const pct = Math.max(2, Math.round((v / maxVal) * 100));
                return '<div style="margin-bottom:0.45rem;">' +
                    '<div style="display:flex;justify-content:space-between;font-size:0.76rem;margin-bottom:0.15rem;">' +
                        '<span><strong>' + esc(b.label) + '</strong></span>' +
                        '<span style="color:#0f766e;font-weight:700;">' + fmtNum(v.toFixed(2)) + (b.unit ? (' ' + esc(b.unit)) : '') + '</span>' +
                    '</div>' +
                    '<div style="height:11px;background:#e2e8f0;border-radius:999px;overflow:hidden;">' +
                        '<div style="height:100%;width:' + pct + '%;background:' + (b.color || 'linear-gradient(90deg,#0f766e,#14b8a6)') + ';border-radius:999px;transition:width 0.45s ease;"></div>' +
                    '</div>' +
                '</div>';
            }).join("");

            let donutHtml = "";
            if (donutSegments && donutSegments.length) {
                const totD = donutSegments.reduce(function (acc, s) { return acc + (Number(s.value) || 0); }, 0) || 1;
                let offset = 0;
                const r = 40, c = 2 * Math.PI * r;
                const circles = donutSegments.map(function (seg) {
                    const val = Number(seg.value) || 0;
                    const len = (val / totD) * c;
                    const dash = len.toFixed(2) + " " + (c - len).toFixed(2);
                    const el = '<circle cx="52" cy="52" r="' + r + '" fill="none" stroke="' + seg.color + '" stroke-width="14" stroke-dasharray="' + dash + '" stroke-dashoffset="' + (-offset).toFixed(2) + '"/>';
                    offset += len;
                    return el;
                }).join("");
                const legend = donutSegments.map(function (seg) {
                    const val = Number(seg.value) || 0;
                    const pct = Math.round((val / totD) * 100);
                    return '<div style="display:flex;align-items:center;gap:0.35rem;font-size:0.75rem;margin-bottom:0.2rem;">' +
                        '<span style="width:10px;height:10px;border-radius:3px;background:' + seg.color + ';display:inline-block;"></span>' +
                        '<span>' + esc(seg.label) + ': <strong>' + pct + '%</strong> (' + fmtNum(val.toFixed(1)) + ')</span>' +
                    '</div>';
                }).join("");
                donutHtml = '<div style="display:flex;align-items:center;gap:0.9rem;flex-wrap:wrap;background:#f8fafc;padding:0.55rem;border-radius:10px;border:1px solid #e2e8f0;margin-top:0.5rem;">' +
                    '<svg width="104" height="104" viewBox="0 0 104 104" style="transform:rotate(-90deg);flex-shrink:0;">' +
                        '<circle cx="52" cy="52" r="' + r + '" fill="none" stroke="#e2e8f0" stroke-width="14"/>' + circles +
                    '</svg>' +
                    '<div style="flex:1;min-width:150px;">' + legend + '</div>' +
                '</div>';
            }

            return '<div class="f3d-op-section" style="border-color:#0f766e;background:linear-gradient(135deg,#f0fdfa,#ffffff);">' +
                '<div class="f3d-op-section-title"><span>📈 ' + esc(title) + '</span><span class="badge badge-primary">رسم بياني تفاعلي</span></div>' +
                (barsHtml || '<p class="muted" style="font-size:0.8rem;">لا توجد بيانات كافية للرسم البياني.</p>') +
                donutHtml +
            '</div>';
        }

        let selectedRcvBatchForInvoiceId = null;

        function renderReceivingPanel() {
            insTitle.textContent = "1. قسم الاستلام والتوريدات (منفصل عن الجودة)";
            insBadge.textContent = "الاستلام";
            insBadge.className = "badge badge-warning";

            const filteredSuppliers = activeSuppliers.filter(function (s) {
                if (rcvSupFilter === "own") return Boolean(s.is_company_owned);
                if (rcvSupFilter === "ext") return !s.is_company_owned;
                return true;
            });
            const curSup = filteredSuppliers.find(function (s) { return s.id === selectedSupplierId; })
                || filteredSuppliers[0]
                || activeSuppliers[0]
                || null;
            if (curSup) selectedSupplierId = curSup.id;

            const uninvoicedBatches = receivingBatches.filter(function (b) { return !b.has_invoice; });

            const tabBarHtml =
                '<div style="display:flex;gap:0.35rem;flex-wrap:wrap;margin-bottom:0.6rem;">' +
                    '<button type="button" id="f3d-rcv-tab-new" class="btn btn-sm ' + (rcvSubTab === "new" ? "btn-primary" : "btn-secondary") + '" style="flex:1;">📥 تسجيل كمية مستلمة (BOXs)</button>' +
                    '<button type="button" id="f3d-rcv-tab-inv" class="btn btn-sm ' + (rcvSubTab === "invoices" ? "btn-primary" : "btn-secondary") + '" style="flex:1;">🧾 فواتير الاستلام (' + receivingInvoices.length + ')</button>' +
                    '<button type="button" id="f3d-rcv-tab-stats" class="btn btn-sm ' + (rcvSubTab === "stats" ? "btn-primary" : "btn-secondary") + '" style="flex:1;">📊 إحصائيات وحسابات الموردين</button>' +
                '</div>';

            if (rcvSubTab === "invoices") {
                const targetBatch = uninvoicedBatches.find(function (b) { return b.id === selectedRcvBatchForInvoiceId; })
                    || uninvoicedBatches[0]
                    || null;
                if (targetBatch) selectedRcvBatchForInvoiceId = targetBatch.id;

                const batchOpts = uninvoicedBatches.map(function (b) {
                    const wt = parseFloat(b.received_weight_kg || "0") > 0 ? fmtNum(b.received_weight_kg) : fmtNum(b.total_received_kg);
                    return '<option value="' + b.id + '"' + (targetBatch && targetBatch.id === b.id ? ' selected' : '') + '>' +
                        esc(b.batch_code) + ' — ' + esc(b.supplier_name) + ' (' + b.box_count + ' BOX • ' + wt + ' كجم)' +
                    '</option>';
                }).join("");

                const defWt = targetBatch
                    ? (parseFloat(targetBatch.received_weight_kg || "0") > 0 ? targetBatch.received_weight_kg : targetBatch.total_received_kg)
                    : "0";

                insSummary.innerHTML =
                    tabBarHtml +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>إنشاء فاتورة استلام على كمية مستلمة</span><span class="badge badge-warning">' + uninvoicedBatches.length + ' بانتظار الفوترة</span></div>' +
                        '<div id="f3d-rcvinv-err" class="f3d-error-box" style="display:none;"></div>' +
                        (uninvoicedBatches.length ? '<form id="f3d-rcvinv-create-form" class="form-grid" style="gap:0.55rem;">' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">اختر الكمية المستلمة</label><select name="receiving_batch_id" id="f3d-rcvinv-batch-sel" class="form-select">' + batchOpts + '</select></div>' +
                            '<div class="form-group"><label class="form-label">رقم فاتورة الاستلام</label><input type="text" name="invoice_number" class="form-control" value="' + esc(suggestedArabicCode("فاتورة-استلام")) + '" required></div>' +
                            '<div class="form-group"><label class="form-label">تاريخ الفاتورة</label><input type="datetime-local" name="invoice_date" class="form-control" value="' + esc(cfg.defaultReceivedAt || nowInputValue(0)) + '"></div>' +
                            '<div class="form-group"><label class="form-label">إجمالي الوزن (كجم)</label><input type="number" step="0.001" min="0.001" name="total_weight_kg" id="f3d-rcvinv-wt" class="form-control" value="' + esc(fmtNum(defWt)) + '" required></div>' +
                            '<div class="form-group"><label class="form-label">سعر الكيلو</label><input type="number" step="0.001" min="0" name="unit_price" id="f3d-rcvinv-price" class="form-control" value="0" required></div>' +
                            '<div class="form-group"><label class="form-label">إجمالي الفاتورة</label><input type="number" step="0.001" min="0" name="total_amount" id="f3d-rcvinv-tot" class="form-control" value="0" required></div>' +
                            '<div class="form-group"><label class="form-label">نوع السداد</label><select name="payment_type" id="f3d-rcvinv-ptype" class="form-select"><option value="CREDIT">آجل (يُضاف لحساب المورّد)</option><option value="PAID">مدفوعة بالكامل</option></select></div>' +
                            '<div class="form-group"><label class="form-label">المبلغ المسدد</label><input type="number" step="0.001" min="0" name="paid_amount" id="f3d-rcvinv-paid" class="form-control" value="0"></div>' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">ملاحظات الفاتورة</label><input type="text" name="notes" class="form-control"></div>' +
                            '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-primary" style="width:100%;">إنشاء فاتورة الاستلام ✓</button></div>' +
                        '</form>' : '<p class="muted" style="font-size:0.84rem;">جميع الكميات المستلمة الحالية تم إصدار فواتير لها.</p>') +
                    '</div>' +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>سجل فواتير الاستلام</span><span class="badge badge-info">' + receivingInvoices.length + ' فاتورة</span></div>' +
                        '<input type="search" id="f3d-rcvinv-search" class="form-control" placeholder="ابحث برقم الفاتورة أو اسم المورّد..." style="margin-bottom:0.55rem;">' +
                        '<div id="f3d-rcvinv-list"></div>' +
                    '</div>';

                const bSel = document.getElementById("f3d-rcvinv-batch-sel");
                const wtInp = document.getElementById("f3d-rcvinv-wt");
                const prInp = document.getElementById("f3d-rcvinv-price");
                const totInp = document.getElementById("f3d-rcvinv-tot");
                const ptSel = document.getElementById("f3d-rcvinv-ptype");
                const paidInp = document.getElementById("f3d-rcvinv-paid");

                const syncInvCalc = function () {
                    if (!wtInp || !prInp || !totInp) return;
                    const w = parseFloat(wtInp.value || "0") || 0;
                    const p = parseFloat(prInp.value || "0") || 0;
                    const calc = (w * p).toFixed(3);
                    totInp.value = fmtNum(calc);
                    if (ptSel && ptSel.value === "PAID" && paidInp) {
                        paidInp.value = totInp.value;
                        paidInp.readOnly = true;
                    } else if (paidInp) {
                        paidInp.readOnly = false;
                    }
                };
                if (bSel) {
                    bSel.addEventListener("change", function () {
                        selectedRcvBatchForInvoiceId = Number(bSel.value);
                        const hit = uninvoicedBatches.find(function (x) { return x.id === selectedRcvBatchForInvoiceId; });
                        if (hit && wtInp) {
                            const w = parseFloat(hit.received_weight_kg || "0") > 0 ? hit.received_weight_kg : hit.total_received_kg;
                            wtInp.value = fmtNum(w);
                            syncInvCalc();
                        }
                    });
                }
                if (wtInp) wtInp.addEventListener("input", syncInvCalc);
                if (prInp) prInp.addEventListener("input", syncInvCalc);
                if (ptSel) ptSel.addEventListener("change", syncInvCalc);
                if (totInp) {
                    totInp.addEventListener("input", function () {
                        if (ptSel && ptSel.value === "PAID" && paidInp) paidInp.value = totInp.value;
                    });
                }

                const invForm = document.getElementById("f3d-rcvinv-create-form");
                if (invForm) {
                    invForm.addEventListener("submit", async function (ev) {
                        ev.preventDefault();
                        const errBox = document.getElementById("f3d-rcvinv-err");
                        if (errBox) { errBox.style.display = "none"; errBox.innerHTML = ""; }
                        const subBtn = invForm.querySelector('button[type="submit"]');
                        setButtonLoading(subBtn, true, "جاري الحفظ...");
                        try {
                            const res = await postAction(cfg.receiveInvoiceUrl, new FormData(invForm));
                            selectedRcvBatchForInvoiceId = null;
                            applyServerState(res.state);
                            showToast(res.message, "success");
                            renderReceivingPanel();
                        } catch (err) {
                            if (errBox) { errBox.style.display = "block"; errBox.textContent = err.message || "تعذر إنشاء الفاتورة."; }
                            showToast(err.message || "تعذر إنشاء الفاتورة", "error");
                        } finally {
                            setButtonLoading(subBtn, false, "إنشاء فاتورة الاستلام ✓");
                        }
                    });
                }

                const listEl = document.getElementById("f3d-rcvinv-list");
                const searchEl = document.getElementById("f3d-rcvinv-search");
                const renderInvList = function () {
                    const q = (searchEl ? searchEl.value : "").trim().toLowerCase();
                    const rows = receivingInvoices.filter(function (inv) {
                        if (!q) return true;
                        return (inv.invoice_number || "").toLowerCase().includes(q)
                            || (inv.supplier_name || "").toLowerCase().includes(q)
                            || (inv.batch_code || "").toLowerCase().includes(q);
                    });
                    if (!rows.length) {
                        listEl.innerHTML = '<p class="muted" style="font-size:0.84rem;">لا توجد فواتير استلام مطابقة.</p>';
                        return;
                    }
                    listEl.innerHTML = rows.map(function (inv) {
                        const rem = parseFloat(inv.remaining_amount || "0") || 0;
                        return '<div class="f3d-list-card" style="margin-bottom:0.45rem;">' +
                            '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;flex-wrap:wrap;">' +
                                '<div><strong>' + esc(inv.invoice_number) + '</strong> &bull; ' + esc(inv.supplier_name) + ' <span class="badge ' + (inv.is_company_owned ? "badge-primary" : "badge-info") + '" style="font-size:0.68rem;">' + esc(inv.source_type_label) + '</span></div>' +
                                '<div style="display:flex;gap:0.3rem;align-items:center;">' +
                                    '<span class="badge ' + (rem <= 0.0005 ? "badge-success" : "badge-danger") + '">' + esc(inv.payment_type_label) + '</span>' +
                                    '<a href="' + esc(inv.print_url) + '" target="_blank" class="btn btn-sm btn-teal">🖨️ طباعة</a>' +
                                '</div>' +
                            '</div>' +
                            '<div class="muted" style="font-size:0.76rem;margin:0.25rem 0;">التاريخ: ' + esc(inv.invoice_date) + ' &bull; الوزن: <strong>' + fmtNum(inv.total_weight_kg) + ' كجم</strong> &bull; الإجمالي: <strong>' + fmtNum(inv.total_amount) + '</strong> &bull; المسدد: <strong style="color:#047857;">' + fmtNum(inv.paid_amount) + '</strong> &bull; المتبقي: <strong style="color:' + (rem > 0 ? "#dc2626" : "#047857") + ';">' + fmtNum(inv.remaining_amount) + '</strong></div>' +
                            '<details style="margin-top:0.3rem;"><summary style="cursor:pointer;font-size:0.74rem;font-weight:700;color:#0284c7;">✏️ تعديل فاتورة الاستلام</summary>' +'<form class="f3d-rcvinv-edit-form form-grid" data-inv-id="' + inv.id + '" style="gap:0.3rem;margin-top:0.3rem;background:#f8fafc;padding:0.45rem;border-radius:6px;border:1px solid #cbd5e1;">' +'<div class="form-group"><label class="form-label">رقم الفاتورة</label><input type="text" name="invoice_number" class="form-control" value="' + esc(inv.invoice_number) + '" required></div>' +'<div class="form-group"><label class="form-label">الوزن (كجم)</label><input type="number" step="0.001" min="0.001" name="total_weight_kg" class="form-control" value="' + esc(fmtNum(inv.total_weight_kg)) + '" required></div>' +'<div class="form-group"><label class="form-label">الإجمالي</label><input type="number" step="0.001" min="0" name="total_amount" class="form-control" value="' + esc(fmtNum(inv.total_amount)) + '" required></div>' +'<div class="form-group"><label class="form-label">نوع السداد</label><select name="payment_type" class="form-select"><option value="CREDIT"' + (inv.payment_type !== "PAID" ? " selected" : "") + '>آجل</option><option value="PAID"' + (inv.payment_type === "PAID" ? " selected" : "") + '>مدفوعة بالكامل</option></select></div>' +'<div class="form-group"><label class="form-label">المسدد</label><input type="number" step="0.001" min="0" name="paid_amount" class="form-control" value="' + esc(fmtNum(inv.paid_amount)) + '"></div>' +'<div class="form-group"><label class="form-label">ملاحظات</label><input type="text" name="notes" class="form-control" value="' + esc(inv.notes || "") + '"></div>' +'<div style="grid-column:1/-1;"><button type="submit" class="btn btn-sm btn-primary">حفظ تعديل الفاتورة ✓</button></div>' +'</form></details>' +(rem > 0.0005 ? '<details style="margin-top:0.3rem;"><summary style="cursor:pointer;font-size:0.74rem;font-weight:700;color:#0f766e;">💳 سداد مستحقات للمورّد</summary>' +
                                '<form class="f3d-rcvinv-pay-form form-grid" data-inv-id="' + inv.id + '" style="gap:0.3rem;margin-top:0.3rem;background:#f0fdfa;padding:0.4rem;border-radius:6px;">' +
                                    '<div class="form-group"><label class="form-label">نوع السداد</label><select name="payment_type" class="form-select"><option value="CREDIT"' + (inv.payment_type !== "PAID" ? " selected" : "") + '>آجل</option><option value="PAID"' + (inv.payment_type === "PAID" ? " selected" : "") + '>مدفوعة بالكامل</option></select></div>' +
                                    '<div class="form-group"><label class="form-label">المبلغ المسدد</label><input type="number" step="0.001" min="0" max="' + esc(inv.total_amount) + '" name="paid_amount" class="form-control" value="' + esc(fmtNum(inv.paid_amount)) + '"></div>' +
                                    '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-sm btn-teal">حفظ السداد ✓</button></div>' +
                                '</form></details>' : '') +
                        '</div>';
                    }).join("");

                    listEl.querySelectorAll(".f3d-rcvinv-edit-form").forEach(function (ef) {
                        ef.addEventListener("submit", async function (ev) {
                            ev.preventDefault();
                            const iid = ef.getAttribute("data-inv-id");
                            try {
                                const url = cfg.receiveInvoiceUpdateUrlTpl.replace("__ID__", String(iid));
                                const res = await postAction(url, new FormData(ef));
                                applyServerState(res.state);
                                showToast(res.message, "success");
                                renderReceivingPanel();
                            } catch (err) {
                                showToast(err.message || "تعذر تعديل الفاتورة", "error");
                            }
                        });
                    });
                    listEl.querySelectorAll(".f3d-rcvinv-pay-form").forEach(function (pf) {
                        pf.addEventListener("submit", async function (ev) {
                            ev.preventDefault();
                            const iid = pf.getAttribute("data-inv-id");
                            try {
                                const url = cfg.receiveInvoicePaymentUrlTpl.replace("__ID__", String(iid));
                                const res = await postAction(url, new FormData(pf));
                                applyServerState(res.state);
                                showToast(res.message, "success");
                                renderReceivingPanel();
                            } catch (err) {
                                showToast(err.message || "تعذر تحديث السداد", "error");
                            }
                        });
                    });
                };
                renderInvList();
                if (searchEl) searchEl.addEventListener("input", renderInvList);
                insTree.innerHTML =
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>ملخص فواتير الاستلام</span></div>' +
                        '<div class="muted" style="font-size:0.82rem;">إجمالي الفواتير: <strong>' + receivingInvoices.length + '</strong><br>بانتظار الفوترة: <strong>' + uninvoicedBatches.length + '</strong></div>' +
                    '</div>';
            } else if (rcvSubTab === "stats") {
                const activeStatsObj = rcvStatsCustomData || receivingStats;
                const periods = activeStatsObj.periods || {};
                const effPeriod = activeStatsObj.range_active ? "all" : rcvStatsPeriod;
                const pData = periods[effPeriod] || periods.all || { total_weight_kg: "0", total_amount: "0", total_paid: "0", total_remaining: "0", invoices_count: 0, company_owned_kg: "0", external_kg: "0" };
                const bySupAll = activeStatsObj.by_supplier || [];
                const qSupLow = rcvStatsQuery.trim().toLowerCase();
                const bySup = bySupAll.filter(function (sr) {
                    if (rcvSupFilter === "own" && !sr.is_company_owned) return false;
                    if (rcvSupFilter === "ext" && sr.is_company_owned) return false;
                    if (qSupLow && !(sr.supplier_name || "").toLowerCase().includes(qSupLow)) return false;
                    return true;
                });
                const pageSize = 20;
                const totalPages = Math.max(1, Math.ceil(bySup.length / pageSize));
                if (rcvStatsPage > totalPages) rcvStatsPage = totalPages;
                if (rcvStatsPage < 1) rcvStatsPage = 1;
                const pageStart = (rcvStatsPage - 1) * pageSize;
                const pageRows = bySup.slice(pageStart, pageStart + pageSize);
                const bySp = receivingStats.by_species || [];
                const periodField = rcvStatsPeriod === "day" ? "day_kg" : (rcvStatsPeriod === "month" ? "month_kg" : (rcvStatsPeriod === "year" ? "year_kg" : "all_kg"));

                const totWtNum = parseFloat(pData.total_weight_kg || "0") || 0;
                const ownWtNum = parseFloat(pData.company_owned_kg || "0") || 0;
                const extWtNum = parseFloat(pData.external_kg || "0") || 0;
                const totAmtNum = parseFloat(pData.total_amount || "0") || 0;
                const totPaidNum = parseFloat(pData.total_paid || "0") || 0;
                const totRemNum = parseFloat(pData.total_remaining || "0") || 0;

                const ownPct = totWtNum > 0 ? Math.round((ownWtNum / totWtNum) * 100) : 0;
                const extPct = totWtNum > 0 ? Math.round((extWtNum / totWtNum) * 100) : 0;
                const paidPct = totAmtNum > 0 ? Math.round((totPaidNum / totAmtNum) * 100) : 0;
                const remPct = totAmtNum > 0 ? Math.round((totRemNum / totAmtNum) * 100) : 0;

                const gaugeHtml = window.DuqmCharts ? window.DuqmCharts.renderRadialGaugeGrid({
                    cards: [
                        { title: "سيارات الحج سعيد الغلاني", percent: ownPct, centerText: ownPct + "%", subtitle: fmtNum(pData.company_owned_kg) + " كجم", color: "#2563eb" },
                        { title: "موردون من الخارج", percent: extPct, centerText: extPct + "%", subtitle: fmtNum(pData.external_kg) + " كجم", color: "#10b981" },
                        { title: "المسدّد للموردين", percent: paidPct, centerText: paidPct + "%", subtitle: fmtNum(pData.total_paid || "0") + " مسدّد", color: "#f43f5e" },
                        { title: "الآجل (حساب الموردين)", percent: remPct, centerText: remPct + "%", subtitle: fmtNum(pData.total_remaining || "0") + " متبقي", color: "#8b5cf6" }
                    ]
                }) : "";

                insSummary.innerHTML =
                    tabBarHtml +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>تصنيف وإحصائيات الموردين والاستلام</span><span class="badge badge-primary">' + (rcvStatsPeriod === "day" ? "اليوم" : rcvStatsPeriod === "month" ? "هذا الشهر" : rcvStatsPeriod === "year" ? "هذه السنة" : "الإجمالي الكلي") + '</span></div>' +
                        '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;">' +
                            '<div style="display:flex;gap:0.3rem;flex-wrap:wrap;">' +
                                '<button type="button" class="btn btn-sm ' + (rcvStatsPeriod === "day" ? "btn-teal" : "btn-secondary") + ' f3d-rcv-pbtn" data-p="day">اليوم</button>' +
                                '<button type="button" class="btn btn-sm ' + (rcvStatsPeriod === "month" ? "btn-teal" : "btn-secondary") + ' f3d-rcv-pbtn" data-p="month">الشهر</button>' +
                                '<button type="button" class="btn btn-sm ' + (rcvStatsPeriod === "year" ? "btn-teal" : "btn-secondary") + ' f3d-rcv-pbtn" data-p="year">السنة</button>' +
                                '<button type="button" class="btn btn-sm ' + (rcvStatsPeriod === "all" ? "btn-teal" : "btn-secondary") + ' f3d-rcv-pbtn" data-p="all">الإجمالي الكلي</button>' +
                            '</div>' +
                            '<div style="display:flex;gap:0.3rem;flex-wrap:wrap;">' +
                                '<button type="button" class="btn btn-sm ' + (rcvSupFilter === "all" ? "btn-primary" : "btn-secondary") + ' f3d-rcv-sflt" data-f="all">كل الموردين</button>' +
                                '<button type="button" class="btn btn-sm ' + (rcvSupFilter === "own" ? "btn-primary" : "btn-secondary") + ' f3d-rcv-sflt" data-f="own">🏢 سيارات الحج سعيد الغلاني</button>' +
                                '<button type="button" class="btn btn-sm ' + (rcvSupFilter === "ext" ? "btn-primary" : "btn-secondary") + ' f3d-rcv-sflt" data-f="ext">🌐 موردون من الخارج</button>' +
                            '</div>' +
                        '</div>' +
                        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:0.5rem;margin-top:0.65rem;padding-top:0.6rem;border-top:1px solid #e2e8f0;align-items:end;">' +
                            '<div><label class="form-label" style="font-size:0.74rem;">🔍 بحث عن مورد بالاسم</label><input type="search" id="f3d-rcv-stats-q" class="form-control" value="' + esc(rcvStatsQuery) + '" placeholder="اكتب اسم المورد..."></div>' +
                            '<div><label class="form-label" style="font-size:0.74rem;">من تاريخ</label><input type="date" id="f3d-rcv-stats-from" class="form-control" value="' + esc(rcvStatsFrom) + '"></div>' +
                            '<div><label class="form-label" style="font-size:0.74rem;">إلى تاريخ</label><input type="date" id="f3d-rcv-stats-to" class="form-control" value="' + esc(rcvStatsTo) + '"></div>' +
                            '<div style="display:flex;gap:0.3rem;"><button type="button" id="f3d-rcv-stats-apply" class="btn btn-sm btn-primary" style="flex:1;">عرض الموردين بالفترة</button><button type="button" id="f3d-rcv-stats-clear" class="btn btn-sm btn-secondary">مسح</button></div>' +
                        '</div>' +
                        (activeStatsObj.range_active ? '<div style="margin-top:0.4rem;font-size:0.78rem;color:#0f766e;font-weight:700;">✅ يتم عرض الموردين الذين وردوا خلال الفترة المحددة فقط (' + bySup.length + ' مورد)</div>' : '') +
                    '</div>' +
                    gaugeHtml +
                    '<div class="duqm-charts-2col">' +
                        (window.DuqmCharts ? window.DuqmCharts.renderPieOrDonut({
                            title: "توزيع الاستلام حسب المصدر",
                            subtitle: "سيارات الحج سعيد الغلاني مقابل الموردين من الخارج",
                            isDonut: true,
                            slices: [
                                { label: "سيارات الحج سعيد الغلاني", value: parseFloat(pData.company_owned_kg || "0") || 0, color: "#0f766e" },
                                { label: "موردون من الخارج", value: parseFloat(pData.external_kg || "0") || 0, color: "#54a8e8" }
                            ]
                        }) : "") +
                        (window.DuqmCharts ? window.DuqmCharts.renderGroupedColumns({
                            title: "كميات الموردين (يوم / شهر / سنة)",
                            subtitle: "أعلى الموردين بالكيلوجرام",
                            yTitle: "الكمية (كجم)",
                            categories: bySup.slice(0, 5).map(function (sr) { return sr.supplier_name; }),
                            series: [
                                { name: "اليوم", color: "#5ee173", data: bySup.slice(0, 5).map(function (sr) { return parseFloat(sr.day_kg || "0") || 0; }) },
                                { name: "الشهر", color: "#54a8e8", data: bySup.slice(0, 5).map(function (sr) { return parseFloat(sr.month_kg || "0") || 0; }) },
                                { name: "السنة", color: "#0f766e", data: bySup.slice(0, 5).map(function (sr) { return parseFloat(sr.year_kg || "0") || 0; }) }
                            ]
                        }) : "") +
                    '</div>' +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>حسابات وكميات كل مورد (يوم / شهر / سنة)</span><span class="badge badge-info">' + bySup.length + ' مورد</span></div>' +
                        '<div class="table-wrap"><table class="table table-sm" style="width:100%;font-size:0.78rem;">' +
                            '<thead><tr><th>المورّد</th><th>النوع</th><th>اليوم (كجم)</th><th>الشهر (كجم)</th><th>السنة (كجم)</th><th>الإجمالي (كجم)</th><th>الفواتير</th><th>المسدد</th><th>المتبقي (آجل)</th></tr></thead>' +
                            '<tbody>' +
                            (pageRows.length ? pageRows.map(function (sr) {
                                const remN = parseFloat(sr.total_remaining || "0") || 0;
                                return '<tr>' +
                                    '<td><strong>' + esc(sr.supplier_name) + '</strong></td>' +
                                    '<td><span class="badge ' + (sr.is_company_owned ? "badge-primary" : "badge-secondary") + '" style="font-size:0.68rem;">' + esc(sr.source_type_label) + '</span></td>' +
                                    '<td>' + fmtNum(sr.day_kg) + '</td>' +
                                    '<td>' + fmtNum(sr.month_kg) + '</td>' +
                                    '<td>' + fmtNum(sr.year_kg) + '</td>' +
                                    '<td><strong>' + fmtNum(sr.all_kg) + '</strong></td>' +
                                    '<td>' + fmtNum(sr.total_amount) + '</td>' +
                                    '<td style="color:#047857;">' + fmtNum(sr.total_paid || "0") + '</td>' +
                                    '<td style="color:' + (remN > 0 ? "#dc2626" : "#047857") + ';font-weight:700;">' + fmtNum(sr.total_remaining || "0") + '</td>' +
                                '</tr>';
                            }).join("") : '<tr><td colspan="9" class="muted">لا توجد بيانات استلام مسجلة بعد.</td></tr>') +
                            '</tbody></table></div>' +
                        (bySup.length > pageSize ? (
                            '<div style="display:flex;justify-content:space-between;align-items:center;margin-top:0.6rem;flex-wrap:wrap;gap:0.4rem;">' +
                                '<span class="muted" style="font-size:0.78rem;">عرض ' + (pageStart + 1) + ' - ' + Math.min(pageStart + pageSize, bySup.length) + ' من أصل ' + bySup.length + ' مورد</span>' +
                                '<div style="display:flex;gap:0.35rem;">' +
                                    '<button type="button" id="f3d-rcv-pg-prev" class="btn btn-sm btn-secondary"' + (rcvStatsPage <= 1 ? ' disabled' : '') + '>السابق</button>' +
                                    '<span class="badge badge-info">صفحة ' + rcvStatsPage + ' / ' + totalPages + '</span>' +
                                    '<button type="button" id="f3d-rcv-pg-next" class="btn btn-sm btn-secondary"' + (rcvStatsPage >= totalPages ? ' disabled' : '') + '>التالي</button>' +
                                '</div>' +
                            '</div>'
                        ) : '') +
                    '</div>';

                const supSorted = bySup.slice().sort(function (a, b) {
                    const wa = parseFloat(a[periodField] || a.all_kg || "0") || 0;
                    const wb = parseFloat(b[periodField] || b.all_kg || "0") || 0;
                    return wb - wa;
                });
                const supTotalKg = supSorted.reduce(function (acc, sr) {
                    return acc + (parseFloat(sr[periodField] || sr.all_kg || "0") || 0);
                }, 0);
                const supClassRows = supSorted.map(function (sr, idx) {
                    const wt = parseFloat(sr[periodField] || sr.all_kg || "0") || 0;
                    const sharePct = supTotalKg > 0 ? ((wt / supTotalKg) * 100) : 0;
                    const tierKey = wt <= 0 ? "none" : (sharePct >= 20 || (idx === 0 && wt > 0) ? "gold" : (sharePct >= 8 ? "silver" : "active"));
                    const tierHtml = tierKey === "none"
                        ? '<span class="badge badge-secondary" style="font-size:0.68rem;">بدون توريد</span>'
                        : (tierKey === "gold"
                            ? '<span class="badge badge-warning" style="font-size:0.68rem;">🥇 ذهبي</span>'
                            : (tierKey === "silver"
                                ? '<span class="badge badge-success" style="font-size:0.68rem;">🥈 ممتاز</span>'
                                : '<span class="badge badge-info" style="font-size:0.68rem;">🥉 نشط</span>'));
                    const remN = parseFloat(sr.total_remaining || "0") || 0;
                    const sTxt = (sr.supplier_name + " " + sr.source_type_label).toLowerCase();
                    return '<tr data-search="' + esc(sTxt) + '" data-cat="' + tierKey + '">' +
                        '<td style="font-weight:800;color:#64748b;">' + (idx + 1) + '</td>' +
                        '<td><strong>' + esc(sr.supplier_name) + '</strong></td>' +
                        '<td><span class="badge ' + (sr.is_company_owned ? "badge-primary" : "badge-secondary") + '" style="font-size:0.68rem;">' + esc(sr.source_type_label) + '</span></td>' +
                        '<td>' + tierHtml + '</td>' +
                        '<td><strong>' + fmtNum(wt.toFixed(3)) + '</strong> كجم</td>' +
                        '<td>' + sharePct.toFixed(1) + '%</td>' +
                        '<td>' + fmtNum(sr.total_amount || "0") + '</td>' +
                        '<td style="color:#047857;">' + fmtNum(sr.total_paid || "0") + '</td>' +
                        '<td style="color:' + (remN > 0 ? "#dc2626" : "#047857") + ';font-weight:700;">' + fmtNum(sr.total_remaining || "0") + '</td>' +
                    '</tr>';
                }).join("");

                insTree.innerHTML =
                    '<div class="f3d-op-section" style="border-color:#0f766e;">' +
                        '<div class="f3d-op-section-title"><span>🏆 جدول تصنيف الموردين (مرتب حسب التوريد)</span><span class="badge badge-primary">' + supSorted.length + ' مورد</span></div>' +
                        buildTableFilterBarHtml({
                            tableId: "sup-class",
                            totalCount: supSorted.length,
                            searchPlaceholder: "🔍 ابحث باسم المورد أو النوع...",
                            filterOptions: [
                                { value: "all", label: "كل الفئات" },
                                { value: "gold", label: "🥇 ذهبي" },
                                { value: "silver", label: "🥈 ممتاز" },
                                { value: "active", label: "🥉 نشط" },
                                { value: "none", label: "بدون توريد" }
                            ]
                        }) +
                        '<div class="table-wrap"><table class="table table-sm" data-f3d-tbl="sup-class" style="width:100%;font-size:0.78rem;margin-bottom:0;">' +
                            '<thead><tr><th>#</th><th>المورّد</th><th>التصنيف</th><th>الفئة</th><th>الوزن</th><th>النسبة %</th><th>الإجمالي</th><th>المسدد</th><th>المتبقي</th></tr></thead>' +
                            '<tbody>' + (supClassRows || '<tr><td colspan="9" class="muted">لا توجد بيانات موردين مطابقة.</td></tr>') + '</tbody>' +
                        '</table></div>' +
                    '</div>';
                wireTableSearchAndFilter(insTree);

                insSummary.querySelectorAll(".f3d-rcv-pbtn").forEach(function (pb) {
                    pb.addEventListener("click", function () {
                        rcvStatsPeriod = pb.getAttribute("data-p") || "month";
                        renderReceivingPanel();
                    });
                });
                insSummary.querySelectorAll(".f3d-rcv-sflt").forEach(function (fb) {
                    fb.addEventListener("click", function () {
                        rcvSupFilter = fb.getAttribute("data-f") || "all";
                        rcvStatsPage = 1;
                        renderReceivingPanel();
                    });
                });
                const qInp = document.getElementById("f3d-rcv-stats-q");
                if (qInp) {
                    qInp.addEventListener("input", function () {
                        rcvStatsQuery = qInp.value;
                        rcvStatsPage = 1;
                        renderReceivingPanel();
                        const newQ = document.getElementById("f3d-rcv-stats-q");
                        if (newQ) { newQ.focus(); newQ.setSelectionRange(newQ.value.length, newQ.value.length); }
                    });
                }
                const applyBtn = document.getElementById("f3d-rcv-stats-apply");
                if (applyBtn) {
                    applyBtn.addEventListener("click", async function () {
                        const fEl = document.getElementById("f3d-rcv-stats-from");
                        const tEl = document.getElementById("f3d-rcv-stats-to");
                        rcvStatsFrom = fEl ? fEl.value : "";
                        rcvStatsTo = tEl ? tEl.value : "";
                        rcvStatsPage = 1;
                        if (!rcvStatsFrom && !rcvStatsTo) {
                            rcvStatsCustomData = null;
                            renderReceivingPanel();
                            return;
                        }
                        try {
                            const url = cfg.receivingStatsUrl + "?date_from=" + encodeURIComponent(rcvStatsFrom) + "&date_to=" + encodeURIComponent(rcvStatsTo);
                            const resp = await fetch(url, { credentials: "same-origin" });
                            const data = await resp.json();
                            if (data.ok && data.stats) {
                                rcvStatsCustomData = data.stats;
                                renderReceivingPanel();
                            }
                        } catch (err) {
                            showToast("تعذر تصفية الموردين بالفترة.", "error");
                        }
                    });
                }
                const clearBtn = document.getElementById("f3d-rcv-stats-clear");
                if (clearBtn) {
                    clearBtn.addEventListener("click", function () {
                        rcvStatsFrom = "";
                        rcvStatsTo = "";
                        rcvStatsQuery = "";
                        rcvStatsCustomData = null;
                        rcvStatsPage = 1;
                        renderReceivingPanel();
                    });
                }
                const pgPrev = document.getElementById("f3d-rcv-pg-prev");
                const pgNext = document.getElementById("f3d-rcv-pg-next");
                if (pgPrev) pgPrev.addEventListener("click", function () { if (rcvStatsPage > 1) { rcvStatsPage--; renderReceivingPanel(); } });
                if (pgNext) pgNext.addEventListener("click", function () { if (rcvStatsPage < totalPages) { rcvStatsPage++; renderReceivingPanel(); } });
            } else {
                const qPickLow = rcvPickQuery.trim().toLowerCase();
                const matchedSuppliers = filteredSuppliers.filter(function (s) {
                    if (!qPickLow) return true;
                    return (s.name || "").toLowerCase().includes(qPickLow) || (s.code || "").toLowerCase().includes(qPickLow);
                });
                const supplierOpts = matchedSuppliers.slice(0, 120).map(function (s) {
                    const badgeIcon = s.is_company_owned ? "🏢 " : "🌐 ";
                    return '<option value="' + s.id + '"' + (s.id === selectedSupplierId ? ' selected' : '') + '>' + badgeIcon + esc(s.name) + ' (' + esc(s.code) + ') — ' + esc(s.source_type_label) + '</option>';
                }).join("");

                insSummary.innerHTML =
                    tabBarHtml +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>اختيار المورّد</span><span class="badge badge-info">' + matchedSuppliers.length + ' / ' + filteredSuppliers.length + ' مورد</span></div>' +
                        '<div style="display:flex;gap:0.3rem;flex-wrap:wrap;margin-bottom:0.5rem;">' +
                            '<button type="button" class="btn btn-sm ' + (rcvSupFilter === "all" ? "btn-teal" : "btn-secondary") + ' f3d-rcv-sflt" data-f="all">الكل</button>' +
                            '<button type="button" class="btn btn-sm ' + (rcvSupFilter === "own" ? "btn-teal" : "btn-secondary") + ' f3d-rcv-sflt" data-f="own">🏢 سيارات الحج سعيد الغلاني</button>' +
                            '<button type="button" class="btn btn-sm ' + (rcvSupFilter === "ext" ? "btn-teal" : "btn-secondary") + ' f3d-rcv-sflt" data-f="ext">🌐 من الخارج</button>' +
                        '</div>' +
                        '<input type="search" id="f3d-rcv-pick-search" class="form-control" value="' + esc(rcvPickQuery) + '" placeholder="🔍 ابحث عن المورد بالاسم أو الكود..." style="margin-bottom:0.45rem;">' +
                        (matchedSuppliers.length
                            ? '<select id="f3d-rcv-pick-select" class="form-select" size="' + Math.min(5, Math.max(2, matchedSuppliers.length)) + '">' + supplierOpts + '</select>'
                            : '<p class="muted" style="font-size:0.82rem;">لا يوجد مورد مطابق للبحث.</p>') +
                    '</div>' +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>تسجيل الكمية المستلمة (BOXs) — الفرز في قسم الجودة</span>' + (curSup ? '<span class="f3d-locked-pill">🔒 ' + esc(curSup.name) + ' (' + esc(curSup.source_type_label) + ')</span>' : '') + '</div>' +
                        '<div id="f3d-rcv-form-err" class="f3d-error-box" style="display:none;"></div>' +
                        (curSup ? '<form id="f3d-rcv-form" class="form-grid" style="gap:0.55rem;">' +
                            '<input type="hidden" name="supplier" value="' + curSup.id + '">' +
                            lockedBoxHtml("المورّد المحدد", curSup.name + " — " + curSup.source_type_label) +
                            '<div class="form-group"><label class="form-label">كود الكمية المستلمة</label><input type="text" name="batch_code" class="form-control" required value="' + esc(suggestedArabicCode("استلام")) + '"></div>' +
                            '<div class="form-group"><label class="form-label">رقم المركبة (اختياري)</label><input type="text" name="vehicle_number" class="form-control" value="' + esc(curSup.latest_vehicle_number || "") + '" placeholder="مثال: 4582 أ ب ج"></div>' +
                            '<div class="form-group"><label class="form-label">عدد الصناديق (BOXs)</label><input type="number" min="1" step="1" name="box_count" id="f3d-rcv-box-count" class="form-control" required placeholder="مثال: 20"></div>' +
                            '<div class="form-group"><label class="form-label">وزن الصندوق الواحد (كجم)</label><input type="number" min="0.1" step="0.1" name="box_weight_kg" id="f3d-rcv-box-wt" class="form-control" required value="55"></div>' +
                            '<div class="form-group"><label class="form-label">تاريخ ووقت الاستلام</label><input type="datetime-local" name="received_at" class="form-control" required value="' + esc(cfg.defaultReceivedAt || nowInputValue(0)) + '"></div>' +
                            '<div class="form-group"><label class="form-label">إجمالي الوزن المستلم</label><div id="f3d-rcv-total-kg-box" class="form-control" style="background:#f0fdfa;color:#0f766e;font-weight:800;">0 كجم</div></div>' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">ملاحظات الاستلام</label><textarea name="notes" class="form-control" rows="2"></textarea></div>' +
                            '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-primary" style="width:100%;">حفظ الكمية المستلمة ✓</button></div>' +
                        '</form>' : '<p class="muted">لا يوجد مورد نشط للاختيار.</p>') +
                    '</div>';

                insTree.innerHTML =
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>الكميات المستلمة المسجلة</span><span class="badge badge-info">' + receivingBatches.length + '</span></div>' +
                        (receivingBatches.length ? receivingBatches.slice(0, 12).map(function (b) {
                            const wt = parseFloat(b.received_weight_kg || "0") > 0 ? b.received_weight_kg : b.total_received_kg;
                            return '<div class="f3d-list-card">' +
                                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;flex-wrap:wrap;">' +
                                    '<strong>' + esc(b.supplier_name) + ' — ' + esc(b.batch_code) + '</strong>' +
                                    '<span class="badge ' + (b.is_company_owned ? "badge-primary" : "badge-secondary") + '">' + esc(b.source_type_label || "") + '</span>' +
                                '</div>' +
                                '<div class="muted" style="font-size:0.76rem;margin:0.2rem 0;">الصناديق: <strong>' + (b.box_count || 0) + ' BOX</strong> &times; ' + fmtNum(b.box_weight_kg || "55") + ' كجم = <strong>' + fmtNum(wt) + ' كجم</strong> &bull; ' + esc(b.received_at) + '</div>' +
                                '<div style="display:flex;gap:0.35rem;flex-wrap:wrap;margin-top:0.25rem;">' +
                                    (b.has_invoice
                                        ? '<span class="badge badge-success">تمت الفوترة: ' + esc(b.invoice_number) + '</span>'
                                        : '<button type="button" class="btn btn-sm btn-teal f3d-make-rcvinv-btn" data-batch-id="' + b.id + '">🧾 إنشاء فاتورة استلام</button>') +
                                '</div>' +
                                '<details style="margin-top:0.3rem;"><summary style="cursor:pointer;font-size:0.74rem;font-weight:700;color:#0284c7;">✏️ تعديل الكمية المستلمة</summary>' +
                                '<form class="f3d-rcv-edit-form form-grid" data-batch-id="' + b.id + '" style="gap:0.3rem;margin-top:0.3rem;background:#f8fafc;padding:0.4rem;border-radius:6px;">' +
                                    '<div class="form-group"><label class="form-label">عدد الصناديق (BOXs)</label><input type="number" min="1" step="1" name="box_count" class="form-control" value="' + (b.box_count || 1) + '" required></div>' +
                                    '<div class="form-group"><label class="form-label">وزن الصندوق (كجم)</label><input type="number" min="0.1" step="0.1" name="box_weight_kg" class="form-control" value="' + esc(fmtNum(b.box_weight_kg || "55")) + '" required></div>' +
                                    '<div class="form-group"><label class="form-label">المركبة</label><input type="text" name="vehicle_number" class="form-control" value="' + esc(b.vehicle_number || "") + '"></div>' +
                                    '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-sm btn-primary">حفظ التعديل ✓</button></div>' +
                                '</form></details>' +
                            '</div>';
                        }).join("") : '<p class="muted" style="font-size:0.84rem;">لم تُسجَّل كميات مستلمة بعد.</p>') +
                    '</div>';

                const bcInp = document.getElementById("f3d-rcv-box-count");
                const bwInp = document.getElementById("f3d-rcv-box-wt");
                const totBox = document.getElementById("f3d-rcv-total-kg-box");
                const updateKg = function () {
                    if (!bcInp || !bwInp || !totBox) return;
                    const c = parseFloat(bcInp.value || "0") || 0;
                    const w = parseFloat(bwInp.value || "0") || 0;
                    totBox.textContent = fmtNum((c * w).toFixed(3)) + " كجم";
                };
                if (bcInp) bcInp.addEventListener("input", updateKg);
                if (bwInp) bwInp.addEventListener("input", updateKg);

                insSummary.querySelectorAll(".f3d-rcv-sflt").forEach(function (fb) {
                    fb.addEventListener("click", function () {
                        rcvSupFilter = fb.getAttribute("data-f") || "all";
                        renderReceivingPanel();
                    });
                });
                const pickSearch = document.getElementById("f3d-rcv-pick-search");
                if (pickSearch) {
                    pickSearch.addEventListener("input", function () {
                        rcvPickQuery = pickSearch.value;
                        renderReceivingPanel();
                        const np = document.getElementById("f3d-rcv-pick-search");
                        if (np) { np.focus(); np.setSelectionRange(np.value.length, np.value.length); }
                    });
                }
                const pickSelect = document.getElementById("f3d-rcv-pick-select");
                if (pickSelect) {
                    pickSelect.addEventListener("change", function () {
                        selectedSupplierId = Number(pickSelect.value);
                        renderReceivingPanel();
                    });
                }
                insTree.querySelectorAll(".f3d-rcv-edit-form").forEach(function (ef) {
                    ef.addEventListener("submit", async function (ev) {
                        ev.preventDefault();
                        const bid = ef.getAttribute("data-batch-id");
                        try {
                            const url = cfg.receiveUpdateUrlTpl.replace("__ID__", String(bid));
                            const res = await postAction(url, new FormData(ef));
                            applyServerState(res.state);
                            showToast(res.message, "success");
                            renderReceivingPanel();
                        } catch (err) {
                            showToast(err.message || "تعذر تعديل الكمية المستلمة", "error");
                        }
                    });
                });
                insTree.querySelectorAll(".f3d-make-rcvinv-btn").forEach(function (btn) {
                    btn.addEventListener("click", function () {
                        selectedRcvBatchForInvoiceId = Number(btn.getAttribute("data-batch-id"));
                        rcvSubTab = "invoices";
                        renderReceivingPanel();
                    });
                });

                attachAjaxForm("f3d-rcv-form", cfg.receiveUrl, function () {
                    renderReceivingPanel();
                });
            }

            const tNew = document.getElementById("f3d-rcv-tab-new");
            const tInv = document.getElementById("f3d-rcv-tab-inv");
            const tStats = document.getElementById("f3d-rcv-tab-stats");
            if (tNew) tNew.addEventListener("click", function () { rcvSubTab = "new"; renderReceivingPanel(); });
            if (tInv) tInv.addEventListener("click", function () { rcvSubTab = "invoices"; renderReceivingPanel(); });
            if (tStats) tStats.addEventListener("click", function () { rcvSubTab = "stats"; renderReceivingPanel(); });
        }

        function renderQCPanel() {
            insTitle.textContent = "2. قسم الفحص والفرز والجودة";
            insBadge.textContent = "الجودة والفرز";
            insBadge.className = "badge badge-info";

            const inProg = receivingBatches.filter(function (b) { return b.status === "IN_PROGRESS"; });
            const currentBatch = receivingBatches.find(function (b) { return b.id === selectedReceivingBatchId; }) || inProg[0] || receivingBatches[0] || null;
            if (currentBatch) selectedReceivingBatchId = currentBatch.id;

            const batchSelectorHtml = receivingBatches.length ? (
                '<select id="f3d-qc-batch-pick" class="form-select" style="margin-bottom:0.55rem;">' +
                receivingBatches.map(function (b) {
                    return '<option value="' + b.id + '"' + (currentBatch && b.id === currentBatch.id ? " selected" : "") + '>' +
                        esc(b.batch_code) + " — " + esc(b.supplier_name) + " (" + esc(b.status_label) + ")</option>";
                }).join("") +
                '</select>'
            ) : '<p class="muted">سجّل دفعة استلام أولاً من البوابة.</p>';

            let mainHtml = '<div class="f3d-op-section"><div class="f3d-op-section-title"><span>اختر دفعة الاستلام للفحص</span></div>' + batchSelectorHtml + '</div>';

            if (currentBatch) {
                const isComp = currentBatch.status === "COMPLETED";
                const insps = currentBatch.inspections || [];
                const activeInsp = insps.length ? insps[insps.length - 1] : null;

                if (!isComp) {
                    const userOpts = activeUsers.map(function (u) {
                        const sel = (cfg.currentUserId && u.id === cfg.currentUserId) ? " selected" : "";
                        return '<option value="' + u.id + '"' + sel + '>' + esc(u.label) + '</option>';
                    }).join("");

                    mainHtml +=
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>' + (insps.length ? "فتح فحص جودة إضافي" : "بدء فحص جودة جديد") + '</span><span class="f3d-locked-pill">🔒 ' + esc(currentBatch.batch_code) + '</span></div>' +
                            '<div id="f3d-qc-create-err" class="f3d-error-box" style="display:none;"></div>' +
                            '<form id="f3d-qc-create-form" class="form-grid" style="gap:0.5rem;">' +
                                '<input type="hidden" name="receiving_batch" value="' + currentBatch.id + '">' +
                                lockedBoxHtml("دفعة الاستلام (مقفول على الدفعة الحالية)", currentBatch.batch_code + " — " + currentBatch.supplier_name) +
                                '<div class="form-group"><label class="form-label">الفاحص</label><select name="inspected_by" class="form-select" required>' + userOpts + '</select></div>' +
                                '<div class="form-group"><label class="form-label">تاريخ الفحص</label><input type="datetime-local" name="inspection_date" class="form-control" required value="' + esc(nowInputValue(0)) + '"></div>' +
                                '<div class="form-group"><label class="form-label">درجة حرارة الوصول (م° ثابتة -35) 🔒</label><input type="number" step="0.01" name="arrival_temperature" class="form-control" value="-35" readonly style="background:#f1f5f9;font-weight:700;cursor:not-allowed;"></div>' +
                                '<div class="form-group"><label class="form-label">ملاحظات الفحص</label><input type="text" name="notes" class="form-control"></div>' +
                                '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-teal btn-sm" style="width:100%;">حفظ وفتح فحص الجودة</button></div>' +
                            '</form>' +
                        '</div>';

                    if (activeInsp) {
                        const speciesOpts = activeSpecies.map(function (sp) {
                            return '<option value="' + sp.id + '">' + esc(sp.name) + '</option>';
                        }).join("");
                        mainHtml +=
                            '<div class="f3d-op-section">' +
                                '<div class="f3d-op-section-title"><span>تقسيم بند جودة</span><span class="f3d-locked-pill">🔒 ' + esc(activeInsp.code) + '</span></div>' +
                                '<div id="f3d-qii-form-err" class="f3d-error-box" style="display:none;"></div>' +
                                '<form id="f3d-qii-form" class="form-grid" style="gap:0.5rem;">' +
                                    '<input type="hidden" name="quality_inspection" value="' + activeInsp.id + '">' +
                                    lockedBoxHtml("فحص الجودة (مقفول على الفحص النشط)", activeInsp.code + " — " + currentBatch.batch_code) +
                                    '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">نوع السمك</label><select name="fish_species" class="form-select" required>' + speciesOpts + '</select></div>' +
                                    '<div class="form-group"><label class="form-label">المستلمة (كجم)</label><input type="number" step="0.001" min="0.001" name="received_quantity" id="f3d-qii-rec" class="form-control" required placeholder="100"></div>' +
                                    '<div class="form-group"><label class="form-label">المقبولة للإنتاج</label><input type="number" step="0.001" min="0" name="accepted_quantity" id="f3d-qii-acc" class="form-control" required value="0"></div>' +
                                    '<div class="form-group"><label class="form-label">المرفوضة</label><input type="number" step="0.001" min="0" name="rejected_quantity" id="f3d-qii-rej" class="form-control" required value="0"></div>' +
                                    '<div class="form-group"><label class="form-label">الهالك</label><input type="number" step="0.001" min="0" name="waste_quantity" id="f3d-qii-wst" class="form-control" required value="0"></div>' +
                                    '<div id="f3d-qii-balance-hint" style="grid-column:1/-1;font-size:0.78rem;font-weight:700;color:#0369a1;">توازن الكتل: المستلمة = المقبولة + المرفوضة + الهالك</div>' +
                                    '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">سبب الرفض (إن وُجد)</label><input type="text" name="rejection_reason" class="form-control"></div>' +
                                    '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-primary btn-sm" style="width:100%;">+ إضافة بند الفرز والكميات</button></div>' +
                                '</form>' +
                            '</div>';
                    }
                }

                if (!isComp) {
                    if (currentBatch.can_complete) {
                        mainHtml += '<div style="display:flex;gap:0.45rem;flex-wrap:wrap;margin-bottom:0.7rem;">' +
                            '<button type="button" id="f3d-complete-rcv-btn" class="btn btn-primary" style="flex:1 1 180px;">✓ إتمام الدفعة</button>' +
                            '<button type="button" id="f3d-complete-and-prod-btn" class="btn btn-teal" style="flex:1 1 200px;">🏭 إتمام وتوجيه إلى الإنتاج &larr;</button>' +
                        '</div>';
                    } else if (currentBatch.blockers && currentBatch.blockers.length) {
                        mainHtml += '<div class="f3d-error-box" style="margin-bottom:0.7rem;">' + esc(currentBatch.blockers.join("\n")) + '</div>';
                    }
                } else {
                    mainHtml += '<button type="button" id="f3d-goto-prod-btn" class="btn btn-teal" style="width:100%;margin-bottom:0.7rem;">🏭 توجيه إلى قسم الإنتاج والتعبئة &larr;</button>';
                }

                insSummary.innerHTML = mainHtml;

                let treeHtml = '<div class="f3d-op-section"><div class="f3d-op-section-title"><span>ملخص الفحوصات والبنود</span><span class="badge ' + (isComp ? "badge-success" : "badge-warning") + '">' + esc(currentBatch.status_label) + '</span></div>';
                insps.forEach(function (qi) {
                    treeHtml += '<div class="f3d-list-card">' +
                        '<div><strong>' + esc(qi.code) + '</strong> • ' + esc(qi.inspected_by_name) + (qi.arrival_temperature ? (' • ' + esc(qi.arrival_temperature) + ' م°') : '') + '</div>' +
                        (qi.items.length ? '<div style="margin-top:0.35rem;font-size:0.8rem;">' + qi.items.map(function (it) {
                            return '<div style="border-top:1px dashed #cbd5e1;padding:0.22rem 0;"><strong>' + esc(it.fish_species_name) + '</strong>: مستلم ' + fmtNum(it.received_kg) + ' | <span style="color:#047857;font-weight:700;">مقبول ' + fmtNum(it.accepted_kg) + '</span> | مرفوض ' + fmtNum(it.rejected_kg) + ' | هالك ' + fmtNum(it.waste_kg) + '</div>';
                        }).join("") + '</div>' : '<div class="muted" style="font-size:0.78rem;margin-top:0.2rem;">لا توجد بنود فرز بعد.</div>') +
                    '</div>';
                });
                if (!insps.length) {
                    treeHtml += '<p class="muted" style="font-size:0.82rem;">لم يتم إنشاء فحص جودة لهذه الدفعة بعد.</p>';
                }
                treeHtml += '</div>';
                insTree.innerHTML = treeHtml;

                insTree.querySelectorAll(".f3d-del-empty-qi-btn").forEach(function (btn) {
                    btn.addEventListener("click", async function () {
                        const qiId = btn.getAttribute("data-qi-id");
                        if (!qiId || !window.confirm("هل تريد حذف فحص الجودة الفارغ؟")) return;
                        setButtonLoading(btn, true, btn.textContent);
                        try {
                            const body = new URLSearchParams();
                            body.append("csrfmiddlewaretoken", csrfToken);
                            const resp = await fetch("/receiving/inspections/" + qiId + "/delete/", {
                                method: "POST",
                                credentials: "same-origin",
                                headers: { "Content-Type": "application/x-www-form-urlencoded", "X-CSRFToken": csrfToken },
                                body: body.toString(),
                            });
                            if (!resp.ok) throw new Error("تعذر حذف الفحص الفارغ.");
                            window.location.href = "/dashboard/?station=qc";
                        } catch (err) {
                            showToast(err.message || "تعذر حذف الفحص الفارغ.", true);
                            setButtonLoading(btn, false, "🗑️ حذف الفحص الفارغ");
                        }
                    });
                });
                insTree.querySelectorAll(".f3d-add-on-qi-btn").forEach(function (btn) {
                    btn.addEventListener("click", function () {
                        const qiId = btn.getAttribute("data-qi-id");
                        const qiiForm = document.getElementById("f3d-qii-form");
                        if (qiiForm) {
                            const sel = qiiForm.querySelector('select[name="quality_inspection"]');
                            if (sel && qiId) sel.value = qiId;
                            qiiForm.scrollIntoView({ behavior: "smooth", block: "center" });
                            const firstInput = qiiForm.querySelector("select, input");
                            if (firstInput) firstInput.focus();
                        }
                    });
                });

                const pick = document.getElementById("f3d-qc-batch-pick");
                if (pick) {
                    pick.addEventListener("change", function () {
                        selectedReceivingBatchId = Number(pick.value);
                        renderQCPanel();
                    });
                }

                const recEl = document.getElementById("f3d-qii-rec");
                const accEl = document.getElementById("f3d-qii-acc");
                const rejEl = document.getElementById("f3d-qii-rej");
                const wstEl = document.getElementById("f3d-qii-wst");
                const balHint = document.getElementById("f3d-qii-balance-hint");
                function updateQiiHint() {
                    if (!recEl || !balHint) return;
                    const rec = parseFloat(recEl.value || "0");
                    const sum = parseFloat(accEl.value || "0") + parseFloat(rejEl.value || "0") + parseFloat(wstEl.value || "0");
                    const diff = +(rec - sum).toFixed(3);
                    balHint.textContent = "المجموع: " + sum.toFixed(3) + " كجم من أصل " + rec.toFixed(3) + " كجم" + (diff === 0 && rec > 0 ? " ✓ متوازن" : " (الفرق: " + diff + ")");
                    balHint.style.color = (diff === 0 && rec > 0) ? "#047857" : "#b45309";
                }
                [recEl, accEl, rejEl, wstEl].forEach(function (el) {
                    if (el) el.addEventListener("input", updateQiiHint);
                });

                attachAjaxForm("f3d-qc-create-form", cfg.inspectionCreateUrl);
                attachAjaxForm("f3d-qii-form", cfg.inspectionItemCreateUrl);

                const compBtn = document.getElementById("f3d-complete-rcv-btn");
                if (compBtn) {
                    compBtn.addEventListener("click", async function () {
                        setButtonLoading(compBtn, true, compBtn.textContent);
                        try {
                            const url = cfg.receivingCompleteUrlTpl.replace("__ID__", String(currentBatch.id));
                            const res = await postAction(url, {});
                            applyServerState(res.state);
                            showToast(res.message);
                        } catch (err) {
                            showToast(err.message, true);
                            setButtonLoading(compBtn, false, "✓ إتمام الدفعة");
                        }
                    });
                }
                const compAndProdBtn = document.getElementById("f3d-complete-and-prod-btn");
                if (compAndProdBtn) {
                    compAndProdBtn.addEventListener("click", async function () {
                        setButtonLoading(compAndProdBtn, true, compAndProdBtn.textContent);
                        try {
                            const url = cfg.receivingCompleteUrlTpl.replace("__ID__", String(currentBatch.id));
                            const res = await postAction(url, {});
                            applyServerState(res.state);
                            showToast(res.message);
                            focusStation("production", "production");
                        } catch (err) {
                            showToast(err.message, true);
                            setButtonLoading(compAndProdBtn, false, "🏭 إتمام وترحيل إلى الإنتاج ←");
                        }
                    });
                }
                const goProd = document.getElementById("f3d-goto-prod-btn");
                if (goProd) {
                    goProd.addEventListener("click", function () { focusStation("production", "production"); });
                }
            } else {
                insSummary.innerHTML = mainHtml;
                insTree.innerHTML = "";
            }
        }

        // 3) ULTRA-SIMPLE 2-TAB PRODUCTION & PACKING PANEL
        function buildTableFilterBarHtml(opts) {
            const tid = esc(opts.tableId);
            const totalCnt = opts.totalCount || 0;
            const filterOpts = (opts.filterOptions || []).map(function (o) {
                return '<option value="' + esc(o.value) + '">' + esc(o.label) + '</option>';
            }).join("");
            return '<div style="display:flex;flex-wrap:wrap;gap:0.4rem;align-items:center;margin:0.4rem 0 0.5rem;padding:0.4rem 0.5rem;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;">' +
                '<input type="search" class="form-control" data-f3d-tbl-search="' + tid + '" placeholder="' + esc(opts.searchPlaceholder || "🔍 بحث في الجدول...") + '" style="flex:1;min-width:150px;padding:0.28rem 0.5rem;font-size:0.78rem;">' +
                (filterOpts ? ('<select class="form-select" data-f3d-tbl-filter="' + tid + '" style="width:auto;min-width:130px;padding:0.28rem 0.5rem;font-size:0.78rem;">' + filterOpts + '</select>') : '') +
                '<span class="badge badge-info" data-f3d-tbl-count="' + tid + '" style="font-size:0.72rem;">' + totalCnt + ' / ' + totalCnt + '</span>' +
            '</div>';
        }

        function wireTableSearchAndFilter(rootEl) {
            if (!rootEl) return;
            rootEl.querySelectorAll("table[data-f3d-tbl]").forEach(function (tbl) {
                const tid = tbl.getAttribute("data-f3d-tbl");
                const searchInp = rootEl.querySelector('[data-f3d-tbl-search="' + tid + '"]');
                const filterSel = rootEl.querySelector('[data-f3d-tbl-filter="' + tid + '"]');
                const countBadge = rootEl.querySelector('[data-f3d-tbl-count="' + tid + '"]');
                const apply = function () {
                    const q = searchInp ? searchInp.value.trim().toLowerCase() : "";
                    const cat = filterSel ? filterSel.value : "all";
                    const rows = tbl.querySelectorAll("tbody tr[data-search]");
                    let vis = 0;
                    rows.forEach(function (tr) {
                        const txt = (tr.getAttribute("data-search") || "").toLowerCase();
                        const rowCat = tr.getAttribute("data-cat") || "";
                        const okQ = !q || txt.indexOf(q) !== -1;
                        const okC = !cat || cat === "all" || rowCat === cat;
                        const show = okQ && okC;
                        tr.style.display = show ? "" : "none";
                        if (show) vis += 1;
                    });
                    if (countBadge) countBadge.textContent = vis + " / " + rows.length;
                };
                if (searchInp && !searchInp.dataset.f3dWired) {
                    searchInp.dataset.f3dWired = "1";
                    searchInp.addEventListener("input", apply);
                }
                if (filterSel && !filterSel.dataset.f3dWired) {
                    filterSel.dataset.f3dWired = "1";
                    filterSel.addEventListener("change", apply);
                }
            });
        }

        function buildProductionClassificationHtml() {
            const prodMap = {};
            (activeProducts || []).forEach(function (p) { prodMap[p.id] = p; });
            const availMap = {};
            (productAvailability || []).forEach(function (pa) {
                if (pa && pa.product_id !== undefined) {
                    availMap[pa.product_id] = parseFloat(pa.available_kg || pa.total_available_kg || "0") || 0;
                }
            });

            const rowsByProd = {};
            let grandProducedKg = 0;
            let grandBoxes = 0;
            let grandPallets = 0;
            let totalBatchCount = (productionBatches || []).length;
            let completedBatchCount = 0;

            (productionBatches || []).forEach(function (pb) {
                if (pb.status === "COMPLETED") completedBatchCount += 1;
                (pb.issued_lots || []).forEach(function (lot) {
                    const pid = lot.product_id || lot.product_name;
                    const pInfo = prodMap[lot.product_id] || {};
                    const qty = parseFloat(lot.quantity_produced || "0") || 0;
                    const boxes = parseInt(lot.box_count || 0, 10) || 0;
                    grandProducedKg += qty;
                    grandBoxes += boxes;
                    grandPallets += 1;
                    if (!rowsByProd[pid]) {
                        rowsByProd[pid] = {
                            product_id: lot.product_id,
                            product_name: lot.product_name || pInfo.label || "منتج",
                            species_name: lot.species_name || pInfo.species_name || "—",
                            size_name: pInfo.size_name || "—",
                            grade_name: pInfo.grade_name || "—",
                            pallets: 0,
                            boxes: 0,
                            produced_kg: 0,
                            batches: {},
                        };
                    }
                    rowsByProd[pid].pallets += 1;
                    rowsByProd[pid].boxes += boxes;
                    rowsByProd[pid].produced_kg += qty;
                    rowsByProd[pid].batches[pb.batch_code] = true;
                });
            });

            const rows = Object.keys(rowsByProd).map(function (k) { return rowsByProd[k]; })
                .sort(function (a, b) { return b.produced_kg - a.produced_kg; });

            if (!rows.length) {
                return '<div class="f3d-op-section" style="margin-top:0.55rem;">' +
                    '<div class="f3d-op-section-title"><span>📊 جدول التصنيف المفصل على الإنتاج</span><span class="badge badge-secondary">0 بالتة</span></div>' +
                    '<div class="muted" style="font-size:0.79rem;">لا توجد بالتات منتجة بعد لعرض التصنيف المفصل.</div>' +
                '</div>';
            }

            const bodyRows = rows.map(function (r, idx) {
                const pct = grandProducedKg > 0 ? ((r.produced_kg / grandProducedKg) * 100) : 0;
                const tierKey = pct >= 25 ? "main" : (pct >= 10 ? "mid" : "sub");
                const tierBadge = tierKey === "main"
                    ? '<span class="badge badge-success" style="font-size:0.68rem;">رئيسي</span>'
                    : (tierKey === "mid"
                        ? '<span class="badge badge-primary" style="font-size:0.68rem;">متوسط</span>'
                        : '<span class="badge badge-secondary" style="font-size:0.68rem;">فرعي</span>');
                const availKg = r.product_id && availMap[r.product_id] !== undefined ? availMap[r.product_id].toFixed(2) : "—";
                const batchCnt = Object.keys(r.batches).length;
                const sTxt = (r.species_name + " " + r.size_name + " " + r.grade_name + " " + r.product_name).toLowerCase();
                return '<tr data-search="' + esc(sTxt) + '" data-cat="' + tierKey + '">' +
                    '<td style="font-weight:800;color:#64748b;">' + (idx + 1) + '</td>' +
                    '<td><strong>' + esc(r.species_name) + '</strong><div class="muted" style="font-size:0.71rem;">' + esc(r.size_name) + ' / ' + esc(r.grade_name) + '</div></td>' +
                    '<td>' + tierBadge + '</td>' +
                    '<td>' + batchCnt + '</td>' +
                    '<td><strong>' + r.pallets + '</strong></td>' +
                    '<td>' + r.boxes + '</td>' +
                    '<td><strong>' + r.produced_kg.toFixed(2) + '</strong> كجم</td>' +
                    '<td>' + pct.toFixed(1) + '%</td>' +
                    '<td>' + availKg + (availKg !== "—" ? ' كجم' : '') + '</td>' +
                '</tr>';
            }).join("");

            return '<div class="f3d-op-section" style="margin-top:0.55rem;border-color:#0ea5e9;">' +
                '<div class="f3d-op-section-title">' +
                    '<span>📊 جدول التصنيف المفصل على الإنتاج</span>' +
                    '<span class="badge badge-primary">' + completedBatchCount + '/' + totalBatchCount + ' دفعة مكتملة • ' + grandPallets + ' بالتة</span>' +
                '</div>' +
                buildTableFilterBarHtml({
                    tableId: "prod-class",
                    totalCount: rows.length,
                    searchPlaceholder: "🔍 ابحث بالصنف أو المقاس أو الدرجة...",
                    filterOptions: [
                        { value: "all", label: "كل التصنيفات" },
                        { value: "main", label: "رئيسي (≥ 25%)" },
                        { value: "mid", label: "متوسط (10% - 24%)" },
                        { value: "sub", label: "فرعي (< 10%)" }
                    ]
                }) +
                '<div style="overflow-x:auto;">' +
                    '<table class="table" data-f3d-tbl="prod-class" style="font-size:0.76rem;margin-bottom:0;">' +
                        '<thead><tr>' +
                            '<th>#</th><th>الصنف / المقاس / الدرجة</th><th>التصنيف</th><th>الدفعات</th><th>البالتات</th><th>الصناديق</th><th>المُنتج</th><th>النسبة</th><th>المتاح بالفريزر</th>' +
                        '</tr></thead>' +
                        '<tbody>' + bodyRows + '</tbody>' +
                        '<tfoot><tr style="background:#f8fafc;font-weight:800;">' +
                            '<td colspan="4">الإجمالي</td>' +
                            '<td>' + grandPallets + '</td>' +
                            '<td>' + grandBoxes + '</td>' +
                            '<td>' + grandProducedKg.toFixed(2) + ' كجم</td>' +
                            '<td>100%</td>' +
                            '<td>—</td>' +
                        '</tr></tfoot>' +
                    '</table>' +
                '</div>' +
            '</div>';
        }

        function renderProductionPanel() {
            insTitle.textContent = "3. قسم الإنتاج والتعبئة";
            insBadge.textContent = "الإنتاج والتعبئة";
            insBadge.className = "badge badge-primary";

            const canEditExp = !!(hudData && hudData.can_edit_freezing_schedule);
            const inProgProd = productionBatches.filter(function (b) { return b.status === "IN_PROGRESS"; });
            const compProd = productionBatches.filter(function (b) { return b.status === "COMPLETED"; });
            if (prodSubTab === "pack" && !inProgProd.length) prodSubTab = "new";

            const activeBatch = inProgProd.find(function (b) { return b.id === selectedProdBatchId; })
                || inProgProd[0]
                || null;
            if (activeBatch) selectedProdBatchId = activeBatch.id;

            // Top Switch Tabs (Clean separation: Working on Active Batch vs Starting a New Batch!)
            let summaryHtml =
                '<div style="display:flex;gap:0.45rem;margin-bottom:0.65rem;">' +
                    '<button type="button" id="f3d-ptab-pack" class="btn btn-sm ' + (prodSubTab === "pack" ? "btn-primary" : "btn-secondary") + '" style="flex:1;"' + (inProgProd.length ? '' : ' disabled') + '>تشغيل وتعبئة دفعة (' + inProgProd.length + ')</button>' +
                    '<button type="button" id="f3d-ptab-new" class="btn btn-sm ' + (prodSubTab === "new" ? "btn-teal" : "btn-secondary") + '" style="flex:1;">+ دفعة إنتاج جديدة</button>' +
                '</div>';

            if (prodSubTab === "new") {
                // TAB 1: ONE-CLICK BATCH CREATE + FISH PICKER (Zero multi-form clutter!)
                const firstFreeFrzIdx = freezerLocations.findIndex(function (f) { return f.state !== "full"; });
                const freezerCards = freezerLocations.map(function (f, idx) {
                    const isFull = f.state === "full";
                    const capTxt = f.capacity_kg !== null && f.capacity_kg !== undefined
                        ? (' <span class="muted" style="font-size:0.74rem;">(إشغال ' + esc(f.percent) + '% • متبقي ' + esc(f.remaining_kg) + ' كجم)</span>' +
                            (isFull ? ' <span class="badge badge-danger" style="font-size:0.68rem;">🔒 ممتلئة ومقفولة</span>' : (f.state === "near" ? ' <span class="badge badge-warning" style="font-size:0.68rem;">قرب الامتلاء</span>' : '')))
                        : ' <span class="muted" style="font-size:0.74rem;">(سعة مفتوحة)</span>';
                    const isSel = !isFull && (idx === firstFreeFrzIdx || (firstFreeFrzIdx === -1 && idx === 0));
                    return '<label class="term-option-card" style="padding:0.4rem 0.65rem;font-size:0.81rem;' + (isFull ? 'opacity:0.6;background:#fef2f2;border-color:#fca5a5;cursor:not-allowed;' : '') + '">' +
                        '<input type="radio" name="freezing_location" value="' + f.id + '"' + (isSel ? " checked" : "") + (isFull ? " disabled" : "") + '> ❄ ' + esc(f.name) + capTxt +
                    '</label>';
                }).join("");

                const inputChecksHtml = eligibleInputs.length ? eligibleInputs.map(function (ei) {
                    return '<div class="f3d-list-card" style="padding:0.45rem 0.6rem;display:flex;align-items:center;justify-content:space-between;gap:0.45rem;">' +
                        '<label style="display:flex;align-items:center;gap:0.45rem;cursor:pointer;font-size:0.81rem;flex:1;">' +
                            '<input type="checkbox" name="selected_qii_ids" value="' + ei.id + '" checked style="width:16px;height:16px;">' +
                            '<span><strong>' + esc(ei.species_name) + '</strong> <span class="muted">(' + esc(ei.receiving_batch_code) + ')</span></span>' +
                        '</label>' +
                        '<div style="display:flex;align-items:center;gap:0.25rem;">' +
                            '<input type="number" step="0.001" min="0.001" max="' + esc(ei.remaining_kg) + '" name="selected_qii_qty_' + ei.id + '" value="' + esc(fmtNum(ei.remaining_kg)) + '" class="form-control" style="width:86px;padding:0.25rem 0.4rem;font-size:0.82rem;">' +
                            '<span class="muted" style="font-size:0.75rem;">كجم</span>' +
                        '</div>' +
                    '</div>';
                }).join("") : '<div class="f3d-error-box">لا توجد كميات سمك مقبولة من الجودة بعد؛ أتمم دفعة استلام في قسم الجودة أولاً.</div>';

                summaryHtml +=
                    '<div class="f3d-op-section">' +
                        '<div id="f3d-prod-create-err" class="f3d-error-box" style="display:none;"></div>' +
                        '<form id="f3d-prod-create-form">' +
                            '<div style="margin-bottom:0.65rem;">' +
                                '<div style="font-size:0.82rem;font-weight:800;color:var(--navy);margin-bottom:0.35rem;">1. اختر الفريزر الذي سيدخله السمك:</div>' +
                                '<div style="display:flex;flex-wrap:wrap;gap:0.35rem;">' + (freezerCards || '<span class="muted">لا توجد فريزرات.</span>') + '</div>' +
                            '</div>' +
                            '<div style="margin-bottom:0.65rem;">' +
                                '<div style="font-size:0.82rem;font-weight:800;color:var(--navy);margin-bottom:0.35rem;">2. علّم على السمك الجاهز للتصنيع:</div>' +
                                inputChecksHtml +
                            '</div>' +
                            '<details style="background:#ffffff;border:1px solid #d7e6f0;border-radius:8px;padding:0.4rem 0.6rem;margin-bottom:0.65rem;">' +
                                '<summary style="cursor:pointer;font-size:0.78rem;font-weight:700;color:#475569;">⚙ خيارات الاسم والوقت (مملوءة تلقائياً: الآن + 8 ساعات)</summary>' +
                                '<div class="form-grid" style="gap:0.4rem;margin-top:0.45rem;">' +
                                    '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">اسم الدفعة</label><input type="text" name="batch_code" class="form-control" required value="' + esc(suggestedArabicCode("إنتاج")) + '"></div>' +
                                    '<div class="form-group"><label class="form-label">وقت البدء</label><input type="datetime-local" name="started_at" id="f3d-prod-start" class="form-control" required value="' + esc(nowInputValue(0)) + '"></div>' +
                                    '<div class="form-group"><label class="form-label">انتهاء التجميد (+8س) ' + (canEditExp ? '' : '🔒') + '</label><input type="datetime-local" name="expected_freezing_ended_at" id="f3d-prod-exp" class="form-control" value="' + esc(nowInputValue(8)) + '"' + (canEditExp ? '' : ' readonly style="background:#f1f5f9;"') + '></div>' +
                                    '<input type="hidden" name="waste_quantity" value="0.000">' +
                                '</div>' +
                            '</details>' +
                            '<button type="submit" class="btn btn-primary" style="width:100%;">فتح الدفعة وتحميل السمك فوراً ✓</button>' +
                        '</form>' +
                    '</div>';

                insSummary.innerHTML = summaryHtml;
                const prodClassHtml = buildProductionClassificationHtml();
                const compArchiveHtml = compProd.length ? (
                    '<details open class="f3d-op-section" style="border-color:#94a3b8;background:#f8fafc;"><summary style="cursor:pointer;font-weight:800;font-size:0.82rem;color:#334155;">🔒 الدفعات المكتملة والمقفولة (' + compProd.length + ')</summary>' +
                    '<div style="margin-top:0.45rem;display:flex;flex-direction:column;gap:0.35rem;">' + compProd.map(function (cp) {
                        const lotsCnt = (cp.issued_lots || []).length;
                        return '<div class="f3d-list-card" style="font-size:0.78rem;background:#ffffff;border-color:#cbd5e1;opacity:0.9;">' +
                            '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;">' +
                                '<span><strong>' + esc(cp.batch_code) + '</strong> &bull; ❄ ' + esc(cp.freezing_location_name) + '</span>' +
                                '<span class="f3d-locked-pill">🔒 مقفولة (مكتملة / تم النقل)</span>' +
                            '</div>' +
                            '<div class="muted" style="font-size:0.74rem;margin-top:0.2rem;">المدخلات: ' + esc(cp.total_input_kg) + ' كجم &bull; المُنتج: ' + esc(cp.issued_total_kg || "0") + ' كجم &bull; عدد البالتات: ' + lotsCnt + '</div>' +
                        '</div>';
                    }).join("") + '</div></details>'
                ) : "";
                insTree.innerHTML = compArchiveHtml + prodClassHtml;
                wireTableSearchAndFilter(insTree);
            } else {
                // TAB 2: CLEAN ISOLATED PACKING & LOT-SPLITTING WORKSPACE
                const stationPills = inProgProd.map(function (pb, idx) {
                    const isSel = activeBatch && pb.id === activeBatch.id;
                    return '<button type="button" class="btn btn-sm ' + (isSel ? "btn-primary" : "btn-secondary") + ' f3d-select-prod-btn" data-pb-id="' + pb.id + '">' +
                        'محطة ' + (idx + 1) + ': ' + esc(pb.batch_code) + ' (' + esc(pb.total_input_kg) + ' كجم)</button>';
                }).join("");

                summaryHtml +=
                    '<div class="f3d-op-section" style="padding:0.55rem 0.65rem;">' +
                        '<div style="font-size:0.76rem;font-weight:800;color:#475569;margin-bottom:0.35rem;">اختر المحطة التي تعمل عليها:</div>' +
                        '<div style="display:flex;flex-wrap:wrap;gap:0.35rem;">' + stationPills + '</div>' +
                    '</div>';

                if (activeBatch) {
                    const remTotalNum = parseFloat(activeBatch.remaining_total_kg || activeBatch.total_input_kg || "0");
                    const issuedTotalNum = parseFloat(activeBatch.issued_total_kg || "0");
                    const spBreakdown = activeBatch.species_breakdown || [];
                    const issuedLots = activeBatch.issued_lots || [];

                    const spPillsHtml = spBreakdown.map(function (sb) {
                        const sbRem = parseFloat(sb.remaining_kg || "0");
                        const sbIn = parseFloat(sb.input_kg || "0");
                        const done = sbRem <= 0.0005;
                        return '<span style="display:inline-flex;align-items:center;gap:0.25rem;padding:0.18rem 0.45rem;border-radius:6px;font-size:0.74rem;font-weight:700;background:' + (done ? '#dcfce7' : '#e0f2fe') + ';color:' + (done ? '#166534' : '#0369a1') + ';border:1px solid ' + (done ? '#86efac' : '#bae6fd') + ';">' +
                            esc(sb.species_name) + ': ' + (done ? '0.000 كجم ✓ خلص' : ('متبقي ' + sbRem.toFixed(3) + ' / ' + sbIn.toFixed(3) + ' كجم')) +
                        '</span>';
                    }).join("");

                    summaryHtml +=
                        '<div class="f3d-locked-field" style="margin-bottom:0.55rem;flex-direction:column;align-items:stretch;gap:0.4rem;">' +
                            '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.4rem;">' +
                                '<div><strong>' + esc(activeBatch.batch_code) + '</strong> &larr; ❄ ' + esc(activeBatch.freezing_location_name) + '<br>' +
                                '<span style="font-size:0.76rem;color:#047857;">المدخلات: ' + esc(activeBatch.total_input_kg) + ' كجم &bull; مُدخل للفريزر: ' + issuedTotalNum.toFixed(3) + ' كجم &bull; متبقي: <strong>' + remTotalNum.toFixed(3) + ' كجم</strong></span></div>' +
                                '<span class="f3d-locked-pill">🔒 محطة معزولة</span>' +
                            '</div>' +
                            (spPillsHtml ? ('<div style="display:flex;flex-wrap:wrap;gap:0.3rem;">' + spPillsHtml + '</div>') : '') +
                        '</div>';

                    if (issuedLots.length) {
                        summaryHtml +=
                            '<details open class="f3d-op-section" style="padding:0.45rem 0.65rem;margin-bottom:0.55rem;background:#f0fdf4;border-color:#86efac;">' +
                                '<summary style="cursor:pointer;font-size:0.79rem;font-weight:800;color:#166534;">✓ بالتات دخلت الفريزر بالفعل (' + issuedLots.length + ' بالتة &bull; ' + issuedTotalNum.toFixed(3) + ' كجم)</summary>' +
                                '<div style="margin-top:0.35rem;display:flex;flex-direction:column;gap:0.25rem;">' +
                                    issuedLots.map(function (il) {
                                        return '<div style="display:flex;justify-content:space-between;align-items:center;font-size:0.76rem;background:#ffffff;border:1px solid #bbf7d0;border-radius:6px;padding:0.25rem 0.45rem;">' +
                                            '<span><strong>' + esc(il.lot_code) + '</strong> &bull; ' + esc(il.product_name) + '</span>' +
                                            '<span style="color:#15803d;font-weight:700;">' + esc(il.quantity_produced) + ' كجم (' + esc(il.box_count) + ' صندوق)</span>' +
                                        '</div>';
                                    }).join("") +
                                '</div>' +
                            '</details>';
                    }
                }
                insSummary.innerHTML = summaryHtml;

                let treeHtml = '';
                if (activeBatch) {
                    const isBatchLocked = activeBatch.status === "COMPLETED";
                    if (isBatchLocked) {
                        treeHtml += '<div class="f3d-locked-field" style="border-color:#94a3b8;background:#f8fafc;margin-bottom:0.55rem;">' +
                            '<span><strong>🔒 الدفعة مكتملة ومقفولة:</strong> تم نقل جميع البالتات إلى الفريزرات ولا يمكن التعديل أو الإضافة عليها.</span>' +
                            '<span class="f3d-locked-pill">مقفولة</span>' +
                        '</div>';
                    }
                    const usedQiiIds = activeBatch.inputs.map(function (x) { return x.qii_id; });
                    const availForBatch = isBatchLocked ? [] : eligibleInputs.filter(function (x) { return usedQiiIds.indexOf(x.id) === -1 && parseFloat(x.remaining_kg || "0") > 0.0005; });

                    // If no fish loaded yet -> prominent add section; if loaded -> neat collapsible!
                    if (availForBatch.length) {
                        const addContent =
                            '<div id="f3d-prod-inp-err" class="f3d-error-box" style="display:none;margin-top:0.4rem;"></div>' +
                            availForBatch.map(function (ei) {
                                return '<div class="f3d-list-card" style="padding:0.38rem 0.5rem;display:flex;align-items:center;justify-content:space-between;gap:0.35rem;margin-top:0.35rem;">' +
                                    '<span style="font-size:0.79rem;"><strong>' + esc(ei.species_name) + '</strong> (' + esc(ei.remaining_kg) + ' كجم)</span>' +
                                    '<div style="display:flex;gap:0.25rem;align-items:center;">' +
                                        '<input type="number" step="0.001" min="0.001" max="' + esc(ei.remaining_kg) + '" class="form-control f3d-quick-inp-qty" data-qii="' + ei.id + '" value="' + esc(fmtNum(ei.remaining_kg)) + '" style="width:78px;padding:0.2rem 0.35rem;font-size:0.8rem;">' +
                                        '<button type="button" class="btn btn-sm btn-teal f3d-quick-inp-btn" data-qii="' + ei.id + '">+ سحب</button>' +
                                    '</div>' +
                                '</div>';
                            }).join("");

                        treeHtml += activeBatch.inputs.length === 0
                            ? ('<div class="f3d-op-section"><div class="f3d-op-section-title"><span>اسحب السمك لهذه المحطة:</span></div>' + addContent + '</div>')
                            : ('<details class="f3d-op-section" style="padding:0.5rem 0.7rem;"><summary style="cursor:pointer;font-size:0.8rem;font-weight:700;color:#0f766e;">+ إضافة سمك إضافي من الجودة لهذه المحطة (' + availForBatch.length + ')</summary>' + addContent + '</details>');
                    }

                    const matchingProducts = activeProducts.filter(function (p) {
                        return activeBatch.species_ids.indexOf(p.species_id) !== -1;
                    });
                    if (!isBatchLocked && activeBatch.inputs.length && matchingProducts.length) {
                        const startMs = Date.parse(activeBatch.started_at_iso);
                        const safeEndedMs = Math.max(Date.now(), (isNaN(startMs) ? Date.now() : startMs) + 60000);
                        const pad2 = function (n) { return (n < 10 ? "0" : "") + n; };
                        const ed = new Date(safeEndedMs);
                        const defaultEndedIso = ed.getFullYear() + "-" + pad2(ed.getMonth() + 1) + "-" + pad2(ed.getDate()) + "T" + pad2(ed.getHours()) + ":" + pad2(ed.getMinutes());
                        const spBreakdown = activeBatch.species_breakdown || [];
                        const spRemMap = {};
                        spBreakdown.forEach(function (sb) { spRemMap[sb.species_id] = parseFloat(sb.remaining_kg || "0"); });
                        const genRowsHtml = matchingProducts.map(function (p) {
                            const spRem = spRemMap[p.species_id] || 0;
                            const spDone = spRem <= 0.0005;
                            return '<div style="display:flex;align-items:center;justify-content:space-between;gap:0.4rem;background:' + (spDone ? '#f0fdf4' : '#ffffff') + ';border:1px solid ' + (spDone ? '#86efac' : '#e2e8f0') + ';border-radius:7px;padding:0.35rem 0.5rem;">' +
                                '<div style="font-size:0.78rem;line-height:1.25;">' +
                                    '<strong>' + esc(p.label) + '</strong><br>' +
                                    (spDone
                                        ? '<span style="color:#15803d;font-size:0.73rem;font-weight:700;">0.000 كجم ✓ خلص</span>'
                                        : '<span style="color:#0369a1;font-size:0.73rem;font-weight:700;">متبقي: ' + spRem.toFixed(3) + ' كجم</span>') +
                                '</div>' +
                                '<div style="display:flex;align-items:center;gap:0.2rem;flex-shrink:0;">' +
                                    '<button type="button" class="btn btn-sm btn-secondary f3d-cnt-step" data-step="-1" data-prod-id="' + p.id + '" style="padding:0.15rem 0.42rem;font-weight:800;"' + (spDone ? ' disabled' : '') + '>-</button>' +
                                    '<input type="number" step="1" min="0" max="50" class="form-control f3d-gen-prod-count" data-prod-id="' + p.id + '" data-species-id="' + p.species_id + '" value="0" style="width:52px;padding:0.2rem 0.25rem;font-size:0.84rem;font-weight:800;text-align:center;"' + (spDone ? ' disabled' : '') + '>' +
                                    '<button type="button" class="btn btn-sm btn-secondary f3d-cnt-step" data-step="1" data-prod-id="' + p.id + '" style="padding:0.15rem 0.42rem;font-weight:800;"' + (spDone ? ' disabled' : '') + '>+</button>' +
                                '</div>' +
                            '</div>';
                        }).join("");

                        treeHtml +=
                            '<div class="f3d-op-section" style="border-color:#2563eb;border-width:2px;">' +
                                '<div class="f3d-op-section-title"><span>بدء بالتة وتوزيع الأصناف</span><span class="badge badge-primary">متبقي ' + esc(activeBatch.remaining_total_kg) + ' كجم</span></div>' +
                                '<div id="f3d-prod-comp-err" class="f3d-error-box" style="display:none;"></div>' +
                                '<div style="background:#f8fafc;border:1px solid #cbd5e1;border-radius:9px;padding:0.5rem;margin-bottom:0.55rem;">' +
                                    '<div style="font-size:0.79rem;font-weight:800;color:var(--navy);margin-bottom:0.35rem;">🎲 حدد عدد البالتات أمام الصنف المطلوب (مثلاً 2 للسردين):</div>' +
                                    '<div style="display:flex;flex-direction:column;gap:0.3rem;margin-bottom:0.45rem;">' + genRowsHtml + '</div>' +
                                    '<div style="display:flex;gap:0.35rem;flex-wrap:wrap;">' +
                                        '<button type="button" id="f3d-generate-by-counts-btn" class="btn btn-sm btn-primary" style="flex:2;font-size:0.78rem;">توليد وتقسيم البالتات المحددة ⚡</button>' +
                                        '<button type="button" id="f3d-add-split-lot-btn" class="btn btn-sm btn-teal" style="flex:1;font-size:0.76rem;">+ بالتة يدوي</button>' +
                                    '</div>' +
                                '</div>' +
                                '<form id="f3d-prod-comp-form">' +
                                    '<input type="hidden" name="lots-TOTAL_FORMS" id="f3d-lots-total" value="0">' +
                                    '<input type="hidden" name="lots-INITIAL_FORMS" value="0">' +
                                    '<input type="hidden" name="lots-MIN_NUM_FORMS" value="1">' +
                                    '<input type="hidden" name="lots-MAX_NUM_FORMS" value="1000">' +
                                    '<div style="display:flex;align-items:center;justify-content:space-between;gap:0.5rem;background:#ffffff;border:1px solid #cbd5e1;border-radius:8px;padding:0.4rem 0.55rem;margin-bottom:0.45rem;">' +
                                        '<span style="font-size:0.79rem;font-weight:700;">هالك الإنتاج الإجمالي (كجم):</span>' +
                                        '<input type="number" step="0.001" min="0" name="waste_quantity" id="f3d-comp-waste" class="form-control" required value="' + esc(fmtNum(activeBatch.waste_quantity || "0")) + '" style="width:105px;padding:0.22rem 0.4rem;">' +
                                    '</div>' +
                                    '<div id="f3d-mass-bar" class="f3d-list-card" style="background:#f0f9ff;border-color:#7dd3fc;font-size:0.77rem;"></div>' +
                                    '<div id="f3d-lots-container"></div>' +
                                    '<details style="margin-bottom:0.5rem;font-size:0.77rem;">' +
                                        '<summary style="cursor:pointer;color:#475569;font-weight:700;">⚙ وقت انتهاء الدفعة العام (مضبوط تلقائياً)</summary>' +
                                        '<div style="margin-top:0.35rem;"><input type="datetime-local" name="ended_at" class="form-control" required value="' + esc(defaultEndedIso) + '"></div>' +
                                    '</details>' +
                                    '<div style="display:flex;flex-direction:column;gap:0.38rem;">' +
                                        '<button type="button" id="f3d-issue-partial-btn" class="btn btn-teal" style="width:100%;">إدخال البالتات المعروضة للثلاجة الآن ❄</button>' +
                                        '<button type="submit" id="f3d-complete-submit-btn" class="btn btn-primary" style="width:100%;">إتمام الدفعة بالكامل وإغلاقها بالرافعة ✓</button>' +
                                    '</div>' +
                                '</form>' +
                            '</div>';
                    } else if (!isBatchLocked && activeBatch.inputs.length && !matchingProducts.length) {
                        treeHtml += '<div class="f3d-error-box">لا توجد منتجات نشطة مطابقة لأنواع الأسماك المضافة في هذه الدفعة.</div>';
                    }
                }
                treeHtml += buildProductionClassificationHtml();
                insTree.innerHTML = treeHtml;
                wireTableSearchAndFilter(insTree);
            }

            // Tab Switch Listeners
            const tabPackBtn = document.getElementById("f3d-ptab-pack");
            const tabNewBtn = document.getElementById("f3d-ptab-new");
            if (tabPackBtn) tabPackBtn.addEventListener("click", function () { prodSubTab = "pack"; renderProductionPanel(); });
            if (tabNewBtn) tabNewBtn.addEventListener("click", function () { prodSubTab = "new"; renderProductionPanel(); });

            insSummary.querySelectorAll(".f3d-select-prod-btn").forEach(function (btn) {
                btn.addEventListener("click", function () {
                    selectedProdBatchId = Number(btn.getAttribute("data-pb-id"));
                    prodSubTab = "pack";
                    renderProductionPanel();
                });
            });

            const pStart = document.getElementById("f3d-prod-start");
            const pExp = document.getElementById("f3d-prod-exp");
            if (pStart && pExp && !pExp.readOnly) {
                pStart.addEventListener("change", function () {
                    const dt = new Date(pStart.value);
                    if (!isNaN(dt.getTime())) {
                        const d2 = new Date(dt.getTime() + 8 * 3600000);
                        const pad = function (n) { return (n < 10 ? "0" : "") + n; };
                        pExp.value = d2.getFullYear() + "-" + pad(d2.getMonth() + 1) + "-" + pad(d2.getDate()) + "T" + pad(d2.getHours()) + ":" + pad(d2.getMinutes());
                    }
                });
            }

            insTree.querySelectorAll(".f3d-quick-inp-btn").forEach(function (btn) {
                btn.addEventListener("click", async function () {
                    const qiiId = btn.getAttribute("data-qii");
                    const qtyInp = insTree.querySelector('.f3d-quick-inp-qty[data-qii="' + qiiId + '"]');
                    const qtyVal = qtyInp ? qtyInp.value : "";
                    const errBox = document.getElementById("f3d-prod-inp-err");
                    if (errBox) errBox.style.display = "none";
                    setButtonLoading(btn, true, "+ سحب");
                    try {
                        const res = await postAction(
                            cfg.productionInputAddUrlTpl.replace("__ID__", String(activeBatch.id)),
                            { quality_inspection_item: qiiId, quantity_used: qtyVal }
                        );
                        applyServerState(res.state);
                        showToast(res.message);
                    } catch (err) {
                        if (errBox) { errBox.textContent = err.message; errBox.style.display = "block"; }
                        else showToast(err.message, true);
                        setButtonLoading(btn, false, "+ سحب");
                    }
                });
            });

            const lotsContainer = document.getElementById("f3d-lots-container");
            const totalFormsInp = document.getElementById("f3d-lots-total");
            const wasteInp = document.getElementById("f3d-comp-waste");
            const massBar = document.getElementById("f3d-mass-bar");
            const addSplitBtn = document.getElementById("f3d-add-split-lot-btn");
            const genCountsBtn = document.getElementById("f3d-generate-by-counts-btn");
            const issuePartialBtn = document.getElementById("f3d-issue-partial-btn");
            const compSubmitBtn = document.getElementById("f3d-complete-submit-btn");

            if (lotsContainer && activeBatch && activeBatch.status === "IN_PROGRESS") {
                const matchingProducts = activeProducts.filter(function (p) {
                    return activeBatch.species_ids.indexOf(p.species_id) !== -1;
                });
                const totalInputKg = parseFloat(activeBatch.total_input_kg || "0");
                const issuedTotalKg = parseFloat(activeBatch.issued_total_kg || "0");
                const issuedLotsCount = (activeBatch.issued_lots || []).length;
                const spRemMap = {};
                const spNameMap = {};
                (activeBatch.species_breakdown || []).forEach(function (sb) {
                    spRemMap[sb.species_id] = parseFloat(sb.remaining_kg || "0");
                    spNameMap[sb.species_id] = sb.species_name;
                });

                let hasManualWeightEdit = false;
                let lastOkComplete = false;
                let lastRowsCount = 0;

                function netRemainingBeforeDraftsKg() {
                    const waste = parseFloat((wasteInp && wasteInp.value) || "0") || 0;
                    return Math.max(0, +(totalInputKg - issuedTotalKg - waste).toFixed(3));
                }

                function computeRemainingKg(excludeIdx) {
                    let sumLots = 0;
                    lotsContainer.querySelectorAll(".f3d-split-qty").forEach(function (inp, i) {
                        if (excludeIdx !== undefined && i === excludeIdx) return;
                        sumLots += parseFloat(inp.value || "0") || 0;
                    });
                    return +(netRemainingBeforeDraftsKg() - sumLots).toFixed(3);
                }

                function computeRemainingForSpeciesKg(speciesId, excludeIdx) {
                    const baseRem = spRemMap[speciesId] || 0;
                    let sumSpLots = 0;
                    lotsContainer.querySelectorAll(".f3d-lot-row-form").forEach(function (rowEl, i) {
                        if (excludeIdx !== undefined && i === excludeIdx) return;
                        const sel = rowEl.querySelector(".f3d-split-prod");
                        const opt = sel && sel.options[sel.selectedIndex];
                        const rSpId = Number((opt && opt.getAttribute("data-species-id")) || "0");
                        if (rSpId === speciesId) {
                            sumSpLots += parseFloat((rowEl.querySelector(".f3d-split-qty") || {}).value || "0") || 0;
                        }
                    });
                    const spRem = +(baseRem - sumSpLots).toFixed(3);
                    const totalRem = computeRemainingKg(excludeIdx);
                    return Math.max(0, Math.min(spRem, totalRem));
                }

                function updateMassBar() {
                    if (!massBar) return;
                    const waste = parseFloat((wasteInp && wasteInp.value) || "0") || 0;
                    let sumDrafts = 0;
                    const draftBySp = {};
                    lotsContainer.querySelectorAll(".f3d-lot-row-form").forEach(function (rowEl) {
                        const sel = rowEl.querySelector(".f3d-split-prod");
                        const opt = sel && sel.options[sel.selectedIndex];
                        const rSpId = Number((opt && opt.getAttribute("data-species-id")) || "0");
                        const q = parseFloat((rowEl.querySelector(".f3d-split-qty") || {}).value || "0") || 0;
                        sumDrafts += q;
                        draftBySp[rSpId] = (draftBySp[rSpId] || 0) + q;
                    });
                    const targetLeft = +(totalInputKg - issuedTotalKg - waste).toFixed(3);
                    const remAfterDrafts = +(targetLeft - sumDrafts).toFixed(3);
                    const rowsCount = lotsContainer.querySelectorAll(".f3d-lot-row-form").length;
                    const okComplete = Math.abs(remAfterDrafts) < 0.0005 && (sumDrafts > 0 || issuedLotsCount > 0);
                    let spWarnings = "";
                    Object.keys(draftBySp).forEach(function (sidStr) {
                        const sid = Number(sidStr);
                        const availSp = spRemMap[sid] || 0;
                        if (draftBySp[sid] - availSp > 0.0005) {
                            spWarnings += '<br><strong style="color:#dc2626;">⚠ كمية ' + esc(spNameMap[sid] || "النوع") + ' (' + draftBySp[sid].toFixed(3) + ') تتجاوز المتبقي (' + availSp.toFixed(3) + ' كجم)</strong>';
                        }
                    });
                    if (issuePartialBtn) {
                        issuePartialBtn.style.display = rowsCount > 0 ? "block" : "none";
                        issuePartialBtn.textContent = rowsCount > 1
                            ? ("إدخال جميع البالتات المعروضة (" + rowsCount + " بالتة) للمخزن الآن ❄")
                            : "إدخال البالتة المعروض للمخزن الآن ❄";
                    }
                    lastOkComplete = okComplete;
                    lastRowsCount = rowsCount;
                    if (compSubmitBtn) {
                        compSubmitBtn.style.display = okComplete ? "block" : "none";
                        compSubmitBtn.disabled = !okComplete;
                        compSubmitBtn.textContent = rowsCount === 0 && issuedLotsCount > 0
                            ? "إتمام الدفعة وإغلاقها نهائياً ✓"
                            : "إدخال البالتات للثلاجة وإتمام الدفعة بالكامل ✓";
                    }
                    massBar.innerHTML =
                        '<strong>المتبقي بالدفعة:</strong> ' + fmtNum(Math.max(0, targetLeft).toFixed(3)) + ' كجم &bull; ' +
                        '<strong>بالبالتات المعروضة الآن:</strong> ' + fmtNum(sumDrafts.toFixed(3)) + ' كجم<br>' +
                        '<strong style="color:' + (okComplete ? "#047857" : "#0369a1") + ';">' +
                        (okComplete
                            ? "✓ كل كميات الدفعة مكتملة — يمكنك إتمام وإغلاق الدفعة بالكامل الآن"
                            : (rowsCount > 0
                                ? ("سيُدخل " + fmtNum(sumDrafts.toFixed(3)) + " كجم للثلاجة ويتبقى بالدفعة " + fmtNum(remAfterDrafts.toFixed(3)) + " كجم")
                                : "حدد عدد البالتات أمام أي صنف بالأعلى (مثلاً 2 للسردين) لتجهيز البالتات فوراً")) +
                        '</strong>' + stripIntZerosText(spWarnings);
                }

                function syncLocLockingForRow(rowEl, qty) {
                    const locSel = rowEl.querySelector(".f3d-split-loc");
                    if (!locSel) return false;
                    let firstValidIdx = -1;
                    let currentInvalid = false;
                    Array.prototype.forEach.call(locSel.options, function (opt, idx) {
                        if (!opt.dataset.baseLabel) opt.dataset.baseLabel = opt.textContent;
                        const isAlwaysFull = opt.getAttribute("data-full") === "1";
                        const remRaw = opt.getAttribute("data-rem");
                        const hasRem = remRaw !== null && remRaw !== "";
                        const remNum = hasRem ? parseFloat(remRaw) : NaN;
                        const overCap = !isNaN(remNum) && qty > 0 && qty > remNum + 0.0005;
                        const shouldLock = isAlwaysFull || overCap;
                        opt.disabled = shouldLock;
                        if (shouldLock) {
                            const cleanBase = opt.dataset.baseLabel.replace(/^🔒\s*/, "");
                            opt.textContent = isAlwaysFull ? ("🔒 " + cleanBase) : ("🔒 " + cleanBase + " [مقفولة: المتاح أصغر من كمية البالتة]");
                        } else {
                            opt.textContent = opt.dataset.baseLabel;
                            if (firstValidIdx === -1) firstValidIdx = idx;
                        }
                        if (idx === locSel.selectedIndex && shouldLock) currentInvalid = true;
                    });
                    if (currentInvalid && firstValidIdx !== -1) {
                        locSel.selectedIndex = firstValidIdx;
                        currentInvalid = false;
                    }
                    return currentInvalid;
                }

                function updateRowBoxHint(rowEl) {
                    const sel = rowEl.querySelector(".f3d-split-prod");
                    const qtyInp = rowEl.querySelector(".f3d-split-qty");
                    const hintEl = rowEl.querySelector(".f3d-split-box-hint");
                    if (!sel || !qtyInp || !hintEl) return;
                    const opt = sel.options[sel.selectedIndex];
                    const stdW = parseFloat((opt && opt.getAttribute("data-std")) || "0");
                    const maxW = parseFloat((opt && opt.getAttribute("data-max")) || "0");
                    const qty = parseFloat(qtyInp.value || "0");
                    const noFittingLoc = syncLocLockingForRow(rowEl, qty);
                    if (stdW > 0 && qty > 0) {
                        const full = Math.floor(qty / stdW + 1e-9);
                        const rem = +(qty - full * stdW).toFixed(3);
                        let msg = "= " + full + " صندوق قياسي (" + stdW + " كجم)";
                        if (rem > 0.0005) {
                            msg += " + صندوق منفصل " + rem + " كجم";
                            if (maxW > 0 && rem > maxW) msg += " ⚠️ يتجاوز الحد الأقصى (" + maxW + ")";
                        }
                        const locSel = rowEl.querySelector(".f3d-split-loc");
                        const locOpt = locSel && locSel.options[locSel.selectedIndex];
                        const locRemRaw = locOpt ? locOpt.getAttribute("data-rem") : "";
                        let overCap = noFittingLoc;
                        if (locRemRaw !== "" && locRemRaw !== null) {
                            const locRemNum = parseFloat(locRemRaw);
                            if (!isNaN(locRemNum)) {
                                if (qty > locRemNum + 0.0005) {
                                    msg += " | 🔒 يتجاوز المساحة الفارغة بالثلاجة (" + locRemNum.toFixed(3) + " كجم)!";
                                    overCap = true;
                                } else {
                                    msg += " | متاح بمكان التخزين: " + locRemNum.toFixed(3) + " كجم";
                                }
                            }
                        }
                        hintEl.style.color = overCap ? "#dc2626" : "#0369a1";
                        hintEl.textContent = stripIntZerosText(msg);
                    } else {
                        hintEl.textContent = "أدخل الوزن لحساب الصناديق.";
                    }
                }

                function getRowSpeciesId(rowEl) {
                    const sel = rowEl.querySelector(".f3d-split-prod");
                    const opt = sel && sel.options[sel.selectedIndex];
                    return Number((opt && opt.getAttribute("data-species-id")) || "0");
                }

                function rebalanceSiblingLots(editedRowEl) {
                    const sid = getRowSpeciesId(editedRowEl);
                    if (!sid) return;
                    const allRows = Array.prototype.slice.call(lotsContainer.querySelectorAll(".f3d-lot-row-form"));
                    const sameSpRows = allRows.filter(function (r) { return getRowSpeciesId(r) === sid; });
                    const autoSiblings = sameSpRows.filter(function (r) {
                        return r !== editedRowEl && r.dataset.userEdited !== "1";
                    });
                    if (!autoSiblings.length) return;

                    let otherSpDraftMg = 0;
                    let lockedSameSpMg = 0;
                    allRows.forEach(function (r) {
                        const rSp = getRowSpeciesId(r);
                        const mg = Math.max(0, Math.round((parseFloat((r.querySelector(".f3d-split-qty") || {}).value || "0") || 0) * 1000));
                        if (rSp !== sid) {
                            otherSpDraftMg += mg;
                        } else if (r === editedRowEl || r.dataset.userEdited === "1") {
                            lockedSameSpMg += mg;
                        }
                    });

                    const wasteMg = Math.max(0, Math.round((parseFloat((wasteInp && wasteInp.value) || "0") || 0) * 1000));
                    const batchTargetLeftMg = Math.max(0, Math.round((totalInputKg - issuedTotalKg) * 1000) - wasteMg);
                    const spCapMg = Math.max(0, Math.round((spRemMap[sid] || 0) * 1000));
                    const effectiveSpBudgetMg = Math.min(spCapMg, Math.max(0, batchTargetLeftMg - otherSpDraftMg));

                    const remForAutoMg = Math.max(0, effectiveSpBudgetMg - lockedSameSpMg);
                    const k = autoSiblings.length;
                    const base = Math.floor(remForAutoMg / k);
                    const rem = remForAutoMg - base * k;
                    autoSiblings.forEach(function (sibRow, i) {
                        const qtyMg = base + (i < rem ? 1 : 0);
                        const qInp = sibRow.querySelector(".f3d-split-qty");
                        if (qInp) qInp.value = fmtNum((qtyMg / 1000).toFixed(3));
                        updateRowBoxHint(sibRow);
                    });
                }

                function syncCountInputsFromRows() {
                    const countByProd = {};
                    lotsContainer.querySelectorAll(".f3d-lot-row-form").forEach(function (rowEl) {
                        const sel = rowEl.querySelector(".f3d-split-prod");
                        if (sel && sel.value) {
                            countByProd[sel.value] = (countByProd[sel.value] || 0) + 1;
                        }
                    });
                    insTree.querySelectorAll(".f3d-gen-prod-count").forEach(function (inp) {
                        const pid = inp.getAttribute("data-prod-id");
                        inp.value = String(countByProd[pid] || 0);
                    });
                }

                function nextUniqueLotCode(batchId, minSeq) {
                    const usedCodes = {};
                    (activeBatch.issued_lots || []).forEach(function (il) {
                        if (il.lot_code) usedCodes[il.lot_code] = true;
                    });
                    lotsContainer.querySelectorAll('input[name$="-lot_code"]').forEach(function (inp) {
                        if (inp.value) usedCodes[inp.value.trim()] = true;
                    });
                    let seq = Math.max(1, minSeq || 1);
                    while (seq < 1000) {
                        const cand = suggestedArabicCode("د" + batchId + "-ل" + seq);
                        const prefix = "د" + batchId + "-ل" + seq + "-";
                        const collision = Object.keys(usedCodes).some(function (c) {
                            return c === cand || c.indexOf(prefix) === 0;
                        });
                        if (!collision) return cand;
                        seq += 1;
                    }
                    return suggestedArabicCode("د" + batchId + "-ل" + seq);
                }

                function rebalanceUneditedSpecies(speciesId) {
                    if (!speciesId) return;
                    const allRows = Array.prototype.slice.call(lotsContainer.querySelectorAll(".f3d-lot-row-form"));
                    const unedited = allRows.filter(function (r) {
                        return getRowSpeciesId(r) === speciesId && r.dataset.userEdited !== "1";
                    });
                    if (!unedited.length) return;
                    let usedElsewhereMg = 0;
                    let lockedSameSpMg = 0;
                    allRows.forEach(function (r) {
                        const rSp = getRowSpeciesId(r);
                        const mg = Math.max(0, Math.round((parseFloat((r.querySelector(".f3d-split-qty") || {}).value || "0") || 0) * 1000));
                        if (rSp !== speciesId) usedElsewhereMg += mg;
                        else if (r.dataset.userEdited === "1") lockedSameSpMg += mg;
                    });
                    const wasteMg = Math.max(0, Math.round((parseFloat((wasteInp && wasteInp.value) || "0") || 0) * 1000));
                    const batchLeftMg = Math.max(0, Math.round((totalInputKg - issuedTotalKg) * 1000) - wasteMg);
                    const spCapMg = Math.max(0, Math.round((spRemMap[speciesId] || 0) * 1000));
                    const budgetMg = Math.min(spCapMg, Math.max(0, batchLeftMg - usedElsewhereMg));
                    const remMg = Math.max(0, budgetMg - lockedSameSpMg);
                    const k = unedited.length;
                    const base = Math.floor(remMg / k);
                    const rem = remMg - base * k;
                    unedited.forEach(function (rowEl, i) {
                        const qtyMg = base + (i < rem ? 1 : 0);
                        const qInp = rowEl.querySelector(".f3d-split-qty");
                        if (qInp) qInp.value = qtyMg > 0 ? fmtNum((qtyMg / 1000).toFixed(3)) : "";
                        updateRowBoxHint(rowEl);
                    });
                }

                function reindexRows() {
                    const rows = Array.prototype.slice.call(lotsContainer.querySelectorAll(".f3d-lot-row-form"));
                    if (totalFormsInp) totalFormsInp.value = String(rows.length);
                    rows.forEach(function (rowEl, idx) {
                        rowEl.querySelector(".f3d-row-num").textContent = "بالتة #" + (issuedLotsCount + idx + 1);
                        const delBtn = rowEl.querySelector(".f3d-del-split-btn");
                        if (delBtn) delBtn.style.display = (rows.length > 1 || issuedLotsCount > 0) ? "inline-flex" : "none";
                        const sendOneBtn = rowEl.querySelector(".f3d-send-one-lot-btn");
                        if (sendOneBtn) sendOneBtn.style.display = "inline-flex";
                        rowEl.querySelectorAll("[name]").forEach(function (el) {
                            el.name = el.name.replace(/^lots-\d+-/, "lots-" + idx + "-");
                        });
                    });
                    updateMassBar();
                }

                function appendLotRow(initialQty, productId, skipCountSync) {
                    const idx = lotsContainer.querySelectorAll(".f3d-lot-row-form").length;
                    const seqNum = issuedLotsCount + idx + 1;
                    const uniqueLotCode = nextUniqueLotCode(activeBatch.id, seqNum);
                    const chosenId = productId ? Number(productId) : (matchingProducts[0] ? matchingProducts[0].id : 0);
                    const prodOptsHtml = matchingProducts.map(function (p) {
                        return '<option value="' + p.id + '" data-species-id="' + p.species_id + '" data-std="' + esc(p.net_weight_per_box) + '" data-max="' + esc(p.max_box_weight || "") + '"' + (p.id === chosenId ? ' selected' : '') + '>' + esc(p.label) + '</option>';
                    }).join("");
                    const sortedLocs = transferLocations.slice().sort(function (a, b) {
                        const aFull = a.state === "full" ? 1 : 0;
                        const bFull = b.state === "full" ? 1 : 0;
                        if (aFull !== bFull) return aFull - bFull;
                        const aOpen = (a.remaining_kg === null || a.remaining_kg === undefined) ? 1 : 0;
                        const bOpen = (b.remaining_kg === null || b.remaining_kg === undefined) ? 1 : 0;
                        if (aOpen !== bOpen) return aOpen - bOpen;
                        const aRem = parseFloat(a.remaining_kg || "0") || 0;
                        const bRem = parseFloat(b.remaining_kg || "0") || 0;
                        return bRem - aRem;
                    });
                    const defaultLocId = Number(activeBatch.freezing_location_id || 0);
                    const defLocObj = sortedLocs.find(function (l) { return l.id === defaultLocId; });
                    const firstNonFullLoc = sortedLocs.find(function (l) { return l.state !== "full"; });
                    const pickedLocId = (defLocObj && defLocObj.state !== "full") ? defaultLocId : (firstNonFullLoc ? firstNonFullLoc.id : defaultLocId);
                    const locOptsHtml = sortedLocs.map(function (loc) {
                        const isFull = loc.state === "full";
                        const remAttr = loc.remaining_kg !== null && loc.remaining_kg !== undefined ? esc(loc.remaining_kg) : "";
                        const capMeta = loc.capacity_kg !== null && loc.capacity_kg !== undefined
                            ? (" — متبقي " + fmtNum(loc.remaining_kg) + " كجم (إشغال " + fmtNum(loc.percent) + "%)" + (isFull ? " [🔒 ممتلئة ومقفولة]" : (loc.state === "near" ? " [قرب الامتلاء]" : "")))
                            : " — سعة مفتوحة";
                        return '<option value="' + loc.id + '" data-rem="' + remAttr + '" data-full="' + (isFull ? "1" : "0") + '"' + (loc.id === pickedLocId && !isFull ? ' selected' : '') + (isFull ? ' disabled' : '') + '>' + (isFull ? '🔒 ' : '') + esc(loc.path_label) + " (" + esc(loc.type_label) + ")" + esc(capMeta) + '</option>';
                    }).join("");
                    const resCustOptsHtml = '<option value="">— حر بدون حجز (متاح للبيع) —</option>' + activeCustomers.map(function (c) {
                        return '<option value="' + c.id + '">' + esc(c.name) + ' (' + esc(c.customer_type_label) + ')</option>';
                    }).join("");
                    const rowEl = document.createElement("div");
                    rowEl.className = "f3d-lot-row-form";
                    rowEl.innerHTML =
                        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.35rem;gap:0.25rem;flex-wrap:wrap;">' +
                            '<strong class="f3d-row-num" style="font-size:0.82rem;color:var(--navy);">بالتة #' + seqNum + '</strong>' +
                            '<div style="display:flex;gap:0.25rem;flex-wrap:wrap;">' +
                                '<button type="button" class="btn btn-sm btn-teal f3d-send-one-lot-btn" style="padding:0.15rem 0.45rem;font-size:0.73rem;">إدخال لمكان التخزين الآن ❄</button>' +
                                '<button type="button" class="btn btn-sm btn-secondary f3d-fill-rem-btn" style="padding:0.15rem 0.4rem;font-size:0.73rem;">تعبئة الباقي</button>' +
                                '<button type="button" class="btn btn-sm btn-secondary f3d-del-split-btn" style="padding:0.15rem 0.4rem;font-size:0.73rem;color:#dc2626;">× حذف</button>' +
                            '</div>' +
                        '</div>' +
                        '<div class="form-grid" style="gap:0.4rem;">' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">المنتج</label><select name="lots-' + idx + '-product" class="form-select f3d-split-prod" required>' + prodOptsHtml + '</select></div>' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">مكان التخزين (فريزر / غرفة تبريد / صف / رف)</label><select name="lots-' + idx + '-storage_location" class="form-select f3d-split-loc">' + locOptsHtml + '</select></div>' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">الوزن (كجم)</label><input type="number" step="0.001" min="0.001" name="lots-' + idx + '-total_quantity" class="form-control f3d-split-qty" required value="' + esc(initialQty > 0 ? fmtNum(initialQty.toFixed(3)) : "") + '"></div>' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">🔒 حجز البالتة باسم عميل (اختياري)</label><select name="lots-' + idx + '-reserved_customer" class="form-select f3d-split-res-cust">' + resCustOptsHtml + '</select></div>' +
                            '<div class="f3d-split-box-hint" style="grid-column:1/-1;font-size:0.76rem;font-weight:700;color:#0369a1;"></div>' +
                            '<details style="grid-column:1/-1;font-size:0.76rem;">' +
                                '<summary style="cursor:pointer;color:#64748b;font-weight:700;">⚙ كود البالتة والتوقيت والصلاحية (تلقائي)</summary>' +
                                '<div class="form-grid" style="gap:0.35rem;margin-top:0.35rem;">' +
                                    '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">اسم / كود البالتة</label><input type="text" name="lots-' + idx + '-lot_code" class="form-control" required value="' + esc(uniqueLotCode) + '"></div>' +
                                    '<div class="form-group"><label class="form-label">بدء التجميد</label><input type="datetime-local" name="lots-' + idx + '-freezing_started_at" class="form-control" required value="' + esc(activeBatch.started_at_iso) + '"></div>' +
                                    '<div class="form-group"><label class="form-label">المتوقع (+8س) ' + (canEditExp ? '' : '🔒') + '</label><input type="datetime-local" name="lots-' + idx + '-expected_freezing_ended_at" class="form-control" value="' + esc(activeBatch.expected_freezing_ended_at_iso) + '"' + (canEditExp ? '' : ' readonly style="background:#f1f5f9;"') + '></div>' +
                                    '<div class="form-group"><label class="form-label">انتهاء التجميد الفعلي</label><input type="datetime-local" name="lots-' + idx + '-freezing_ended_at" class="form-control" required value="' + esc(activeBatch.expected_freezing_ended_at_iso) + '"></div>' +
                                    '<div class="form-group"><label class="form-label">تاريخ الصلاحية</label><input type="date" name="lots-' + idx + '-expiry_date" class="form-control"></div>' +
                                '</div>' +
                            '</details>' +
                            '<input type="hidden" name="lots-' + idx + '-status" value="AVAILABLE">' +
                        '</div>';

                    lotsContainer.appendChild(rowEl);
                    rowEl.querySelector(".f3d-split-prod").addEventListener("change", function () { updateRowBoxHint(rowEl); updateMassBar(); syncCountInputsFromRows(); });
                    const locSelEl = rowEl.querySelector(".f3d-split-loc");
                    if (locSelEl) locSelEl.addEventListener("change", function () { updateRowBoxHint(rowEl); });
                    rowEl.querySelector(".f3d-split-qty").addEventListener("input", function () {
                        hasManualWeightEdit = true;
                        rowEl.dataset.userEdited = "1";
                        updateRowBoxHint(rowEl);
                        rebalanceSiblingLots(rowEl);
                        updateMassBar();
                    });
                    rowEl.querySelector(".f3d-fill-rem-btn").addEventListener("click", function () {
                        hasManualWeightEdit = true;
                        rowEl.dataset.userEdited = "1";
                        const rows = Array.prototype.slice.call(lotsContainer.querySelectorAll(".f3d-lot-row-form"));
                        const myIdx = rows.indexOf(rowEl);
                        const sel = rowEl.querySelector(".f3d-split-prod");
                        const opt = sel && sel.options[sel.selectedIndex];
                        const rSpId = Number((opt && opt.getAttribute("data-species-id")) || "0");
                        const rem = rSpId ? computeRemainingForSpeciesKg(rSpId, myIdx) : Math.max(0, computeRemainingKg(myIdx));
                        rowEl.querySelector(".f3d-split-qty").value = fmtNum(rem.toFixed(3));
                        updateRowBoxHint(rowEl);
                        updateMassBar();
                    });
                    rowEl.querySelector(".f3d-del-split-btn").addEventListener("click", function () {
                        rowEl.remove();
                        reindexRows();
                        syncCountInputsFromRows();
                    });
                    rowEl.querySelector(".f3d-send-one-lot-btn").addEventListener("click", async function () {
                        const sendBtn = rowEl.querySelector(".f3d-send-one-lot-btn");
                        const errBox = document.getElementById("f3d-prod-comp-err");
                        if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
                        const fd = new FormData();
                        fd.append("lots-TOTAL_FORMS", "1");
                        fd.append("lots-INITIAL_FORMS", "0");
                        fd.append("lots-MIN_NUM_FORMS", "1");
                        fd.append("lots-MAX_NUM_FORMS", "1000");
                        rowEl.querySelectorAll("[name]").forEach(function (el) {
                            const fieldName = el.name.replace(/^lots-\d+-/, "lots-0-");
                            fd.append(fieldName, el.value);
                        });
                        setButtonLoading(sendBtn, true, "إدخال للفريزر الآن ❄");
                        try {
                            const res = await postAction(cfg.productionIssueLotsUrlTpl.replace("__ID__", String(activeBatch.id)), fd);
                            const dst = freezerCenterMap[res.freezer_id] || { x: 0, z: 6 };
                            activeForkliftAnim = {
                                startTime: timeSec, duration: 2.0,
                                label: "إدخال " + (res.lot_codes && res.lot_codes.length ? res.lot_codes[0] : "") + " → " + res.freezer_code,
                                fromX: 0, fromZ: 18.5, toX: dst.x, toZ: dst.z, color: "#0d9488",
                            };
                            applyServerState(res.state);
                            showToast(res.message);
                        } catch (err) {
                            if (errBox) { errBox.textContent = err.message; errBox.style.display = "block"; }
                            else showToast(err.message, true);
                            setButtonLoading(sendBtn, false, "إدخال للفريزر الآن ❄");
                        }
                    });
                    updateRowBoxHint(rowEl);
                    reindexRows();
                    if (!skipCountSync) syncCountInputsFromRows();
                }

                function generateLotsFromCounts(quietEmpty) {
                    const countInputs = Array.prototype.slice.call(insTree.querySelectorAll(".f3d-gen-prod-count"));
                    const reqByProduct = [];
                    const totalCountBySp = {};
                    countInputs.forEach(function (inp) {
                        const prodId = Number(inp.getAttribute("data-prod-id"));
                        const spId = Number(inp.getAttribute("data-species-id"));
                        const cnt = Math.max(0, parseInt(inp.value || "0", 10) || 0);
                        if (cnt > 0) {
                            reqByProduct.push({ prodId: prodId, spId: spId, cnt: cnt });
                            totalCountBySp[spId] = (totalCountBySp[spId] || 0) + cnt;
                        }
                    });
                    const errBox = document.getElementById("f3d-prod-comp-err");
                    if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
                    if (!reqByProduct.length) {
                        if (quietEmpty || (issuedLotsCount > 0 && Math.abs(netRemainingBeforeDraftsKg()) < 0.0005)) {
                            lotsContainer.innerHTML = "";
                            reindexRows();
                            return;
                        }
                        if (errBox) { errBox.textContent = "أدخل عدد بالتات (1 فأكثر) لمنتج واحد على الأقل."; errBox.style.display = "block"; }
                        return;
                    }
                    const activeSpIds = Object.keys(totalCountBySp).map(Number);
                    let sumActiveRemMg = 0;
                    const spBudgetMg = {};
                    activeSpIds.forEach(function (sid) {
                        const mg = Math.max(0, Math.round((spRemMap[sid] || 0) * 1000));
                        spBudgetMg[sid] = mg;
                        sumActiveRemMg += mg;
                    });
                    const wasteMg = Math.max(0, Math.round((parseFloat((wasteInp && wasteInp.value) || "0") || 0) * 1000));
                    let wasteLeftMg = Math.min(wasteMg, sumActiveRemMg);
                    if (wasteLeftMg > 0 && sumActiveRemMg > 0) {
                        activeSpIds.forEach(function (sid, i) {
                            const ded = (i === activeSpIds.length - 1)
                                ? Math.min(spBudgetMg[sid], wasteLeftMg)
                                : Math.min(spBudgetMg[sid], Math.floor((wasteMg * spBudgetMg[sid]) / sumActiveRemMg));
                            spBudgetMg[sid] -= ded;
                            wasteLeftMg -= ded;
                        });
                        for (let i = 0; i < activeSpIds.length && wasteLeftMg > 0; i++) {
                            const sid = activeSpIds[i];
                            const extra = Math.min(spBudgetMg[sid], wasteLeftMg);
                            spBudgetMg[sid] -= extra;
                            wasteLeftMg -= extra;
                        }
                    }

                    const spPerLotArrays = {};
                    activeSpIds.forEach(function (sid) {
                        const k = totalCountBySp[sid];
                        const budget = spBudgetMg[sid];
                        const base = Math.floor(budget / k);
                        const rem = budget - base * k;
                        const arr = [];
                        for (let i = 0; i < k; i++) {
                            arr.push((base + (i < rem ? 1 : 0)) / 1000);
                        }
                        spPerLotArrays[sid] = arr;
                    });

                    lotsContainer.innerHTML = "";
                    const spCursor = {};
                    reqByProduct.forEach(function (item) {
                        spCursor[item.spId] = spCursor[item.spId] || 0;
                        for (let j = 0; j < item.cnt; j++) {
                            const qtyKg = spPerLotArrays[item.spId][spCursor[item.spId]] || 0;
                            spCursor[item.spId] += 1;
                            appendLotRow(qtyKg, item.prodId, true);
                        }
                    });
                    syncCountInputsFromRows();
                }

                function syncManualProductCount(prodId, speciesId, targetCount) {
                    const pidStr = String(prodId);
                    const matchingRows = Array.prototype.slice.call(lotsContainer.querySelectorAll(".f3d-lot-row-form")).filter(function (r) {
                        const sel = r.querySelector(".f3d-split-prod");
                        return sel && sel.value === pidStr;
                    });
                    if (targetCount > matchingRows.length) {
                        const need = targetCount - matchingRows.length;
                        const remKg = computeRemainingForSpeciesKg(Number(speciesId));
                        const remMg = Math.max(0, Math.round(remKg * 1000));
                        const base = Math.floor(remMg / need);
                        const rem = remMg - base * need;
                        for (let i = 0; i < need; i++) {
                            const qtyKg = (base + (i < rem ? 1 : 0)) / 1000;
                            appendLotRow(qtyKg, Number(prodId), true);
                        }
                        if (remMg <= 0) {
                            rebalanceUneditedSpecies(Number(speciesId));
                        }
                        syncCountInputsFromRows();
                    } else if (targetCount < matchingRows.length) {
                        let toRemove = matchingRows.length - targetCount;
                        const ordered = matchingRows.slice().sort(function (a, b) {
                            const ae = a.dataset.userEdited === "1" ? 1 : 0;
                            const be = b.dataset.userEdited === "1" ? 1 : 0;
                            return ae - be;
                        });
                        for (let i = ordered.length - 1; i >= 0 && toRemove > 0; i--) {
                            ordered[i].remove();
                            toRemove -= 1;
                        }
                        reindexRows();
                        syncCountInputsFromRows();
                    }
                }

                // Start clean with 0 counts so user picks only the species/products they are packing now
                reindexRows();

                insTree.querySelectorAll(".f3d-cnt-step").forEach(function (btn) {
                    btn.addEventListener("click", function () {
                        const pid = btn.getAttribute("data-prod-id");
                        const step = parseInt(btn.getAttribute("data-step") || "0", 10);
                        const inp = insTree.querySelector('.f3d-gen-prod-count[data-prod-id="' + pid + '"]');
                        if (!inp) return;
                        const cur = Math.max(0, parseInt(inp.value || "0", 10) || 0);
                        const nextVal = Math.max(0, Math.min(50, cur + step));
                        inp.value = String(nextVal);
                        if (!hasManualWeightEdit) {
                            generateLotsFromCounts(true);
                        } else {
                            syncManualProductCount(pid, inp.getAttribute("data-species-id"), nextVal);
                        }
                    });
                });
                insTree.querySelectorAll(".f3d-gen-prod-count").forEach(function (inp) {
                    inp.addEventListener("input", function () {
                        const nextVal = Math.max(0, Math.min(50, parseInt(inp.value || "0", 10) || 0));
                        if (!hasManualWeightEdit) {
                            generateLotsFromCounts(true);
                        } else {
                            syncManualProductCount(inp.getAttribute("data-prod-id"), inp.getAttribute("data-species-id"), nextVal);
                        }
                    });
                });

                if (wasteInp) {
                    wasteInp.addEventListener("input", function () {
                        const rows = lotsContainer.querySelectorAll(".f3d-lot-row-form");
                        if (rows.length === 1) {
                            const sel = rows[0].querySelector(".f3d-split-prod");
                            const opt = sel && sel.options[sel.selectedIndex];
                            const rSpId = Number((opt && opt.getAttribute("data-species-id")) || "0");
                            const target = Math.min(spRemMap[rSpId] || netRemainingBeforeDraftsKg(), netRemainingBeforeDraftsKg());
                            const q = rows[0].querySelector(".f3d-split-qty");
                            if (q) q.value = fmtNum(Math.max(0, target).toFixed(3));
                            updateRowBoxHint(rows[0]);
                        }
                        updateMassBar();
                    });
                }
                if (genCountsBtn) {
                    genCountsBtn.addEventListener("click", function () {
                        hasManualWeightEdit = false;
                        generateLotsFromCounts(false);
                    });
                }
                if (addSplitBtn) {
                    addSplitBtn.addEventListener("click", function () {
                        const firstProd = matchingProducts[0];
                        const defQty = firstProd ? computeRemainingForSpeciesKg(firstProd.species_id) : Math.max(0, computeRemainingKg());
                        appendLotRow(defQty, firstProd ? firstProd.id : 0);
                        if (defQty <= 0.0005 && firstProd) {
                            rebalanceUneditedSpecies(firstProd.species_id);
                        }
                    });
                }
                if (issuePartialBtn) {
                    issuePartialBtn.addEventListener("click", async function () {
                        const compForm = document.getElementById("f3d-prod-comp-form");
                        const errBox = document.getElementById("f3d-prod-comp-err");
                        if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
                        if (!compForm) return;
                        setButtonLoading(issuePartialBtn, true, "إدخال البالتات المعروضة للثلاجة الآن ❄");
                        try {
                            const res = await postAction(
                                cfg.productionIssueLotsUrlTpl.replace("__ID__", String(activeBatch.id)),
                                new FormData(compForm)
                            );
                            const dst = freezerCenterMap[res.freezer_id] || { x: 0, z: 6 };
                            activeForkliftAnim = {
                                startTime: timeSec, duration: 2.2,
                                label: "إدخال " + (res.lot_codes && res.lot_codes.length ? res.lot_codes.join("، ") : "") + " → " + res.freezer_code,
                                fromX: 0, fromZ: 18.5, toX: dst.x, toZ: dst.z, color: "#0d9488",
                            };
                            applyServerState(res.state);
                            showToast(res.message);
                        } catch (err) {
                            if (errBox) { errBox.textContent = err.message; errBox.style.display = "block"; }
                            else showToast(err.message, true);
                            setButtonLoading(issuePartialBtn, false, "إدخال البالتات المعروضة للثلاجة الآن ❄");
                        }
                    });
                }
                const compFormEl = document.getElementById("f3d-prod-comp-form");
                if (compFormEl) {
                    compFormEl.addEventListener("submit", function (ev) {
                        if (!lastOkComplete && lastRowsCount > 0 && issuePartialBtn) {
                            ev.preventDefault();
                            ev.stopImmediatePropagation();
                            issuePartialBtn.click();
                        }
                    });
                }
            }

            attachAjaxForm("f3d-prod-create-form", cfg.productionCreateUrl, function (res) {
                if (res.production_batch_id) selectedProdBatchId = res.production_batch_id;
                prodSubTab = "pack";
            });
            attachAjaxForm("f3d-prod-comp-form", function () {
                return cfg.productionCompleteUrlTpl.replace("__ID__", String(activeBatch.id));
            }, function (res) {
                const dst = freezerCenterMap[res.freezer_id] || { x: 0, z: 6 };
                activeForkliftAnim = {
                    startTime: timeSec, duration: 2.2,
                    label: "إدخال " + (res.lot_codes && res.lot_codes.length ? res.lot_codes[0] : (activeBatch ? activeBatch.batch_code : "")) + " → " + res.freezer_code,
                    fromX: 0, fromZ: 18.5, toX: dst.x, toZ: dst.z, color: "#0284c7",
                };
            });
        }

        function buildFridgeSelectionCardHtml(ctx, showUnlockBtn) {
            if (!ctx) return "";
            return '<div class="f3d-locked-field" style="flex-direction:column;align-items:stretch;gap:0.35rem;background:#f0fdf4;border:1.5px solid #4ade80;color:#14532d;margin-bottom:0.5rem;padding:0.55rem 0.7rem;">' +
                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;flex-wrap:wrap;">' +
                    '<strong>🔒 منتج محدد من الثلاجة (بنفس البالتة والدفعة والموقع)</strong>' +
                    (showUnlockBtn ? '<button type="button" id="f3d-unlock-fridge-item-btn" class="btn btn-sm btn-outline" style="padding:0.12rem 0.45rem;font-size:0.72rem;">🔓 فتح الاختيار اليدوي</button>' : '<span class="badge badge-success">جاهز للخطوة 2 ✓</span>') +
                '</div>' +
                '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:0.3rem;font-size:0.78rem;background:#ffffff;border:1px solid #bbf7d0;border-radius:7px;padding:0.4rem 0.5rem;">' +
                    '<div><span class="muted">المنتج:</span><br><strong>' + esc(ctx.productName || "") + '</strong>' + (ctx.productCode ? (' <span class="mono muted">(' + esc(ctx.productCode) + ')</span>') : '') + '</div>' +
                    '<div><span class="muted">البالتة:</span><br><strong class="mono">' + esc(ctx.lotCode || "—") + ' 🔒</strong></div>' +
                    '<div><span class="muted">دفعة الإنتاج:</span><br><strong class="mono">' + esc(ctx.batchCode || "—") + ' 🔒</strong></div>' +
                    '<div><span class="muted">الثلاجة / الموقع:</span><br><strong>' + esc(ctx.locationPath || ctx.locationName || "—") + ' 🔒</strong></div>' +
                '</div>' +
                '<div style="font-size:0.74rem;color:#15803d;">' +
                    'المتاح الحر: <strong>' + fmtNum(ctx.qty || "0") + ' كجم</strong>' +
                    (ctx.boxCount ? (' &bull; الصناديق: <strong>' + esc(ctx.boxCount) + '</strong>') : '') +
                    (ctx.expiryDate && ctx.expiryDate !== "—" ? (' &bull; الصلاحية: <strong dir="ltr">' + esc(ctx.expiryDate) + '</strong>') : '') +
                '</div>' +
            '</div>';
        }

        function buildInvoiceProductsTableHtml(inv, showDispatchCol) {
            if (!inv || !inv.items || !inv.items.length) {
                return '<div class="muted" style="font-size:0.8rem;padding:0.55rem 0.7rem;background:#ffffff;border:1px dashed #cbd5e1;border-radius:8px;">لا توجد منتجات مضافة على هذه الفاتورة بعد.</div>';
            }
            const tidInv = "inv-items-" + String(inv.id || "0");
            return buildTableFilterBarHtml({
                tableId: tidInv,
                totalCount: inv.items.length,
                searchPlaceholder: "🔍 ابحث بالمنتج أو البالتة أو الثلاجة...",
                filterOptions: [
                    { value: "all", label: "كل البنود" },
                    { value: "pending", label: "بانتظار الصرف" },
                    { value: "done", label: "منصرف بالكامل" }
                ]
            }) + '<div class="f3d-compact-table-wrap"><table class="f3d-compact-table" data-f3d-tbl="' + esc(tidInv) + '">' +
                '<thead><tr>' +
                    '<th>#</th>' +
                    '<th>المنتج والمواصفات</th>' +
                    '<th>البالتة / الدفعة / الثلاجة</th>' +
                    '<th>الكمية (كجم)</th>' +
                    '<th>السعر</th>' +
                    '<th>الخصم</th>' +
                    '<th>الإجمالي (' + esc(inv.currency_code) + ')</th>' +
                    (showDispatchCol ? '<th>الصرف</th>' : '') +
                '</tr></thead>' +
                '<tbody>' +
                inv.items.map(function (it, idx) {
                    const remKg = parseFloat(it.remaining_kg || "0");
                    const catKey = remKg <= 0.0005 ? "done" : "pending";
                    const dispBadge = remKg <= 0.0005
                        ? '<span class="badge badge-success" style="font-size:0.68rem;">تم الصرف ✓</span>'
                        : '<span class="badge badge-warning" style="font-size:0.68rem;">متبقي ' + fmtNum(it.remaining_kg) + ' كجم</span>';
                    const traceParts = [];
                    if (it.stock_lot_code) traceParts.push('بالتة: <strong class="mono">' + esc(it.stock_lot_code) + '</strong>');
                    if (it.production_batch_code) traceParts.push('دفعة: <strong class="mono">' + esc(it.production_batch_code) + '</strong>');
                    if (it.storage_location_code || it.storage_location_name) {
                        traceParts.push('موقع: ' + esc(it.storage_location_name ? (it.storage_location_name + ' (' + it.storage_location_code + ')') : it.storage_location_code));
                    }
                    const sTxt = [it.product_name, it.product_code, it.stock_lot_code, it.production_batch_code, it.storage_location_name, it.storage_location_code].filter(Boolean).join(" ").toLowerCase();
                    return '<tr data-search="' + esc(sTxt) + '" data-cat="' + catKey + '">' +
                        '<td class="mono">' + (idx + 1) + '</td>' +
                        '<td><strong>' + esc(it.product_name) + '</strong>' + (it.product_code ? (' <span class="muted mono" style="font-size:0.7rem;">(' + esc(it.product_code) + ')</span>') : '') + '</td>' +
                        '<td style="font-size:0.74rem;line-height:1.45;">' + (traceParts.length ? traceParts.join('<br>') : '—') + '</td>' +
                        '<td class="mono"><strong>' + fmtNum(it.quantity_kg) + '</strong></td>' +
                        '<td class="mono">' + fmtNum(it.unit_price) + '</td>' +
                        '<td class="mono">' + (Number(it.discount_amount || 0) > 0 ? fmtNum(it.discount_amount) : '0') + '</td>' +
                        '<td class="mono"><strong style="color:var(--navy);">' + fmtNum(it.line_total) + '</strong></td>' +
                        (showDispatchCol ? ('<td>' + dispBadge + '</td>') : '') +
                    '</tr>';
                }).join("") +
                '</tbody></table></div>';
        }

        function defaultSellingPriceForProduct(prodId) {
            const p = activeProducts.find(function (x) { return x.id === Number(prodId); });
            if (p && p.selling_price !== undefined && p.selling_price !== null && Number(p.selling_price) > 0) {
                return fmtNum(p.selling_price);
            }
            return "1";
        }

        // 4) SALES INVOICING — 4-STEP GUIDED WIZARD & PRINT READY SUMMARY
        function renderSalesPanel() {
            insTitle.textContent = "5. قسم المبيعات — إصدار الفاتورة خطوة بخطوة";
            insBadge.textContent = "المبيعات والطباعة";
            insBadge.className = "badge badge-success";

            const curInvoice = salesInvoices.find(function (inv) { return inv.id === selectedInvoiceId; }) || salesInvoices[0] || null;
            if (curInvoice) selectedInvoiceId = curInvoice.id;
            const lockedDraftInv = lockedDraftInvoiceId
                ? (salesInvoices.find(function (inv) { return inv.id === lockedDraftInvoiceId && inv.status === "DRAFT"; }) || null)
                : null;
            if (!lockedDraftInv) lockedDraftInvoiceId = null;

            if (!curInvoice) {
                salesCreatingNew = true;
                salesWizardStep = 1;
            } else if (salesCreatingNew) {
                salesWizardStep = 1;
            } else if (curInvoice.status === "APPROVED") {
                salesWizardStep = 4;
            } else {
                if (salesWizardStep < 1 || salesWizardStep > 3) salesWizardStep = 2;
                if (salesWizardStep === 3 && !curInvoice.items.length) salesWizardStep = 2;
            }

            const isCreating = Boolean(salesCreatingNew || !curInvoice);
            const activeInv = isCreating ? null : curInvoice;
            const isDraft = Boolean(activeInv && activeInv.status === "DRAFT");
            const isApproved = Boolean(activeInv && activeInv.status === "APPROVED");
            const hasItems = Boolean(activeInv && activeInv.items && activeInv.items.length > 0);
            const printUrl = activeInv ? (activeInv.print_url || ("/sales/invoices/" + activeInv.id + "/print/")) : "#";

            const custOpts = activeCustomers.map(function (c) {
                return '<option value="' + c.id + '" data-cur="' + (c.default_currency_id || "") + '" data-type="' + esc(c.customer_type) + '" data-country="' + esc(c.country || "") + '">' + esc(c.name) + " (" + esc(c.customer_type_label) + ")</option>";
            }).join("");
            const curOpts = currencies.map(function (c) {
                return '<option value="' + c.id + '" data-rate="' + esc(c.default_rate) + '" data-base="' + (c.is_base_currency ? "1" : "0") + '" data-code="' + esc(c.code) + '" data-base-code="' + esc(c.base_currency_code || "") + '" data-updated="' + esc(c.rate_updated_at || c.rate_updated_date || "") + '" data-is-today="' + (c.rate_is_today ? "1" : "0") + '">' + esc(c.name_ar) + " (" + esc(c.code) + ")</option>";
            }).join("");
            const termsHtml = deliveryTerms.length ? deliveryTerms.map(function (t) {
                return '<label class="term-option-card" style="padding:0.25rem 0.5rem;font-size:0.77rem;"><input type="checkbox" name="delivery_terms" value="' + t.id + '"> ' + esc(t.name_ar) + '</label>';
            }).join("") : '<span class="muted" style="font-size:0.78rem;">لا توجد شروط تسليم نشطة.</span>';

            // Top Toolbar: pick existing invoice OR start new invoice
            let toolbarHtml = '<div class="f3d-wizard-toolbar">';
            if (salesInvoices.length) {
                toolbarHtml += '<select id="f3d-inv-pick" class="form-select" aria-label="اختر فاتورة قائمة">' +
                    salesInvoices.map(function (inv) {
                        const sel = (!isCreating && curInvoice && inv.id === curInvoice.id) ? " selected" : "";
                        return '<option value="' + inv.id + '"' + sel + '>' +
                            esc(inv.invoice_number) + " — " + esc(inv.customer_name) + " (" + esc(inv.status_label) + " • " + fmtNum(inv.total_amount) + " " + esc(inv.currency_code) + ")</option>";
                    }).join("") +
                '</select>';
            }
            if (!isCreating) {
                toolbarHtml += '<button type="button" id="f3d-new-inv-start-btn" class="btn btn-sm btn-primary">+ فاتورة جديدة</button>';
            } else if (curInvoice) {
                toolbarHtml += '<button type="button" id="f3d-resume-inv-btn" class="btn btn-sm btn-secondary">عودة للفاتورة المحددة (' + esc(curInvoice.invoice_number) + ')</button>';
            }
            toolbarHtml += '</div>';

            if (lockedDraftInv && !isCreating && activeInv && lockedDraftInv.id === activeInv.id) {
                toolbarHtml += '<div class="f3d-locked-field" style="margin-bottom:0.6rem;padding:0.35rem 0.6rem;background:#f0fdfa;border-color:#0f766e;">' +
                    '<span style="font-size:0.77rem;color:#0f766e;">🔒 جاري إدخال الفاتورة: <strong>' + esc(lockedDraftInv.invoice_number) + '</strong> — ' + esc(lockedDraftInv.customer_name) + '</span>' +
                    '<button type="button" id="f3d-unlock-inv-create-btn" class="btn btn-sm btn-outline" style="padding:0.15rem 0.45rem;font-size:0.72rem;">🔓 فك القفل</button>' +
                '</div>';
            }

            // 4-Step Progress Bar
            const step2Enabled = Boolean(activeInv && isDraft);
            const step3Enabled = Boolean(activeInv && isDraft && hasItems);
            const step4Enabled = Boolean(activeInv && isApproved);
            const stepDefs = [
                { num: 1, title: "بيانات الفاتورة", sub: isCreating ? "الخطوة الحالية" : (activeInv ? esc(activeInv.invoice_number) : ""), enabled: true, done: !isCreating && Boolean(activeInv) && salesWizardStep > 1 },
                { num: 2, title: "إضافة المنتجات", sub: activeInv ? (activeInv.items.length + " منتج") : "بانتظار الخطوة 1", enabled: step2Enabled || isApproved, done: (step3Enabled && salesWizardStep >= 3) || isApproved },
                { num: 3, title: "المراجعة والاعتماد", sub: isApproved ? "معتمدة ✓" : (hasItems ? "جاهزة للاعتماد" : "أضف منتجات أولاً"), enabled: step3Enabled, done: isApproved },
                { num: 4, title: "المنتجات والطباعة", sub: isApproved ? "جاهزة للطباعة 🖨️" : "بعد الاعتماد", enabled: step4Enabled, done: isApproved && salesWizardStep === 4 },
            ];
            const stepperHtml = '<div class="f3d-wizard-steps" role="tablist" aria-label="خطوات إصدار الفاتورة">' +
                stepDefs.map(function (st) {
                    const isCur = salesWizardStep === st.num;
                    const cls = "f3d-wizard-step" + (isCur ? " is-active" : (st.done ? " is-done" : (!st.enabled ? " is-locked" : "")));
                    const badge = st.done && !isCur ? "✓" : String(st.num);
                    return '<button type="button" class="' + cls + '" data-step="' + st.num + '"' + (st.enabled ? '' : ' disabled') + '>' +
                        '<span class="f3d-wizard-step-num">' + badge + '</span>' +
                        '<span class="f3d-wizard-step-text"><span>' + st.title + '</span><span class="f3d-wizard-step-sub">' + st.sub + '</span></span>' +
                    '</button>';
                }).join("") +
            '</div>';

            const pendingDispatchInvoices = salesInvoices.filter(function (inv) {
                return inv.status === "APPROVED" && inv.items && inv.items.some(function (it) { return parseFloat(it.remaining_kg || "0") > 0.0005; });
            });
            const draftInvoicesList = salesInvoices.filter(function (inv) { return inv.status === "DRAFT"; });

            const salesSubTabsHtml =
                '<div class="f3d-subtabs-bar" role="tablist" aria-label="سجلات المبيعات والصرف">' +
                    '<button type="button" class="btn btn-sm ' + (salesSubTab === "wizard" ? "btn-primary" : "btn-secondary") + ' f3d-sales-stab" data-stab="wizard">🧾 معالج الفاتورة</button>' +
                    '<button type="button" class="btn btn-sm ' + (salesSubTab === "pending_dispatch" ? "btn-warning" : "btn-secondary") + ' f3d-sales-stab" data-stab="pending_dispatch">⏳ لم تُصرف (' + pendingDispatchInvoices.length + ')</button>' +
                    '<button type="button" class="btn btn-sm ' + (salesSubTab === "drafts" ? "btn-teal" : "btn-secondary") + ' f3d-sales-stab" data-stab="drafts">📝 المسودات (' + draftInvoicesList.length + ')</button>' +
                    '<button type="button" class="btn btn-sm ' + (salesSubTab === "dispatches" ? "btn-primary" : "btn-secondary") + ' f3d-sales-stab" data-stab="dispatches">🚚 سجل الصرف (' + recentDispatches.length + ')</button>' +
                '</div>';

            function buildReservedPreDispatchDetailsHtml(inv) {
                if (!inv) return "";
                const items = inv.items || [];
                const exps = inv.additional_expenses || [];
                const expSum = exps.reduce(function (a, e) { return a + (parseFloat(e.line_total || "0") || 0); }, 0);
                const orderedSum = items.reduce(function (a, it) { return a + (parseFloat(it.quantity_kg || "0") || 0); }, 0);
                const dispatchedSum = items.reduce(function (a, it) { return a + (parseFloat(it.dispatched_kg || "0") || 0); }, 0);
                const remSum = items.reduce(function (a, it) { return a + (parseFloat(it.remaining_kg || "0") || 0); }, 0);
                const tidRes = "res-inv-" + String(inv.id || "0");
                const itemRows = items.map(function (it, idx) {
                    const remN = parseFloat(it.remaining_kg || "0") || 0;
                    const catKey = remN <= 0.0005 ? "done" : "pending";
                    const sTxt = [it.product_name, it.stock_lot_code, it.storage_location_code].filter(Boolean).join(" ").toLowerCase();
                    return '<tr data-search="' + esc(sTxt) + '" data-cat="' + catKey + '">' +
                        '<td>' + (idx + 1) + '</td>' +
                        '<td><strong>' + esc(it.product_name) + '</strong>' +
                            (it.stock_lot_code ? ('<div class="muted" style="font-size:0.7rem;">بالتة: ' + esc(it.stock_lot_code) + (it.storage_location_code ? (' • ' + esc(it.storage_location_code)) : '') + '</div>') : '') +
                        '</td>' +
                        '<td>' + fmtNum(it.quantity_kg) + ' كجم</td>' +
                        '<td>' + fmtNum(it.dispatched_kg || "0") + ' كجم</td>' +
                        '<td><strong style="color:#b45309;">' + fmtNum(it.remaining_kg) + ' كجم</strong></td>' +
                        '<td>' + fmtNum(it.unit_price) + '</td>' +
                        '<td><strong>' + fmtNum(it.line_total) + '</strong></td>' +
                    '</tr>';
                }).join("");
                return '<details class="f3d-op-section" style="margin-top:0.45rem;background:#fffbeb;border-color:#fcd34d;padding:0.45rem 0.6rem;">' +
                    '<summary style="cursor:pointer;font-size:0.79rem;font-weight:800;color:#92400e;">📋 تفصيل الفاتورة المحجوزة قبل بدء الصرف (' + items.length + ' بند • متبقي ' + fmtNum(remSum.toFixed(3)) + ' كجم)</summary>' +
                    '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:0.35rem;margin-top:0.45rem;padding:0.4rem;background:#ffffff;border:1px solid #fde68a;border-radius:8px;font-size:0.75rem;">' +
                        '<div>نوع البيع: <strong>' + esc(inv.sale_type_label || inv.sale_type || "—") + '</strong></div>' +
                        '<div>السداد: <strong>' + esc(inv.payment_type_label || "—") + '</strong></div>' +
                        '<div>الوجهة: <strong>' + esc(inv.destination_country || "—") + '</strong></div>' +
                        '<div>الحاوية: <strong class="mono">' + esc(inv.container_number || "—") + '</strong></div>' +
                        '<div>الإنكوترمز: <strong class="mono">' + esc(inv.incoterm || "—") + '</strong></div>' +
                        '<div>المسدد: <strong>' + fmtNum(inv.paid_amount || "0") + '</strong> / المتبقي: <strong style="color:#dc2626;">' + fmtNum(inv.remaining_amount || "0") + '</strong></div>' +
                        '<div>الخصم: <strong>' + fmtNum(inv.discount_amount || "0") + '</strong></div>' +
                        '<div>مصاريف إضافية: <strong>' + fmtNum(expSum.toFixed(2)) + ' ' + esc(inv.currency_code) + '</strong></div>' +
                    '</div>' +
                    (inv.notes ? ('<div style="font-size:0.74rem;color:#78350f;margin-top:0.3rem;">📝 ملاحظات: ' + esc(inv.notes) + '</div>') : '') +
                    (items.length ? (
                        buildTableFilterBarHtml({
                            tableId: tidRes,
                            totalCount: items.length,
                            searchPlaceholder: "🔍 ابحث بالمنتج أو البالتة أو الموقع...",
                            filterOptions: [
                                { value: "all", label: "كل البنود" },
                                { value: "pending", label: "بانتظار الصرف" },
                                { value: "done", label: "منصرف بالكامل" }
                            ]
                        }) +
                        '<div style="overflow-x:auto;margin-top:0.25rem;">' +
                            '<table class="table" data-f3d-tbl="' + esc(tidRes) + '" style="font-size:0.73rem;margin-bottom:0;background:#ffffff;">' +
                                '<thead><tr><th>#</th><th>المنتج / البالتة / الموقع</th><th>المطلوب</th><th>المنصرف</th><th>المتبقي</th><th>السعر</th><th>الإجمالي</th></tr></thead>' +
                                '<tbody>' + itemRows + '</tbody>' +
                                '<tfoot><tr style="background:#fef3c7;font-weight:800;"><td colspan="2">الإجمالي</td><td>' + fmtNum(orderedSum.toFixed(3)) + ' كجم</td><td>' + fmtNum(dispatchedSum.toFixed(3)) + ' كجم</td><td>' + fmtNum(remSum.toFixed(3)) + ' كجم</td><td>—</td><td>' + fmtNum(inv.total_amount) + ' ' + esc(inv.currency_code) + '</td></tr></tfoot>' +
                            '</table>' +
                        '</div>'
                    ) : '') +
                '</details>';
            }

            if (salesSubTab !== "wizard") {
                let regSummary = salesSubTabsHtml;
                let regTree = '';
                if (salesSubTab === "pending_dispatch") {
                    insTitle.textContent = "⏳ سجل الفواتير المعتمدة التي لم تُصرف بعد";
                    insBadge.textContent = pendingDispatchInvoices.length + " فاتورة";
                    insBadge.className = "badge badge-warning";
                    regSummary += '<div class="f3d-op-section"><div class="f3d-op-section-title"><span>فواتير معتمدة بانتظار الصرف من الثلاجات</span><span class="badge badge-warning">' + pendingDispatchInvoices.length + '</span></div>' +
                        (pendingDispatchInvoices.length ? pendingDispatchInvoices.map(function (inv) {
                            const remKgSum = (inv.items || []).reduce(function (acc, it) { return acc + (parseFloat(it.remaining_kg || "0") || 0); }, 0);
                            const pUrl = inv.print_url || ("/sales/invoices/" + inv.id + "/print/");
                            return '<div class="f3d-list-card is-reserved">' +
                                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;flex-wrap:wrap;">' +
                                    '<div><strong class="mono">' + esc(inv.invoice_number) + '</strong> &bull; <strong>🔒 ' + esc(inv.customer_name) + '</strong><br>' +
                                    '<span style="font-size:0.75rem;color:#64748b;">' + esc(inv.invoice_date) + ' &bull; ' + inv.items.length + ' بند &bull; الإجمالي: <strong>' + fmtNum(inv.total_amount) + ' ' + esc(inv.currency_code) + '</strong></span></div>' +
                                    '<span class="badge badge-warning">متبقي للصرف: ' + fmtNum(remKgSum.toFixed(3)) + ' كجم</span>' +
                                '</div>' +
                                '<div style="display:flex;gap:0.35rem;flex-wrap:wrap;margin-top:0.45rem;">' +
                                    '<button type="button" class="btn btn-sm btn-primary f3d-reg-open-inv" data-inv-id="' + inv.id + '" data-step="4">✏️ تعديل التفاصيل والصرف ←</button>' +
                                    '<a href="' + esc(pUrl) + '?autoprint=1" target="_blank" class="btn btn-sm btn-teal">🖨️ طباعة</a>' +
                                    (inv.can_cancel ? '<button type="button" class="btn btn-sm btn-secondary f3d-reg-cancel-inv" data-inv-id="' + inv.id + '" style="color:#dc2626;">🔓 إلغاء الحجز</button>' : '') +
                                '</div>' +
                                buildReservedPreDispatchDetailsHtml(inv) +
                            '</div>';
                        }).join("") : '<p class="muted">لا توجد فواتير معتمدة بانتظار الصرف حالياً ✓.</p>') + '</div>';
                    regTree = '<div class="f3d-op-section"><div class="f3d-op-section-title"><span>ملخص</span></div><p class="muted" style="font-size:0.82rem;">اضغط «فتح للصرف والطباعة» للدخول مباشرة إلى شاشة الصرف بالرافعة والطباعة باسم العميل المقفول.</p></div>';
                } else if (salesSubTab === "drafts") {
                    insTitle.textContent = "📝 سجل الفواتير المسودة";
                    insBadge.textContent = draftInvoicesList.length + " مسودة";
                    insBadge.className = "badge badge-secondary";
                    regSummary += '<div class="f3d-op-section"><div class="f3d-op-section-title"><span>الفواتير المسودة المفتوحة</span><span class="badge badge-primary">' + draftInvoicesList.length + '</span></div>' +
                        (draftInvoicesList.length ? draftInvoicesList.map(function (inv) {
                            return '<div class="f3d-list-card">' +
                                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;flex-wrap:wrap;">' +
                                    '<div><strong class="mono">' + esc(inv.invoice_number) + '</strong> &bull; <strong>' + esc(inv.customer_name) + '</strong><br>' +
                                    '<span style="font-size:0.75rem;color:#64748b;">' + esc(inv.invoice_date) + ' &bull; ' + inv.items.length + ' بند &bull; الإجمالي: <strong>' + fmtNum(inv.total_amount) + ' ' + esc(inv.currency_code) + '</strong></span></div>' +
                                    '<span class="badge badge-secondary">مسودة</span>' +
                                '</div>' +
                                '<div style="display:flex;gap:0.35rem;flex-wrap:wrap;margin-top:0.45rem;">' +
                                    '<button type="button" class="btn btn-sm btn-teal f3d-reg-open-inv" data-inv-id="' + inv.id + '" data-step="2">✏️ متابعة الإدخال ←</button>' +
                                    (inv.can_cancel ? '<button type="button" class="btn btn-sm btn-secondary f3d-reg-cancel-inv" data-inv-id="' + inv.id + '" style="color:#dc2626;">إلغاء المسودة</button>' : '') +
                                '</div>' +
                            '</div>';
                        }).join("") : '<p class="muted">لا توجد فواتير مسودة حالياً.</p>') + '</div>';
                    regTree = '<div class="f3d-op-section"><button type="button" id="f3d-reg-new-inv-btn" class="btn btn-primary" style="width:100%;">+ بدء فاتورة جديدة (الخطوة 1)</button></div>';
                } else {
                    insTitle.textContent = "🚚 سجل الصرف من الثلاجات";
                    insBadge.textContent = recentDispatches.length + " حركة صرف";
                    insBadge.className = "badge badge-success";
                    const frzFilterMap = {};
                    recentDispatches.forEach(function (d) {
                        const fc = d.from_code || d.from_name || "";
                        if (fc) frzFilterMap[fc] = d.from_name || d.from_code;
                    });
                    const frzFilterOpts = [{ value: "all", label: "كل الثلاجات" }].concat(
                        Object.keys(frzFilterMap).map(function (k) { return { value: k, label: frzFilterMap[k] }; })
                    );
                    regSummary += '<div class="f3d-op-section"><div class="f3d-op-section-title"><span>🚚 أحدث حركات الصرف من الثلاجات (SALE_ISSUE)</span><span class="badge badge-success">' + recentDispatches.length + '</span></div>' +
                        (recentDispatches.length ? (
                            buildTableFilterBarHtml({
                                tableId: "sale-issue",
                                totalCount: recentDispatches.length,
                                searchPlaceholder: "🔍 ابحث بالمنتج أو البالتة أو الفاتورة أو العميل...",
                                filterOptions: frzFilterOpts
                            }) +
                            '<div class="table-responsive"><table class="f3d-sale-issue-table" data-f3d-tbl="sale-issue">' +
                                '<thead><tr><th>التاريخ والوقت</th><th>المنتج والبالتة</th><th>الثلاجة</th><th>الكمية المصروفة</th><th>الفاتورة والعميل</th></tr></thead>' +
                                '<tbody>' + recentDispatches.map(function (d) {
                                    const fc = d.from_code || d.from_name || "";
                                    const sTxt = [d.product_name, d.species_name, d.lot_code, d.batch_code, d.from_name, d.from_code, d.invoice_number, d.customer_name].filter(Boolean).join(" ").toLowerCase();
                                    return '<tr data-search="' + esc(sTxt) + '" data-cat="' + esc(fc) + '">' +
                                        '<td dir="ltr" class="mono muted" style="font-size:0.75rem;white-space:nowrap;">' + esc(d.occurred_at) + '</td>' +
                                        '<td><strong style="color:#0f172a;">' + esc(d.product_name || d.species_name) + '</strong><div style="margin-top:3px;display:flex;gap:4px;flex-wrap:wrap;"><span class="badge badge-info" style="font-size:0.7rem;">بالتة: ' + esc(d.lot_code) + '</span>' + (d.batch_code ? ('<span class="badge badge-secondary" style="font-size:0.7rem;">دفعة: ' + esc(d.batch_code) + '</span>') : '') + '</div></td>' +
                                        '<td><strong>' + esc(d.from_name || d.from_code) + '</strong> <span class="mono muted" style="font-size:0.74rem;">(' + esc(d.from_code) + ')</span></td>' +
                                        '<td class="mono"><span class="badge badge-success" style="font-size:0.78rem;">' + fmtNum(d.quantity_kg) + ' كجم</span></td>' +
                                        '<td><strong class="mono" style="color:#0f172a;">' + esc(d.invoice_number) + '</strong><div style="font-size:0.75rem;color:#0f766e;font-weight:700;">' + esc(d.customer_name) + '</div></td>' +
                                    '</tr>';
                                }).join("") + '</tbody></table></div>'
                        ) : '<p class="muted">لم تُسجّل حركات صرف من الثلاجات بعد.</p>') + '</div>';
                    regTree = '<div class="f3d-op-section"><p class="muted" style="font-size:0.82rem;margin:0;">يعرض هذا السجل أحدث حركات الصرف الفعلية التي خرجت من الثلاجات بالرافعة لصالح الفواتير المعتمدة.</p></div>';
                }

                insSummary.innerHTML = regSummary;
                insTree.innerHTML = regTree;
                wireTableSearchAndFilter(insSummary);
                wireTableSearchAndFilter(insTree);
                insSummary.querySelectorAll(".f3d-sales-stab").forEach(function (b) {
                    b.addEventListener("click", function () { salesSubTab = b.getAttribute("data-stab"); renderSalesPanel(); });
                });
                insSummary.querySelectorAll(".f3d-reg-open-inv").forEach(function (b) {
                    b.addEventListener("click", function () {
                        selectedInvoiceId = Number(b.getAttribute("data-inv-id"));
                        salesCreatingNew = false;
                        salesSubTab = "wizard";
                        salesWizardStep = Number(b.getAttribute("data-step") || "4");
                        renderSalesPanel();
                    });
                });
                insSummary.querySelectorAll(".f3d-reg-cancel-inv").forEach(function (b) {
                    b.addEventListener("click", async function () {
                        const invId = Number(b.getAttribute("data-inv-id"));
                        setButtonLoading(b, true, b.textContent);
                        try {
                            const res = await postAction(cfg.salesCancelUrlTpl.replace("__ID__", String(invId)), {});
                            if (lockedDraftInvoiceId === invId) lockedDraftInvoiceId = null;
                            applyServerState(res.state);
                            showToast(res.message);
                        } catch (err) {
                            showToast(err.message, true);
                            renderSalesPanel();
                        }
                    });
                });
                const regNewBtn = document.getElementById("f3d-reg-new-inv-btn");
                if (regNewBtn) regNewBtn.addEventListener("click", function () { salesSubTab = "wizard"; salesCreatingNew = true; salesWizardStep = 1; renderSalesPanel(); });
                return;
            }

            function buildAdditionalExpensesBlockHtml(inv, allowEdit) {
                if (!inv) return "";
                const exRows = (inv.additional_expenses || []).map(function (ex) {
                    return '<div style="display:flex;justify-content:space-between;font-size:0.78rem;padding:0.22rem 0;border-bottom:1px dashed #e2e8f0;">' +
                        '<span>' + esc(ex.expense_type_name) + ' (' + fmtNum(ex.quantity) + ' × ' + fmtNum(ex.unit_price) + ')</span>' +
                        '<strong>' + fmtNum(ex.line_total) + ' ' + esc(inv.currency_code) + '</strong>' +
                    '</div>';
                }).join("");
                let expFormHtml = "";
                if (allowEdit && expenseTypes.length) {
                    const expOpts = expenseTypes.map(function (et) {
                        return '<option value="' + et.id + '" data-price="' + esc(et.default_unit_price || "0") + '">' + esc(et.name_ar) + ' (' + fmtNum(et.default_unit_price || "0") + ')</option>';
                    }).join("");
                    const defPrice = expenseTypes[0] ? (expenseTypes[0].default_unit_price || "0") : "0";
                    expFormHtml =
                        '<div id="f3d-inv-exp-err" class="f3d-error-box" style="display:none;margin-top:0.45rem;"></div>' +
                        '<form id="f3d-inv-exp-form" class="form-grid" style="margin-top:0.45rem;">' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">نوع المصروف</label><select name="expense_type" id="f3d-exp-type" class="form-select" required>' + expOpts + '</select></div>' +
                            '<div class="form-group"><label class="form-label">الكمية</label><input type="number" step="0.001" min="0.001" name="quantity" class="form-control" required value="1"></div>' +
                            '<div class="form-group"><label class="form-label">سعر الوحدة (تلقائي من القاعدة)</label><input type="number" step="0.0001" min="0" name="unit_price" id="f3d-exp-unit-price" class="form-control" required value="' + esc(fmtNum(defPrice)) + '"></div>' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">ملاحظات</label><input type="text" name="notes" class="form-control"></div>' +
                            '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-secondary btn-sm" style="width:100%;">+ إضافة المصروف على الفاتورة</button></div>' +
                        '</form>';
                }
                if (!exRows && !expFormHtml) return "";
                return '<details class="f3d-op-section" open style="border-color:#cbd5e1;margin-top:0.55rem;">' +
                    '<summary style="cursor:pointer;font-weight:800;font-size:0.84rem;color:var(--navy);">➕ المصاريف الإضافية على الفاتورة (' + (inv.additional_expenses || []).length + ')</summary>' +
                    (exRows ? ('<div style="margin-top:0.35rem;">' + exRows + '</div>') : '') +
                    expFormHtml +
                '</details>';
            }

            let summaryHtml = salesSubTabsHtml + toolbarHtml + stepperHtml;
            let invTreeHtml = '';

            // ------------------------------------------------------------------
            // STEP 1: Invoice Header & Customer
            // ------------------------------------------------------------------
            if (salesWizardStep === 1) {
                if (isCreating) {
                    const initExpOpts = expenseTypes.length ? (
                        '<option value="">— بدون مصروف إضافي عند الإنشاء —</option>' +
                        expenseTypes.map(function (et) {
                            return '<option value="' + et.id + '" data-price="' + esc(et.default_unit_price || "0") + '">' + esc(et.name_ar) + ' (' + fmtNum(et.default_unit_price || "0") + ')</option>';
                        }).join("")
                    ) : "";
                    const initExpHtml = expenseTypes.length ? (
                        '<div class="form-group" style="grid-column:1/-1;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:0.55rem;">' +
                            '<div style="font-size:0.8rem;font-weight:800;color:var(--navy);margin-bottom:0.35rem;">➕ مصروف إضافي عند الإنشاء (اختياري)</div>' +
                            '<div class="form-grid" style="gap:0.4rem;">' +
                                '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">نوع المصروف</label><select name="initial_expense_type" id="f3d-init-exp-type" class="form-select">' + initExpOpts + '</select></div>' +
                                '<div class="form-group"><label class="form-label">الكمية</label><input type="number" step="0.001" min="0.001" name="initial_expense_qty" class="form-control" value="1"></div>' +
                                '<div class="form-group"><label class="form-label">سعر المصروف (تلقائي)</label><input type="number" step="0.0001" min="0" name="initial_expense_price" id="f3d-init-exp-price" class="form-control" value="0"></div>' +
                            '</div>' +
                        '</div>'
                    ) : "";
                    summaryHtml +=
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>الخطوة 1 من 4: بيانات الفاتورة والعميل</span><span class="badge badge-info">جديدة</span></div>' +
                            (prefillSaleContext ? buildFridgeSelectionCardHtml(prefillSaleContext, false) : '') +
                            '<div id="f3d-inv-create-err" class="f3d-error-box" style="display:none;"></div>' +
                            '<form id="f3d-inv-create-form" class="form-grid">' +
                                '<div class="form-group"><label class="form-label">رقم الفاتورة</label><input type="text" name="invoice_number" class="form-control" required value="' + esc(suggestedArabicCode("فاتورة")) + '"></div>' +
                                '<div class="form-group"><label class="form-label">العميل (اكتب الاسم أو اختر من المسجلين)</label>' +
                                    (prefillSaleContext && prefillSaleContext.lockedCustomerId
                                        ? ('<input type="hidden" name="customer" value="' + esc(prefillSaleContext.lockedCustomerId) + '">' + lockedBoxHtml("العميل (مقفول من الحجز)", prefillSaleContext.lockedCustomerName))
                                        : ('<input type="hidden" name="customer" id="f3d-inv-cust-id">' +
                                           '<input type="text" name="customer_name" id="f3d-inv-cust-name" list="f3d-cust-datalist" class="form-control" required autocomplete="off" placeholder="اكتب اسم العميل أو الشركة...">' +
                                           '<datalist id="f3d-cust-datalist">' +
                                               activeCustomers.map(function (c) { return '<option value="' + esc(c.name) + '"></option>'; }).join("") +
                                           '</datalist>' +
                                           '<div id="f3d-cust-match-hint" style="font-size:0.72rem;margin-top:0.2rem;color:#64748b;">اكتب اسم شركة مسجلة لتعبئة بياناتها تلقائياً، أو اسماً جديداً لإضافتها تلقائياً.</div>')) +
                                '</div>' +
                                (prefillSaleContext && prefillSaleContext.lockedCustomerId ? '' : '<div class="form-group"><label class="form-label">هاتف العميل (اختياري للعملاء الجدد)</label><input type="text" name="customer_phone" id="f3d-inv-cust-phone" class="form-control" dir="ltr" placeholder="اختياري"></div>') +
                                '<div class="form-group"><label class="form-label">نوع البيع</label><select name="sale_type" id="f3d-inv-type" class="form-select" required><option value="LOCAL">محلي</option><option value="EXPORT">تصدير</option></select></div>' +
                                '<div class="form-group"><label class="form-label">العملة</label><select name="currency" id="f3d-inv-cur" class="form-select" required>' + curOpts + '</select></div>' +
                                '<div class="form-group"><label class="form-label">سعر الصرف (مقابل العملة الأساسية)</label><div id="f3d-inv-rate-banner" class="f3d-rate-lock-banner" style="display:none;"></div><input type="number" step="0.0000000001" min="0.0000000001" name="exchange_rate" id="f3d-inv-rate" class="form-control" dir="ltr" placeholder="تلقائي"></div>' +
                                '<div class="form-group"><label class="form-label">تاريخ الفاتورة</label><input type="datetime-local" name="invoice_date" class="form-control" required value="' + esc(nowInputValue(0)) + '"></div>' +
                                '<div class="form-group"><label class="form-label">الوجهة (الدولة)</label><input type="text" name="destination_country" id="f3d-inv-dest" class="form-control" placeholder="مثال: الإمارات / السعودية"></div>' +
                                '<div class="form-group"><label class="form-label">رقم الحاوية</label><input type="text" name="container_number" id="f3d-inv-container" class="form-control" dir="ltr" placeholder="اختياري"></div>' +
                                '<div class="form-group"><label class="form-label">إنكوترمز (Incoterm)</label><input type="text" name="incoterm" id="f3d-inv-incoterm" class="form-control" dir="ltr" placeholder="مثال: FOB / CIF"></div>' +
                                '<div class="form-group"><label class="form-label">نوع السداد</label><select name="payment_type" id="f3d-inv-pay-type" class="form-select"><option value="CREDIT">آجل (دفع جزئي أو لاحق)</option><option value="PAID">مدفوعة بالكامل</option></select></div>' +
                                '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">شروط التسليم الاختيارية</label><div style="display:flex;flex-wrap:wrap;gap:0.35rem;">' + termsHtml + '</div></div>' +
                                initExpHtml +
                                '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-primary" style="width:100%;">حفظ الخطوة 1 والانتقال لإضافة المنتجات ←</button></div>' +
                            '</form>' +
                        '</div>';
                    invTreeHtml =
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>🧭 مسار عمل الفاتورة</span><span class="badge badge-primary">4 خطوات واضحة</span></div>' +
                            '<div class="f3d-list-card"><strong>1. بيانات الفاتورة والعميل:</strong> حدد العميل والعملة ونوع السداد.</div>' +
                            '<div class="f3d-list-card"><strong>2. إضافة المنتجات:</strong> اختر المنتج والبالتة من الفريزر وحدد الكمية والسعر.</div>' +
                            '<div class="f3d-list-card"><strong>3. المراجعة والاعتماد:</strong> راجع جميع البنود والإجمالي ثم اعتمد الفاتورة.</div>' +
                            '<div class="f3d-list-card" style="border-color:#86efac;background:#f0fdf4;"><strong>4. عرض المنتجات والطباعة:</strong> تظهر كل منتجات الفاتورة جاهزة للطباعة فوراً 🖨️.</div>' +
                        '</div>';
                } else if (activeInv) {
                    summaryHtml +=
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>الخطوة 1: بيانات الفاتورة المسودة</span><span class="badge badge-secondary">' + esc(activeInv.status_label) + '</span></div>' +
                            '<div class="f3d-list-card">' +
                                '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:0.45rem;font-size:0.82rem;">' +
                                    '<div>رقم الفاتورة:<br><strong>' + esc(activeInv.invoice_number) + '</strong></div>' +
                                    '<div>العميل:<br><strong>' + esc(activeInv.customer_name) + '</strong></div>' +
                                    '<div>نوع البيع:<br><strong>' + esc(activeInv.sale_type_label) + '</strong></div>' +
                                    '<div>العملة:<br><strong>' + esc(activeInv.currency_code) + ' (سعر الصرف: ' + fmtNum(activeInv.exchange_rate) + ')</strong></div>' +
                                    '<div>تاريخ الفاتورة:<br><strong dir="ltr">' + esc(activeInv.invoice_date) + '</strong></div>' +
                                    '<div>نوع السداد:<br><strong>' + esc(activeInv.payment_type_label) + '</strong></div>' +
                                    (activeInv.destination_country ? ('<div>الوجهة:<br><strong>' + esc(activeInv.destination_country) + '</strong></div>') : '') +
                                    (activeInv.container_number ? ('<div>رقم الحاوية:<br><strong class="mono">' + esc(activeInv.container_number) + '</strong></div>') : '') +
                                    (activeInv.incoterm ? ('<div>إنكوترمز:<br><strong class="mono">' + esc(activeInv.incoterm) + '</strong></div>') : '') +
                                '</div>' +
                                '<div class="muted" style="font-size:0.77rem;margin-top:0.45rem;">شروط التسليم: ' + (activeInv.delivery_terms_labels.length ? esc(activeInv.delivery_terms_labels.join("، ")) : 'لا توجد شروط تسليم') + '</div>' +
                            '</div>' +
                            '<div class="f3d-wizard-footer">' +
                                '<button type="button" id="f3d-step1-new-inv-btn" class="btn btn-sm btn-outline">+ إنشاء فاتورة جديدة أخرى</button>' +
                                '<button type="button" id="f3d-wiz-go-2" class="btn btn-primary">التالي: إضافة المنتجات ←</button>' +
                            '</div>' +
                        '</div>';
                    invTreeHtml =
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>المنتجات المضافة حالياً</span><span class="badge badge-primary">' + activeInv.items.length + ' بند</span></div>' +
                            buildInvoiceProductsTableHtml(activeInv, false) +
                        '</div>' +
                        buildAdditionalExpensesBlockHtml(activeInv, isDraft);
                }
            }

            // ------------------------------------------------------------------
            // STEP 2: Add Products & Lots (+ Optional Expense)
            // ------------------------------------------------------------------
            else if (salesWizardStep === 2 && activeInv && isDraft) {
                const isLockedFridgeItem = Boolean(prefillSaleContext && prefillSaleContext.lockedFromFridge && prefillSaleContext.productId && prefillSaleContext.stockLotId);
                const draftProdOpts = activeProducts.map(function (p) {
                    const sel = prefillSaleContext && prefillSaleContext.productId === p.id ? " selected" : "";
                    return '<option value="' + p.id + '" data-pname="' + esc(p.species_name + " (" + p.size_name + " / " + p.grade_name + ")") + '"' + sel + '>' + esc(p.label) + "</option>";
                }).join("");

                const productLotSelectionFieldsHtml = isLockedFridgeItem
                    ? (
                        '<input type="hidden" name="product" id="f3d-sale-prod-hidden" value="' + esc(prefillSaleContext.productId) + '">' +
                        '<input type="hidden" name="stock_lot" id="f3d-sale-lot-hidden" value="' + esc(prefillSaleContext.stockLotId) + '">' +
                        '<input type="hidden" name="storage_location" id="f3d-sale-loc-hidden" value="' + esc(prefillSaleContext.storageLocationId || "") + '">' +
                        '<div style="grid-column:1/-1;">' + buildFridgeSelectionCardHtml(prefillSaleContext, true) + '</div>'
                    )
                    : (
                        '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">المنتج</label><select name="product" id="f3d-sale-prod" class="form-select" required>' + draftProdOpts + '</select></div>' +
                        '<div id="f3d-sale-avail-box" style="grid-column:1/-1;"></div>' +
                        '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">تحديد بالتة (اختياري — يُظهر المنتج والدفعة)</label><select name="stock_lot" id="f3d-sale-lot" class="form-select"><option value="">— أي بالتة متاح —</option></select></div>' +
                        '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">تحديد فريزر/موقع</label><select name="storage_location" id="f3d-sale-loc" class="form-select"><option value="">— أي موقع —</option></select></div>' +
                        '<div id="f3d-selected-lot-product-box" style="grid-column:1/-1;display:none;"></div>'
                    );

                summaryHtml +=
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>الخطوة 2 من 4: إضافة المنتجات على الفاتورة</span><span class="f3d-locked-pill">🔒 ' + esc(activeInv.invoice_number) + '</span></div>' +
                        '<div id="f3d-inv-item-err" class="f3d-error-box" style="display:none;"></div>' +
                        '<form id="f3d-inv-item-form" class="form-grid">' +
                            '<div style="grid-column:1/-1;">' + lockedBoxHtml("الفاتورة والعميل (مقفول)", activeInv.invoice_number + " — " + activeInv.customer_name) + '</div>' +
                            productLotSelectionFieldsHtml +
                            '<div id="f3d-sale-merge-note" style="grid-column:1/-1;display:none;"></div>' +
                            '<div class="form-group"><label class="form-label">الكمية (كجم)</label><input type="number" step="0.001" min="0.001" name="quantity" id="f3d-sale-qty" class="form-control" required value="' + esc(prefillSaleContext ? fmtNum(prefillSaleContext.qty) : "") + '"></div>' +
                            '<div class="form-group"><label class="form-label">سعر الوحدة (' + esc(activeInv.currency_code) + ')</label><input type="number" step="0.0001" min="0" name="unit_price" id="f3d-sale-unit-price" class="form-control" required value="' + esc(defaultSellingPriceForProduct(prefillSaleContext ? prefillSaleContext.productId : (activeProducts[0] ? activeProducts[0].id : 0))) + '"></div>' +
                            '<div class="form-group"><label class="form-label">الخصم</label><input type="number" step="0.001" min="0" name="discount_amount" id="f3d-sale-discount" class="form-control" required value="0"></div>' +
                            '<div class="form-group" style="align-self:end;"><div id="f3d-sale-line-preview" class="f3d-locked-field" style="padding:0.42rem 0.6rem;font-size:0.78rem;justify-content:center;">صافي البند: <strong>0 ' + esc(activeInv.currency_code) + '</strong></div></div>' +
                            '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-teal" style="width:100%;">+ إضافة المنتج على الفاتورة</button></div>' +
                        '</form>' +
                    '</div>';

                summaryHtml += buildAdditionalExpensesBlockHtml(activeInv, true);

                invTreeHtml +=
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>📦 المنتجات المضافة على الفاتورة</span><span class="badge badge-primary">' + activeInv.items.length + ' منتج</span></div>' +
                        (activeInv.items.length ? activeInv.items.map(function (it, idx) {
                            return '<div class="f3d-list-card" style="background:#ffffff;border-right:3px solid #0d9488;margin-bottom:0.4rem;">' +
                                '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.4rem;flex-wrap:wrap;">' +
                                    '<strong>منتج #' + (idx + 1) + ': ' + esc(it.product_name) + '</strong>' +
                                    '<strong style="color:var(--navy);">' + fmtNum(it.line_total) + ' ' + esc(activeInv.currency_code) + '</strong>' +
                                '</div>' +
                                '<div style="font-size:0.78rem;margin-top:0.22rem;color:#334155;">' +
                                    'الكمية: <strong>' + fmtNum(it.quantity_kg) + ' كجم</strong> &bull; السعر: ' + fmtNum(it.unit_price) +
                                    (Number(it.discount_amount || 0) > 0 ? (' &bull; خصم: ' + fmtNum(it.discount_amount)) : '') +
                                    (it.stock_lot_code ? (' &bull; البالتة: <strong>' + esc(it.stock_lot_code) + ' 🔒</strong>') : '') +
                                    (it.production_batch_code ? (' &bull; الدفعة: <strong>' + esc(it.production_batch_code) + ' 🔒</strong>') : '') +
                                    (it.storage_location_code ? (' &bull; الموقع: ' + esc(it.storage_location_name ? (it.storage_location_name + ' (' + it.storage_location_code + ')') : it.storage_location_code) + ' 🔒') : '') +
                                '</div>' +
                            '</div>';
                        }).join("") : '<div class="muted" style="font-size:0.8rem;padding:0.65rem;background:#ffffff;border:1px dashed #cbd5e1;border-radius:8px;">لم تُضف منتجات بعد — استخدم النموذج لإضافة أول منتج على الفاتورة.</div>') +
                        '<div class="f3d-list-card" style="margin-top:0.55rem;background:#f8fafc;">' +
                            '<div style="display:flex;justify-content:space-between;font-size:0.82rem;"><span>المجموع الفرعي:</span><strong>' + fmtNum(activeInv.subtotal_amount) + ' ' + esc(activeInv.currency_code) + '</strong></div>' +
                            (Number(activeInv.additional_expense_total || 0) > 0 ? '<div style="display:flex;justify-content:space-between;font-size:0.82rem;margin-top:0.2rem;"><span>المصروفات الإضافية:</span><strong>' + fmtNum(activeInv.additional_expense_total) + ' ' + esc(activeInv.currency_code) + '</strong></div>' : '') +
                            '<div style="display:flex;justify-content:space-between;font-size:0.9rem;margin-top:0.25rem;padding-top:0.25rem;border-top:1px dashed #cbd5e1;color:var(--navy);"><strong>الإجمالي الحالي:</strong><strong>' + fmtNum(activeInv.total_amount) + ' ' + esc(activeInv.currency_code) + '</strong></div>' +
                        '</div>' +
                        '<div class="f3d-wizard-footer">' +
                            '<button type="button" id="f3d-wiz-back-1" class="btn btn-sm btn-secondary">&rarr; السابق: بيانات الفاتورة</button>' +
                            '<button type="button" id="f3d-wiz-go-3" class="btn btn-primary"' + (hasItems ? '' : ' disabled title="أضف منتجاً واحداً على الأقل للمتابعة"') + '>التالي: المراجعة والاعتماد (' + activeInv.items.length + ') &larr;</button>' +
                        '</div>' +
                    '</div>';
            }

            // ------------------------------------------------------------------
            // STEP 3: Review, Payment & Approve
            // ------------------------------------------------------------------
            else if (salesWizardStep === 3 && activeInv && isDraft && hasItems) {
                summaryHtml +=
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>الخطوة 3 من 4: مراجعة المنتجات واعتماد الفاتورة</span><span class="badge badge-warning">مسودة جاهزة للاعتماد</span></div>' +
                        '<div class="f3d-list-card">' +
                            '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.35rem;">' +
                                '<strong>' + esc(activeInv.invoice_number) + ' &bull; ' + esc(activeInv.customer_name) + '</strong>' +
                                '<span class="badge badge-info">' + esc(activeInv.sale_type_label) + ' • ' + esc(activeInv.currency_code) + '</span>' +
                            '</div>' +
                            '<div class="muted" style="font-size:0.76rem;margin-top:0.25rem;">' +
                                'التاريخ: <span dir="ltr">' + esc(activeInv.invoice_date) + '</span> &bull; شروط التسليم: ' +
                                (activeInv.delivery_terms_labels.length ? esc(activeInv.delivery_terms_labels.join("، ")) : 'لا توجد شروط تسليم') +
                                (activeInv.destination_country ? (' &bull; الوجهة: <strong>' + esc(activeInv.destination_country) + '</strong>') : '') +
                                (activeInv.container_number ? (' &bull; الحاوية: <strong class="mono">' + esc(activeInv.container_number) + '</strong>') : '') +
                                (activeInv.incoterm ? (' &bull; إنكوترمز: <strong class="mono">' + esc(activeInv.incoterm) + '</strong>') : '') +
                            '</div>' +
                        '</div>' +
                        '<div style="margin:0.55rem 0 0.35rem;font-size:0.84rem;font-weight:800;color:var(--navy);">📋 جدول المنتجات على الفاتورة (' + activeInv.items.length + ')</div>' +
                        buildInvoiceProductsTableHtml(activeInv, false) +
                        buildAdditionalExpensesBlockHtml(activeInv, true) +
                        '<div class="f3d-list-card" style="margin-top:0.55rem;background:#f0f9ff;border-color:#7dd3fc;">' +
                            '<div style="display:flex;justify-content:space-between;font-size:0.84rem;"><span>المجموع الفرعي:</span><strong>' + fmtNum(activeInv.subtotal_amount) + ' ' + esc(activeInv.currency_code) + '</strong></div>' +
                            '<div style="display:flex;justify-content:space-between;font-size:0.84rem;margin-top:0.2rem;"><span>المصروفات الإضافية:</span><strong>' + fmtNum(activeInv.additional_expense_total) + ' ' + esc(activeInv.currency_code) + '</strong></div>' +
                            '<div style="display:flex;justify-content:space-between;font-size:0.96rem;margin-top:0.3rem;padding-top:0.3rem;border-top:1px dashed #38bdf8;color:var(--navy);"><strong>الإجمالي النهائي للفاتورة:</strong><strong>' + fmtNum(activeInv.total_amount) + ' ' + esc(activeInv.currency_code) + '</strong></div>' +
                        '</div>' +
                        '<div class="f3d-wizard-footer">' +
                            '<button type="button" id="f3d-wiz-back-2" class="btn btn-sm btn-secondary">&rarr; السابق: تعديل / إضافة منتجات</button>' +
                            '<button type="button" id="f3d-approve-inv-btn" class="btn btn-primary">✓ اعتماد وإنهاء الفاتورة وتجهيزها للطباعة 🔒</button>' +
                        '</div>' +
                    '</div>';

                const remAmtNum3 = parseFloat(activeInv.remaining_amount || "0");
                invTreeHtml =
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>💳 تأكيد السداد قبل الاعتماد</span><span class="badge ' + (remAmtNum3 > 0 ? "badge-danger" : "badge-success") + '">' + esc(activeInv.payment_type_label || "آجل") + '</span></div>' +
                        '<div id="f3d-inv-pay-err" class="f3d-error-box" style="display:none;"></div>' +
                        '<form id="f3d-inv-pay-form" class="form-grid">' +
                            '<div class="form-group"><label class="form-label">نوع السداد</label><select name="payment_type" id="f3d-edit-pay-type" class="form-select"><option value="PAID"' + (activeInv.payment_type === "PAID" ? " selected" : "") + '>مدفوعة بالكامل</option><option value="CREDIT"' + (activeInv.payment_type !== "PAID" ? " selected" : "") + '>آجل</option></select></div>' +
                            '<div class="form-group"><label class="form-label">المبلغ المسدد (' + esc(activeInv.currency_code) + ')</label><input type="number" step="0.001" min="0" max="' + esc(activeInv.total_amount) + '" name="paid_amount" id="f3d-edit-paid-amt" class="form-control" value="' + esc(fmtNum(activeInv.paid_amount || "0")) + '"' + (activeInv.payment_type === "PAID" ? ' readonly style="background:#f1f5f9;"' : '') + '></div>' +
                            '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-teal btn-sm" style="width:100%;">حفظ بيانات السداد ✓</button></div>' +
                        '</form>' +
                        (activeInv.can_cancel ? '<button type="button" id="f3d-cancel-inv-btn" class="btn btn-sm btn-secondary" style="width:100%;margin-top:0.65rem;">إلغاء مسودة الفاتورة</button>' : '') +
                    '</div>';
            }

            // ------------------------------------------------------------------
            // STEP 4: Finished Invoice — Products Displayed & Ready to Print!
            // ------------------------------------------------------------------
            else if (activeInv && isApproved) {
                const isPaidFull4 = activeInv.payment_type === "PAID";
                const remAmtNum4 = parseFloat(activeInv.remaining_amount || "0");
                const canEditApprovedMeta = Boolean(activeInv.can_cancel);
                const metaTermChecks = deliveryTerms.length ? deliveryTerms.map(function (t) {
                    const isChk = (activeInv.delivery_term_ids || []).indexOf(t.id) !== -1;
                    return '<label class="term-option-card" style="padding:0.25rem 0.5rem;font-size:0.77rem;"><input type="checkbox" name="delivery_terms" value="' + t.id + '"' + (isChk ? ' checked' : '') + '> ' + esc(t.name_ar) + '</label>';
                }).join("") : '';
                const metaEditHtml = canEditApprovedMeta ? (
                    '<details class="f3d-op-section" open style="border-color:#0891b2;margin-top:0.55rem;">' +
                        '<summary style="cursor:pointer;font-weight:800;font-size:0.84rem;color:var(--navy);">📝 تعديل تفاصيل الفاتورة المحجوزة قبل بدء الصرف</summary>' +
                        '<div id="f3d-inv-meta-err" class="f3d-error-box" style="display:none;margin-top:0.45rem;"></div>' +
                        '<form id="f3d-inv-meta-form" class="form-grid" style="margin-top:0.45rem;">' +
                            '<div class="form-group"><label class="form-label">نوع البيع</label><select name="sale_type" class="form-select"><option value="LOCAL"' + (activeInv.sale_type === "LOCAL" ? " selected" : "") + '>محلي</option><option value="EXPORT"' + (activeInv.sale_type === "EXPORT" ? " selected" : "") + '>تصدير</option></select></div>' +
                            '<div class="form-group"><label class="form-label">الوجهة (الدولة)</label><input type="text" name="destination_country" class="form-control" value="' + esc(activeInv.destination_country || "") + '" placeholder="مثال: الإمارات"></div>' +
                            '<div class="form-group"><label class="form-label">رقم الحاوية</label><input type="text" name="container_number" class="form-control" dir="ltr" value="' + esc(activeInv.container_number || "") + '"></div>' +
                            '<div class="form-group"><label class="form-label">إنكوترمز</label><input type="text" name="incoterm" class="form-control" dir="ltr" value="' + esc(activeInv.incoterm || "") + '"></div>' +
                            '<div class="form-group"><label class="form-label">نوع السداد</label><select name="payment_type" id="f3d-meta-pay-type" class="form-select"><option value="CREDIT"' + (activeInv.payment_type === "CREDIT" ? " selected" : "") + '>آجل</option><option value="PAID"' + (activeInv.payment_type === "PAID" ? " selected" : "") + '>مدفوعة بالكامل</option></select></div>' +
                            '<div class="form-group"><label class="form-label">المبلغ المسدد (' + esc(activeInv.currency_code) + ')</label><input type="number" step="0.001" min="0" name="paid_amount" id="f3d-meta-paid-amt" class="form-control" value="' + esc(fmtNum(activeInv.paid_amount || "0")) + '"' + (activeInv.payment_type === "PAID" ? ' readonly style="background:#f1f5f9;"' : '') + '></div>' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">ملاحظات الفاتورة</label><input type="text" name="notes" class="form-control" value="' + esc(activeInv.notes || "") + '"></div>' +
                            (metaTermChecks ? ('<div class="form-group" style="grid-column:1/-1;"><label class="form-label">شروط التسليم</label><div style="display:flex;flex-wrap:wrap;gap:0.35rem;">' + metaTermChecks + '</div></div>') : '') +
                            '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-teal btn-sm" style="width:100%;">💾 حفظ تعديلات الفاتورة</button></div>' +
                        '</form>' +
                    '</details>'
                ) : '';

                summaryHtml +=
                    '<div class="f3d-finish-banner">' +
                        '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;">' +
                            '<div>' +
                                '<div style="font-size:1rem;font-weight:800;">✓ اكتملت الفاتورة بنجاح — جاهزة للطباعة</div>' +
                                '<div style="font-size:0.82rem;margin-top:0.15rem;"><strong>' + esc(activeInv.invoice_number) + '</strong> &bull; العميل: <strong>' + esc(activeInv.customer_name) + '</strong> &bull; <span dir="ltr">' + esc(activeInv.invoice_date) + '</span></div>' +
                            '</div>' +
                            '<span class="badge ' + (isPaidFull4 || remAmtNum4 <= 0 ? "badge-success" : "badge-danger") + '">' + esc(activeInv.payment_type_label || "آجل") + '</span>' +
                        '</div>' +
                        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:0.4rem;margin-top:0.55rem;padding-top:0.45rem;border-top:1px dashed #6ee7b7;font-size:0.8rem;">' +
                            '<div>الإجمالي: <strong>' + fmtNum(activeInv.total_amount) + ' ' + esc(activeInv.currency_code) + '</strong></div>' +
                            '<div>المسدد: <strong>' + fmtNum(activeInv.paid_amount || "0") + ' ' + esc(activeInv.currency_code) + '</strong></div>' +
                            '<div>المتبقي: <strong>' + fmtNum(activeInv.remaining_amount || "0") + ' ' + esc(activeInv.currency_code) + '</strong></div>' +
                            '<div>المنصرف: <strong>' + fmtNum(activeInv.net_dispatched_kg) + ' كجم</strong></div>' +
                        '</div>' +
                        '<div class="actions-bar" style="margin-top:0.7rem;display:flex;flex-wrap:wrap;gap:0.45rem;">' +
                            '<a href="' + esc(printUrl) + '?autoprint=1" target="_blank" class="btn btn-primary">🖨️ طباعة الفاتورة الآن</a>' +
                            '<a href="' + esc(printUrl) + '" target="_blank" class="btn btn-teal">👁️ معاينة صفحة الطباعة</a>' +
                            '<a href="' + esc(activeInv.detail_url) + '" class="btn btn-secondary">📄 تفاصيل الفاتورة</a>' +
                            '<button type="button" id="f3d-step4-new-inv-btn" class="btn btn-outline">+ فاتورة جديدة</button>' +
                        '</div>' +
                    '</div>' +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>📦 المنتجات المسجلة على الفاتورة</span><span class="badge badge-primary">' + activeInv.items.length + ' منتج</span></div>' +
                        buildInvoiceProductsTableHtml(activeInv, true) +
                        buildAdditionalExpensesBlockHtml(activeInv, canEditApprovedMeta) +
                        '<div class="muted" style="font-size:0.76rem;margin-top:0.45rem;">شروط التسليم: ' + (activeInv.delivery_terms_labels.length ? esc(activeInv.delivery_terms_labels.join("، ")) : 'لا توجد شروط تسليم') + '</div>' +
                    '</div>' +
                    metaEditHtml;

                const pendingItems = activeInv.items.filter(function (it) { return parseFloat(it.remaining_kg) > 0; });
                if (pendingItems.length) {
                    invTreeHtml += buildReservedPreDispatchDetailsHtml(activeInv);
                }
                invTreeHtml += '<div class="f3d-op-section"><div class="f3d-op-section-title"><span>🚚 صرف المنتجات من الفريزر بالرافعة</span><span class="badge ' + (pendingItems.length ? 'badge-warning' : 'badge-success') + '">' + (pendingItems.length ? ('متبقي ' + pendingItems.length) : 'مكتمل ✓') + '</span></div>';
                if (pendingItems.length) {
                    invTreeHtml += pendingItems.map(function (it) {
                        const avail = productAvailability[String(it.product_id)];
                        const rows = avail ? avail.rows : [];
                        const matchingLots = rows.filter(function (r) {
                            return (!it.stock_lot_id || r.stock_lot_id === it.stock_lot_id) &&
                                (!it.storage_location_id || r.storage_location_id === it.storage_location_id || r.fridge_id === it.storage_location_id);
                        });
                        const activeRows = matchingLots.length ? matchingLots : rows;
                        const firstRow = activeRows[0] || null;
                        const itemRemNum = parseFloat(it.remaining_kg || "0") || 0;
                        const initLotPhys = firstRow ? (parseFloat(firstRow.physical_qty || "0") || 0) : itemRemNum;
                        const initAutoQty = Math.max(0, Math.min(initLotPhys, itemRemNum));

                        const lotFieldHtml = it.stock_lot_id
                            ? ('<input type="hidden" name="stock_lot" value="' + it.stock_lot_id + '" data-phys="' + esc(initLotPhys) + '"><div class="f3d-locked-field" style="padding:0.35rem 0.5rem;"><span>' + esc(it.stock_lot_code) + ' (متاح: ' + fmtNum(initLotPhys) + ' كجم)</span><span class="f3d-locked-pill">🔒 مقفول</span></div>')
                            : ('<select name="stock_lot" class="form-select f3d-disp-lot" required>' + activeRows.map(function (r) {
                                return '<option value="' + r.stock_lot_id + '" data-loc="' + r.storage_location_id + '" data-phys="' + esc(r.physical_qty) + '">' + esc(r.lot_code) + " — " + esc(r.product_name || it.product_name) + " @ " + esc(r.location_name) + " (متاح: " + fmtNum(r.physical_qty) + ")</option>";
                            }).join("") + '</select>');
                        const locFieldHtml = (it.storage_location_id && activeRows.some(function (r) { return r.storage_location_id === it.storage_location_id; }))
                            ? ('<input type="hidden" name="from_location" value="' + it.storage_location_id + '"><div class="f3d-locked-field" style="padding:0.35rem 0.5rem;"><span>' + esc(it.storage_location_code) + '</span><span class="f3d-locked-pill">🔒 مقفول</span></div>')
                            : ('<select name="from_location" class="form-select f3d-disp-loc" required>' + activeRows.map(function (r) {
                                return '<option value="' + r.storage_location_id + '" data-phys="' + esc(r.physical_qty) + '">' + esc(r.location_name) + " (" + esc(r.location_code) + " — " + fmtNum(r.physical_qty) + " كجم)</option>";
                            }).join("") + '</select>');

                        return '<div class="f3d-list-card">' +
                            '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.35rem;margin-bottom:0.35rem;">' +
                                '<strong>' + esc(it.product_name) + '</strong>' +
                                '<span class="badge badge-warning">متبقي ' + fmtNum(it.remaining_kg) + ' كجم</span>' +
                            '</div>' +
                            '<form class="f3d-dispatch-form" data-item-id="' + it.id + '" data-item-rem="' + esc(itemRemNum) + '" data-lot-max="' + esc(initAutoQty) + '">' +
                                '<div class="f3d-error-box f3d-disp-err" style="display:none;"></div>' +
                                '<div class="form-grid">' +
                                    '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">البالتة</label>' + lotFieldHtml + '</div>' +
                                    '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">من الفريزر/الموقع</label>' + locFieldHtml + '</div>' +
                                    '<div class="form-group"><label class="form-label">كمية الصرف (تلقائي حسب البالتة)</label><input type="number" step="0.001" min="0.001" max="' + esc(fmtNum(initAutoQty)) + '" name="quantity" class="form-control f3d-disp-qty" required value="' + esc(fmtNum(initAutoQty)) + '"><div class="muted f3d-disp-limit-hint" style="font-size:0.71rem;margin-top:0.15rem;">الحد الأقصى لهذا البالتة: <strong>' + fmtNum(initLotPhys) + ' كجم</strong></div></div>' +
                                    '<div class="form-group" style="align-self:end;"><button type="submit" class="btn btn-primary btn-sm" style="width:100%;">صرف من الفريزر بالرافعة</button></div>' +
                                '</div>' +
                            '</form>' +
                        '</div>';
                    }).join("");
                } else {
                    invTreeHtml += '<div class="muted" style="font-size:0.82rem;">✓ تم صرف جميع منتجات هذه الفاتورة بالكامل.</div>';
                }
                if (activeInv.can_cancel) {
                    invTreeHtml += '<button type="button" id="f3d-cancel-inv-btn" class="btn btn-sm btn-secondary" style="width:100%;margin-top:0.55rem;">إلغاء الفاتورة وفك الحجز</button>';
                }
                invTreeHtml += '</div>';
            }

            insSummary.innerHTML = summaryHtml;
            insTree.innerHTML = invTreeHtml;
            wireTableSearchAndFilter(insSummary);
            wireTableSearchAndFilter(insTree);

            insSummary.querySelectorAll(".f3d-sales-stab").forEach(function (b) {
                b.addEventListener("click", function () {
                    salesSubTab = b.getAttribute("data-stab");
                    renderSalesPanel();
                });
            });
            // Toolbar & Wizard Navigation Bindings
            const invPick = document.getElementById("f3d-inv-pick");
            if (invPick) {
                invPick.addEventListener("change", function () {
                    const pickedId = Number(invPick.value);
                    const picked = salesInvoices.find(function (x) { return x.id === pickedId; });
                    selectedInvoiceId = pickedId;
                    salesCreatingNew = false;
                    salesWizardStep = (picked && picked.status === "APPROVED") ? 4 : 2;
                    renderSalesPanel();
                });
            }
            ["f3d-new-inv-start-btn", "f3d-step1-new-inv-btn", "f3d-step4-new-inv-btn"].forEach(function (bid) {
                const b = document.getElementById(bid);
                if (b) {
                    b.addEventListener("click", function () {
                        salesCreatingNew = true;
                        lockedDraftInvoiceId = null;
                        salesWizardStep = 1;
                        renderSalesPanel();
                    });
                }
            });
            const resumeInvBtn = document.getElementById("f3d-resume-inv-btn");
            if (resumeInvBtn && curInvoice) {
                resumeInvBtn.addEventListener("click", function () {
                    salesCreatingNew = false;
                    salesWizardStep = curInvoice.status === "APPROVED" ? 4 : 2;
                    renderSalesPanel();
                });
            }
            const unlockCreateBtn = document.getElementById("f3d-unlock-inv-create-btn");
            if (unlockCreateBtn) {
                unlockCreateBtn.addEventListener("click", function () {
                    lockedDraftInvoiceId = null;
                    salesCreatingNew = true;
                    salesWizardStep = 1;
                    renderSalesPanel();
                });
            }
            insSummary.querySelectorAll(".f3d-wizard-step[data-step]").forEach(function (stBtn) {
                stBtn.addEventListener("click", function () {
                    if (stBtn.disabled) return;
                    const targetStep = Number(stBtn.getAttribute("data-step"));
                    if (targetStep === 1 && isCreating) {
                        salesWizardStep = 1;
                    } else if (activeInv) {
                        if (targetStep === 1) {
                            salesCreatingNew = false;
                            salesWizardStep = 1;
                        } else if (targetStep === 2 && activeInv.status === "DRAFT") {
                            salesCreatingNew = false;
                            salesWizardStep = 2;
                        } else if (targetStep === 3 && activeInv.status === "DRAFT" && activeInv.items.length) {
                            salesCreatingNew = false;
                            salesWizardStep = 3;
                        } else if (targetStep === 4 && activeInv.status === "APPROVED") {
                            salesCreatingNew = false;
                            salesWizardStep = 4;
                        }
                    }
                    renderSalesPanel();
                });
            });
            const go2Btn = document.getElementById("f3d-wiz-go-2");
            if (go2Btn) go2Btn.addEventListener("click", function () { salesCreatingNew = false; salesWizardStep = 2; renderSalesPanel(); });
            const back1Btn = document.getElementById("f3d-wiz-back-1");
            if (back1Btn) back1Btn.addEventListener("click", function () { salesWizardStep = 1; renderSalesPanel(); });
            const go3Btn = document.getElementById("f3d-wiz-go-3");
            if (go3Btn) go3Btn.addEventListener("click", function () { salesWizardStep = 3; renderSalesPanel(); });
            const back2Btn = document.getElementById("f3d-wiz-back-2");
            if (back2Btn) back2Btn.addEventListener("click", function () { salesWizardStep = 2; renderSalesPanel(); });

            // Step 1 Customer & Currency auto-sync (Manual entry + Auto-fill for existing)
            const custIdInp = document.getElementById("f3d-inv-cust-id");
            const custNameInp = document.getElementById("f3d-inv-cust-name");
            const custPhoneInp = document.getElementById("f3d-inv-cust-phone");
            const custHint = document.getElementById("f3d-cust-match-hint");
            const curSel = document.getElementById("f3d-inv-cur");
            const typeSel = document.getElementById("f3d-inv-type");
            const rateInp = document.getElementById("f3d-inv-rate");
            function applyExchangeRateLock(selEl, inpEl, bannerEl) {
                if (!selEl || !inpEl) return;
                const opt = selEl.options[selEl.selectedIndex];
                if (!opt) return;
                const isBase = opt.getAttribute("data-base") === "1";
                const rateVal = opt.getAttribute("data-rate") || "";
                const curCode = opt.getAttribute("data-code") || "";
                const baseCode = opt.getAttribute("data-base-code") || "";
                const updatedStr = opt.getAttribute("data-updated") || "";
                const isToday = opt.getAttribute("data-is-today") === "1";

                if (isBase) {
                    inpEl.value = "1";
                    inpEl.readOnly = true;
                    inpEl.style.background = "#f1f5f9";
                } else if (rateVal) {
                    inpEl.value = rateVal;
                    inpEl.readOnly = true;
                    inpEl.style.background = "#f1f5f9";
                } else {
                    inpEl.value = "";
                    inpEl.readOnly = false;
                    inpEl.style.background = "";
                }

                if (bannerEl) {
                    bannerEl.style.display = "block";
                    if (isBase) {
                        bannerEl.className = "f3d-rate-lock-banner is-base";
                        bannerEl.textContent = "🔒 العملة الأساسية (" + curCode + ") — سعر الصرف مقفل على 1";
                    } else if (!rateVal) {
                        bannerEl.className = "f3d-rate-lock-banner is-missing";
                        bannerEl.textContent = "⚠️ تحذير: لا يوجد سعر صرف مسجل لعملة " + curCode + " مقابل العملة الأساسية (" + baseCode + ") — يُرجى تحديث سعر الصرف.";
                    } else if (!isToday) {
                        bannerEl.className = "f3d-rate-lock-banner is-warn";
                        bannerEl.textContent = "⚠️ تحذير: سعر الصرف مقفل على العملة الأساسية (" + baseCode + ") ولكن آخر تحديث بتاريخ " + updatedStr + " وليس بتاريخ اليوم!";
                    } else {
                        bannerEl.className = "f3d-rate-lock-banner is-ok";
                        bannerEl.textContent = "🔒 سعر الصرف مقفل على العملة الأساسية (" + baseCode + ") — آخر تحديث اليوم: " + updatedStr;
                    }
                }
            }
            const rateBanner = document.getElementById("f3d-inv-rate-banner");
            function syncCurRate() {
                applyExchangeRateLock(curSel, rateInp, rateBanner);
            }
            const destInp = document.getElementById("f3d-inv-dest");
            if (custNameInp && custIdInp) {
                const syncCustByName = function () {
                    const val = custNameInp.value.trim().toLowerCase();
                    const matched = val ? activeCustomers.find(function (c) { return (c.name || "").trim().toLowerCase() === val; }) : null;
                    if (matched) {
                        custIdInp.value = String(matched.id);
                        if (curSel && matched.default_currency_id) curSel.value = String(matched.default_currency_id);
                        if (typeSel && matched.customer_type) typeSel.value = matched.customer_type;
                        if (destInp) destInp.value = matched.country || "";
                        if (custPhoneInp) custPhoneInp.value = matched.phone || "";
                        if (custHint) {
                            custHint.style.color = "#047857";
                            custHint.textContent = "✓ عميل مسجل (" + matched.code + ") — تم تحميل بياناته تلقائياً.";
                        }
                        syncCurRate();
                    } else {
                        custIdInp.value = "";
                        if (custHint) {
                            if (val) {
                                custHint.style.color = "#0284c7";
                                custHint.textContent = "🆕 عميل جديد — سيتم تسجيله تلقائياً مع الفاتورة.";
                            } else {
                                custHint.style.color = "#64748b";
                                custHint.textContent = "اكتب اسم شركة مسجلة لتعبئة بياناتها تلقائياً، أو اسماً جديداً لإضافتها تلقائياً.";
                            }
                        }
                    }
                };
                custNameInp.addEventListener("input", syncCustByName);
                custNameInp.addEventListener("change", syncCustByName);
            }
            if (curSel) { curSel.addEventListener("change", syncCurRate); syncCurRate(); }
            if (typeSel && destInp) {
                const syncDestCountry = function () {
                    if (typeSel.value === "LOCAL") {
                        if (!destInp.value.trim()) destInp.value = "عمان";
                    } else if (destInp.value.trim() === "عمان") {
                        destInp.value = "";
                    }
                };
                typeSel.addEventListener("change", syncDestCountry);
                syncDestCountry();
            }

            // Step 2 Product, Lot & Live Net Preview
            const saleProd = document.getElementById("f3d-sale-prod");
            const saleLot = document.getElementById("f3d-sale-lot");
            const saleLoc = document.getElementById("f3d-sale-loc");
            const saleQty = document.getElementById("f3d-sale-qty");
            const saleUnitPrice = document.getElementById("f3d-sale-unit-price");
            const saleDiscount = document.getElementById("f3d-sale-discount");
            const saleLinePreview = document.getElementById("f3d-sale-line-preview");
            const availBox = document.getElementById("f3d-sale-avail-box");
            const lotProdBox = document.getElementById("f3d-selected-lot-product-box");

            function updateSaleLinePreview() {
                if (!saleLinePreview || !activeInv) return;
                const q = parseFloat((saleQty && saleQty.value) || "0") || 0;
                const p = parseFloat((saleUnitPrice && saleUnitPrice.value) || "0") || 0;
                const d = parseFloat((saleDiscount && saleDiscount.value) || "0") || 0;
                const net = Math.max(0, q * p - d);
                saleLinePreview.innerHTML = 'صافي البند: <strong>' + fmtNum(net.toFixed(3)) + ' ' + esc(activeInv.currency_code) + '</strong>';
            }
            function updateSaleMergeNotice() {
                const mergeEl = document.getElementById("f3d-sale-merge-note");
                if (!mergeEl || !activeInv || !activeInv.items) return;
                const pInp = document.getElementById("f3d-sale-prod") || document.getElementById("f3d-sale-prod-hidden");
                const pid = pInp ? Number(pInp.value) : 0;
                const existing = pid ? activeInv.items.find(function (it) { return it.product_id === pid; }) : null;
                if (existing) {
                    mergeEl.style.display = "block";
                    mergeEl.innerHTML = '<div class="f3d-locked-field" style="background:#eff6ff;border-color:#93c5fd;color:#1e40af;padding:0.35rem 0.55rem;font-size:0.75rem;">📦 هذا المنتج موجود على الفاتورة (' + fmtNum(existing.quantity_kg) + ' كجم) — عند الإضافة سيُجمَع في بند واحد مجمع.</div>';
                } else {
                    mergeEl.style.display = "none";
                    mergeEl.innerHTML = "";
                }
            }
            if (saleProd) saleProd.addEventListener("change", updateSaleMergeNotice);
            updateSaleMergeNotice();
            if (saleQty) saleQty.addEventListener("input", updateSaleLinePreview);
            if (saleUnitPrice) saleUnitPrice.addEventListener("input", updateSaleLinePreview);
            if (saleDiscount) saleDiscount.addEventListener("input", updateSaleLinePreview);
            updateSaleLinePreview();

            const allAvailableLotRows = [];
            Object.keys(productAvailability || {}).forEach(function (pidKey) {
                const pav = productAvailability[pidKey];
                (pav && pav.rows ? pav.rows : []).forEach(function (r) {
                    if (Number(r.net_qty || 0) > 0) {
                        allAvailableLotRows.push(r);
                    }
                });
            });

            const unlockFridgeBtn = document.getElementById("f3d-unlock-fridge-item-btn");
            if (unlockFridgeBtn && prefillSaleContext) {
                unlockFridgeBtn.addEventListener("click", function () {
                    prefillSaleContext.lockedFromFridge = false;
                    renderSalesPanel();
                });
            }

            function updateSelectedLotProductBanner() {
                if (!lotProdBox || !saleLot) return;
                const selOpt = saleLot.options[saleLot.selectedIndex];
                const lotId = saleLot.value;
                if (!lotId || !selOpt) {
                    lotProdBox.style.display = "none";
                    lotProdBox.innerHTML = "";
                    return;
                }
                const pId = selOpt.getAttribute("data-prod-id");
                const pName = selOpt.getAttribute("data-prod-name") || "";
                const pCode = selOpt.getAttribute("data-prod-code") || "";
                const locId = selOpt.getAttribute("data-loc") || "";
                const locName = selOpt.getAttribute("data-loc-name") || "";
                const netQty = selOpt.getAttribute("data-net") || "";
                const lotCode = selOpt.getAttribute("data-lot-code") || "";
                const batchCode = selOpt.getAttribute("data-batch-code") || "";
                const expDate = selOpt.getAttribute("data-expiry") || "";
                if (pId && saleProd && saleProd.value !== String(pId)) {
                    saleProd.value = String(pId);
                }
                if (locId && saleLoc) {
                    const hasLocOpt = Array.prototype.some.call(saleLoc.options, function (o) { return o.value === String(locId); });
                    if (hasLocOpt) saleLoc.value = String(locId);
                }
                lotProdBox.style.display = "block";
                lotProdBox.innerHTML =
                    '<div class="f3d-locked-field" style="background:#f0fdf4;border-color:#86efac;color:#14532d;margin:0;padding:0.45rem 0.65rem;">' +
                        '<div><strong>🐟 المنتج:</strong> ' + esc(pName || pCode) +
                        (pCode ? (' <span class="badge badge-primary" style="font-size:0.7rem;">' + esc(pCode) + '</span>') : '') +
                        '<br><span style="font-size:0.75rem;color:#15803d;">البالتة: <strong class="mono">' + esc(lotCode) + '</strong>' +
                        (batchCode ? (' &bull; الدفعة: <strong class="mono">' + esc(batchCode) + '</strong>') : '') +
                        ' &bull; الموقع: <strong>' + esc(locName) + '</strong>' +
                        (expDate && expDate !== "—" ? (' &bull; الصلاحية: ' + esc(expDate)) : '') +
                        ' &bull; المتاح الحر: <strong>' + fmtNum(netQty) + ' كجم</strong></span></div>' +
                        '<span class="badge badge-success">مطابق للتلاجة ✓</span>' +
                    '</div>';
            }

            function syncSaleProductAvail(preserveLotSelection) {
                if (!saleProd || !availBox) return;
                const avail = productAvailability[String(saleProd.value)] || { total_physical: "0", total_reserved: "0", net_available: "0", rows: [] };
                const prodOpt = saleProd.options[saleProd.selectedIndex];
                const curProdName = (prodOpt && prodOpt.getAttribute("data-pname")) || "";
                availBox.innerHTML =
                    '<div class="f3d-list-card" style="margin-bottom:0;font-size:0.78rem;background:#f0f9ff;border-color:#7dd3fc;">' +
                        '<div><strong>الفعلي:</strong> ' + fmtNum(avail.total_physical) + ' كجم &bull; <strong style="color:#b45309;">المحجوز:</strong> ' + fmtNum(avail.total_reserved) + ' كجم &bull; <strong style="color:#047857;">الحر:</strong> ' + fmtNum(avail.net_available) + ' كجم</div>' +
                        (avail.rows.length ? '<div style="margin-top:0.3rem;display:flex;flex-wrap:wrap;gap:0.25rem;">' + avail.rows.map(function (r) {
                            const pTitle = r.product_name || curProdName;
                            return '<button type="button" class="btn btn-sm btn-secondary f3d-pick-avail-row" data-lot="' + r.stock_lot_id + '" data-loc="' + r.storage_location_id + '" data-prod-id="' + (r.product_id || saleProd.value) + '" data-net="' + esc(r.net_qty) + '" style="font-size:0.74rem;padding:0.15rem 0.45rem;">' +
                                esc(r.lot_code) + (r.batch_code ? (' (دفعة ' + esc(r.batch_code) + ')') : '') + " — " + esc(pTitle) + " @ " + esc(r.fridge_name) + " / " + esc(r.location_name) + " (حر: " + fmtNum(r.net_qty) + ")</button>";
                        }).join("") + '</div>' : '<div class="muted">لا توجد كمية متاحة لهذا المنتج في الفريزرات.</div>') +
                    '</div>';

                if (saleLot && saleLoc) {
                    const prevLotVal = preserveLotSelection ? saleLot.value : "";
                    const lotSource = allAvailableLotRows.length ? allAvailableLotRows : avail.rows;
                    const seenLocIds = {};
                    const uniqueLocOpts = [];
                    lotSource.forEach(function (r) {
                        if (r.storage_location_id && !seenLocIds[r.storage_location_id]) {
                            seenLocIds[r.storage_location_id] = true;
                            uniqueLocOpts.push('<option value="' + r.storage_location_id + '">' + esc(r.fridge_name ? (r.fridge_name + " / " + r.location_name) : r.location_name) + " (" + esc(r.location_code) + ")</option>");
                        }
                    });
                    saleLot.innerHTML = '<option value="">— أي بالتة متاح —</option>' + lotSource.map(function (r) {
                        const rProdName = r.product_name || curProdName;
                        const rProdId = r.product_id || saleProd.value;
                        const rLocName = r.fridge_name + " / " + r.location_name;
                        return '<option value="' + r.stock_lot_id + '" data-prod-id="' + rProdId + '" data-prod-name="' + esc(rProdName) + '" data-prod-code="' + esc(r.product_code || "") + '" data-batch-code="' + esc(r.batch_code || "") + '" data-expiry="' + esc(r.expiry_date || "") + '" data-loc="' + r.storage_location_id + '" data-loc-name="' + esc(rLocName) + '" data-net="' + esc(r.net_qty) + '" data-lot-code="' + esc(r.lot_code) + '">' +
                            esc(r.lot_code) + (r.batch_code ? (' [دفعة ' + esc(r.batch_code) + ']') : '') + " — " + esc(rProdName) + " @ " + esc(rLocName) + " (حر: " + fmtNum(r.net_qty) + ")</option>";
                    }).join("");
                    saleLoc.innerHTML = '<option value="">— أي موقع —</option>' + uniqueLocOpts.join("");
                    if (prevLotVal) {
                        saleLot.value = prevLotVal;
                    } else if (prefillSaleContext && Number(saleProd.value) === prefillSaleContext.productId) {
                        if (prefillSaleContext.stockLotId) saleLot.value = String(prefillSaleContext.stockLotId);
                        if (prefillSaleContext.storageLocationId) saleLoc.value = String(prefillSaleContext.storageLocationId);
                    }
                    updateSelectedLotProductBanner();
                }
                availBox.querySelectorAll(".f3d-pick-avail-row").forEach(function (b) {
                    b.addEventListener("click", function () {
                        const lotId = b.getAttribute("data-lot");
                        const locId = b.getAttribute("data-loc");
                        const pId = b.getAttribute("data-prod-id");
                        const netQty = b.getAttribute("data-net");
                        if (pId && saleProd && saleProd.value !== String(pId)) {
                            saleProd.value = String(pId);
                            if (saleUnitPrice) saleUnitPrice.value = defaultSellingPriceForProduct(pId);
                        }
                        if (saleLot && lotId) saleLot.value = lotId;
                        if (saleLoc && locId) saleLoc.value = locId;
                        if (saleQty && netQty) saleQty.value = fmtNum(netQty);
                        updateSelectedLotProductBanner();
                        updateSaleMergeNotice();
                        updateSaleLinePreview();
                    });
                });
            }
            if (saleProd) {
                saleProd.addEventListener("change", function () {
                    syncSaleProductAvail(false);
                    if (saleUnitPrice) saleUnitPrice.value = defaultSellingPriceForProduct(saleProd.value);
                    updateSaleMergeNotice();
                    updateSaleLinePreview();
                });
                syncSaleProductAvail(false);
            }
            if (saleLot) {
                saleLot.addEventListener("change", function () {
                    const selOpt = saleLot.options[saleLot.selectedIndex];
                    const pId = selOpt ? selOpt.getAttribute("data-prod-id") : "";
                    const locId = selOpt ? selOpt.getAttribute("data-loc") : "";
                    const netVal = selOpt ? selOpt.getAttribute("data-net") : "";
                    if (pId && saleProd) {
                        const prodChanged = saleProd.value !== String(pId);
                        saleProd.value = String(pId);
                        if (prodChanged) {
                            syncSaleProductAvail(true);
                        } else {
                            updateSelectedLotProductBanner();
                        }
                        if (saleUnitPrice) saleUnitPrice.value = defaultSellingPriceForProduct(pId);
                    } else {
                        updateSelectedLotProductBanner();
                    }
                    if (locId && saleLoc) saleLoc.value = String(locId);
                    if (saleQty && netVal) saleQty.value = fmtNum(netVal);
                    updateSaleMergeNotice();
                    updateSaleLinePreview();
                });
            }

            const initExpTypeSel = document.getElementById("f3d-init-exp-type");
            const initExpPriceInp = document.getElementById("f3d-init-exp-price");
            if (initExpTypeSel && initExpPriceInp) {
                initExpTypeSel.addEventListener("change", function () {
                    const opt = initExpTypeSel.options[initExpTypeSel.selectedIndex];
                    const p = opt ? opt.getAttribute("data-price") : "";
                    initExpPriceInp.value = p ? fmtNum(p) : "0";
                });
            }

            const expTypeSel = document.getElementById("f3d-exp-type");
            const expPriceInp = document.getElementById("f3d-exp-unit-price");
            if (expTypeSel && expPriceInp) {
                function syncExpDefaultPrice() {
                    const opt = expTypeSel.options[expTypeSel.selectedIndex];
                    const p = opt ? opt.getAttribute("data-price") : "";
                    if (p !== null && p !== "") expPriceInp.value = fmtNum(p);
                }
                expTypeSel.addEventListener("change", syncExpDefaultPrice);
                syncExpDefaultPrice();
            }

            // AJAX Form Submitters
            attachAjaxForm("f3d-inv-create-form", cfg.salesInvoiceCreateUrl, function (res) {
                if (res.invoice_id) {
                    selectedInvoiceId = res.invoice_id;
                    lockedDraftInvoiceId = res.invoice_id;
                    salesCreatingNew = false;
                    salesWizardStep = 2;
                }
            });
            attachAjaxForm("f3d-inv-item-form", function () {
                return cfg.salesItemAddUrlTpl.replace("__ID__", String(activeInv.id));
            }, function () {
                prefillSaleContext = null;
                salesWizardStep = 2;
            });
            attachAjaxForm("f3d-inv-exp-form", function () {
                return cfg.salesExpenseAddUrlTpl.replace("__ID__", String(activeInv.id));
            });
            attachAjaxForm("f3d-inv-meta-form", function () {
                return (cfg.salesUpdateMetaUrlTpl || ("/inventory/cold-storage-3d/sales/invoice/" + String(activeInv.id) + "/update-meta/")).replace("__ID__", String(activeInv.id));
            });
            attachAjaxForm("f3d-inv-pay-form", function () {
                return cfg.salesPaymentUrlTpl.replace("__ID__", String(activeInv.id));
            });

            const editPayType = document.getElementById("f3d-edit-pay-type");
            const editPaidAmt = document.getElementById("f3d-edit-paid-amt");
            if (editPayType && editPaidAmt && activeInv) {
                editPayType.addEventListener("change", function () {
                    if (editPayType.value === "PAID") {
                        editPaidAmt.value = fmtNum(activeInv.total_amount);
                        editPaidAmt.readOnly = true;
                        editPaidAmt.style.background = "#f1f5f9";
                    } else {
                        editPaidAmt.readOnly = false;
                        editPaidAmt.style.background = "";
                    }
                });
            }
            const metaPayType = document.getElementById("f3d-meta-pay-type");
            const metaPaidAmt = document.getElementById("f3d-meta-paid-amt");
            if (metaPayType && metaPaidAmt && activeInv) {
                metaPayType.addEventListener("change", function () {
                    if (metaPayType.value === "PAID") {
                        metaPaidAmt.value = fmtNum(activeInv.total_amount);
                        metaPaidAmt.readOnly = true;
                        metaPaidAmt.style.background = "#f1f5f9";
                    } else {
                        metaPaidAmt.readOnly = false;
                        metaPaidAmt.style.background = "";
                    }
                });
            }

            const approveBtn = document.getElementById("f3d-approve-inv-btn");
            if (approveBtn && activeInv) {
                approveBtn.addEventListener("click", async function () {
                    setButtonLoading(approveBtn, true, approveBtn.textContent);
                    try {
                        const res = await postAction(cfg.salesApproveUrlTpl.replace("__ID__", String(activeInv.id)), {});
                        if (lockedDraftInvoiceId === activeInv.id) lockedDraftInvoiceId = null;
                        salesCreatingNew = false;
                        salesWizardStep = 4;
                        applyServerState(res.state);
                        showToast(res.message);
                    } catch (err) {
                        showToast(err.message, true);
                        setButtonLoading(approveBtn, false, "✓ اعتماد وإنهاء الفاتورة وتجهيزها للطباعة 🔒");
                    }
                });
            }

            const cancelBtn = document.getElementById("f3d-cancel-inv-btn");
            if (cancelBtn && activeInv) {
                cancelBtn.addEventListener("click", async function () {
                    setButtonLoading(cancelBtn, true, cancelBtn.textContent);
                    try {
                        const res = await postAction(cfg.salesCancelUrlTpl.replace("__ID__", String(activeInv.id)), {});
                        if (lockedDraftInvoiceId === activeInv.id) lockedDraftInvoiceId = null;
                        salesWizardStep = 1;
                        applyServerState(res.state);
                        showToast(res.message);
                    } catch (err) {
                        showToast(err.message, true);
                        setButtonLoading(cancelBtn, false, "إلغاء الفاتورة وفك الحجز");
                    }
                });
            }

            insTree.querySelectorAll(".f3d-dispatch-form").forEach(function (dForm) {
                const lotSel = dForm.querySelector(".f3d-disp-lot");
                const locSel = dForm.querySelector(".f3d-disp-loc");
                const qtyInp = dForm.querySelector(".f3d-disp-qty");
                const errBox = dForm.querySelector(".f3d-disp-err");
                const hintEl = dForm.querySelector(".f3d-disp-limit-hint");
                const itemRem = parseFloat(dForm.getAttribute("data-item-rem") || "0") || 0;

                function currentLotPhys() {
                    if (lotSel) {
                        const opt = lotSel.options[lotSel.selectedIndex];
                        return opt ? (parseFloat(opt.getAttribute("data-phys") || "0") || 0) : itemRem;
                    }
                    const hiddenLot = dForm.querySelector('input[name="stock_lot"]');
                    return hiddenLot ? (parseFloat(hiddenLot.getAttribute("data-phys") || "0") || itemRem) : itemRem;
                }
                function syncDispatchCap(resetValue) {
                    const lotPhys = currentLotPhys();
                    const allowedMax = Math.max(0, Math.min(lotPhys, itemRem));
                    dForm.setAttribute("data-lot-max", String(allowedMax));
                    if (qtyInp) {
                        qtyInp.max = fmtNum(allowedMax);
                        if (resetValue) qtyInp.value = fmtNum(allowedMax);
                    }
                    if (hintEl) {
                        hintEl.innerHTML = 'الحد الأقصى لهذا البالتة: <strong>' + fmtNum(lotPhys) + ' كجم</strong>';
                    }
                    if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
                }
                if (lotSel && locSel) {
                    lotSel.addEventListener("change", function () {
                        const opt = lotSel.options[lotSel.selectedIndex];
                        if (opt && opt.getAttribute("data-loc")) locSel.value = opt.getAttribute("data-loc");
                        syncDispatchCap(true);
                    });
                }
                if (qtyInp) {
                    qtyInp.addEventListener("input", function () {
                        const lotPhys = currentLotPhys();
                        const allowedMax = Math.max(0, Math.min(lotPhys, itemRem));
                        const v = parseFloat(qtyInp.value || "0") || 0;
                        if (v > lotPhys + 0.0005) {
                            qtyInp.value = fmtNum(allowedMax);
                            const warnMsg = "⚠️ هذا هو الحد الأقصى المتاح في هذا البالتة (" + fmtNum(lotPhys) + " كجم) — لا يمكن زيادتها، يمكنك سحب الكمية المتبقية من بالتة آخر.";
                            if (errBox) { errBox.textContent = warnMsg; errBox.style.display = "block"; }
                            showToast(warnMsg, true);
                        } else if (v > itemRem + 0.0005) {
                            qtyInp.value = fmtNum(allowedMax);
                            const warnMsg = "⚠️ الحد الأقصى المتبقي على بند الفاتورة هو " + fmtNum(itemRem) + " كجم.";
                            if (errBox) { errBox.textContent = warnMsg; errBox.style.display = "block"; }
                            showToast(warnMsg, true);
                        } else if (errBox) {
                            errBox.style.display = "none";
                            errBox.textContent = "";
                        }
                    });
                }
                dForm.addEventListener("submit", async function (ev) {
                    ev.preventDefault();
                    const lotPhys = currentLotPhys();
                    const allowedMax = Math.max(0, Math.min(lotPhys, itemRem));
                    const entered = qtyInp ? (parseFloat(qtyInp.value || "0") || 0) : 0;
                    if (entered > lotPhys + 0.0005) {
                        const warnMsg = "⚠️ هذا هو الحد الأقصى المتاح في هذا البالتة (" + fmtNum(lotPhys) + " كجم) — لا يمكن زيادتها، يمكنك سحب الكمية المتبقية من بالتة آخر.";
                        if (qtyInp) qtyInp.value = fmtNum(allowedMax);
                        if (errBox) { errBox.textContent = warnMsg; errBox.style.display = "block"; }
                        showToast(warnMsg, true);
                        return;
                    }
                    if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
                    const btn = dForm.querySelector("button[type='submit']");
                    const orig = btn.textContent;
                    setButtonLoading(btn, true, orig);
                    try {
                        const itemId = dForm.getAttribute("data-item-id");
                        const res = await postAction(cfg.salesDispatchUrlTpl.replace("__ID__", itemId), new FormData(dForm));
                        const fromNode = nodeById[res.dispatch.from_id];
                        const srcPos = (fromNode && freezerCenterMap[fromNode._rootFreezerId || fromNode.id]) || { x: 0, z: 6 };
                        activeForkliftAnim = {
                            startTime: timeSec, duration: 2.3,
                            label: "صرف " + res.dispatch.quantity_kg + " كجم → " + res.dispatch.invoice_number,
                            fromX: srcPos.x, fromZ: srcPos.z, toX: 11.5, toZ: 6.5, color: "#10b981",
                        };
                        applyServerState(res.state);
                        showToast(res.message);
                    } catch (err) {
                        if (errBox) { errBox.textContent = err.message; errBox.style.display = "block"; }
                        else showToast(err.message, true);
                        setButtonLoading(btn, false, orig);
                    }
                });
            });
        }

        function unreadReportsCount() {
            return reportNotifications.filter(function (n) { return !n.is_read; }).length;
        }

        function playNotificationSound() {
            try {
                const AudioCtx = window.AudioContext || window.webkitAudioContext;
                if (!AudioCtx) return;
                const ac = new AudioCtx();
                const now = ac.currentTime;
                [660, 880].forEach(function (freq, idx) {
                    const osc = ac.createOscillator();
                    const gain = ac.createGain();
                    osc.type = "sine";
                    osc.frequency.setValueAtTime(freq, now + idx * 0.14);
                    gain.gain.setValueAtTime(0.001, now + idx * 0.14);
                    gain.gain.exponentialRampToValueAtTime(0.14, now + idx * 0.14 + 0.02);
                    gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.14 + 0.24);
                    osc.connect(gain);
                    gain.connect(ac.destination);
                    osc.start(now + idx * 0.14);
                    osc.stop(now + idx * 0.14 + 0.25);
                });
            } catch (_e) { /* ignore Web Audio autoplay restrictions */ }
        }

        async function openNotificationReportTable(notifId) {
            const nid = Number(notifId);
            if (!nid) return;
            selectedReportNotificationId = nid;
            analyticsSubTab = "reports";
            const target = reportNotifications.find(function (x) { return Number(x.id) === nid; });
            focusStation("analytics", "analytics");
            if (drawerEl) drawerEl.scrollTop = 0;
            if (target && !target.is_read && cfg.reportNotifReadUrl) {
                try {
                    const res = await postAction(cfg.reportNotifReadUrl, { notification_id: nid });
                    applyServerState(res.state);
                } catch (_e) { /* ignore read mark failure */ }
            }
        }

        function showFloatingNotificationPopup(title, body, isWarning, notifId) {
            if (!notifPopupStackEl) return;
            const card = document.createElement("div");
            card.style.cssText =
                "background:" + (isWarning ? "#fffbeb" : "#ffffff") + ";" +
                "border:2px solid " + (isWarning ? "#f59e0b" : "#0d9488") + ";" +
                "border-radius:12px;padding:0.75rem 0.85rem;box-shadow:0 12px 30px rgba(7,37,48,0.28);color:#0f172a;font-size:0.82rem;direction:rtl;" +
                (notifId ? "cursor:pointer;" : "");
            card.innerHTML =
                '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.4rem;">' +
                    '<strong style="color:' + (isWarning ? "#92400e" : "#0f766e") + ';">' + esc(title) + '</strong>' +
                    '<button type="button" class="f3d-pop-close" style="border:0;background:transparent;cursor:pointer;font-size:1rem;line-height:1;color:#64748b;">×</button>' +
                '</div>' +
                '<div style="margin-top:0.35rem;line-height:1.45;color:#334155;">' + esc(body || "") + '</div>' +
                '<div style="display:flex;gap:0.35rem;margin-top:0.5rem;flex-wrap:wrap;">' +
                    '<button type="button" class="btn btn-sm btn-teal f3d-pop-open" style="font-size:0.74rem;">' + (notifId ? "📊 عرض التقرير في الجدول" : "فتح مكتب التقارير") + '</button>' +
                    (window.location.hostname === "0.0.0.0"
                        ? '<a href="' + esc(window.location.protocol + "//localhost" + (window.location.port ? (":" + window.location.port) : "") + window.location.pathname) + '" class="btn btn-sm btn-primary" style="font-size:0.74rem;">فتح عبر localhost ↗</a>'
                        : '') +
                '</div>';
            notifPopupStackEl.prepend(card);
            const closeBtn = card.querySelector(".f3d-pop-close");
            const openBtn = card.querySelector(".f3d-pop-open");
            if (closeBtn) {
                closeBtn.addEventListener("click", function (ev) {
                    ev.stopPropagation();
                    card.remove();
                });
            }
            const handleOpen = function () {
                if (notifId) {
                    openNotificationReportTable(notifId);
                } else {
                    analyticsSubTab = "reports";
                    focusStation("analytics", "analytics");
            if (drawerEl) drawerEl.scrollTop = 0;
                }
                card.remove();
            };
            if (openBtn) {
                openBtn.addEventListener("click", function (ev) {
                    ev.stopPropagation();
                    handleOpen();
                });
            }
            if (notifId) {
                card.addEventListener("click", handleOpen);
            }
            window.setTimeout(function () {
                if (card.parentNode) card.remove();
            }, 14000);
        }

        function getBrowserNotifEnv() {
            const hasApi = ("Notification" in window);
            const secure = (window.isSecureContext !== false) && (window.location.hostname !== "0.0.0.0");
            const perm = (hasApi && secure) ? window.Notification.permission : "unsupported";
            return { hasApi: hasApi, secure: secure, perm: perm };
        }

        function syncQuickNotifButton() {
            if (!notifQuickBtn) return;
            const env = getBrowserNotifEnv();
            if (!env.secure || !env.hasApi) {
                notifQuickBtn.className = "btn btn-sm btn-warning";
                notifQuickBtn.textContent = window.location.hostname === "0.0.0.0" ? "🔔 افتح localhost للإشعارات" : "🔔 الإشعارات (داخلي فقط)";
            } else if (env.perm === "granted") {
                notifQuickBtn.className = "btn btn-sm btn-teal";
                notifQuickBtn.textContent = "🔔 الإشعارات مفعّلة ✓";
            } else if (env.perm === "denied") {
                notifQuickBtn.className = "btn btn-sm btn-danger";
                notifQuickBtn.textContent = "🚫 الإشعارات محظورة (اضغط للتفعيل)";
            } else {
                notifQuickBtn.className = "btn btn-sm btn-warning";
                notifQuickBtn.textContent = "🔔 تفعيل إشعارات المتصفح";
            }
        }

        function fireBrowserNotification(title, body, tag, notifId) {
            const env = getBrowserNotifEnv();
            if (!env.hasApi || !env.secure || env.perm !== "granted") {
                return false;
            }
            const opts = {
                body: body || "",
                tag: tag || ("fishfactory-report-" + Date.now()),
                icon: "/static/img/icon-192.png",
            };
            if ("serviceWorker" in navigator) {
                navigator.serviceWorker.ready.then(function (reg) {
                    if (reg && typeof reg.showNotification === "function") {
                        return reg.showNotification(title, opts);
                    }
                }).catch(function () {});
                return true;
            }
            if (/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || "")) {
                return false;
            }
            try {
                const bn = new window.Notification(title, opts);
                bn.onclick = function () {
                    try { window.focus(); } catch (_e) { /* ignore */ }
                    if (notifId) {
                        openNotificationReportTable(notifId);
                    } else {
                        analyticsSubTab = "reports";
                        focusStation("analytics", "analytics");
                        if (drawerEl) drawerEl.scrollTop = 0;
                    }
                    bn.close();
                };
                return true;
            } catch (err) {
                showToast("تعذر عرض إشعار المتصفح: " + (err && err.message ? err.message : "خطأ غير معروف"), true);
                return false;
            }
        }

        async function activateOrTestNotifications() {
            playNotificationSound();
            const env = getBrowserNotifEnv();
            if (!env.secure || !env.hasApi) {
                const hint = window.location.hostname === "0.0.0.0"
                    ? "أنت تفتح النظام عبر 0.0.0.0، والمتصفح يمنع إشعارات سطح المكتب إلا على localhost أو 127.0.0.1. اضغط (فتح عبر localhost) بالأسفل لتفعيل إشعارات المتصفح فوراً."
                    : "المتصفح يمنع إشعارات سطح المكتب على روابط HTTP الخارجية (يتطلب localhost أو HTTPS). ستصلك التنبيهات والصوت داخل صفحة المصنع.";
                showFloatingNotificationPopup("⚠️ تنبيه تفعيل إشعارات المتصفح", hint, true);
                analyticsSubTab = "reports";
                focusStation("analytics", "analytics");
            if (drawerEl) drawerEl.scrollTop = 0;
                syncQuickNotifButton();
                return;
            }
            if (env.perm === "denied") {
                showFloatingNotificationPopup(
                    "🚫 الإشعارات محظورة في إعدادات المتصفح",
                    "للتفعيل: اضغط على أيقونة القفل/الإعدادات بجانب رابط الموقع في أعلى المتصفح، ثم غيّر (الإشعارات / Notifications) إلى (سماح / Allow) وأعد تحميل الصفحة.",
                    true
                );
                analyticsSubTab = "reports";
                focusStation("analytics", "analytics");
            if (drawerEl) drawerEl.scrollTop = 0;
                syncQuickNotifButton();
                return;
            }
            if (env.perm === "default") {
                try {
                    const resPerm = await window.Notification.requestPermission();
                    syncQuickNotifButton();
                    if (resPerm === "granted") {
                        showToast("تم تفعيل إشعارات المتصفح بنجاح 🔔");
                        fireBrowserNotification("تم تفعيل إشعارات أسماك الدقم الطيبة 🔔", "ستصلك تقارير المصنع المجدولة هنا تلقائياً عند حلول موعدها.", "fishfactory-perm-ok");
                        showFloatingNotificationPopup("✅ تم تفعيل الإشعارات بنجاح 🔔", "تم تشغيل إشعارات المتصفح والصوت والتنبيهات الفورية لمواعيد التقارير.", false);
                    } else if (resPerm === "denied") {
                        showFloatingNotificationPopup("🚫 تم رفض الإشعارات", "لتفعيلها لاحقاً: افتح أيقونة القفل بجانب الرابط واسمح بالإشعارات.", true);
                    } else {
                        showToast("اضغط (سماح / Allow) في نافذة المتصفح لتفعيل الإشعارات.", true);
                    }
                } catch (err) {
                    showToast("تعذر طلب إذن الإشعارات: " + (err && err.message ? err.message : ""), true);
                }
                if (drawerMode === "analytics") renderAnalyticsPanel();
                return;
            }
            const sent = fireBrowserNotification(
                "اختبار إشعارات مصنع ربوع الوطن 🔔",
                "إشعارات المتصفح مفعّلة وتعمل بنجاح.",
                "fishfactory-test-" + Date.now()
            );
            showFloatingNotificationPopup("🔔 إشعارات المتصفح مفعّلة وتعمل بنجاح", "تم إرسال إشعار تجريبي للمتصفح ونظام التشغيل مع التنبيه الصوتي.", false);
            if (sent) showToast("تم إرسال إشعار تجريبي للمتصفح 🔔");
            syncQuickNotifButton();
        }

        function notifyDeliveredReports(list) {
            if (!list || !list.length) return;
            const first = list[0];
            playNotificationSound();
            showToast("🔔 وصل تقرير مجدول: " + first.title);
            list.slice(0, 3).forEach(function (item) {
                showFloatingNotificationPopup("🔔 " + item.title, item.summary_text, false, item.id);
                fireBrowserNotification(item.title, item.summary_text, "fishfactory-rep-" + item.id, item.id);
            });
        }

        function updateUnreadReportsBadge() {
            const cnt = unreadReportsCount();
            if (hudData) hudData.unread_reports_count = cnt;
            if (unreadBadgeEl) {
                unreadBadgeEl.style.display = cnt > 0 ? "inline-flex" : "none";
                unreadBadgeEl.textContent = cnt + " 🔔";
            }
        }

        // 5) OPERATIONS ANALYTICS (DAY/MONTH/YEAR) & FUTURE SCHEDULED REPORTS DESK (6th Department!)
        function renderAnalyticsPanel() {
            const unreadCnt = unreadReportsCount();
            insTitle.textContent = "6. مكتب الإحصاء والتقارير والإبلاغات";
            insBadge.textContent = unreadCnt > 0 ? (unreadCnt + " إشعار جديد 🔔") : "إحصاء وتقارير";
            insBadge.className = "badge " + (unreadCnt > 0 ? "badge-danger" : "badge-primary");

            insSummary.innerHTML =
                '<div style="display:flex;gap:0.35rem;margin-bottom:0.55rem;flex-wrap:wrap;">' +
                    '<button type="button" id="f3d-ana-tab-stats" class="btn btn-sm ' + (analyticsSubTab === "stats" ? "btn-primary" : "btn-secondary") + '" style="flex:1;">📊 البيانات</button>' +
                    '<button type="button" id="f3d-ana-tab-products" class="btn btn-sm ' + (analyticsSubTab === "products" ? "btn-primary" : "btn-secondary") + '" style="flex:1;">📦 المنتجات والدول</button>' +
                    '<button type="button" id="f3d-ana-tab-reports" class="btn btn-sm ' + (analyticsSubTab === "reports" ? "btn-primary" : "btn-secondary") + '" style="flex:1;">🔔 التقارير' + (unreadCnt > 0 ? (' (' + unreadCnt + ')') : '') + '</button>' +
                    '<a href="/export/xlsx/products_report/" class="btn btn-sm btn-teal">📥 XLSX</a>' +
                    '<a href="/export/pdf/products_report/" class="btn btn-sm btn-danger">📄 PDF</a>' +
                    '<a href="/export/xlsx/reports/" class="btn btn-sm btn-secondary">📥 تقارير XLSX</a>' +
                '</div>' +
                '<div id="f3d-ana-top-card"></div>';

            const topCardEl = document.getElementById("f3d-ana-top-card");
            const tabStatsBtn = document.getElementById("f3d-ana-tab-stats");
            const tabProdBtn = document.getElementById("f3d-ana-tab-products");
            const tabRepBtn = document.getElementById("f3d-ana-tab-reports");
            if (tabStatsBtn) tabStatsBtn.addEventListener("click", function () { analyticsSubTab = "stats"; renderAnalyticsPanel(); });
            if (tabProdBtn) tabProdBtn.addEventListener("click", function () { analyticsSubTab = "products"; renderAnalyticsPanel(); });
            if (tabRepBtn) tabRepBtn.addEventListener("click", function () { analyticsSubTab = "reports"; renderAnalyticsPanel(); });

            async function loadPeriodStats(mode, customDateStr) {
                analyticsPeriodMode = mode;
                analyticsCustomDate = customDateStr || "";
                if (!analyticsCustomDate && periodStats[mode]) {
                    analyticsActiveStats = periodStats[mode];
                    renderAnalyticsPanel();
                    return;
                }
                try {
                    const url = cfg.analyticsPeriodUrl + "?mode=" + encodeURIComponent(mode) + (analyticsCustomDate ? ("&date=" + encodeURIComponent(analyticsCustomDate)) : "");
                    const resp = await fetch(url);
                    const data = await resp.json();
                    if (data.ok && data.stats) {
                        analyticsActiveStats = data.stats;
                        renderAnalyticsPanel();
                    }
                } catch (err) {
                    showToast("تعذر تحميل بيانات الفترة المطلوبة.", true);
                }
            }

            if (analyticsSubTab === "stats" || analyticsSubTab === "products") {
                const stats = analyticsActiveStats || periodStats[analyticsPeriodMode] || periodStats.day || {};
                const baseCur = stats.base_currency_code ? (" " + stats.base_currency_code) : "";
                const curListHtml = (stats.approved_by_currency && stats.approved_by_currency.length)
                    ? stats.approved_by_currency.map(function (c) {
                        return '<div style="font-size:0.75rem;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;padding:0.28rem 0.45rem;margin-top:0.25rem;">' +
                            '<strong>' + esc(c.currency_code) + ' (' + c.count + '):</strong> إجمالي ' + esc(c.total_amount) + ' &bull; مسدد <span style="color:#047857;">' + esc(c.total_paid) + '</span> &bull; متبقي <span style="color:#dc2626;">' + esc(c.total_remaining) + '</span>' +
                        '</div>';
                    }).join("")
                    : "";

                if (topCardEl) {
                    topCardEl.innerHTML =
                        '<div class="f3d-op-section" style="margin-bottom:0;">' +
                            '<div class="f3d-op-section-title"><span>النطاق الزمني: ' + esc(stats.period_label || "") + '</span></div>' +
                            '<div style="display:flex;gap:0.3rem;margin-bottom:0.45rem;flex-wrap:wrap;">' +
                                '<button type="button" class="btn btn-sm f3d-ana-pm ' + (analyticsPeriodMode === "day" ? "btn-primary" : "btn-secondary") + '" data-mode="day" style="flex:1;">يوم</button>' +
                                '<button type="button" class="btn btn-sm f3d-ana-pm ' + (analyticsPeriodMode === "month" ? "btn-primary" : "btn-secondary") + '" data-mode="month" style="flex:1;">شهر</button>' +
                                '<button type="button" class="btn btn-sm f3d-ana-pm ' + (analyticsPeriodMode === "year" ? "btn-primary" : "btn-secondary") + '" data-mode="year" style="flex:1;">سنة</button>' +
                                '<button type="button" class="btn btn-sm f3d-ana-pm ' + (analyticsPeriodMode === "all" ? "btn-primary" : "btn-secondary") + '" data-mode="all" style="flex:1;">الكل</button>' +
                            '</div>' +
                            '<div style="display:flex;gap:0.35rem;align-items:center;">' +
                                '<input type="date" id="f3d-ana-date-inp" class="form-control" value="' + esc(analyticsCustomDate || stats.ref_date || "") + '" style="flex:1;padding:0.25rem 0.45rem;font-size:0.8rem;">' +
                                '<button type="button" id="f3d-ana-apply-date" class="btn btn-sm btn-teal">عرض تاريخ</button>' +
                            '</div>' +
                        '</div>';
                }

                if (analyticsSubTab === "products") {
                    const pr = stats.products_report || {};
                    const prodRows = pr.product_rows || [];
                    const countryRows = pr.country_rows || [];
                    const speciesRows = pr.species_receiving_rows || [];
                    const fullUrl = (cfg.productsReportUrl || "/reports/products/") + "?mode=" + encodeURIComponent(analyticsPeriodMode || "all") + (analyticsCustomDate ? ("&date=" + encodeURIComponent(analyticsCustomDate)) : "");

                    const countriesHtml = countryRows.length
                        ? countryRows.map(function (cr, idx) {
                            return '<div class="f3d-list-card" style="padding:0.42rem 0.55rem;border-color:' + (idx === 0 ? "#f59e0b" : "#e2e8f0") + ';background:' + (idx === 0 ? "#fffbeb" : "#ffffff") + ';">' +
                                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.3rem;">' +
                                    '<strong style="font-size:0.8rem;">#' + (idx + 1) + ' 🌍 ' + esc(cr.country) + '</strong>' +
                                    '<span class="badge ' + (idx === 0 ? "badge-warning" : "badge-primary") + '" style="font-size:0.68rem;">' + esc(cr.share_pct) + '% من الاستهلاك</span>' +
                                '</div>' +
                                '<div style="font-size:0.74rem;color:#475569;margin-top:0.2rem;">' +
                                    'الكمية: <strong>' + esc(cr.total_qty_kg) + ' كجم</strong> &bull; القيمة: <strong>' + esc(cr.total_base_amount) + esc(baseCur) + '</strong><br>' +
                                    'الأكثر استهلاكاً: <strong>' + esc(cr.top_product_label) + '</strong> (' + esc(cr.top_product_kg) + ' كجم)' +
                                '</div>' +
                            '</div>';
                        }).join("")
                        : '<p class="muted" style="font-size:0.8rem;">لا توجد مبيعات معتمدة في هذه الفترة لتحديد الدول.</p>';

                    const productsHtml = prodRows.length
                        ? prodRows.map(function (p) {
                            return '<div class="f3d-list-card" style="padding:0.45rem 0.55rem;background:#ffffff;">' +
                                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.3rem;flex-wrap:wrap;">' +
                                    '<strong style="font-size:0.8rem;">' + esc(p.product_label) + '</strong>' +
                                    (p.top_country && p.top_country !== "—"
                                        ? '<span class="badge badge-warning" style="font-size:0.68rem;">🌍 ' + esc(p.top_country) + ' (' + esc(p.top_country_pct) + '%)</span>'
                                        : '<span class="badge badge-secondary" style="font-size:0.68rem;">بدون مبيعات</span>') +
                                '</div>' +
                                '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:0.25rem;margin-top:0.3rem;font-size:0.73rem;background:#f8fafc;border-radius:6px;padding:0.28rem 0.4rem;">' +
                                    '<div>مستلم النوع:<br><strong>' + esc(p.species_received_kg) + ' كجم</strong></div>' +
                                    '<div>الإنتاج / المتاح:<br><strong>' + esc(p.produced_kg) + ' / ' + esc(p.on_hand_kg) + '</strong></div>' +
                                    '<div>المبيعات:<br><strong style="color:#1d4ed8;">' + esc(p.sold_qty_kg) + ' كجم</strong></div>' +
                                '</div>' +
                                '<div style="font-size:0.72rem;color:#475569;margin-top:0.2rem;">' +
                                    'قيمة المبيعات: <strong>' + esc(p.sold_base_amount) + esc(baseCur) + '</strong> &bull; المنصرف: <strong>' + esc(p.dispatched_kg) + ' كجم</strong>' +
                                    (p.top_country && p.top_country !== "—" ? ('<br>الدولة الأكثر استهلاكاً: <strong>' + esc(p.top_country) + '</strong> (' + esc(p.top_country_kg) + ' كجم)') : '') +
                                '</div>' +
                            '</div>';
                        }).join("")
                        : '<p class="muted" style="font-size:0.8rem;">لا توجد منتجات مسجلة بعد.</p>';

                    const spHtml = speciesRows.length
                        ? '<div class="table-wrap"><table class="data-table" style="font-size:0.73rem;"><thead><tr><th>النوع</th><th>المستلم</th><th>المقبول</th><th>الهالك</th></tr></thead><tbody>' +
                            speciesRows.map(function (sr) {
                                return '<tr><td><strong>' + esc(sr.species_name) + '</strong></td><td class="mono">' + esc(sr.received_kg) + '</td><td class="mono" style="color:#047857;">' + esc(sr.accepted_kg) + '</td><td class="mono" style="color:#dc2626;">' + esc(sr.waste_kg) + '</td></tr>';
                            }).join("") +
                          '</tbody></table></div>'
                        : '<p class="muted" style="font-size:0.8rem;">لا توجد كميات مستلمة في هذه الفترة.</p>';

                    insTree.innerHTML =
                        '<div class="f3d-op-section" style="border-color:#d97706;background:linear-gradient(135deg,#fffbeb,#ffffff);">' +
                            '<div class="f3d-op-section-title"><span>ملخص المنتجات والاستهلاك</span><a href="' + esc(fullUrl) + '" class="btn btn-sm btn-teal" style="font-size:0.72rem;">🖨️ تقرير جدولي كامل</a></div>' +
                            '<div class="f3d-kpi-grid">' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">المنتج الأكثر مبيعاً</div><div class="f3d-kpi-val" style="font-size:0.82rem;">' + esc(pr.top_product_label || "—") + '</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">الدولة الأكثر استهلاكاً</div><div class="f3d-kpi-val" style="font-size:0.88rem;color:#b45309;">🌍 ' + esc(pr.top_country_name || "—") + ' (' + esc(pr.top_country_share_pct || 0) + '%)</div></div>' +
                            '</div>' +
                        '</div>' +
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>🌍 ترتيب الدول الأكثر استهلاكاً</span><span class="badge badge-warning">' + countryRows.length + '</span></div>' +
                            countriesHtml +
                        '</div>' +
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>📦 تقرير كل المنتجات</span><span class="badge badge-primary">' + prodRows.length + '</span></div>' +
                            productsHtml +
                        '</div>' +
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>🚚 المستلم والمقبول لكل نوع سمك</span></div>' +
                            spHtml +
                        '</div>';
                } else {
                    const rcvTotKg = parseFloat(stats.received_kg || "0") || 0;
                    const accTotKg = parseFloat(stats.accepted_kg || "0") || 0;
                    const qcPct = rcvTotKg > 0 ? Math.round((accTotKg / rcvTotKg) * 100) : 0;
                    const sTot = parseFloat(stats.sales_base_total || "0") || 0;
                    const sPaid = parseFloat(stats.sales_base_paid || "0") || 0;
                    const collPct = sTot > 0 ? Math.round((sPaid / sTot) * 100) : 0;
                    const pIn = parseFloat(stats.production_input_kg || "0") || 0;
                    const pOut = parseFloat(stats.production_output_kg || "0") || 0;
                    const prodPct = pIn > 0 ? Math.min(100, Math.round((pOut / pIn) * 100)) : 0;
                    const frUsed = parseFloat(stats.freezer_used_kg || "0") || 0;
                    const frFree = parseFloat(stats.freezer_free_kg || "0") || 0;
                    const frPct = (frUsed + frFree) > 0 ? Math.round((frUsed / (frUsed + frFree)) * 100) : 0;

                    const anaGaugeHtml = window.DuqmCharts ? window.DuqmCharts.renderRadialGaugeGrid({
                        cards: [
                            { title: "نسبة قبول الجودة", percent: qcPct, centerText: qcPct + "%", subtitle: fmtNum(stats.accepted_kg || "0") + " كجم مقبول", color: "#2563eb" },
                            { title: "نسبة التحصيل المالي", percent: collPct, centerText: collPct + "%", subtitle: fmtNum(stats.sales_base_paid || "0") + esc(baseCur) + " محصّل", color: "#10b981" },
                            { title: "كفاءة الإنتاج", percent: prodPct, centerText: prodPct + "%", subtitle: fmtNum(stats.production_output_kg || "0") + " كجم منتج", color: "#f43f5e" },
                            { title: "إشغال الفريزرات", percent: frPct, centerText: frPct + "%", subtitle: fmtNum(stats.freezer_used_kg || "0") + " كجم مخزن", color: "#8b5cf6" }
                        ]
                    }) : "";

                    insTree.innerHTML =
                        anaGaugeHtml +
                        '<div class="duqm-charts-2col">' +
                            (window.DuqmCharts ? window.DuqmCharts.renderGroupedColumns({
                                title: "حركة الكميات بالمصنع (يوم / شهر / سنة)",
                                subtitle: stats.period_label || "",
                                yTitle: "الكمية (كجم)",
                                categories: ["اليوم", "الشهر", "السنة"],
                                series: [
                                    {
                                        name: "الاستلام",
                                        color: "#fb923c",
                                        data: [
                                            parseFloat((periodStats.day && periodStats.day.received_kg) || "0") || 0,
                                            parseFloat((periodStats.month && periodStats.month.received_kg) || "0") || 0,
                                            parseFloat((periodStats.year && periodStats.year.received_kg) || "0") || 0
                                        ]
                                    },
                                    {
                                        name: "الإنتاج",
                                        color: "#0f766e",
                                        data: [
                                            parseFloat((periodStats.day && periodStats.day.production_output_kg) || "0") || 0,
                                            parseFloat((periodStats.month && periodStats.month.production_output_kg) || "0") || 0,
                                            parseFloat((periodStats.year && periodStats.year.production_output_kg) || "0") || 0
                                        ]
                                    },
                                    {
                                        name: "المبيعات",
                                        color: "#54a8e8",
                                        data: [
                                            parseFloat((periodStats.day && periodStats.day.sales_qty_kg) || "0") || 0,
                                            parseFloat((periodStats.month && periodStats.month.sales_qty_kg) || "0") || 0,
                                            parseFloat((periodStats.year && periodStats.year.sales_qty_kg) || "0") || 0
                                        ]
                                    }
                                ]
                            }) : "") +
                            (window.DuqmCharts ? window.DuqmCharts.renderPieOrDonut({
                                title: "نسبة التحصيل والآجل والمخزون",
                                subtitle: "توزيع المبيعات المعتمدة",
                                isDonut: false,
                                slices: [
                                    { label: "المحصّل", value: parseFloat(stats.sales_base_paid || "0") || 0, color: "#0f766e" },
                                    { label: "المتبقي (آجل)", value: parseFloat(stats.sales_base_remaining || "0") || 0, color: "#f43f5e" }
                                ]
                            }) : "") +
                        '</div>' +
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>الاستلام والجودة (' + esc(stats.period_label || "") + ')</span><span class="badge badge-warning">' + (stats.receiving_total || 0) + ' دفعة</span></div>' +
                            '<div class="f3d-kpi-grid">' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">قيد الفحص / مكتملة</div><div class="f3d-kpi-val">' + (stats.receiving_active || 0) + ' / ' + (stats.receiving_completed || 0) + '</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">المستلم الكلي</div><div class="f3d-kpi-val">' + esc(stats.received_kg || "0.000") + ' كجم</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">المقبول للإنتاج</div><div class="f3d-kpi-val" style="color:#047857;">' + esc(stats.accepted_kg || "0.000") + ' كجم</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">المرفوض + الهالك</div><div class="f3d-kpi-val" style="color:#b45309;">' + esc(stats.rejected_kg || "0") + ' / ' + esc(stats.receiving_waste_kg || "0") + '</div></div>' +
                            '</div>' +
                        '</div>' +
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>الإنتاج والتعبئة</span><span class="badge badge-primary">' + (stats.production_total || 0) + ' دفعة</span></div>' +
                            '<div class="f3d-kpi-grid">' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">نشطة / مكتملة / ملغاة</div><div class="f3d-kpi-val">' + (stats.production_active || 0) + ' / ' + (stats.production_completed || 0) + ' / ' + (stats.production_cancelled || 0) + '</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">الصناديق المنتجة</div><div class="f3d-kpi-val">' + (stats.boxes_produced || 0) + ' صندوق</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">المدخل / المنتج</div><div class="f3d-kpi-val">' + esc(stats.production_input_kg || "0") + ' / ' + esc(stats.production_output_kg || "0") + '</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">هالك الإنتاج</div><div class="f3d-kpi-val" style="color:#dc2626;">' + esc(stats.production_waste_kg || "0.000") + ' كجم</div></div>' +
                            '</div>' +
                        '</div>' +
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>المبيعات والتحصيل</span><span class="badge badge-success">' + (stats.invoices_approved || 0) + ' معتمدة</span></div>' +
                            '<div class="f3d-kpi-grid">' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">مدفوعة بالكامل / آجل</div><div class="f3d-kpi-val">' + (stats.invoices_paid_count || 0) + ' / ' + (stats.invoices_credit_count || 0) + '</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">المباع / المنصرف (كجم)</div><div class="f3d-kpi-val">' + esc(stats.sales_qty_kg || "0") + ' / ' + esc(stats.net_dispatched_kg || "0") + '</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">إجمالي المبيعات (أساسي)</div><div class="f3d-kpi-val">' + esc(stats.sales_base_total || "0.000") + esc(baseCur) + '</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">المسدد / المتبقي (أساسي)</div><div class="f3d-kpi-val"><span style="color:#047857;">' + esc(stats.sales_base_paid || "0") + '</span> / <span style="color:#dc2626;">' + esc(stats.sales_base_remaining || "0") + '</span></div></div>' +
                            '</div>' +
                            curListHtml +
                        '</div>' +
                        '<div class="f3d-op-section">' +
                            '<div class="f3d-op-section-title"><span>رصيد الفريزرات اللحظي الآن</span><span class="badge badge-info">' + (stats.lots_available || 0) + ' بالتة متاح</span></div>' +
                            '<div class="f3d-kpi-grid">' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">المخزون الفعلي</div><div class="f3d-kpi-val">' + esc(stats.freezer_used_kg || "0.000") + ' كجم</div></div>' +
                                '<div class="f3d-kpi-tile"><div class="detail-label">المحجوز / الحر</div><div class="f3d-kpi-val" style="color:#b45309;">' + esc(stats.freezer_reserved_kg || "0") + ' / ' + esc(stats.freezer_free_kg || "0") + '</div></div>' +
                            '</div>' +
                            '<button type="button" id="f3d-open-acc-office-btn" class="btn btn-primary btn-sm" style="width:100%;margin-top:0.55rem;">📒 فتح مكتب الفواتير والحسابات التفصيلي &larr;</button>' +
                        '</div>';
                }

                insSummary.querySelectorAll(".f3d-ana-pm").forEach(function (b) {
                    b.addEventListener("click", function () {
                        loadPeriodStats(b.getAttribute("data-mode"), analyticsCustomDate);
                    });
                });
                const applyDateBtn = document.getElementById("f3d-ana-apply-date");
                const dateInp = document.getElementById("f3d-ana-date-inp");
                if (applyDateBtn && dateInp) {
                    applyDateBtn.addEventListener("click", function () {
                        loadPeriodStats(analyticsPeriodMode === "all" ? "day" : analyticsPeriodMode, dateInp.value);
                    });
                }
                const openAccBtn = document.getElementById("f3d-open-acc-office-btn");
                if (openAccBtn) {
                    openAccBtn.addEventListener("click", function () { focusStation("accounts", "accounts"); });
                }
            } else {
                const defaultNextRun = nowInputMinutes(5);
                const userCheckboxesHtml =
                    '<label style="display:inline-flex;align-items:center;gap:0.25rem;padding:0.2rem 0.45rem;border:1px solid #0f766e;border-radius:6px;background:#f0fdfa;font-size:0.75rem;cursor:pointer;">' +
                        '<input type="checkbox" id="f3d-rep-users-all" checked> <strong>كل المستخدمين</strong>' +
                    '</label>' +
                    activeUsers.map(function (u) {
                        const isMe = cfg.currentUserId && Number(u.id) === Number(cfg.currentUserId);
                        return '<label style="display:inline-flex;align-items:center;gap:0.25rem;padding:0.2rem 0.45rem;border:1px solid #cbd5e1;border-radius:6px;background:#ffffff;font-size:0.75rem;cursor:pointer;">' +
                            '<input type="checkbox" class="f3d-rep-target-cb" name="target_users" value="' + u.id + '"> ' +
                            '<span>' + esc(u.label) + (isMe ? " (حسابي)" : "") + '</span>' +
                        '</label>';
                    }).join("");

                if (topCardEl) {
                    topCardEl.innerHTML =
                        '<div class="f3d-op-section" style="margin-bottom:0;border-color:#7c3aed;background:#faf5ff;">' +
                            '<div class="f3d-op-section-title"><span>جدولة تقرير / إبلاغ مستقبلي جديد</span><span class="badge badge-primary">' + scheduledReports.length + ' مجدول</span></div>' +
                            '<div id="f3d-report-create-err" class="f3d-error-box" style="display:none;"></div>' +
                            '<form id="f3d-report-create-form" class="form-grid" style="gap:0.4rem;">' +
                                '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">عنوان التقرير / الإشعار</label><input type="text" name="title" class="form-control" required placeholder="مثال: تقرير المبيعات والآجل اليومي"></div>' +
                                '<div class="form-group"><label class="form-label">النطاق / الدورية</label><select name="report_scope" class="form-select"><option value="DAILY">يومي</option><option value="MONTHLY">شهري</option><option value="YEARLY">سنوي</option><option value="ONE_TIME">موعد مستقبلي (مرة واحدة)</option></select></div>' +
                                '<div class="form-group"><label class="form-label">البيانات المطلوبة</label><select name="report_category" class="form-select"><option value="ALL">كل الأقسام</option><option value="SALES_ACCOUNTS">المبيعات والآجل</option><option value="PRODUCTION">الإنتاج والتعبئة</option><option value="RECEIVING">الاستلام والجودة</option><option value="INVENTORY">الثلاجات والمخزون</option></select></div>' +
                                '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">يُعرض لحساب مين من المستخدمين؟</label><div style="display:flex;gap:0.35rem;flex-wrap:wrap;">' + userCheckboxesHtml + '</div></div>' +
                                '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">تاريخ ووقت الإشعار المستقبلي (بتوقيت جهازك)</label><input type="datetime-local" id="f3d-rep-next-run-inp" name="next_run_at" class="form-control" required value="' + esc(defaultNextRun) + '"></div>' +
                                '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-primary btn-sm" style="width:100%;">حفظ التقرير وتفعيل الإشعار المستقبلي 🔔</button></div>' +
                            '</form>' +
                        '</div>';
                }

                function buildReportTableHtml(n) {
                    const p = n.payload_json || {};
                    const cat = p.category || "ALL";
                    const dt = p.detail_tables || {};
                    const baseCur = p.base_currency_code ? (" " + p.base_currency_code) : "";
                    const kpiRows = [];
                    if (cat === "ALL" || cat === "RECEIVING") {
                        kpiRows.push('<tr><td><strong>الاستلام والجودة</strong></td><td>' + (p.receiving_total || 0) + ' دفعة (' + (p.receiving_completed || 0) + ' مكتملة)</td><td>مستلم ' + esc(p.received_kg || "0") + ' كجم &bull; مقبول ' + esc(p.accepted_kg || "0") + ' كجم</td></tr>');
                    }
                    if (cat === "ALL" || cat === "PRODUCTION") {
                        kpiRows.push('<tr><td><strong>الإنتاج والتعبئة</strong></td><td>' + (p.production_total || 0) + ' دفعة (' + (p.boxes_produced || 0) + ' صندوق)</td><td>مدخل ' + esc(p.production_input_kg || "0") + ' &bull; منتج ' + esc(p.production_output_kg || "0") + ' كجم</td></tr>');
                    }
                    if (cat === "ALL" || cat === "INVENTORY") {
                        kpiRows.push('<tr><td><strong>الفريزرات والمخزون</strong></td><td>' + (p.lots_available || 0) + ' بالتة متاح</td><td>رصيد ' + esc(p.freezer_used_kg || "0") + ' &bull; محجوز ' + esc(p.freezer_reserved_kg || "0") + ' &bull; حر ' + esc(p.freezer_free_kg || "0") + ' كجم</td></tr>');
                    }
                    if (cat === "ALL" || cat === "SALES_ACCOUNTS") {
                        kpiRows.push('<tr><td><strong>المبيعات والحسابات</strong></td><td>' + (p.invoices_approved || 0) + ' فاتورة (مدفوعة ' + (p.invoices_paid_count || 0) + ' / آجل ' + (p.invoices_credit_count || 0) + ')</td><td>إجمالي ' + esc(p.sales_base_total || "0") + esc(baseCur) + ' &bull; باقي <strong style="color:#dc2626;">' + esc(p.sales_base_remaining || "0") + esc(baseCur) + '</strong></td></tr>');
                    }

                    const curRowsHtml = (p.approved_by_currency && p.approved_by_currency.length)
                        ? ('<div style="margin-top:0.55rem;"><strong style="font-size:0.78rem;">💱 ملخص المبيعات بالعملات:</strong>' +
                            '<div class="table-wrap" style="margin-top:0.25rem;"><table class="data-table" style="font-size:0.74rem;"><thead><tr><th>العملة</th><th>فواتير</th><th>الإجمالي</th><th>المسدد</th><th>المتبقي</th></tr></thead><tbody>' +
                            p.approved_by_currency.map(function (c) {
                                return '<tr><td class="mono"><strong>' + esc(c.currency_code) + '</strong></td><td class="mono">' + c.count + '</td><td class="mono">' + esc(c.total_amount) + '</td><td class="mono" style="color:#047857;">' + esc(c.total_paid) + '</td><td class="mono" style="color:#dc2626;">' + esc(c.total_remaining) + '</td></tr>';
                            }).join("") +
                            '</tbody></table></div></div>')
                        : '';

                    const invRowsHtml = (dt.invoice_rows && dt.invoice_rows.length)
                        ? ('<div style="margin-top:0.55rem;"><strong style="font-size:0.78rem;">🧾 جدول الفواتير (' + dt.invoice_rows.length + '):</strong>' +
                            '<div class="table-wrap" style="margin-top:0.25rem;"><table class="data-table" style="font-size:0.72rem;"><thead><tr><th>الفاتورة</th><th>العميل</th><th>العملة</th><th>الإجمالي</th><th>المسدد</th><th>المتبقي</th><th>النوع</th></tr></thead><tbody>' +
                            dt.invoice_rows.map(function (r) {
                                return '<tr><td class="mono">' + esc(r.invoice_number) + '</td><td>' + esc(r.customer_name) + '</td><td class="mono">' + esc(r.currency_code) + '</td><td class="mono">' + esc(r.total_amount) + '</td><td class="mono" style="color:#047857;">' + esc(r.paid_amount) + '</td><td class="mono" style="color:#dc2626;">' + esc(r.remaining_amount) + '</td><td>' + esc(r.payment_type_label) + '</td></tr>';
                            }).join("") +
                            '</tbody></table></div></div>')
                        : '';

                    const freezerRowsHtml = (dt.freezer_rows && dt.freezer_rows.length)
                        ? ('<div style="margin-top:0.55rem;"><strong style="font-size:0.78rem;">❄️ جدول الفريزرات:</strong>' +
                            '<div class="table-wrap" style="margin-top:0.25rem;"><table class="data-table" style="font-size:0.72rem;"><thead><tr><th>الثلاجة</th><th>الرصيد (كجم)</th><th>محجوز</th><th>حر</th><th>الامتلاء</th></tr></thead><tbody>' +
                            dt.freezer_rows.map(function (f) {
                                return '<tr><td>' + esc(f.name) + '</td><td class="mono">' + esc(f.used_kg) + '</td><td class="mono">' + esc(f.reserved_kg) + '</td><td class="mono">' + esc(f.free_kg) + '</td><td class="mono">' + esc(f.percent) + '%</td></tr>';
                            }).join("") +
                            '</tbody></table></div></div>')
                        : '';

                    const prodRowsHtml = (dt.production_rows && dt.production_rows.length)
                        ? ('<div style="margin-top:0.55rem;"><strong style="font-size:0.78rem;">🏭 جدول الإنتاج (' + dt.production_rows.length + '):</strong>' +
                            '<div class="table-wrap" style="margin-top:0.25rem;"><table class="data-table" style="font-size:0.72rem;"><thead><tr><th>الدفعة</th><th>مدخل (كجم)</th><th>منتج (كجم)</th><th>هالك</th><th>الحالة</th></tr></thead><tbody>' +
                            dt.production_rows.map(function (pb) {
                                return '<tr><td class="mono">' + esc(pb.batch_code) + '</td><td class="mono">' + esc(pb.input_kg) + '</td><td class="mono">' + esc(pb.output_kg) + '</td><td class="mono">' + esc(pb.waste_kg) + '</td><td>' + esc(pb.status_label) + '</td></tr>';
                            }).join("") +
                            '</tbody></table></div></div>')
                        : '';

                    const rcvRowsHtml = (dt.receiving_rows && dt.receiving_rows.length)
                        ? ('<div style="margin-top:0.55rem;"><strong style="font-size:0.78rem;">🚚 جدول الاستلام والجودة (' + dt.receiving_rows.length + '):</strong>' +
                            '<div class="table-wrap" style="margin-top:0.25rem;"><table class="data-table" style="font-size:0.72rem;"><thead><tr><th>الكود</th><th>المورّد</th><th>مستلم</th><th>مقبول</th><th>الحالة</th></tr></thead><tbody>' +
                            dt.receiving_rows.map(function (rb) {
                                return '<tr><td class="mono">' + esc(rb.batch_code) + '</td><td>' + esc(rb.supplier_name) + '</td><td class="mono">' + esc(rb.received_kg) + '</td><td class="mono" style="color:#047857;">' + esc(rb.accepted_kg) + '</td><td>' + esc(rb.status_label) + '</td></tr>';
                            }).join("") +
                            '</tbody></table></div></div>')
                        : '';

                    const countryRowsHtml = (dt.country_rows && dt.country_rows.length)
                        ? ('<div style="margin-top:0.55rem;"><strong style="font-size:0.78rem;">🌍 الدول الأكثر استهلاكاً:</strong>' +
                            '<div class="table-wrap" style="margin-top:0.25rem;"><table class="data-table" style="font-size:0.72rem;"><thead><tr><th>الدولة</th><th>الكمية</th><th>النسبة</th><th>الأكثر طلباً</th></tr></thead><tbody>' +
                            dt.country_rows.map(function (c) {
                                return '<tr><td><strong>' + esc(c.country) + '</strong></td><td class="mono">' + esc(c.total_qty_kg) + '</td><td class="mono">' + esc(c.share_pct) + '%</td><td>' + esc(c.top_product_label) + '</td></tr>';
                            }).join("") +
                            '</tbody></table></div></div>')
                        : '';

                    const prodSummaryRowsHtml = (dt.product_rows && dt.product_rows.length)
                        ? ('<div style="margin-top:0.55rem;"><strong style="font-size:0.78rem;">📦 تقرير المنتجات (' + dt.product_rows.length + '):</strong>' +
                            '<div class="table-wrap" style="margin-top:0.25rem;"><table class="data-table" style="font-size:0.72rem;"><thead><tr><th>المنتج</th><th>مستلم</th><th>إنتاج</th><th>مبيعات</th><th>أكثر دولة</th></tr></thead><tbody>' +
                            dt.product_rows.map(function (p) {
                                return '<tr><td>' + esc(p.product_label) + '</td><td class="mono">' + esc(p.species_received_kg) + '</td><td class="mono">' + esc(p.produced_kg) + '</td><td class="mono">' + esc(p.sold_qty_kg) + '</td><td>' + esc(p.top_country || "—") + '</td></tr>';
                            }).join("") +
                            '</tbody></table></div></div>')
                        : '';

                    return '<div class="f3d-op-section" style="border-color:#0f766e;background:#ffffff;">' +
                        '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.35rem;flex-wrap:wrap;margin-bottom:0.45rem;">' +
                            '<button type="button" id="f3d-notif-back-list" class="btn btn-sm btn-secondary">&rarr; صندوق الإشعارات</button>' +
                            '<a href="' + esc(n.detail_url || "#") + '" class="btn btn-sm btn-teal">🖨️ فتح الجدول الكامل / طباعة</a>' +
                        '</div>' +
                        '<div style="font-size:0.86rem;font-weight:800;color:#0f172a;">' + esc(n.title) + '</div>' +
                        '<div class="muted" style="font-size:0.74rem;margin:0.15rem 0 0.45rem;">' +
                            'صدر: ' + esc(n.triggered_at) +
                            (p.period_label ? (' &bull; النطاق: ' + esc(p.period_label)) : '') +
                            ' &bull; يُعرض لـ: <strong>' + esc(n.target_summary || "جميع المستخدمين") + '</strong>' +
                        '</div>' +
                        '<div class="table-wrap"><table class="data-table" style="font-size:0.75rem;">' +
                            '<thead><tr><th>القسم</th><th>العدد / الرصيد</th><th>التفاصيل</th></tr></thead>' +
                            '<tbody>' + (kpiRows.join("") || '<tr><td colspan="3">' + esc(n.summary_text) + '</td></tr>') + '</tbody>' +
                        '</table></div>' +
                        curRowsHtml + countryRowsHtml + prodSummaryRowsHtml + invRowsHtml + freezerRowsHtml + prodRowsHtml + rcvRowsHtml +
                    '</div>';
                }

                const selectedNotif = selectedReportNotificationId
                    ? reportNotifications.find(function (x) { return Number(x.id) === Number(selectedReportNotificationId); })
                    : null;
                if (topCardEl) {
                    topCardEl.style.display = selectedNotif ? "none" : "";
                }

                const env = getBrowserNotifEnv();
                syncQuickNotifButton();
                let browserNotifBanner = "";
                if (!env.secure || !env.hasApi) {
                    const switchHtml = window.location.hostname === "0.0.0.0"
                        ? (' <a href="' + esc(window.location.protocol + "//localhost" + (window.location.port ? (":" + window.location.port) : "") + window.location.pathname) + '" class="btn btn-sm btn-primary" style="margin-top:0.35rem;">الانتقال إلى localhost لتفعيل إشعارات المتصفح ↗</a>')
                        : "";
                    browserNotifBanner =
                        '<div class="f3d-warn-box" style="margin-bottom:0.45rem;font-size:0.75rem;">' +
                            '⚠️ <strong>إشعارات المتصفح متوقفة على هذا الرابط (' + esc(window.location.hostname) + '):</strong> المتصفح يشترط فتح النظام عبر <code>localhost</code> أو <code>127.0.0.1</code> أو <code>HTTPS</code> لإظهار إشعارات سطح المكتب. التنبيهات المنبثقة والصوت داخل النظام تعمل دائماً.' +
                            switchHtml +
                        '</div>';
                } else if (env.perm === "denied") {
                    browserNotifBanner =
                        '<div class="f3d-warn-box" style="margin-bottom:0.45rem;font-size:0.75rem;">' +
                            '🚫 <strong>إشعارات المتصفح محظورة لهذا الموقع:</strong> اضغط على أيقونة القفل/الإعدادات بجانب شريط عنوان المتصفح ثم غيّر <strong>الإشعارات (Notifications)</strong> إلى <strong>سماح (Allow)</strong> وأعد تحميل الصفحة.' +
                        '</div>';
                } else if (env.perm === "default") {
                    browserNotifBanner =
                        '<div style="display:flex;align-items:center;justify-content:space-between;gap:0.4rem;flex-wrap:wrap;padding:0.45rem 0.55rem;margin-bottom:0.45rem;border:1px solid #f59e0b;border-radius:8px;background:#fffbeb;font-size:0.76rem;">' +
                            '<span>🔔 إشعارات سطح المكتب لم تُفعّل بعد — اضغط الزر للسماح بها فوراً.</span>' +
                            '<button type="button" id="f3d-enable-browser-notif" class="btn btn-sm btn-primary">تفعيل إشعارات المتصفح 🔔</button>' +
                        '</div>';
                } else {
                    browserNotifBanner =
                        '<div style="display:flex;align-items:center;justify-content:space-between;gap:0.4rem;flex-wrap:wrap;padding:0.4rem 0.55rem;margin-bottom:0.45rem;border:1px solid #86efac;border-radius:8px;background:#f0fdf4;font-size:0.75rem;">' +
                            '<span style="color:#166534;font-weight:700;">✅ إشعارات المتصفح مفعّلة</span>' +
                            '<button type="button" id="f3d-test-browser-notif" class="btn btn-sm btn-secondary">تجربة إشعار المتصفح 🔔</button>' +
                        '</div>';
                }

                const notifHeaderActions =
                    browserNotifBanner +
                    (unreadCnt > 0
                        ? '<div style="display:flex;gap:0.35rem;flex-wrap:wrap;margin-bottom:0.45rem;"><button type="button" id="f3d-mark-all-read-btn" class="btn btn-sm btn-teal" style="flex:1;">تعليم كل الإشعارات كمقروء ✓</button></div>'
                        : '');

                const notifsHtml = reportNotifications.length
                    ? reportNotifications.map(function (n) {
                        return '<div class="f3d-list-card f3d-notif-card-click" data-nid="' + n.id + '" style="cursor:pointer;padding:0.45rem 0.55rem;border-color:' + (n.is_read ? "#e2e8f0" : "#f59e0b") + ';background:' + (n.is_read ? "#ffffff" : "#fffbeb") + ';">' +
                            '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.3rem;">' +
                                '<strong style="font-size:0.8rem;">' + esc(n.title) + '</strong>' +
                                '<span class="badge ' + (n.is_read ? "badge-secondary" : "badge-danger") + '" style="font-size:0.68rem;">' + (n.is_read ? "مقروء" : "جديد 🔔") + '</span>' +
                            '</div>' +
                            '<div style="font-size:0.76rem;color:#334155;margin-top:0.25rem;line-height:1.45;">' + esc(n.summary_text) + '</div>' +
                            '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.3rem;flex-wrap:wrap;margin-top:0.35rem;">' +
                                '<span class="muted" style="font-size:0.71rem;">صدر: ' + esc(n.triggered_at) + ' • 👤 ' + esc(n.target_summary || "الكل") + '</span>' +
                                '<div style="display:flex;gap:0.25rem;">' +
                                    '<button type="button" class="btn btn-sm btn-primary f3d-notif-open-btn" data-nid="' + n.id + '" style="padding:0.12rem 0.45rem;font-size:0.72rem;">📊 عرض في الجدول</button>' +
                                    (!n.is_read ? '<button type="button" class="btn btn-sm btn-secondary f3d-notif-read-btn" data-nid="' + n.id + '" style="padding:0.12rem 0.45rem;font-size:0.72rem;">✓</button>' : '') +
                                '</div>' +
                            '</div>' +
                        '</div>';
                    }).join("")
                    : '<p class="muted" style="font-size:0.8rem;">لا توجد إشعارات تقارير صادرة لحسابك بعد؛ عند حلول موعد أي تقرير سيظهر إشعاره هنا تلقائياً.</p>';

                const schedHtml = scheduledReports.length
                    ? scheduledReports.map(function (r) {
                        return '<div class="f3d-list-card" style="padding:0.45rem 0.55rem;">' +
                            '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.3rem;">' +
                                '<strong style="font-size:0.8rem;">' + esc(r.title) + '</strong>' +
                                '<span class="badge ' + (r.is_active ? "badge-success" : "badge-secondary") + '" style="font-size:0.68rem;">' + (r.is_active ? "نشط" : "متوقف") + '</span>' +
                            '</div>' +
                            '<div style="font-size:0.74rem;color:#475569;margin-top:0.2rem;">' +
                                esc(r.report_scope_label) + ' • ' + esc(r.report_category_label) + '<br>' +
                                '👤 يُعرض لـ: <strong>' + esc(r.target_summary || "جميع المستخدمين") + '</strong><br>' +
                                'الإشعار القادم: <strong>' + esc(r.next_run_at) + '</strong>' + (r.last_run_at ? (' • آخر إرسال: ' + esc(r.last_run_at)) : '') +
                            '</div>' +
                            '<div style="display:flex;gap:0.3rem;margin-top:0.35rem;flex-wrap:wrap;">' +
                                '<button type="button" class="btn btn-sm btn-teal f3d-rep-run-btn" data-rid="' + r.id + '" style="font-size:0.72rem;">إرسال إشعار الآن ⚡</button>' +
                                '<button type="button" class="btn btn-sm btn-secondary f3d-rep-tog-btn" data-rid="' + r.id + '" style="font-size:0.72rem;">' + (r.is_active ? "إيقاف" : "تفعيل") + '</button>' +
                                '<button type="button" class="btn btn-sm btn-secondary f3d-rep-del-btn" data-rid="' + r.id + '" style="font-size:0.72rem;color:#dc2626;">حذف</button>' +
                            '</div>' +
                        '</div>';
                    }).join("")
                    : '<p class="muted" style="font-size:0.8rem;">لم تتم جدولة تقارير مستقبلية بعد.</p>';

                insTree.innerHTML =
                    (selectedNotif ? buildReportTableHtml(selectedNotif) : '') +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>🔔 صندوق إشعارات التقارير (' + unreadCnt + ' غير مقروء)</span></div>' +
                        notifHeaderActions + notifsHtml +
                    '</div>' +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>📅 جدول التقارير المستقبلية المبرمجة</span></div>' +
                        schedHtml +
                    '</div>';

                const allUsersCb = document.getElementById("f3d-rep-users-all");
                const targetCbs = Array.prototype.slice.call(document.querySelectorAll(".f3d-rep-target-cb"));
                if (allUsersCb) {
                    allUsersCb.addEventListener("change", function () {
                        if (allUsersCb.checked) {
                            targetCbs.forEach(function (cb) { cb.checked = false; });
                        }
                    });
                }
                targetCbs.forEach(function (cb) {
                    cb.addEventListener("change", function () {
                        const anySelected = targetCbs.some(function (x) { return x.checked; });
                        if (allUsersCb) allUsersCb.checked = !anySelected;
                    });
                });

                const backToNotifsBtn = document.getElementById("f3d-notif-back-list");
                if (backToNotifsBtn) {
                    backToNotifsBtn.addEventListener("click", function () {
                        selectedReportNotificationId = null;
                        renderAnalyticsPanel();
                    });
                }

                insTree.querySelectorAll(".f3d-notif-open-btn").forEach(function (b) {
                    b.addEventListener("click", function (ev) {
                        ev.stopPropagation();
                        openNotificationReportTable(b.getAttribute("data-nid"));
                    });
                });
                insTree.querySelectorAll(".f3d-notif-card-click").forEach(function (card) {
                    card.addEventListener("click", function (ev) {
                        if (ev.target && ev.target.closest("button, a")) return;
                        openNotificationReportTable(card.getAttribute("data-nid"));
                    });
                });

                const repForm = document.getElementById("f3d-report-create-form");
                if (repForm) {
                    repForm.addEventListener("submit", async function (ev) {
                        ev.preventDefault();
                        const errBox = document.getElementById("f3d-report-create-err");
                        if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
                        const btn = repForm.querySelector("button[type='submit']");
                        const orig = btn ? btn.textContent : "حفظ";
                        setButtonLoading(btn, true, orig);
                        try {
                            const fd = new FormData(repForm);
                            const dtInp = document.getElementById("f3d-rep-next-run-inp");
                            if (dtInp && dtInp.value) {
                                const dtObj = new Date(dtInp.value);
                                if (!isNaN(dtObj.getTime())) {
                                    fd.set("next_run_at_iso", dtObj.toISOString());
                                }
                            }
                            const res = await postAction(cfg.reportCreateUrl, fd);
                            applyServerState(res.state);
                            showToast(res.message || "تمت جدولة التقرير بنجاح.");
                        } catch (err) {
                            if (errBox) { errBox.textContent = err.message; errBox.style.display = "block"; }
                            else showToast(err.message, true);
                        } finally {
                            setButtonLoading(btn, false, orig);
                        }
                    });
                }

                const markAllBtn = document.getElementById("f3d-mark-all-read-btn");
                if (markAllBtn) {
                    markAllBtn.addEventListener("click", async function () {
                        const res = await postAction(cfg.reportNotifReadUrl, {});
                        applyServerState(res.state);
                        showToast(res.message);
                    });
                }
                const permBtn = document.getElementById("f3d-enable-browser-notif");
                if (permBtn) {
                    permBtn.addEventListener("click", activateOrTestNotifications);
                }
                const testNotifBtn = document.getElementById("f3d-test-browser-notif");
                if (testNotifBtn) {
                    testNotifBtn.addEventListener("click", activateOrTestNotifications);
                }
                insTree.querySelectorAll(".f3d-notif-read-btn").forEach(function (b) {
                    b.addEventListener("click", async function () {
                        const res = await postAction(cfg.reportNotifReadUrl, { notification_id: b.getAttribute("data-nid") });
                        applyServerState(res.state);
                    });
                });
                insTree.querySelectorAll(".f3d-rep-run-btn").forEach(function (b) {
                    b.addEventListener("click", async function () {
                        setButtonLoading(b, true, "إرسال إشعار الآن ⚡");
                        try {
                            const res = await postAction(cfg.reportRunNowUrlTpl.replace("__ID__", b.getAttribute("data-rid")), {});
                            applyServerState(res.state);
                            showToast(res.message);
                        } catch (err) {
                            showToast(err.message, true);
                            setButtonLoading(b, false, "إرسال إشعار الآن ⚡");
                        }
                    });
                });
                insTree.querySelectorAll(".f3d-rep-tog-btn").forEach(function (b) {
                    b.addEventListener("click", async function () {
                        const res = await postAction(cfg.reportToggleUrlTpl.replace("__ID__", b.getAttribute("data-rid")), {});
                        applyServerState(res.state);
                        showToast(res.message);
                    });
                });
                insTree.querySelectorAll(".f3d-rep-del-btn").forEach(function (b) {
                    b.addEventListener("click", async function () {
                        const res = await postAction(cfg.reportDeleteUrlTpl.replace("__ID__", b.getAttribute("data-rid")), {});
                        applyServerState(res.state);
                        showToast(res.message);
                    });
                });
            }
        }

        // 7) STANDALONE INVOICES & CUSTOMER ACCOUNTS OFFICE PANEL
        function renderAccountsOfficePanel() {
            insTitle.textContent = "7. مكتب الفواتير والحسابات";
            insBadge.textContent = "مكتب مالي مستقل";
            insBadge.className = "badge badge-warning";

            const baseCur = hudData.base_currency_code ? (" " + hudData.base_currency_code) : "";
            const totPurchNum = parseFloat(hudData.total_approved_base_purchased || "0") || 0;
            const totPaidNum = parseFloat(hudData.total_approved_base_paid || "0") || 0;
            const totRemNum = parseFloat(hudData.total_approved_base_remaining || "0") || 0;
            const overallCollPct = totPurchNum > 0 ? Math.min(100, Math.round((totPaidNum / totPurchNum) * 100)) : 100;

            const baseOnly = hudData.approved_base_only_totals || {
                currency_code: hudData.base_currency_code || "",
                count: 0,
                total_amount: "0.000",
                total_paid: "0.000",
                total_remaining: "0.000",
            };
            const foreignCurs = hudData.approved_foreign_totals_by_currency || [];
            const foreignInvoicesAll = accountingInvoices.filter(function (inv) { return !inv.is_base_currency; });
            const baseInvoicesAll = accountingInvoices.filter(function (inv) { return inv.is_base_currency; });

            const baseCurCardHtml =
                '<div class="f3d-list-card" style="padding:0.42rem 0.55rem;margin-bottom:0.35rem;font-size:0.77rem;border-color:#99f6e4;background:#f0fdfa;">' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;">' +
                        '<strong>💵 العملة الأساسية: ' + esc(baseOnly.currency_code || "—") + ' (' + (baseOnly.count || 0) + ' فاتورة معتمدة)</strong>' +
                        '<span class="badge badge-success" style="font-size:0.67rem;">محلي</span>' +
                    '</div>' +
                    '<div style="display:flex;gap:0.6rem;flex-wrap:wrap;margin-top:0.2rem;">' +
                        '<span>المبيعات: <strong>' + esc(baseOnly.total_amount) + '</strong></span>' +
                        '<span style="color:#047857;">المسدد: <strong>' + esc(baseOnly.total_paid || "0.000") + '</strong></span>' +
                        '<span style="color:#dc2626;">المتبقي: <strong>' + esc(baseOnly.total_remaining || "0.000") + '</strong></span>' +
                    '</div>' +
                '</div>';

            const foreignCurCardsHtml = foreignCurs.length
                ? foreignCurs.map(function (c) {
                    return '<div class="f3d-list-card" style="padding:0.42rem 0.55rem;margin-bottom:0.35rem;font-size:0.77rem;border-color:#d8b4fe;background:#faf5ff;">' +
                        '<div style="display:flex;justify-content:space-between;align-items:center;">' +
                            '<strong style="color:#5b21b6;">💱 عملة أجنبية: ' + esc(c.currency_code) + ' (' + c.count + ' فاتورة معتمدة)</strong>' +
                            '<span class="muted">مدفوعة: ' + (c.paid_count || 0) + ' | آجل: ' + (c.credit_count || 0) + '</span>' +
                        '</div>' +
                        '<div style="display:flex;gap:0.6rem;flex-wrap:wrap;margin-top:0.2rem;">' +
                            '<span>المبيعات: <strong>' + esc(c.total_amount) + ' ' + esc(c.currency_code) + '</strong></span>' +
                            '<span style="color:#047857;">المسدد: <strong>' + esc(c.total_paid || "0.000") + '</strong></span>' +
                            '<span style="color:#dc2626;">المتبقي: <strong>' + esc(c.total_remaining || "0.000") + '</strong></span>' +
                        '</div>' +
                        '<div class="muted" style="font-size:0.71rem;margin-top:0.15rem;">المعادل بالأساسية: إجمالي ' + esc(c.base_equiv_total) + esc(baseCur) + ' &bull; باقي ' + esc(c.base_equiv_remaining) + esc(baseCur) + '</div>' +
                    '</div>';
                }).join("")
                : '<div class="muted" style="font-size:0.76rem;padding:0.2rem 0;">لا توجد فواتير معتمدة بعملات أجنبية بعد.</div>';

            insSummary.innerHTML =
                '<div class="f3d-op-section" style="border-color:#ca8a04;background:linear-gradient(135deg,#fffbeb,#ffffff);">' +
                    '<div class="f3d-op-section-title"><span>ملخص الخزينة (فصل العملة الأساسية عن الأجنبية)</span><span style="display:flex;gap:0.3rem;align-items:center;"><a href="/export/xlsx/sales/" class="btn btn-sm btn-teal">📥 XLSX</a><a href="/export/pdf/sales/" class="btn btn-sm btn-danger">📄 PDF</a><span class="badge badge-warning">تحصيل ' + overallCollPct + '%</span></span></div>' +
                    '<div class="f3d-kpi-grid">' +
                        '<div class="f3d-kpi-tile"><div class="detail-label">إجمالي المعادل العام</div><div class="f3d-kpi-val">' + esc(hudData.total_approved_base_purchased || "0.000") + esc(baseCur) + '</div></div>' +
                        '<div class="f3d-kpi-tile"><div class="detail-label">إجمالي المحصّل العام</div><div class="f3d-kpi-val" style="color:#047857;">' + esc(hudData.total_approved_base_paid || "0.000") + esc(baseCur) + '</div></div>' +
                        '<div class="f3d-kpi-tile"><div class="detail-label">المتبقي على العملاء</div><div class="f3d-kpi-val" style="color:' + (totRemNum > 0 ? "#dc2626" : "#047857") + ';">' + esc(hudData.total_approved_base_remaining || "0.000") + esc(baseCur) + '</div></div>' +
                        '<div class="f3d-kpi-tile"><div class="detail-label">أجنبي / إجمالي الفواتير</div><div class="f3d-kpi-val"><span style="color:#7c3aed;">' + foreignInvoicesAll.length + '</span> / ' + accountingInvoices.length + '</div></div>' +
                    '</div>' +
                    '<div style="height:7px;background:#e2e8f0;border-radius:999px;overflow:hidden;margin:0.45rem 0;">' +
                        '<div style="height:100%;width:' + overallCollPct + '%;background:linear-gradient(90deg,#0d9488,#16a34a);"></div>' +
                    '</div>' +
                    baseCurCardHtml +
                    foreignCurCardsHtml +
                '</div>' +
                '<div style="display:flex;gap:0.35rem;flex-wrap:wrap;">' +
                    '<button type="button" id="f3d-acc-tab-cust" class="btn btn-sm ' + (accountsSubTab === "customers" ? "btn-primary" : "btn-secondary") + '" style="flex:1;">📒 كل عميل لوحده (' + customerAccounts.length + ')</button>' +
                    '<button type="button" id="f3d-acc-tab-for" class="btn btn-sm ' + (accountsSubTab === "foreign" ? "btn-primary" : "btn-secondary") + '" style="flex:1;">💱 الأجنبية (' + foreignInvoicesAll.length + ')</button>' +
                    '<button type="button" id="f3d-acc-tab-base" class="btn btn-sm ' + (accountsSubTab === "base_invoices" ? "btn-primary" : "btn-secondary") + '" style="flex:1;">💵 الأساسية (' + baseInvoicesAll.length + ')</button>' +
                '</div>';

            function renderInlinePaymentCardHtml(inv) {
                const invRem = parseFloat(inv.remaining_amount || "0");
                const isPaidDone = inv.payment_type === "PAID" || invRem <= 0.0005;
                return '<div class="f3d-list-card" style="padding:0.45rem 0.55rem;margin-top:0.35rem;border-color:' + (isPaidDone ? "#86efac" : "#fca5a5") + ';background:#ffffff;">' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.3rem;flex-wrap:wrap;">' +
                        '<div><strong>' + esc(inv.invoice_number) + '</strong> <span class="muted" style="font-size:0.74rem;">(' + esc(inv.invoice_date) + ')</span></div>' +
                        '<div style="display:flex;gap:0.2rem;align-items:center;">' +
                            '<span class="badge ' + (isPaidDone ? "badge-success" : "badge-danger") + '" style="font-size:0.68rem;">' + esc(inv.payment_type_label) + '</span>' +
                            '<span class="badge badge-secondary" style="font-size:0.68rem;">' + esc(inv.status_label) + '</span>' +
                        '</div>' +
                    '</div>' +
                    '<div style="font-size:0.75rem;color:#475569;margin-top:0.2rem;">' +
                        esc(inv.customer_name) + ' • ' + esc(inv.sale_type_label) + ' • الكمية: ' + esc(inv.ordered_kg) + ' كجم (' + inv.items_count + ' بند)' +
                        (inv.due_date ? (' • استحقاق: ' + esc(inv.due_date)) : '') +
                    '</div>' +
                    '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:0.25rem;margin-top:0.3rem;font-size:0.75rem;background:#f8fafc;border-radius:6px;padding:0.3rem 0.4rem;">' +
                        '<div>البنود: <strong>' + esc(inv.subtotal_amount) + '</strong><br>مصروفات: <strong>' + esc(inv.additional_expense_total) + '</strong></div>' +
                        '<div>الإجمالي: <strong>' + esc(inv.total_amount) + ' ' + esc(inv.currency_code) + '</strong><br><span class="muted">صرف: ' + esc(inv.exchange_rate) + '</span></div>' +
                        '<div>المسدد: <strong style="color:#047857;">' + esc(inv.paid_amount) + '</strong><br>الباقي: <strong style="color:' + (invRem > 0 ? "#dc2626" : "#047857") + ';">' + esc(inv.remaining_amount) + ' ' + esc(inv.currency_code) + '</strong></div>' +
                    '</div>' +
                    '<details style="margin-top:0.35rem;">' +
                        '<summary style="cursor:pointer;font-size:0.75rem;font-weight:700;color:#0f766e;">💳 تحصيل دفعة / تعديل السداد &bull; روابط الفاتورة</summary>' +
                        '<form class="f3d-acc-pay-form form-grid" data-inv-id="' + inv.id + '" style="gap:0.3rem;margin-top:0.35rem;background:#f0fdfa;padding:0.4rem;border-radius:7px;border:1px solid #99f6e4;">' +
                            '<div class="f3d-error-box f3d-acc-pay-err" style="display:none;grid-column:1/-1;"></div>' +
                            '<div class="form-group"><label class="form-label">نوع السداد</label><select name="payment_type" class="form-select f3d-acc-ptype"><option value="CREDIT"' + (inv.payment_type !== "PAID" ? " selected" : "") + '>آجل</option><option value="PAID"' + (inv.payment_type === "PAID" ? " selected" : "") + '>مدفوعة بالكامل</option></select></div>' +
                            '<div class="form-group"><label class="form-label">المبلغ المسدد (' + esc(inv.currency_code) + ')</label><input type="number" step="0.001" min="0" max="' + esc(inv.total_amount) + '" name="paid_amount" class="form-control f3d-acc-pamt" value="' + esc(fmtNum(inv.paid_amount)) + '"' + (inv.payment_type === "PAID" ? ' readonly style="background:#f1f5f9;"' : '') + '></div>' +
                            '<div style="grid-column:1/-1;display:flex;gap:0.3rem;flex-wrap:wrap;">' +
                                '<button type="submit" class="btn btn-sm btn-teal" style="flex:1;">حفظ السداد ✓</button>' +
                                (invRem > 0.0005 ? '<button type="button" class="btn btn-sm btn-primary f3d-acc-settle-btn" data-total="' + esc(inv.total_amount) + '">تحصيل الباقي بالكامل</button>' : '') +
                                '<button type="button" class="btn btn-sm btn-secondary f3d-jump-inv-btn" data-inv-id="' + inv.id + '">الصرف</button>' +
                                '<a href="' + esc(inv.detail_url) + '" class="btn btn-sm btn-secondary">تفاصيل</a>' +
                                '<a href="' + esc(inv.print_url) + '" target="_blank" class="btn btn-sm btn-secondary">طباعة</a>' +
                            '</div>' +
                        '</form>' +
                    '</details>' +
                '</div>';
            }

            function bindAccountsActions(container) {
                if (!container) return;
                container.querySelectorAll(".f3d-jump-inv-btn").forEach(function (btn) {
                    btn.addEventListener("click", function () {
                        selectedInvoiceId = Number(btn.getAttribute("data-inv-id"));
                        focusStation("sales", "sales");
                    });
                });
                container.querySelectorAll(".f3d-acc-pay-form").forEach(function (pForm) {
                    const pType = pForm.querySelector(".f3d-acc-ptype");
                    const pAmt = pForm.querySelector(".f3d-acc-pamt");
                    const settleBtn = pForm.querySelector(".f3d-acc-settle-btn");
                    if (pType && pAmt) {
                        pType.addEventListener("change", function () {
                            if (pType.value === "PAID") {
                                pAmt.value = fmtNum(pAmt.getAttribute("max") || pAmt.value);
                                pAmt.readOnly = true;
                                pAmt.style.background = "#f1f5f9";
                            } else {
                                pAmt.readOnly = false;
                                pAmt.style.background = "";
                            }
                        });
                    }
                    if (settleBtn && pType && pAmt) {
                        settleBtn.addEventListener("click", function () {
                            pType.value = "PAID";
                            pAmt.value = fmtNum(settleBtn.getAttribute("data-total") || pAmt.value);
                            pAmt.readOnly = true;
                            pForm.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
                        });
                    }
                    pForm.addEventListener("submit", async function (ev) {
                        ev.preventDefault();
                        const errBox = pForm.querySelector(".f3d-acc-pay-err");
                        if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
                        const btn = pForm.querySelector("button[type='submit']");
                        const orig = btn.textContent;
                        setButtonLoading(btn, true, orig);
                        try {
                            const invId = pForm.getAttribute("data-inv-id");
                            const res = await postAction(cfg.salesPaymentUrlTpl.replace("__ID__", invId), new FormData(pForm));
                            applyServerState(res.state);
                            showToast(res.message);
                        } catch (err) {
                            if (errBox) { errBox.textContent = err.message; errBox.style.display = "block"; }
                            else showToast(err.message, true);
                            setButtonLoading(btn, false, orig);
                        }
                    });
                });
            }

            if (accountsSubTab === "customers") {
                const selectedCust = selectedAccountCustomerId
                    ? customerAccounts.find(function (ca) { return ca.customer_id === selectedAccountCustomerId; })
                    : null;

                if (selectedCust) {
                    const hasDebt = selectedCust.base_remaining_num > 0.0005;
                    const baseRow = selectedCust.base_currency_totals || {};
                    const foreignRows = selectedCust.foreign_totals_by_currency || [];
                    const baseInvs = selectedCust.base_invoices || [];
                    const foreignInvs = selectedCust.foreign_invoices || [];

                    const foreignTotalsHtml = foreignRows.length
                        ? foreignRows.map(function (c) {
                            return '<div class="f3d-list-card" style="padding:0.4rem 0.55rem;margin-top:0.3rem;border-color:#d8b4fe;background:#faf5ff;font-size:0.76rem;">' +
                                '<div style="display:flex;justify-content:space-between;align-items:center;">' +
                                    '<strong style="color:#5b21b6;">💱 ' + esc(c.currency_code) + ' (' + esc(c.currency_name) + ')</strong>' +
                                    '<span class="badge badge-warning">' + c.count + ' فاتورة</span>' +
                                '</div>' +
                                '<div style="display:flex;gap:0.55rem;flex-wrap:wrap;margin-top:0.2rem;">' +
                                    '<span>اشترى: <strong>' + esc(c.total_purchased) + ' ' + esc(c.currency_code) + '</strong></span>' +
                                    '<span style="color:#047857;">سدد: <strong>' + esc(c.total_paid) + '</strong></span>' +
                                    '<span style="color:' + (c.total_remaining_num > 0 ? "#dc2626" : "#047857") + ';">عليه: <strong>' + esc(c.total_remaining) + ' ' + esc(c.currency_code) + '</strong></span>' +
                                '</div>' +
                                '<div class="muted" style="font-size:0.71rem;">المعادل: ' + esc(c.base_equiv_total) + esc(baseCur) + ' &bull; المتبقي: ' + esc(c.base_equiv_remaining) + esc(baseCur) + '</div>' +
                            '</div>';
                        }).join("")
                        : '<div class="muted" style="font-size:0.76rem;margin-top:0.25rem;">لا توجد معاملات بعملات أجنبية لهذا العميل.</div>';

                    insTree.innerHTML =
                        '<div class="f3d-op-section" style="border-color:#0f766e;">' +
                            '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.35rem;flex-wrap:wrap;margin-bottom:0.45rem;">' +
                                '<button type="button" id="f3d-acc-back-custs" class="btn btn-sm btn-secondary">&rarr; كل العملاء</button>' +
                                '<div style="display:flex;gap:0.3rem;">' +
                                    '<a href="' + esc(selectedCust.account_url) + '" class="btn btn-sm btn-teal">صفحة الحساب المستقلة</a>' +
                                    '<a href="' + esc(selectedCust.detail_url) + '" class="btn btn-sm btn-secondary">بطاقة العميل</a>' +
                                '</div>' +
                            '</div>' +
                            '<div class="f3d-list-card" style="padding:0.5rem 0.6rem;background:' + (hasDebt ? "#fff7ed" : "#f0fdf4") + ';border-color:' + (hasDebt ? "#fca5a5" : "#86efac") + ';">' +
                                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.3rem;">' +
                                    '<div><strong style="font-size:0.9rem;">📒 ' + esc(selectedCust.customer_name) + '</strong> <span class="muted" style="font-size:0.75rem;">(' + esc(selectedCust.customer_code) + ')</span></div>' +
                                    '<span class="badge ' + (hasDebt ? "badge-danger" : "badge-success") + '">' + (hasDebt ? ('عليه ' + esc(selectedCust.base_remaining) + esc(baseCur)) : 'خالص 0.000') + '</span>' +
                                '</div>' +
                                '<div style="font-size:0.74rem;color:#475569;margin-top:0.2rem;">' +
                                    esc(selectedCust.customer_type_label) +
                                    (selectedCust.phone ? (' • هاتف: ' + esc(selectedCust.phone)) : '') +
                                    (selectedCust.country ? (' • ' + esc(selectedCust.country)) : '') +
                                    ' • تحصيل: ' + selectedCust.collection_pct + '%' +
                                '</div>' +
                                '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:0.3rem;font-size:0.76rem;background:#ffffff;border:1px solid #cbd5e1;border-radius:7px;padding:0.35rem 0.45rem;margin-top:0.35rem;">' +
                                    '<div><span class="muted">العملة الأساسية (' + esc(baseRow.currency_code || "") + '):</span><br><strong>' + esc(baseRow.total_purchased || "0.000") + '</strong></div>' +
                                    '<div><span class="muted">المسدد (أساسية):</span><br><strong style="color:#047857;">' + esc(baseRow.total_paid || "0.000") + '</strong></div>' +
                                    '<div><span class="muted">المتبقي (أساسية):</span><br><strong style="color:' + ((baseRow.total_remaining_num || 0) > 0 ? "#dc2626" : "#047857") + ';">' + esc(baseRow.total_remaining || "0.000") + '</strong></div>' +
                                '</div>' +
                                foreignTotalsHtml +
                            '</div>' +
                        '</div>' +
                        '<div class="f3d-op-section" style="border-color:#0d9488;">' +
                            '<div class="f3d-op-section-title"><span>💵 فواتير العملة الأساسية للعميل</span><span class="badge badge-primary">' + baseInvs.length + '</span></div>' +
                            (baseInvs.length ? baseInvs.map(renderInlinePaymentCardHtml).join("") : '<p class="muted" style="font-size:0.8rem;">لا توجد فواتير بالعملة الأساسية لهذا العميل.</p>') +
                        '</div>' +
                        '<div class="f3d-op-section" style="border-color:#7c3aed;background:#faf5ff;">' +
                            '<div class="f3d-op-section-title"><span style="color:#5b21b6;">💱 فواتير العملات الأجنبية للعميل (منفصلة)</span><span class="badge badge-warning">' + foreignInvs.length + '</span></div>' +
                            (foreignInvs.length ? foreignInvs.map(renderInlinePaymentCardHtml).join("") : '<p class="muted" style="font-size:0.8rem;">لا توجد فواتير بعملات أجنبية لهذا العميل.</p>') +
                        '</div>';

                    const backBtnCust = document.getElementById("f3d-acc-back-custs");
                    if (backBtnCust) {
                        backBtnCust.addEventListener("click", function () {
                            selectedAccountCustomerId = null;
                            renderAccountsOfficePanel();
                        });
                    }
                    bindAccountsActions(insTree);
                } else {
                    const renderCustomersList = function (qText) {
                        const q = (qText || "").trim().toLowerCase();
                        const list = customerAccounts.filter(function (ca) {
                            const matchFilter = accountsCustFilter === "all"
                                || (accountsCustFilter === "owing" && ca.base_remaining_num > 0.0005)
                                || (accountsCustFilter === "settled" && ca.base_remaining_num <= 0.0005)
                                || (accountsCustFilter === "foreign" && ca.has_foreign_invoices);
                            const matchQuery = !q
                                || ca.customer_name.toLowerCase().indexOf(q) !== -1
                                || ca.customer_code.toLowerCase().indexOf(q) !== -1
                                || (ca.phone || "").toLowerCase().indexOf(q) !== -1;
                            return matchFilter && matchQuery;
                        });
                        if (!list.length) return '<p class="muted" style="font-size:0.82rem;">لا توجد حسابات عملاء مطابقة للبحث.</p>';
                        return list.map(function (ca) {
                            const hasDebt = ca.base_remaining_num > 0.0005;
                            const fBadges = (ca.foreign_totals_by_currency || []).map(function (fc) {
                                return '<span class="badge badge-warning" style="font-size:0.67rem;">💱 ' + esc(fc.currency_code) + ': باقي ' + esc(fc.total_remaining) + '</span>';
                            }).join(" ");

                            return '<div class="f3d-list-card" style="padding:0.5rem 0.6rem;border-color:' + (hasDebt ? "#fca5a5" : "#cbd5e1") + ';background:' + (hasDebt ? "#fff7ed" : "#ffffff") + ';">' +
                                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.35rem;">' +
                                    '<div style="font-size:0.82rem;">' +
                                        '<strong>' + esc(ca.customer_name) + '</strong> <span class="muted">(' + esc(ca.customer_code) + ' • ' + esc(ca.customer_type_label) + ')</span><br>' +
                                        '<span style="font-size:0.73rem;color:#475569;">أساسية: ' + ca.base_invoices_count + ' • أجنبية: <strong style="color:#7c3aed;">' + ca.foreign_invoices_count + '</strong>' + (ca.draft_count ? (' • مسودة: ' + ca.draft_count) : '') + '</span>' +
                                    '</div>' +
                                    '<span class="badge ' + (hasDebt ? "badge-danger" : "badge-success") + '">' + (hasDebt ? ('عليه ' + esc(ca.base_remaining) + esc(baseCur)) : 'خالص 0.000') + '</span>' +
                                '</div>' +
                                (fBadges ? ('<div style="display:flex;gap:0.25rem;flex-wrap:wrap;margin-top:0.3rem;">' + fBadges + '</div>') : '') +
                                '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:0.3rem;font-size:0.76rem;background:#f8fafc;border:1px solid #e2e8f0;border-radius:7px;padding:0.32rem 0.45rem;margin-top:0.35rem;">' +
                                    '<div><span class="muted">اشترى (معادل):</span><br><strong>' + esc(ca.base_purchased) + esc(baseCur) + '</strong></div>' +
                                    '<div><span class="muted">سدد (معادل):</span><br><strong style="color:#047857;">' + esc(ca.base_paid) + esc(baseCur) + '</strong></div>' +
                                    '<div><span class="muted">عليه (معادل):</span><br><strong style="color:' + (hasDebt ? "#dc2626" : "#047857") + ';">' + esc(ca.base_remaining) + esc(baseCur) + '</strong></div>' +
                                '</div>' +
                                '<div style="display:flex;gap:0.35rem;flex-wrap:wrap;margin-top:0.4rem;">' +
                                    '<button type="button" class="btn btn-sm btn-primary f3d-acc-open-cust" data-cid="' + ca.customer_id + '" style="flex:1;">📒 فتح حساب العميل لوحده 🔍</button>' +
                                    '<a href="' + esc(ca.account_url) + '" class="btn btn-sm btn-teal">صفحة الحساب المستقلة</a>' +
                                '</div>' +
                            '</div>';
                        }).join("");
                    };

                    insTree.innerHTML =
                        '<div class="f3d-op-section">' +
                            '<div style="display:flex;gap:0.3rem;margin-bottom:0.45rem;flex-wrap:wrap;">' +
                                '<button type="button" class="btn btn-sm f3d-acc-cf ' + (accountsCustFilter === "all" ? "btn-primary" : "btn-secondary") + '" data-f="all" style="flex:1;">الكل (' + customerAccounts.length + ')</button>' +
                                '<button type="button" class="btn btn-sm f3d-acc-cf ' + (accountsCustFilter === "owing" ? "btn-primary" : "btn-secondary") + '" data-f="owing" style="flex:1;">عليهم متبقي</button>' +
                                '<button type="button" class="btn btn-sm f3d-acc-cf ' + (accountsCustFilter === "foreign" ? "btn-primary" : "btn-secondary") + '" data-f="foreign" style="flex:1;">لديهم عملات أجنبية</button>' +
                                '<button type="button" class="btn btn-sm f3d-acc-cf ' + (accountsCustFilter === "settled" ? "btn-primary" : "btn-secondary") + '" data-f="settled" style="flex:1;">خالصين</button>' +
                            '</div>' +
                            '<input type="search" id="f3d-acc-cust-search" class="form-control" placeholder="ابحث باسم العميل أو الرمز أو الهاتف..." style="margin-bottom:0.5rem;font-size:0.8rem;">' +
                            '<div id="f3d-acc-list-wrap">' + renderCustomersList("") + '</div>' +
                        '</div>';

                    const bindCustDirectoryClicks = function (container) {
                        if (!container) return;
                        container.querySelectorAll(".f3d-acc-open-cust").forEach(function (btn) {
                            btn.addEventListener("click", function () {
                                selectedAccountCustomerId = Number(btn.getAttribute("data-cid"));
                                renderAccountsOfficePanel();
                            });
                        });
                    };
                    const wrap = document.getElementById("f3d-acc-list-wrap");
                    const qInp = document.getElementById("f3d-acc-cust-search");
                    bindCustDirectoryClicks(wrap);
                    if (qInp && wrap) {
                        qInp.addEventListener("input", function () {
                            wrap.innerHTML = renderCustomersList(qInp.value);
                            bindCustDirectoryClicks(wrap);
                        });
                    }
                    insTree.querySelectorAll(".f3d-acc-cf").forEach(function (b) {
                        b.addEventListener("click", function () {
                            accountsCustFilter = b.getAttribute("data-f");
                            renderAccountsOfficePanel();
                        });
                    });
                }
            } else if (accountsSubTab === "foreign") {
                const distinctForeignCodes = Array.from(new Set(foreignInvoicesAll.map(function (i) { return i.currency_code; }))).sort();
                const renderForeignList = function (qText) {
                    const q = (qText || "").trim().toLowerCase();
                    const list = foreignInvoicesAll.filter(function (inv) {
                        const matchCur = accountsForeignCurFilter === "all" || inv.currency_code === accountsForeignCurFilter;
                        const matchQ = !q
                            || inv.invoice_number.toLowerCase().indexOf(q) !== -1
                            || inv.customer_name.toLowerCase().indexOf(q) !== -1
                            || inv.currency_code.toLowerCase().indexOf(q) !== -1;
                        return matchCur && matchQ;
                    });
                    if (!list.length) return '<p class="muted" style="font-size:0.82rem;">لا توجد فواتير بعملات أجنبية مطابقة.</p>';
                    return list.map(renderInlinePaymentCardHtml).join("");
                };

                const curPillsHtml =
                    '<button type="button" class="btn btn-sm f3d-acc-fcur ' + (accountsForeignCurFilter === "all" ? "btn-primary" : "btn-secondary") + '" data-cur="all" style="font-size:0.74rem;">كل العملات الأجنبية (' + foreignInvoicesAll.length + ')</button>' +
                    distinctForeignCodes.map(function (cc) {
                        return '<button type="button" class="btn btn-sm f3d-acc-fcur ' + (accountsForeignCurFilter === cc ? "btn-primary" : "btn-secondary") + '" data-cur="' + esc(cc) + '" style="font-size:0.74rem;">' + esc(cc) + '</button>';
                    }).join("");

                insTree.innerHTML =
                    '<div class="f3d-op-section" style="border-color:#7c3aed;background:#faf5ff;">' +
                        '<div class="f3d-op-section-title"><span style="color:#5b21b6;">💱 سجل فواتير العملات الأجنبية (منفصل تماماً)</span><span class="badge badge-warning">' + foreignInvoicesAll.length + '</span></div>' +
                        '<div style="display:flex;gap:0.25rem;margin-bottom:0.45rem;flex-wrap:wrap;">' + curPillsHtml + '</div>' +
                        '<input type="search" id="f3d-acc-for-search" class="form-control" placeholder="ابحث برقم الفاتورة أو العميل أو العملة..." style="margin-bottom:0.5rem;font-size:0.8rem;">' +
                        '<div id="f3d-acc-for-wrap">' + renderForeignList("") + '</div>' +
                    '</div>';

                const wrap = document.getElementById("f3d-acc-for-wrap");
                const qInp = document.getElementById("f3d-acc-for-search");
                bindAccountsActions(wrap);
                if (qInp && wrap) {
                    qInp.addEventListener("input", function () {
                        wrap.innerHTML = renderForeignList(qInp.value);
                        bindAccountsActions(wrap);
                    });
                }
                insTree.querySelectorAll(".f3d-acc-fcur").forEach(function (b) {
                    b.addEventListener("click", function () {
                        accountsForeignCurFilter = b.getAttribute("data-cur");
                        renderAccountsOfficePanel();
                    });
                });
            } else {
                const renderInvoicesList = function (qText) {
                    const q = (qText || "").trim().toLowerCase();
                    const list = baseInvoicesAll.filter(function (inv) {
                        const matchF = accountsInvFilter === "all"
                            || (accountsInvFilter === "credit_owing" && inv.status === "APPROVED" && inv.payment_type === "CREDIT" && inv.remaining_num > 0.0005)
                            || (accountsInvFilter === "credit_paid" && inv.status === "APPROVED" && inv.payment_type === "CREDIT" && inv.remaining_num <= 0.0005)
                            || (accountsInvFilter === "paid_full" && inv.status === "APPROVED" && inv.payment_type === "PAID")
                            || (accountsInvFilter === "draft" && inv.status === "DRAFT");
                        const matchQ = !q
                            || inv.invoice_number.toLowerCase().indexOf(q) !== -1
                            || inv.customer_name.toLowerCase().indexOf(q) !== -1;
                        return matchF && matchQ;
                    });
                    if (!list.length) return '<p class="muted" style="font-size:0.82rem;">لا توجد فواتير بالعملة الأساسية مطابقة للتصفية.</p>';
                    return list.map(renderInlinePaymentCardHtml).join("");
                };

                insTree.innerHTML =
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>💵 سجل فواتير العملة الأساسية</span><span class="badge badge-primary">' + baseInvoicesAll.length + '</span></div>' +
                        '<div style="display:flex;gap:0.25rem;margin-bottom:0.45rem;flex-wrap:wrap;">' +
                            '<button type="button" class="btn btn-sm f3d-acc-if ' + (accountsInvFilter === "all" ? "btn-primary" : "btn-secondary") + '" data-f="all" style="font-size:0.74rem;">الكل</button>' +
                            '<button type="button" class="btn btn-sm f3d-acc-if ' + (accountsInvFilter === "credit_owing" ? "btn-primary" : "btn-secondary") + '" data-f="credit_owing" style="font-size:0.74rem;">آجل متبقي</button>' +
                            '<button type="button" class="btn btn-sm f3d-acc-if ' + (accountsInvFilter === "credit_paid" ? "btn-primary" : "btn-secondary") + '" data-f="credit_paid" style="font-size:0.74rem;">آجل مسدد</button>' +
                            '<button type="button" class="btn btn-sm f3d-acc-if ' + (accountsInvFilter === "paid_full" ? "btn-primary" : "btn-secondary") + '" data-f="paid_full" style="font-size:0.74rem;">مدفوعة بالكامل</button>' +
                            '<button type="button" class="btn btn-sm f3d-acc-if ' + (accountsInvFilter === "draft" ? "btn-primary" : "btn-secondary") + '" data-f="draft" style="font-size:0.74rem;">مسودة</button>' +
                        '</div>' +
                        '<input type="search" id="f3d-acc-inv-search" class="form-control" placeholder="ابحث برقم الفاتورة أو اسم العميل..." style="margin-bottom:0.5rem;font-size:0.8rem;">' +
                        '<div id="f3d-acc-inv-wrap">' + renderInvoicesList("") + '</div>' +
                    '</div>';

                const wrap = document.getElementById("f3d-acc-inv-wrap");
                const qInp = document.getElementById("f3d-acc-inv-search");
                bindAccountsActions(wrap);
                if (qInp && wrap) {
                    qInp.addEventListener("input", function () {
                        wrap.innerHTML = renderInvoicesList(qInp.value);
                        bindAccountsActions(wrap);
                    });
                }
                insTree.querySelectorAll(".f3d-acc-if").forEach(function (b) {
                    b.addEventListener("click", function () {
                        accountsInvFilter = b.getAttribute("data-f");
                        renderAccountsOfficePanel();
                    });
                });
            }

            const tabC = document.getElementById("f3d-acc-tab-cust");
            const tabF = document.getElementById("f3d-acc-tab-for");
            const tabB = document.getElementById("f3d-acc-tab-base");
            if (tabC) tabC.addEventListener("click", function () { accountsSubTab = "customers"; renderAccountsOfficePanel(); });
            if (tabF) tabF.addEventListener("click", function () { accountsSubTab = "foreign"; renderAccountsOfficePanel(); });
            if (tabB) tabB.addEventListener("click", function () { accountsSubTab = "base_invoices"; renderAccountsOfficePanel(); });
        }

        // 6) LOT INSPECTOR (Inside Freezer: Reservations + Locked Transfer + Sell!)
        function renderLotInspector() {
            const lot = selectedLot;
            if (!lot) { renderDefaultOverview(); return; }
            insTitle.textContent = lot.species_name + " — " + lot.lot_code;
            insBadge.textContent = lot.is_reserved ? "محجوز 🔒" : lot.status_label;
            insBadge.className = "badge " + (lot.is_reserved ? "badge-warning" : (lot.status === "AVAILABLE" ? "badge-success" : "badge-danger"));

            const sepHtml = (lot.separate_boxes && lot.separate_boxes.length)
                ? ('<div class="alert alert-warning" style="padding:0.45rem 0.6rem;margin:0.45rem 0;font-size:0.8rem;">' + lot.separate_boxes.map(function (sb) {
                    return '<div><strong>صندوق #' + esc(sb.box_number) + ':</strong> ' + esc(sb.weight_kg) + ' كجم — ' + esc(sb.notes) + '</div>';
                }).join("") + '</div>')
                : "";

            const resHtml = (lot.reserving_invoices && lot.reserving_invoices.length)
                ? ('<div class="f3d-list-card is-reserved" style="margin-top:0.5rem;">' +
                    '<div class="f3d-reserved-pill">🔒 محجوز: ' + esc(lot.reserved_kg) + ' كجم | المتاح الحر: ' + esc(lot.net_available_kg) + ' كجم</div>' +
                    '<div style="font-size:0.78rem;margin-top:0.4rem;display:flex;flex-direction:column;gap:0.35rem;">' + lot.reserving_invoices.map(function (ri) {
                        return '<div style="background:#ffffff;border:1px solid #fcd34d;border-radius:7px;padding:0.4rem 0.5rem;">' +
                            '<div>🔒 محجوز باسم العميل: <strong>' + esc(ri.customer_name) + '</strong> &bull; فاتورة <strong class="mono">' + esc(ri.invoice_number) + '</strong> (' + fmtNum(ri.remaining_kg) + ' كجم)</div>' +
                            (ri.notes ? ('<div style="font-size:0.75rem;color:#92400e;margin-top:0.2rem;">📝 ملحوظة: <strong>' + esc(ri.notes) + '</strong></div>') : '') +
                            '<div style="display:flex;gap:0.3rem;flex-wrap:wrap;margin-top:0.3rem;">' +
                                '<button type="button" class="btn btn-sm btn-primary f3d-open-res-inv-btn" data-inv-id="' + ri.invoice_id + '" style="font-size:0.72rem;padding:0.15rem 0.45rem;">🧾 فتح الفاتورة للعميل 🔒</button>' +
                                (ri.can_cancel ? '<button type="button" class="btn btn-sm btn-secondary f3d-cancel-res-btn" data-inv-id="' + ri.invoice_id + '" data-cust="' + esc(ri.customer_name) + '" style="font-size:0.72rem;padding:0.15rem 0.45rem;color:#dc2626;">🔓 إلغاء الحجز</button>' : '<span class="muted" style="font-size:0.7rem;">(بدأ الصرف — لا يمكن إلغاء الحجز)</span>') +
                            '</div>' +
                        '</div>';
                    }).join("") + '</div></div>')
                : '<div style="margin-top:0.45rem;"><span class="badge badge-success">حر غير محجوز (' + esc(lot.net_available_kg) + ' كجم)</span></div>';

            const supText = (lot.suppliers && lot.suppliers.length)
                ? lot.suppliers.map(function (s) { return esc(s.supplier_name) + " (" + esc(s.receiving_code) + ")"; }).join("، ")
                : "—";

            insSummary.innerHTML =
                '<div class="f3d-op-section">' +
                    '<div class="detail-list" style="grid-template-columns:1fr 1fr;gap:0.5rem;font-size:0.82rem;">' +
                        '<div><div class="detail-label">الموقع</div><div class="detail-value">' + esc(lot.location_path) + '</div></div>' +
                        '<div><div class="detail-label">الرصيد الفعلي</div><div class="detail-value">' + esc(lot.quantity_kg) + ' كجم</div></div>' +
                        '<div><div class="detail-label">النوع والمقاس والدرجة</div><div class="detail-value">' + esc(lot.species_name) + ' • ' + esc(lot.size_name) + ' • ' + esc(lot.grade_name) + '</div></div>' +
                        '<div><div class="detail-label">الصناديق</div><div class="detail-value">' + esc(lot.box_count) + ' صندوق</div></div>' +
                        '<div><div class="detail-label">دفعة الإنتاج</div><div class="detail-value">' + esc(lot.batch_code) + '</div></div>' +
                        '<div><div class="detail-label">الصلاحية</div><div class="detail-value">' + esc(lot.expiry_date) + '</div></div>' +
                        '<div><div class="detail-label">بدء التجميد</div><div class="detail-value" style="font-size:0.76rem;">' + esc(lot.freezing_started_at) + '</div></div>' +
                        '<div><div class="detail-label">المتوقع (+8س)</div><div class="detail-value" style="font-size:0.76rem;">' + esc(lot.expected_freezing_ended_at) + '</div></div>' +
                        '<div style="grid-column:1/-1;"><div class="detail-label">المورّد الأصلي</div><div class="detail-value">' + supText + '</div></div>' +
                    '</div>' +
                    sepHtml + resHtml +
                    '<div style="display:flex;gap:0.4rem;margin-top:0.65rem;flex-wrap:wrap;">' +
                        '<button type="button" id="f3d-lot-cart-btn" class="btn btn-sm ' + (freezerSaleCart.some(function (c) { return c.balance_id === lot.balance_id; }) ? "btn-success" : "btn-teal") + '" style="flex:1;"' + (lot.status !== "AVAILABLE" || lot.net_available_num <= 0.0005 ? ' disabled' : '') + '>' +
                            (freezerSaleCart.some(function (c) { return c.balance_id === lot.balance_id; }) ? "✓ مضاف لسلة الفاتورة (اضغط للإزالة)" : "🛒 أضف لسلة الفاتورة التلقائية") +
                        '</button>' +
                        '<button type="button" id="f3d-lot-sell-btn" class="btn btn-primary btn-sm" style="flex:1;"' + (lot.status !== "AVAILABLE" || lot.net_available_num <= 0.0005 ? ' disabled' : '') + '>حجز / بيع في فاتورة</button>' +
                        '<button type="button" id="f3d-lot-back-btn" class="btn btn-secondary btn-sm">رجوع</button>' +
                    '</div>' +
                '</div>';

            const curEntry = allFreezerLots.find(function (e) { return e.lot.balance_id === lot.balance_id; });
            const fromLocId = curEntry ? curEntry.locationId : null;
            const canReserveLot = lot.status === "AVAILABLE" && lot.net_available_num > 0.0005 && activeCustomers.length > 0;
            const resCustOpts = activeCustomers.map(function (c) {
                return '<option value="' + c.id + '">' + esc(c.name) + ' (' + esc(c.customer_type_label) + ')</option>';
            }).join("");
            const quickReserveHtml = canReserveLot ? (
                '<div class="f3d-op-section" style="margin-top:0.65rem;border-color:#f59e0b;background:#fffbeb;">' +
                    '<div class="f3d-op-section-title"><span>🔒 حجز مباشر من الثلاجة + ملحوظة</span><span class="badge badge-warning">متاح ' + fmtNum(lot.net_available_kg) + ' كجم</span></div>' +
                    '<div id="f3d-lot-reserve-err" class="f3d-error-box" style="display:none;"></div>' +
                    '<form id="f3d-lot-reserve-form" class="form-grid" style="gap:0.45rem;">' +
                        '<input type="hidden" name="stock_lot" value="' + lot.lot_id + '">' +
                        '<input type="hidden" name="storage_location" value="' + (fromLocId || "") + '">' +
                        '<div class="form-group"><label class="form-label">العميل</label><select name="customer" class="form-select" required>' + resCustOpts + '</select></div>' +
                        '<div class="form-group"><label class="form-label">الكمية المحجوزة (كجم)</label><input type="number" step="0.001" min="0.001" max="' + esc(lot.net_available_kg) + '" name="quantity" class="form-control" required value="' + esc(fmtNum(lot.net_available_kg)) + '"></div>' +
                        '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">ملحوظة الحجز (تظهر بجانب الحجز)</label><input type="text" name="notes" class="form-control" placeholder="مثال: محجوز للشحن يوم الخميس..."></div>' +
                        '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-warning btn-sm" style="width:100%;">🔒 تأكيد الحجز من الثلاجة وحفظ الملحوظة</button></div>' +
                    '</form>' +
                '</div>'
            ) : '';
            if (quickReserveHtml) {
                insSummary.insertAdjacentHTML("beforeend", quickReserveHtml);
                attachAjaxForm("f3d-lot-reserve-form", cfg.reserveLotUrl || "/inventory/cold-storage-3d/reserve-lot/", function () {
                    selectedLot = null;
                    drawerMode = "default";
                });
            }
            const toLocOpts = transferLocations.filter(function (loc) { return loc.id !== fromLocId; }).map(function (loc) {
                const isFull = loc.state === "full";
                const capMeta = loc.capacity_kg !== null && loc.capacity_kg !== undefined
                    ? (" — إشغال " + loc.percent + "% | متبقي " + loc.remaining_kg + " كجم" + (isFull ? " [🔒 ممتلئة ومقفولة]" : (loc.state === "near" ? " [قرب الامتلاء]" : "")))
                    : " — سعة مفتوحة";
                return '<option value="' + loc.id + '"' + (isFull ? ' disabled' : '') + '>' + (isFull ? '🔒 ' : '') + esc(loc.path_label) + " (" + esc(loc.type_label) + ")" + esc(capMeta) + "</option>";
            }).join("");

            insTree.innerHTML =
                '<div class="f3d-op-section">' +
                    '<div class="f3d-op-section-title"><span>نقل بالرافعة الشوكية</span><span class="f3d-locked-pill">🔒 ' + esc(lot.lot_code) + '</span></div>' +
                    '<div id="f3d-lot-tr-err" class="f3d-error-box" style="display:none;"></div>' +
                    '<form id="f3d-lot-tr-form" class="form-grid" style="gap:0.45rem;">' +
                        '<input type="hidden" name="stock_lot" value="' + lot.lot_id + '">' +
                        '<input type="hidden" name="from_location" value="' + (fromLocId || "") + '">' +
                        lockedBoxHtml("البالتة والمصدر (مقفول)", lot.lot_code + " @ " + lot.location_name) +
                        '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">إلى الموقع</label><select name="to_location" class="form-select" required>' + toLocOpts + '</select></div>' +
                        '<div class="form-group"><label class="form-label">الكمية (كجم)</label><input type="number" step="0.001" min="0.001" name="quantity" class="form-control" required value="' + esc(fmtNum(lot.quantity_kg)) + '"></div>' +
                        '<div class="form-group" style="align-self:end;"><button type="submit" class="btn btn-teal btn-sm" style="width:100%;">تشغيل الرافعة والنقل</button></div>' +
                    '</form>' +
                '</div>';

            insSummary.querySelectorAll(".f3d-open-res-inv-btn").forEach(function (b) {
                b.addEventListener("click", function () {
                    const invId = Number(b.getAttribute("data-inv-id"));
                    if (invId) {
                        selectedInvoiceId = invId;
                        salesCreatingNew = false;
                        salesSubTab = "wizard";
                        salesWizardStep = 4;
                        focusStation("sales", "sales");
                    }
                });
            });
            insSummary.querySelectorAll(".f3d-cancel-res-btn").forEach(function (b) {
                b.addEventListener("click", async function () {
                    const invId = Number(b.getAttribute("data-inv-id"));
                    const custName = b.getAttribute("data-cust") || "";
                    if (!invId) return;
                    setButtonLoading(b, true, b.textContent);
                    try {
                        const res = await postAction(cfg.salesCancelUrlTpl.replace("__ID__", String(invId)), {});
                        if (lockedDraftInvoiceId === invId) lockedDraftInvoiceId = null;
                        applyServerState(res.state);
                        showToast("تم إلغاء الحجز للعميل (" + custName + ") بنجاح.");
                    } catch (err) {
                        showToast(err.message, true);
                        setButtonLoading(b, false, "🔓 إلغاء الحجز");
                    }
                });
            });
            const cartLotBtn = document.getElementById("f3d-lot-cart-btn");
            if (cartLotBtn) {
                cartLotBtn.addEventListener("click", function () {
                    toggleLotEntryInCart(curEntry || { lot: lot, locationId: fromLocId, locationName: lot.location_name });
                    syncUI();
                });
            }
            const sellBtn = document.getElementById("f3d-lot-sell-btn");
            if (sellBtn) {
                sellBtn.addEventListener("click", function () {
                    prefillSaleContext = {
                        productId: lot.product_id,
                        productCode: lot.product_code || "",
                        productName: lot.species_name + " (" + lot.size_name + " / " + lot.grade_name + ")",
                        stockLotId: lot.lot_id,
                        lotCode: lot.lot_code,
                        batchCode: lot.batch_code || "",
                        storageLocationId: fromLocId,
                        locationName: lot.location_name || "",
                        locationPath: lot.location_path || lot.location_name || "",
                        boxCount: lot.box_count,
                        expiryDate: lot.expiry_date || "—",
                        qty: lot.net_available_num > 0 ? lot.net_available_kg : lot.quantity_kg,
                        lockedFromFridge: true,
                    };
                    const openDraft = (lockedDraftInvoiceId && salesInvoices.find(function (inv) { return inv.id === lockedDraftInvoiceId && inv.status === "DRAFT"; }))
                        || salesInvoices.find(function (inv) { return inv.status === "DRAFT"; })
                        || null;
                    if (openDraft) {
                        selectedInvoiceId = openDraft.id;
                        lockedDraftInvoiceId = openDraft.id;
                        salesCreatingNew = false;
                        salesWizardStep = 2;
                    } else {
                        salesCreatingNew = true;
                        salesWizardStep = 1;
                    }
                    focusStation("sales", "sales");
                });
            }
            const backLBtn = document.getElementById("f3d-lot-back-btn");
            if (backLBtn) {
                backLBtn.addEventListener("click", function () {
                    selectedLot = null;
                    drawerMode = "default";
                    syncUI();
                });
            }

            attachAjaxForm("f3d-lot-tr-form", cfg.transferUrl, function (res) {
                const mv = res.movement;
                const fn = nodeById[mv.from_id], tn = nodeById[mv.to_id];
                const p1 = (fn && freezerCenterMap[fn._rootFreezerId || fn.id]) || { x: -2, z: 6 };
                const p2 = (tn && freezerCenterMap[tn._rootFreezerId || tn.id]) || { x: 2, z: 6 };
                activeForkliftAnim = {
                    startTime: timeSec, duration: 2.2,
                    label: "نقل " + mv.quantity_kg + " كجم → " + mv.to_code,
                    fromX: p1.x, fromZ: p1.z, toX: p2.x, toZ: p2.z, color: "#0284c7",
                };
            }, "f3d-lot-tr-err");
        }

        function renderStorageUnitCardHtml(node, btnClass) {
            const stateColor = node.state === "full" ? "#dc2626" : (node.state === "near" ? "#d97706" : "#059669");
            const pct = node.percent !== null && node.percent !== undefined ? Number(node.percent) : null;
            const warnBadge = node.state === "full"
                ? '<span class="badge badge-danger" style="font-size:0.68rem;">🚫 ممتلئة (' + esc(pct) + '%)</span>'
                : (node.state === "near"
                    ? '<span class="badge badge-warning" style="font-size:0.68rem;">⚠️ أوشكت على الامتلاء (' + esc(pct) + '%)</span>'
                    : (pct !== null ? '<span class="badge badge-success" style="font-size:0.68rem;">إشغال ' + esc(pct) + '%</span>' : '<span class="badge badge-neutral" style="font-size:0.68rem;">سعة مفتوحة</span>'));
            const capDetails = node.capacity_kg !== null && node.capacity_kg !== undefined
                ? ('السعة: <strong>' + esc(node.capacity_kg) + ' كجم</strong> &bull; المتبقي: <strong style="color:' + stateColor + ';">' + esc(node.remaining_kg) + ' كجم</strong>')
                : 'سعة غير محددة';
            const childrenBadge = (node.children_count || 0) > 0
                ? ' &bull; <strong>' + esc(node.children_count) + ' تقسيم فرعي (غرف/رفوف)</strong>'
                : '';
            const barHtml = pct !== null
                ? '<div style="width:100%;height:6px;border-radius:999px;background:#e2e8f0;overflow:hidden;margin-top:0.35rem;">' +
                    '<div style="width:' + Math.min(100, Math.max(0, pct)) + '%;height:100%;background:' + stateColor + ';"></div>' +
                  '</div>'
                : '';
            return '<button type="button" class="f3d-list-card ' + esc(btnClass) + ' ' + (Number(node.total_reserved_kg || 0) > 0 ? "is-reserved" : "") + '" data-nid="' + node.id + '" style="width:100%;text-align:right;cursor:pointer;display:block;border-color:' + (node.state !== "normal" ? stateColor : "") + ';">' +
                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;flex-wrap:wrap;">' +
                    '<span><strong>' + esc(node.name) + '</strong> <span class="badge badge-primary" style="font-size:0.68rem;">' + esc(node.type_label) + '</span> ' + warnBadge + '</span>' +
                    '<strong style="color:var(--navy);">' + esc(node.total_used_kg) + ' كجم</strong>' +
                '</div>' +
                '<div style="font-size:0.75rem;color:#475569;margin-top:0.22rem;">' +
                    capDetails + childrenBadge +
                    (Number(node.total_reserved_kg || 0) > 0 ? ' &bull; <span class="f3d-reserved-pill">محجوز ' + esc(node.total_reserved_kg) + ' كجم</span>' : '') +
                '</div>' +
                barHtml +
            '</button>';
        }

        function renderCapacityWarningBannerHtml() {
            if (notifPopupStackEl) return "";
            const list = treeData.near_or_full || [];
            if (!list.length) return "";
            return '<div class="f3d-error-box" style="background:#fffbeb;border-color:#f59e0b;color:#78350f;margin-bottom:0.55rem;">' +
                '<strong>⚠️ تحذير سعة التخزين: مواقع أوشكت على الامتلاء أو امتلأت:</strong>' +
                '<div style="display:flex;flex-wrap:wrap;gap:0.3rem;margin-top:0.3rem;">' +
                    list.map(function (w) {
                        const nidAttr = w.id ? (' data-nid="' + w.id + '"') : '';
                        return '<button type="button" class="btn btn-sm ' + (w.state === "full" ? "btn-danger" : "btn-warning") + ' f3d-warn-jump"' + nidAttr + ' style="font-size:0.72rem;padding:0.15rem 0.45rem;">' +
                            esc(w.name) + ' (' + esc(w.percent) + '% • متبقي ' + esc(w.remaining_kg) + ' كجم)</button>';
                    }).join("") +
                '</div>' +
            '</div>';
        }

        function getShownNotifMap() {
            try {
                return JSON.parse(window.sessionStorage.getItem("ff_shown_notifs_v1") || "{}") || {};
            } catch (_e) {
                return {};
            }
        }
        function hasShownNotif(key) {
            return Boolean(dismissedWarningKeys[key] || getShownNotifMap()[key]);
        }
        function markNotifShown(key) {
            dismissedWarningKeys[key] = true;
            try {
                const map = getShownNotifMap();
                map[key] = true;
                window.sessionStorage.setItem("ff_shown_notifs_v1", JSON.stringify(map));
            } catch (_e) {}
        }
        function appendAutoBubble(el, key) {
            if (!notifPopupStackEl || !el) return;
            markNotifShown(key);
            notifPopupStackEl.appendChild(el);
            window.setTimeout(function () {
                if (el.parentNode) el.remove();
            }, 10000);
        }

        function syncWarningBubbles() {
            if (!notifPopupStackEl) return;
            const capWarnings = treeData.near_or_full || [];
            capWarnings.forEach(function (w) {
                const key = "cap_" + (w.id || w.code) + "_" + w.state;
                if (hasShownNotif(key)) return;
                const isFull = w.state === "full";
                const bEl = document.createElement("div");
                bEl.className = "f3d-bubble-alert " + (isFull ? "is-danger" : "is-warn");
                bEl.innerHTML =
                    '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.4rem;">' +
                        '<div style="font-size:0.8rem;"><strong>' + (isFull ? '🚫 ثلاجة ممتلئة ومقفولة: ' : '⚠️ ثلاجة تقترب من الامتلاء: ') + esc(w.name) + '</strong><br>' +
                        '<span style="font-size:0.74rem;">الإشغال ' + fmtNum(w.percent) + '% &bull; المتبقي ' + fmtNum(w.remaining_kg) + ' كجم</span></div>' +
                        '<button type="button" class="btn btn-sm btn-secondary f3d-bubble-close" style="padding:0.05rem 0.35rem;font-size:0.72rem;">×</button>' +
                    '</div>' +
                    (w.id ? '<button type="button" class="btn btn-sm ' + (isFull ? 'btn-danger' : 'btn-warning') + ' f3d-bubble-jump" style="margin-top:0.35rem;font-size:0.72rem;padding:0.15rem 0.5rem;">فتح الثلاجة &larr;</button>' : '');
                bEl.querySelector(".f3d-bubble-close").addEventListener("click", function () {
                    markNotifShown(key);
                    bEl.remove();
                });
                const jumpB = bEl.querySelector(".f3d-bubble-jump");
                if (jumpB && w.id) {
                    jumpB.addEventListener("click", function () { enterNode(Number(w.id)); });
                }
                appendAutoBubble(bEl, key);
            });

            const pendingDispList = salesInvoices.filter(function (inv) {
                return inv.status === "APPROVED" && inv.items && inv.items.some(function (it) { return parseFloat(it.remaining_kg || "0") > 0.0005; });
            });
            if (pendingDispList.length > 0) {
                const pKey = "dispatch_reminder_" + pendingDispList.map(function (i) { return i.id; }).join("_");
                if (!hasShownNotif(pKey)) {
                    const firstInv = pendingDispList[0];
                    const dueLabel = firstInv.due_date || firstInv.invoice_date || "";
                    const pEl = document.createElement("div");
                    pEl.className = "f3d-bubble-alert is-info";
                    pEl.innerHTML =
                        '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.4rem;">' +
                            '<div style="font-size:0.8rem;"><strong>⏰ تذكير بميعاد الصرف (' + pendingDispList.length + ' فاتورة)</strong><br>' +
                            '<span style="font-size:0.74rem;">' + esc(firstInv.invoice_number) + ' — ' + esc(firstInv.customer_name) + (dueLabel ? (' • الميعاد: <span dir="ltr">' + esc(dueLabel) + '</span>') : '') + '</span></div>' +
                            '<button type="button" class="btn btn-sm btn-secondary f3d-bubble-close" style="padding:0.05rem 0.35rem;font-size:0.72rem;">×</button>' +
                        '</div>' +
                        '<button type="button" class="btn btn-sm btn-teal f3d-bubble-disp" style="margin-top:0.35rem;font-size:0.72rem;padding:0.15rem 0.5rem;">فتح الصرف &larr;</button>';
                    pEl.querySelector(".f3d-bubble-close").addEventListener("click", function () {
                        markNotifShown(pKey);
                        pEl.remove();
                    });
                    pEl.querySelector(".f3d-bubble-disp").addEventListener("click", function () {
                        salesSubTab = "pending_dispatch";
                        focusStation("sales", "sales");
                    });
                    appendAutoBubble(pEl, pKey);
                }
            }
            if ((hudData.receiving_active || 0) > 0) {
                const rKey = "rcv_active_" + hudData.receiving_active;
                if (!hasShownNotif(rKey)) {
                    const rEl = document.createElement("div");
                    rEl.className = "f3d-bubble-alert is-warn";
                    rEl.innerHTML =
                        '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.4rem;">' +
                            '<div style="font-size:0.8rem;"><strong>📥 دفعات استلام قيد الفحص (' + hudData.receiving_active + ')</strong><br>' +
                            '<span style="font-size:0.74rem;">توجد دفعات استلام بانتظار استكمال الجودة والإتمام.</span></div>' +
                            '<button type="button" class="btn btn-sm btn-secondary f3d-bubble-close" style="padding:0.05rem 0.35rem;font-size:0.72rem;">×</button>' +
                        '</div>' +
                        '<button type="button" class="btn btn-sm btn-warning f3d-bubble-rcv" style="margin-top:0.35rem;font-size:0.72rem;padding:0.15rem 0.5rem;">فتح الجودة والفرز &larr;</button>';
                    rEl.querySelector(".f3d-bubble-close").addEventListener("click", function () {
                        markNotifShown(rKey);
                        rEl.remove();
                    });
                    rEl.querySelector(".f3d-bubble-rcv").addEventListener("click", function () {
                        focusStation("qc", "qc");
                    });
                    appendAutoBubble(rEl, rKey);
                }
            }
        }

        function toggleLotEntryInCart(entry) {
            if (!entry || !entry.lot) return;
            const lot = entry.lot;
            const existingIdx = freezerSaleCart.findIndex(function (c) { return c.balance_id === lot.balance_id; });
            if (existingIdx !== -1) {
                freezerSaleCart.splice(existingIdx, 1);
                showToast("تمت إزالة " + lot.lot_code + " من سلة الفاتورة.");
                return;
            }
            if (lot.status !== "AVAILABLE" || Number(lot.net_available_num || 0) <= 0.0005) {
                showToast("هذا البالتة غير متاح للبيع الحر حالياً.", true);
                return;
            }
            const pObj = activeProducts.find(function (p) { return p.id === lot.product_id; });
            const pName = pObj ? (pObj.species_name + " (" + pObj.size_name + " / " + pObj.grade_name + ")") : (lot.species_name + " (" + lot.size_name + " / " + lot.grade_name + ")");
            freezerSaleCart.push({
                balance_id: lot.balance_id,
                lot_id: lot.lot_id,
                lot_code: lot.lot_code,
                batch_code: lot.batch_code || "",
                product_id: lot.product_id,
                product_code: lot.product_code || "",
                product_name: pName,
                storage_location_id: entry.locationId,
                location_name: entry.locationName || lot.location_name || "",
                location_path: lot.location_path || entry.locationName || lot.location_name || "",
                box_count: lot.box_count,
                expiry_date: lot.expiry_date || "—",
                max_qty_num: Number(lot.net_available_num || lot.quantity_num || 0),
                qty: fmtNum(lot.net_available_kg || lot.quantity_kg),
                unit_price: defaultSellingPriceForProduct(lot.product_id),
                discount_amount: "0",
            });
            showToast("أُضيف " + pName + " | بالتة: " + lot.lot_code + (lot.batch_code ? (" | دفعة: " + lot.batch_code) : "") + " إلى سلة الفاتورة.");
        }

        function renderLotCartToggleBtnHtml(lt) {
            if (!lt || lt.status !== "AVAILABLE" || Number(lt.net_available_num || 0) <= 0.0005) {
                return '<span class="badge badge-neutral" style="font-size:0.68rem;">غير متاح للبيع</span>';
            }
            const inCart = freezerSaleCart.some(function (c) { return c.balance_id === lt.balance_id; });
            return '<button type="button" class="btn btn-sm ' + (inCart ? "btn-success" : "btn-outline") + ' f3d-cart-toggle-btn" data-bid="' + lt.balance_id + '" style="padding:0.2rem 0.48rem;font-size:0.72rem;white-space:nowrap;">' +
                (inCart ? "☑ محدد للفاتورة" : "☐ تحديد للفاتورة") +
            '</button>';
        }

        function renderFreezerSaleCartCardHtml() {
            if (!freezerSaleCart.length) return "";
            let totalKg = 0;
            const prodSeen = {};
            let hasMergedProd = false;
            freezerSaleCart.forEach(function (c) {
                totalKg += parseFloat(c.qty || "0") || 0;
                if (prodSeen[c.product_id]) hasMergedProd = true;
                prodSeen[c.product_id] = true;
            });
            const custOpts = activeCustomers.map(function (c) {
                return '<option value="' + c.id + '" data-cur="' + (c.default_currency_id || "") + '" data-type="' + esc(c.customer_type) + '" data-country="' + esc(c.country || "") + '">' + esc(c.name) + " (" + esc(c.customer_type_label) + ")</option>";
            }).join("");
            const curOpts = currencies.map(function (c) {
                return '<option value="' + c.id + '" data-rate="' + esc(c.default_rate) + '" data-base="' + (c.is_base_currency ? "1" : "0") + '" data-code="' + esc(c.code) + '" data-base-code="' + esc(c.base_currency_code || "") + '" data-updated="' + esc(c.rate_updated_at || c.rate_updated_date || "") + '" data-is-today="' + (c.rate_is_today ? "1" : "0") + '">' + esc(c.name_ar) + " (" + esc(c.code) + ")</option>";
            }).join("");
            const termsHtml = deliveryTerms.length ? deliveryTerms.map(function (t) {
                return '<label class="term-option-card" style="padding:0.2rem 0.45rem;font-size:0.74rem;"><input type="checkbox" name="delivery_terms" value="' + t.id + '"> ' + esc(t.name_ar) + '</label>';
            }).join("") : '';

            const rowsHtml = freezerSaleCart.map(function (c, i) {
                return '<div class="f3d-list-card" style="padding:0.45rem 0.55rem;margin-bottom:0.35rem;border-right:3px solid #0f766e;">' +
                    '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.35rem;">' +
                        '<div style="font-size:0.78rem;">' +
                            '<strong>' + (i + 1) + '. ' + esc(c.product_name) + '</strong>' + (c.product_code ? (' <span class="mono muted">(' + esc(c.product_code) + ')</span>') : '') + '<br>' +
                            '<span style="color:#0f766e;font-size:0.72rem;font-weight:700;">بالتة: <span class="mono">' + esc(c.lot_code) + ' 🔒</span>' +
                            (c.batch_code ? (' &bull; دفعة: <span class="mono">' + esc(c.batch_code) + ' 🔒</span>') : '') +
                            ' &bull; موقع: ' + esc(c.location_path || c.location_name) + ' 🔒</span><br>' +
                            '<span style="color:#64748b;font-size:0.71rem;">متاح حر: ' + fmtNum(c.max_qty_num) + ' كجم' +
                            (c.box_count ? (' &bull; ' + esc(c.box_count) + ' صندوق') : '') +
                            (c.expiry_date && c.expiry_date !== "—" ? (' &bull; صلاحية: ' + esc(c.expiry_date)) : '') + '</span>' +
                        '</div>' +
                        '<button type="button" class="btn btn-sm btn-secondary f3d-cart-rm-btn" data-bid="' + c.balance_id + '" style="padding:0.12rem 0.4rem;color:#dc2626;">×</button>' +
                    '</div>' +
                    '<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:0.35rem;margin-top:0.32rem;">' +
                        '<div><label style="font-size:0.7rem;color:#475569;font-weight:700;">الكمية (كجم)</label><input type="number" step="0.001" min="0.001" max="' + esc(c.max_qty_num) + '" class="form-control f3d-cart-qty" data-bid="' + c.balance_id + '" value="' + esc(fmtNum(c.qty)) + '"></div>' +
                        '<div><label style="font-size:0.7rem;color:#475569;font-weight:700;">سعر الوحدة</label><input type="number" step="0.0001" min="0" class="form-control f3d-cart-price" data-bid="' + c.balance_id + '" value="' + esc(fmtNum(c.unit_price)) + '"></div>' +
                        '<div><label style="font-size:0.7rem;color:#475569;font-weight:700;">الخصم</label><input type="number" step="0.001" min="0" class="form-control f3d-cart-discount" data-bid="' + c.balance_id + '" value="' + esc(fmtNum(c.discount_amount || "0")) + '"></div>' +
                    '</div>' +
                '</div>';
            }).join("");

            const cartExpOpts = expenseTypes.length ? (
                '<option value="">— بدون مصروف إضافي —</option>' +
                expenseTypes.map(function (et) {
                    return '<option value="' + et.id + '" data-price="' + esc(et.default_unit_price || "0") + '">' + esc(et.name_ar) + ' (' + fmtNum(et.default_unit_price || "0") + ')</option>';
                }).join("")
            ) : "";
            const cartExpHtml = expenseTypes.length ? (
                '<div class="form-group" style="grid-column:1/-1;background:#ffffff;border:1px solid #cbd5e1;border-radius:10px;padding:0.5rem;">' +
                    '<div style="font-size:0.78rem;font-weight:800;color:var(--navy);margin-bottom:0.3rem;">➕ مصروفات إضافية على الفاتورة (اختياري)</div>' +
                    '<div class="form-grid" style="gap:0.35rem;">' +
                        '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">نوع المصروف</label><select name="initial_expense_type" id="f3d-cart-exp-type" class="form-select">' + cartExpOpts + '</select></div>' +
                        '<div class="form-group"><label class="form-label">الكمية</label><input type="number" step="0.001" min="0.001" name="initial_expense_qty" class="form-control" value="1"></div>' +
                        '<div class="form-group"><label class="form-label">سعر المصروف (تلقائي)</label><input type="number" step="0.0001" min="0" name="initial_expense_price" id="f3d-cart-exp-price" class="form-control" value="0"></div>' +
                    '</div>' +
                '</div>'
            ) : "";

            return '<div class="f3d-op-section" style="border:2px solid #0f766e;background:#f0fdfa;">' +
                '<div class="f3d-op-section-title">' +
                    '<span>🛒 سلة الفاتورة التلقائية (' + freezerSaleCart.length + ' بالتة • ' + fmtNum(totalKg.toFixed(3)) + ' كجم)</span>' +
                    '<button type="button" id="f3d-cart-clear-btn" class="btn btn-sm btn-secondary" style="font-size:0.72rem;padding:0.15rem 0.45rem;color:#dc2626;">إفراغ</button>' +
                '</div>' +
                rowsHtml +
                (hasMergedProd ? '<div style="font-size:0.74rem;color:#0369a1;font-weight:700;margin-bottom:0.4rem;">📦 سيتم تجميع بالتات نفس المنتج في بند واحد مجمع داخل الفاتورة تلقائياً.</div>' : '') +
                '<div id="f3d-cart-inv-err" class="f3d-error-box" style="display:none;"></div>' +
                '<form id="f3d-cart-inv-form" class="form-grid">' +
                    '<div class="form-group"><label class="form-label">رقم الفاتورة</label><input type="text" name="invoice_number" class="form-control" required value="' + esc(suggestedArabicCode("فاتورة")) + '"></div>' +
                    '<div class="form-group"><label class="form-label">العميل</label><select name="customer" id="f3d-cart-cust" class="form-select" required>' + custOpts + '</select></div>' +
                    '<div class="form-group"><label class="form-label">نوع البيع</label><select name="sale_type" id="f3d-cart-type" class="form-select" required><option value="LOCAL">محلي</option><option value="EXPORT">تصدير</option></select></div>' +
                    '<div class="form-group"><label class="form-label">العملة</label><select name="currency" id="f3d-cart-cur" class="form-select" required>' + curOpts + '</select></div>' +
                    '<input type="hidden" name="invoice_date" value="' + esc(nowInputValue(0)) + '">' +
                    '<div class="form-group"><label class="form-label">نوع السداد</label><select name="payment_type" class="form-select"><option value="CREDIT">آجل</option><option value="PAID">مدفوعة بالكامل</option></select></div>' +
                    '<div class="form-group"><label class="form-label">الوجهة (الدولة)</label><input type="text" name="destination_country" id="f3d-cart-dest" class="form-control" placeholder="مثال: الإمارات"></div>' +
                    '<div class="form-group"><label class="form-label">رقم الحاوية</label><input type="text" name="container_number" class="form-control" dir="ltr" placeholder="اختياري"></div>' +
                    '<div class="form-group"><label class="form-label">إنكوترمز</label><input type="text" name="incoterm" class="form-control" dir="ltr" placeholder="FOB / CIF"></div>' +
                    '<div class="form-group"><label class="form-label">سعر الصرف (مقابل العملة الأساسية)</label><div id="f3d-cart-rate-banner" class="f3d-rate-lock-banner" style="display:none;"></div><input type="number" step="0.0000000001" min="0.0000000001" name="exchange_rate" id="f3d-cart-rate" class="form-control" dir="ltr" placeholder="تلقائي"></div>' +
                    (termsHtml ? '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">شروط التسليم</label><div style="display:flex;flex-wrap:wrap;gap:0.25rem;">' + termsHtml + '</div></div>' : '') +
                    cartExpHtml +
                    '<label style="grid-column:1/-1;display:flex;align-items:center;gap:0.4rem;font-size:0.78rem;font-weight:700;cursor:pointer;"><input type="checkbox" name="auto_approve" value="1" checked> اعتماد الفاتورة وحجز الكميات بالثلاجة فور الإنشاء 🔒</label>' +
                    '<div style="grid-column:1/-1;"><button type="submit" class="btn btn-primary btn-sm" style="width:100%;">إنشاء الفاتورة تلقائياً بكل المنتجات المحددة (' + Object.keys(prodSeen).length + ' بند) ⚡</button></div>' +
                '</form>' +
            '</div>';
        }

        function bindFreezerSaleCartEvents() {
            insSummary.querySelectorAll(".f3d-cart-rm-btn").forEach(function (b) {
                b.addEventListener("click", function () {
                    const bid = Number(b.getAttribute("data-bid"));
                    freezerSaleCart = freezerSaleCart.filter(function (c) { return c.balance_id !== bid; });
                    renderDefaultOverview();
                });
            });
            const clearBtn = document.getElementById("f3d-cart-clear-btn");
            if (clearBtn) {
                clearBtn.addEventListener("click", function () {
                    freezerSaleCart = [];
                    renderDefaultOverview();
                });
            }
            insSummary.querySelectorAll(".f3d-cart-qty").forEach(function (inp) {
                inp.addEventListener("input", function () {
                    const bid = Number(inp.getAttribute("data-bid"));
                    const c = freezerSaleCart.find(function (x) { return x.balance_id === bid; });
                    if (c) c.qty = inp.value;
                });
            });
            insSummary.querySelectorAll(".f3d-cart-price").forEach(function (inp) {
                inp.addEventListener("input", function () {
                    const bid = Number(inp.getAttribute("data-bid"));
                    const c = freezerSaleCart.find(function (x) { return x.balance_id === bid; });
                    if (c) c.unit_price = inp.value;
                });
            });
            insSummary.querySelectorAll(".f3d-cart-discount").forEach(function (inp) {
                inp.addEventListener("input", function () {
                    const bid = Number(inp.getAttribute("data-bid"));
                    const c = freezerSaleCart.find(function (x) { return x.balance_id === bid; });
                    if (c) c.discount_amount = inp.value;
                });
            });
            const cExpType = document.getElementById("f3d-cart-exp-type");
            const cExpPrice = document.getElementById("f3d-cart-exp-price");
            if (cExpType && cExpPrice) {
                cExpType.addEventListener("change", function () {
                    const opt = cExpType.options[cExpType.selectedIndex];
                    const p = opt ? opt.getAttribute("data-price") : "";
                    cExpPrice.value = p ? fmtNum(p) : "0";
                });
            }
            const cCust = document.getElementById("f3d-cart-cust");
            const cCur = document.getElementById("f3d-cart-cur");
            const cType = document.getElementById("f3d-cart-type");
            const cRate = document.getElementById("f3d-cart-rate");
            const cRateBanner = document.getElementById("f3d-cart-rate-banner");
            function syncCartRate() {
                if (!cCur || !cRate) return;
                const opt = cCur.options[cCur.selectedIndex];
                if (!opt) return;
                const isBase = opt.getAttribute("data-base") === "1";
                const rateVal = opt.getAttribute("data-rate") || "";
                const curCode = opt.getAttribute("data-code") || "";
                const baseCode = opt.getAttribute("data-base-code") || "";
                const updatedStr = opt.getAttribute("data-updated") || "";
                const isToday = opt.getAttribute("data-is-today") === "1";
                if (isBase) {
                    cRate.value = "1";
                    cRate.readOnly = true;
                    cRate.style.background = "#f1f5f9";
                } else if (rateVal) {
                    cRate.value = rateVal;
                    cRate.readOnly = true;
                    cRate.style.background = "#f1f5f9";
                } else {
                    cRate.value = "";
                    cRate.readOnly = false;
                    cRate.style.background = "";
                }
                if (cRateBanner) {
                    cRateBanner.style.display = "block";
                    if (isBase) {
                        cRateBanner.className = "f3d-rate-lock-banner is-base";
                        cRateBanner.textContent = "🔒 العملة الأساسية (" + curCode + ") — سعر الصرف مقفل على 1";
                    } else if (!rateVal) {
                        cRateBanner.className = "f3d-rate-lock-banner is-missing";
                        cRateBanner.textContent = "⚠️ تحذير: لا يوجد سعر صرف مسجل لعملة " + curCode + " مقابل (" + baseCode + ")";
                    } else if (!isToday) {
                        cRateBanner.className = "f3d-rate-lock-banner is-warn";
                        cRateBanner.textContent = "⚠️ تحذير: آخر تحديث للسعر بتاريخ " + updatedStr + " وليس بتاريخ اليوم!";
                    } else {
                        cRateBanner.className = "f3d-rate-lock-banner is-ok";
                        cRateBanner.textContent = "🔒 مقفل على (" + baseCode + ") — آخر تحديث اليوم: " + updatedStr;
                    }
                }
            }
            const cCartDest = document.getElementById("f3d-cart-dest");
            if (cCust && cCur && cType) {
                cCust.addEventListener("change", function () {
                    const opt = cCust.options[cCust.selectedIndex];
                    if (!opt) return;
                    if (opt.getAttribute("data-cur")) cCur.value = opt.getAttribute("data-cur");
                    if (opt.getAttribute("data-type")) cType.value = opt.getAttribute("data-type");
                    if (cCartDest && opt.getAttribute("data-country")) cCartDest.value = opt.getAttribute("data-country");
                    syncCartRate();
                });
            }
            if (cCur) { cCur.addEventListener("change", syncCartRate); syncCartRate(); }

            const cartForm = document.getElementById("f3d-cart-inv-form");
            if (cartForm) {
                cartForm.addEventListener("submit", async function (ev) {
                    ev.preventDefault();
                    const errBox = document.getElementById("f3d-cart-inv-err");
                    if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
                    const btn = cartForm.querySelector("button[type='submit']");
                    const orig = btn ? btn.textContent : "";
                    setButtonLoading(btn, true, orig);
                    try {
                        const fd = new FormData(cartForm);
                        const payloadItems = freezerSaleCart.map(function (c) {
                            return {
                                product_id: c.product_id,
                                stock_lot_id: c.lot_id,
                                storage_location_id: c.storage_location_id,
                                quantity: c.qty,
                                unit_price: c.unit_price || "1",
                                discount_amount: c.discount_amount || "0",
                            };
                        });
                        fd.append("items_json", JSON.stringify(payloadItems));
                        const res = await postAction(cfg.salesQuickCreateUrl, fd);
                        freezerSaleCart = [];
                        if (res.invoice_id) {
                            selectedInvoiceId = res.invoice_id;
                            lockedDraftInvoiceId = res.auto_approved ? null : res.invoice_id;
                            salesCreatingNew = false;
                            salesWizardStep = res.auto_approved ? 4 : 3;
                        }
                        applyServerState(res.state);
                        showToast(res.message);
                        focusStation("sales", "sales");
                    } catch (err) {
                        if (errBox) { errBox.textContent = err.message; errBox.style.display = "block"; }
                        else showToast(err.message, true);
                        setButtonLoading(btn, false, orig);
                    }
                });
            }

            insTree.querySelectorAll(".f3d-cart-toggle-btn").forEach(function (b) {
                b.addEventListener("click", function (ev) {
                    ev.stopPropagation();
                    const bid = Number(b.getAttribute("data-bid"));
                    const hit = allFreezerLots.find(function (e) { return e.lot.balance_id === bid; });
                    if (hit) {
                        toggleLotEntryInCart(hit);
                        renderDefaultOverview();
                    }
                });
            });
        }

        function buildFreezerSitemapHtml(activeNodeId, activeBatchCode, openByDefault) {
            function walkSitemap(list, depth) {
                if (!list || !list.length) return "";
                return list.map(function (n) {
                    const isCur = Number(n.id) === Number(activeNodeId) && !activeBatchCode;
                    const icon = depth === 0 ? "❄️" : (depth === 1 ? "🚪" : "📦");
                    const capTxt = n.capacity_kg !== null && n.capacity_kg !== undefined ? (fmtNum(n.percent) + "%") : "مفتوحة";
                    const batches = groupLotsByBatch(n.direct_lots || []);
                    const batchPills = batches.length ? (
                        '<div class="f3d-sm-batches">' +
                            batches.map(function (bg) {
                                const isCurBatch = Number(n.id) === Number(activeNodeId) && activeBatchCode === bg.batch_code;
                                return '<button type="button" class="f3d-sm-batch' + (isCurBatch ? ' is-current' : '') + '" data-sm-nid="' + n.id + '" data-sm-batch="' + esc(bg.batch_code) + '">' +
                                    '<span>📦 ' + esc(bg.batch_code) + ' (' + fmtNum(bg.total_kg) + ' كجم)' + (bg.has_reserved ? ' 🔒' : '') + '</span>' +
                                '</button>';
                            }).join("") +
                        '</div>'
                    ) : "";
                    const childrenHtml = (n.children && n.children.length)
                        ? ('<div class="f3d-sitemap-branch">' + walkSitemap(n.children, depth + 1) + '</div>')
                        : "";
                    return '<div style="display:flex;flex-direction:column;gap:4px;">' +
                        '<button type="button" class="f3d-sm-node' + (isCur ? ' is-current' : '') + '" data-sm-nid="' + n.id + '">' +
                            '<span>' + icon + ' ' + esc(n.name) + ' <span style="opacity:0.75;font-size:0.72rem;">(' + esc(n.type_label) + ')</span></span>' +
                            '<span class="badge ' + (n.state === "full" ? "badge-danger" : (n.state === "near" ? "badge-warning" : "badge-secondary")) + '" style="font-size:0.68rem;">' + esc(capTxt) + '</span>' +
                        '</button>' +
                        batchPills +
                        childrenHtml +
                    '</div>';
                }).join("");
            }
            return '<details class="f3d-sitemap-card"' + (openByDefault ? ' open' : '') + '>' +
                '<summary style="cursor:pointer;font-weight:800;font-size:0.84rem;color:var(--navy);">🗺️ خريطة الثلاجات الأم والأقسام (Sitemap)</summary>' +
                '<div class="f3d-sitemap-tree">' +
                    walkSitemap(freezers, 0) +
                '</div>' +
            '</details>';
        }

        function bindFreezerSitemapEvents(containerEl) {
            if (!containerEl) return;
            containerEl.querySelectorAll(".f3d-sm-root").forEach(function (b) {
                b.addEventListener("click", function () {
                    focusStation("freezers", null);
                });
            });
            containerEl.querySelectorAll(".f3d-sm-node").forEach(function (b) {
                b.addEventListener("click", function () {
                    const nid = Number(b.getAttribute("data-sm-nid"));
                    if (nid) enterNode(nid);
                });
            });
            containerEl.querySelectorAll(".f3d-sm-batch").forEach(function (b) {
                b.addEventListener("click", function () {
                    const nid = Number(b.getAttribute("data-sm-nid"));
                    const bcode = b.getAttribute("data-sm-batch") || "";
                    if (nid && bcode) {
                        currentNodeId = nid;
                        currentRoomBatchKey = nid + "::" + bcode;
                        drawerMode = "default";
                        syncUI();
                    }
                });
            });
        }

        function renderDefaultOverview() {
            const node = currentNodeId ? nodeById[currentNodeId] : null;
            if (node) {
                const activeBg = getRoomActiveBatchGroup(node);
                if (activeBg) {
                    insTitle.textContent = "دفعة " + activeBg.batch_code;
                    insBadge.textContent = activeBg.lots.length + " منتج/بالتة";
                    insBadge.className = "badge badge-success";
                    insSummary.innerHTML =
                        renderFreezerSaleCartCardHtml() +
                        buildFreezerSitemapHtml(node.id, activeBg.batch_code, true) +
                        '<div class="f3d-op-section">' +
                            '<div style="font-size:0.82rem;margin-bottom:0.45rem;">' +
                                '<strong>الموقع:</strong> ' + esc(node.name) + '<br>' +
                                '<strong>إجمالي الدفعة:</strong> ' + esc(activeBg.total_kg) + ' كجم &bull; ' +
                                '<span style="color:#b45309;font-weight:700;">محجوز: ' + esc(activeBg.reserved_kg) + ' كجم</span> &bull; ' +
                                '<span style="color:#047857;font-weight:700;">متاح حر: ' + esc(activeBg.free_kg) + ' كجم</span>' +
                            '</div>' +
                            '<button type="button" id="f3d-exit-batch-btn" class="btn btn-sm btn-secondary" style="width:100%;">← رجوع لكل دفعات ' + esc(node.name) + '</button>' +
                        '</div>';

                    let prodListHtml = activeBg.lots.map(function (lt) {
                        return '<div class="f3d-list-card ' + (lt.is_reserved ? "is-reserved" : "") + '" style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;flex-wrap:wrap;">' +
                            '<button type="button" class="f3d-tree-lot" data-bid="' + lt.balance_id + '" style="background:none;border:0;padding:0;text-align:right;cursor:pointer;flex:1;min-width:140px;color:inherit;font-family:inherit;">' +
                                '<strong>' + esc(lt.species_name) + ' • ' + esc(lt.size_name) + ' • ' + esc(lt.grade_name) + '</strong><br>' +
                                '<span style="font-size:0.75rem;color:#64748b;">' + esc(lt.lot_code) + ' (' + esc(lt.box_count) + ' صندوق) &bull; ' + fmtNum(lt.quantity_kg) + ' كجم</span>' +
                                (lt.is_reserved ? (' <span class="f3d-reserved-pill">🔒 محجوز' + (lt.reserving_invoices && lt.reserving_invoices[0] ? (' باسم ' + esc(lt.reserving_invoices[0].customer_name) + (lt.reserving_invoices[0].notes ? (' • 📝 ' + esc(lt.reserving_invoices[0].notes)) : '')) : '') + ' (' + fmtNum(lt.reserved_kg) + ')</span>') : '') +
                            '</button>' +
                            renderLotCartToggleBtnHtml(lt) +
                        '</div>';
                    }).join("");
                    insTree.innerHTML = prodListHtml || '<p class="muted">لا توجد منتجات في هذه الدفعة.</p>';

                    const exitBatchBtn = document.getElementById("f3d-exit-batch-btn");
                    if (exitBatchBtn) {
                        exitBatchBtn.addEventListener("click", function () { enterNode(node.id); });
                    }
                    insTree.querySelectorAll(".f3d-tree-lot").forEach(function (b) {
                        b.addEventListener("click", function () {
                            const bid = Number(b.getAttribute("data-bid"));
                            const hit = allFreezerLots.find(function (e) { return e.lot.balance_id === bid; });
                            if (hit) { selectedLot = hit.lot; drawerMode = "lot"; syncUI(); }
                        });
                    });
                    bindFreezerSaleCartEvents();
                    bindFreezerSitemapEvents(insSummary);
                    stripIntegerZerosInContainer(insSummary);
                    stripIntegerZerosInContainer(insTree);
                    return;
                }

                const batches = groupLotsByBatch(node.direct_lots || []);
                insTitle.textContent = node.name;
                insBadge.textContent = node.type_label;
                insBadge.className = "badge badge-primary";
                const nodeStateColor = node.state === "full" ? "#dc2626" : (node.state === "near" ? "#d97706" : "#059669");
                const nodeWarnHtml = node.state === "full"
                    ? '<div class="f3d-error-box" style="margin-top:0.4rem;">🚫 تحذير: هذه الوحدة ممتلئة بالكامل (' + esc(node.percent) + '%) — لا يمكن إدخال كميات إضافية إليها.</div>'
                    : (node.state === "near"
                        ? '<div class="f3d-error-box" style="background:#fffbeb;border-color:#f59e0b;color:#78350f;margin-top:0.4rem;">⚠️ تحذير: أوشكت هذه الوحدة على الامتلاء (' + esc(node.percent) + '% • متبقي ' + esc(node.remaining_kg) + ' كجم).</div>'
                        : '');
                const nodeCapLine = node.capacity_kg !== null && node.capacity_kg !== undefined
                    ? ('<div style="font-size:0.81rem;margin-top:0.25rem;">السعة: <strong>' + esc(node.capacity_kg) + ' كجم</strong> &bull; نسبة الإشغال: <strong style="color:' + nodeStateColor + ';">' + esc(node.percent) + '%</strong> &bull; المتبقي: <strong style="color:' + nodeStateColor + ';">' + esc(node.remaining_kg) + ' كجم</strong></div>' +
                       '<div style="width:100%;height:7px;border-radius:999px;background:#e2e8f0;overflow:hidden;margin-top:0.35rem;"><div style="width:' + Math.min(100, Math.max(0, Number(node.percent || 0))) + '%;height:100%;background:' + nodeStateColor + ';"></div></div>')
                    : '<div class="muted" style="font-size:0.8rem;margin-top:0.2rem;">السعة: مفتوحة</div>';
                const addSubHtml = (node.allowed_child_types && node.allowed_child_types.length)
                    ? ('<a href="' + esc(node.create_child_url) + '" class="btn btn-sm btn-teal" style="margin-top:0.45rem;">+ إضافة غرفة / رف فرعي داخل ' + esc(node.name) + '</a>')
                    : '';
                insSummary.innerHTML =
                    renderFreezerSaleCartCardHtml() +
                    renderCapacityWarningBannerHtml() +
                    buildFreezerSitemapHtml(node.id, "", true) +
                    '<div class="f3d-op-section">' +
                        '<div>المستخدم: <strong>' + esc(node.total_used_kg) + ' كجم</strong> &bull; <span style="color:#b45309;font-weight:700;">محجوز: ' + esc(node.total_reserved_kg || "0.000") + ' كجم</span> &bull; <span style="color:#047857;font-weight:700;">متاح حر: ' + esc(node.total_free_kg || node.total_used_kg) + ' كجم</span></div>' +
                        nodeCapLine +
                        nodeWarnHtml +
                        addSubHtml +
                    '</div>';

                let listHtml = '';
                (node.children || []).forEach(function (c) {
                    listHtml += renderStorageUnitCardHtml(c, "f3d-tree-node");
                });
                batches.forEach(function (bg) {
                    const lotsInsideHtml = bg.lots.map(function (lt) {
                        return '<div class="f3d-list-card ' + (lt.is_reserved ? "is-reserved" : "") + '" style="display:flex;justify-content:space-between;align-items:center;gap:0.35rem;flex-wrap:wrap;margin:0.25rem 0 0;padding:0.35rem 0.55rem;background:#ffffff;">' +
                            '<button type="button" class="f3d-tree-lot" data-bid="' + lt.balance_id + '" style="background:none;border:0;padding:0;text-align:right;cursor:pointer;flex:1;min-width:140px;color:inherit;font-family:inherit;">' +
                                '<strong>' + esc(lt.lot_code) + '</strong> &bull; <span style="font-size:0.78rem;">' + esc(lt.species_name) + ' (' + esc(lt.size_name) + ' / ' + esc(lt.grade_name) + ')</span>' +
                                ' <span style="font-size:0.73rem;color:#64748b;">(' + fmtNum(lt.quantity_kg) + ' كجم)</span>' +
                                (lt.is_reserved ? (' <span class="f3d-reserved-pill">🔒 محجوز' + (lt.reserving_invoices && lt.reserving_invoices[0] ? (' باسم ' + esc(lt.reserving_invoices[0].customer_name) + (lt.reserving_invoices[0].notes ? (' • 📝 ' + esc(lt.reserving_invoices[0].notes)) : '')) : '') + ' (' + fmtNum(lt.reserved_kg) + ')</span>') : '') +
                            '</button>' +
                            renderLotCartToggleBtnHtml(lt) +
                        '</div>';
                    }).join("");
                    listHtml += '<div class="f3d-op-section" style="padding:0.55rem;margin-bottom:0.55rem;' + (bg.has_reserved ? 'border-color:#f59e0b;background:#fffbeb;' : '') + '">' +
                        '<button type="button" class="f3d-list-card f3d-node-batch-btn ' + (bg.has_reserved ? "is-reserved" : "") + '" data-batch-id="' + esc(bg.batch_id || "") + '" data-batch-code="' + esc(bg.batch_code) + '" style="width:100%;text-align:right;cursor:pointer;display:flex;justify-content:space-between;align-items:center;gap:0.45rem;margin-bottom:0.2rem;">' +
                        '<div><strong>📦 دفعة ' + esc(bg.batch_code) + '</strong> <span class="badge badge-primary" style="font-size:0.7rem;">' + bg.lots.length + ' بالتة</span>' +
                        (bg.has_reserved ? ' <span class="f3d-reserved-pill">محجوز ' + esc(bg.reserved_kg) + '</span>' : '') +
                        '<br><span style="font-size:0.75rem;color:#64748b;">' + esc(bg.species_names.join("، ")) + ' &larr; فتح الدفعة في 3D</span></div>' +
                        '<span style="font-weight:800;">' + esc(bg.total_kg) + ' كجم</span></button>' +
                        lotsInsideHtml +
                    '</div>';
                });
                insTree.innerHTML = listHtml || '<p class="muted">هذا الموقع فارغ حالياً.</p>';

                insSummary.querySelectorAll(".f3d-warn-jump").forEach(function (b) {
                    b.addEventListener("click", function () {
                        const nid = Number(b.getAttribute("data-nid"));
                        if (nid) enterNode(nid);
                    });
                });
                insTree.querySelectorAll(".f3d-tree-node").forEach(function (b) {
                    b.addEventListener("click", function () { enterNode(Number(b.getAttribute("data-nid"))); });
                });
                insTree.querySelectorAll(".f3d-node-batch-btn").forEach(function (b) {
                    b.addEventListener("click", function () {
                        const rawBid = b.getAttribute("data-batch-id");
                        const bCode = b.getAttribute("data-batch-code") || "";
                        enterFreezerBatch(node.id, rawBid ? Number(rawBid) : null, bCode);
                    });
                });
                insTree.querySelectorAll(".f3d-tree-lot").forEach(function (b) {
                    b.addEventListener("click", function () {
                        const bid = Number(b.getAttribute("data-bid"));
                        const hit = allFreezerLots.find(function (e) { return e.lot.balance_id === bid; });
                        if (hit) { selectedLot = hit.lot; drawerMode = "lot"; syncUI(); }
                    });
                });
                bindFreezerSaleCartEvents();
                bindFreezerSitemapEvents(insSummary);
                stripIntegerZerosInContainer(insSummary);
                stripIntegerZerosInContainer(insTree);
                return;
            }

            if (showAllProducts) {
                insTitle.textContent = "📦 كل المنتجات والبالتات داخل الفريزرات";
                insBadge.textContent = allFreezerLots.length + " بالتة مخزن";
                insBadge.className = "badge badge-primary";

                const fridgeOpts = freezers.map(function (f) {
                    return '<option value="' + f.id + '">' + esc(f.name) + ' (' + fmtNum(f.total_used_kg) + ' كجم)</option>';
                }).join("");

                insSummary.innerHTML =
                    renderFreezerSaleCartCardHtml() +
                    renderCapacityWarningBannerHtml() +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>تصفية المنتجات داخل الثلاجات</span><span class="badge badge-info">بحث فوري</span></div>' +
                        '<div class="form-grid">' +
                            '<div class="form-group" style="grid-column:1/-1;"><label class="form-label">بحث بالمنتج أو البالتة أو الدفعة أو الثلاجة</label><input type="search" id="f3d-allprod-search" class="form-control" placeholder="اكتب اسم السمك، كود البالتة، رقم الدفعة..."></div>' +
                            '<div class="form-group"><label class="form-label">الثلاجة الرئيسية</label><select id="f3d-allprod-fridge" class="form-select"><option value="all">كل الثلاجات (' + freezers.length + ')</option>' + fridgeOpts + '</select></div>' +
                            '<div class="form-group"><label class="form-label">حالة البيع</label><select id="f3d-allprod-status" class="form-select"><option value="all">الكل</option><option value="free">متاح للبيع الحر فقط</option><option value="reserved">محجوز فقط</option></select></div>' +
                        '</div>' +
                        '<div class="f3d-wizard-footer" style="display:flex;gap:0.4rem;flex-wrap:wrap;"><a href="/export/xlsx/inventory/" class="btn btn-sm btn-teal">📥 المخزون XLSX</a><a href="/export/pdf/inventory/" class="btn btn-sm btn-danger">📄 المخزون PDF</a><button type="button" id="f3d-allprod-back-btn" class="btn btn-sm btn-secondary">&rarr; عودة لنظرة المصنع العامة</button></div>' +
                    '</div>';

                const renderAllProductsList = function () {
                    const q = (document.getElementById("f3d-allprod-search") ? document.getElementById("f3d-allprod-search").value : "").trim().toLowerCase();
                    const fVal = document.getElementById("f3d-allprod-fridge") ? document.getElementById("f3d-allprod-fridge").value : "all";
                    const stVal = document.getElementById("f3d-allprod-status") ? document.getElementById("f3d-allprod-status").value : "all";

                    const filtered = allFreezerLots.filter(function (entry) {
                        const lt = entry.lot;
                        if (fVal !== "all" && String(entry.rootFreezerId) !== fVal) return false;
                        if (stVal === "free" && (lt.status !== "AVAILABLE" || Number(lt.net_available_num || 0) <= 0.0005)) return false;
                        if (stVal === "reserved" && !lt.is_reserved) return false;
                        if (!q) return true;
                        const hay = (lt.species_name + " " + lt.size_name + " " + lt.grade_name + " " + (lt.product_code || "") + " " + lt.lot_code + " " + (lt.batch_code || "") + " " + (lt.location_path || entry.locationName)).toLowerCase();
                        return hay.indexOf(q) !== -1;
                    });

                    insTree.innerHTML = filtered.length ? filtered.map(function (entry) {
                        const lt = entry.lot;
                        return '<div class="f3d-list-card ' + (lt.is_reserved ? "is-reserved" : "") + '" style="display:flex;justify-content:space-between;align-items:center;gap:0.45rem;flex-wrap:wrap;">' +
                            '<button type="button" class="f3d-tree-lot" data-bid="' + lt.balance_id + '" style="background:none;border:0;padding:0;text-align:right;cursor:pointer;flex:1;min-width:165px;color:inherit;font-family:inherit;">' +
                                '<strong>' + esc(lt.species_name) + ' (' + esc(lt.size_name) + ' / ' + esc(lt.grade_name) + ')</strong><br>' +
                                '<span style="font-size:0.74rem;color:#0f766e;font-weight:700;">بالتة: <span class="mono">' + esc(lt.lot_code) + '</span>' +
                                (lt.batch_code ? (' &bull; دفعة: <span class="mono">' + esc(lt.batch_code) + '</span>') : '') + '</span><br>' +
                                '<span style="font-size:0.73rem;color:#64748b;">' + esc(lt.location_path || entry.locationName) + ' &bull; فعلي: ' + fmtNum(lt.quantity_kg) + ' كجم &bull; حر: <strong>' + fmtNum(lt.net_available_kg) + ' كجم</strong>' +
                                (lt.expiry_date && lt.expiry_date !== "—" ? (' &bull; صلاحية: ' + esc(lt.expiry_date)) : '') + '</span>' +
                                (lt.is_reserved ? (' <span class="f3d-reserved-pill">🔒 محجوز' + (lt.reserving_invoices && lt.reserving_invoices[0] ? (' باسم ' + esc(lt.reserving_invoices[0].customer_name) + (lt.reserving_invoices[0].notes ? (' • 📝 ' + esc(lt.reserving_invoices[0].notes)) : '')) : '') + ' (' + fmtNum(lt.reserved_kg) + ')</span>') : '') +
                            '</button>' +
                            renderLotCartToggleBtnHtml(lt) +
                        '</div>';
                    }).join("") : '<p class="muted" style="font-size:0.84rem;">لا توجد منتجات مطابقة للتصفية الحالية.</p>';

                    insTree.querySelectorAll(".f3d-tree-lot").forEach(function (b) {
                        b.addEventListener("click", function () {
                            const bid = Number(b.getAttribute("data-bid"));
                            const hit = allFreezerLots.find(function (e) { return e.lot.balance_id === bid; });
                            if (hit) { selectedLot = hit.lot; drawerMode = "lot"; syncUI(); }
                        });
                    });
                    insTree.querySelectorAll(".f3d-cart-toggle-btn").forEach(function (b) {
                        b.addEventListener("click", function (ev) {
                            ev.stopPropagation();
                            const bid = Number(b.getAttribute("data-bid"));
                            const hit = allFreezerLots.find(function (e) { return e.lot.balance_id === bid; });
                            if (hit) {
                                toggleLotEntryInCart(hit);
                                renderDefaultOverview();
                            }
                        });
                    });
                    stripIntegerZerosInContainer(insTree);
                };

                renderAllProductsList();
                const sInp = document.getElementById("f3d-allprod-search");
                const fSel = document.getElementById("f3d-allprod-fridge");
                const stSel = document.getElementById("f3d-allprod-status");
                if (sInp) sInp.addEventListener("input", renderAllProductsList);
                if (fSel) fSel.addEventListener("change", renderAllProductsList);
                if (stSel) stSel.addEventListener("change", renderAllProductsList);
                const backAllBtn = document.getElementById("f3d-allprod-back-btn");
                if (backAllBtn) backAllBtn.addEventListener("click", function () { focusStation("overview", null); });
                bindFreezerSaleCartEvents();
                return;
            }

            if (activeStation === "freezers" && !node && !showAllProducts) {
                insTitle.textContent = "❄️ قسم الفريزرات والمخزون المبرد";
                insBadge.textContent = freezers.length + " ثلاجات رئيسية";
                insBadge.className = "badge badge-primary";

                const spAgg = {};
                allFreezerLots.forEach(function (entry) {
                    const lt = entry.lot;
                    const spKey = lt.species_name || "غير محدد";
                    if (!spAgg[spKey]) {
                        spAgg[spKey] = { name: spKey, physical: 0, reserved: 0, free: 0, count: 0 };
                    }
                    spAgg[spKey].physical += parseFloat(lt.quantity_kg || "0") || 0;
                    spAgg[spKey].reserved += parseFloat(lt.reserved_kg || "0") || 0;
                    spAgg[spKey].free += parseFloat(lt.net_available_kg || "0") || 0;
                    spAgg[spKey].count += 1;
                });
                const spList = Object.keys(spAgg).map(function (k) { return spAgg[k]; }).sort(function (a, b) {
                    return b.physical - a.physical;
                });
                const maxSpKg = Math.max.apply(null, spList.map(function (s) { return s.physical; }).concat([1]));
                if (window.__f3dSelectedFreezerSpecies && !spAgg[window.__f3dSelectedFreezerSpecies]) {
                    window.__f3dSelectedFreezerSpecies = "";
                }
                const activeSpFilter = window.__f3dSelectedFreezerSpecies || "";

                const spBarsHtml = spList.length ? spList.map(function (s, idx) {
                    const pct = Math.max(6, Math.min(100, Math.round((s.physical / maxSpKg) * 100)));
                    const isAct = activeSpFilter === s.name;
                    const palette = ["#0284c7", "#0d9488", "#7c3aed", "#059669", "#d97706", "#db2777"];
                    const col = palette[idx % palette.length];
                    return '<button type="button" class="f3d-species-bar-btn' + (isAct ? ' is-active' : '') + '" data-frz-sp="' + esc(s.name) + '">' +
                        '<div class="f3d-bar-meta">' +
                            '<span>🐟 <strong>' + esc(s.name) + '</strong> <span class="badge badge-secondary" style="font-size:0.7rem;">' + s.count + ' بالتة</span></span>' +
                            '<span class="mono"><strong>' + fmtNum(s.physical.toFixed(3)) + ' كجم</strong> <span class="muted">(حر: ' + fmtNum(s.free.toFixed(3)) + (s.reserved > 0.0005 ? (' • محجوز: ' + fmtNum(s.reserved.toFixed(3))) : '') + ')</span></span>' +
                        '</div>' +
                        '<div class="f3d-bar-track"><div class="f3d-bar-fill" style="width:' + pct + '%;background:' + col + ';"></div></div>' +
                    '</button>';
                }).join("") : '<p class="muted" style="margin:0;">لا توجد كميات مخزنة في الثلاجات حالياً.</p>';

                let filteredSpHtml = "";
                if (activeSpFilter) {
                    const spLots = allFreezerLots.filter(function (e) { return e.lot.species_name === activeSpFilter; });
                    filteredSpHtml =
                        '<div class="f3d-op-section" style="border:1.5px solid #0891b2;background:#f0f9ff;">' +
                            '<div class="f3d-op-section-title">' +
                                '<span>🐟 بالتات «' + esc(activeSpFilter) + '» في الثلاجات (' + spLots.length + ')</span>' +
                                '<button type="button" id="f3d-clear-frz-sp-btn" class="btn btn-sm btn-outline" style="min-height:30px;padding:0.15rem 0.55rem;">× إظهار كل الأنواع</button>' +
                            '</div>' +
                            '<div style="display:flex;flex-direction:column;gap:0.4rem;">' +
                                spLots.map(function (entry) {
                                    const lt = entry.lot;
                                    return '<div class="f3d-list-card ' + (lt.is_reserved ? "is-reserved" : "") + '" style="display:flex;justify-content:space-between;align-items:center;gap:0.45rem;flex-wrap:wrap;background:#ffffff;">' +
                                        '<button type="button" class="f3d-tree-lot" data-bid="' + lt.balance_id + '" style="background:none;border:0;padding:0;text-align:right;cursor:pointer;flex:1;min-width:165px;color:inherit;font-family:inherit;">' +
                                            '<strong>' + esc(lt.lot_code) + '</strong> &bull; ' + esc(lt.size_name) + ' / ' + esc(lt.grade_name) + '<br>' +
                                            '<span style="font-size:0.75rem;color:#475569;">📍 ' + esc(lt.location_path || entry.locationName) + ' &bull; فعلي: <strong>' + fmtNum(lt.quantity_kg) + ' كجم</strong> &bull; حر: <strong style="color:#047857;">' + fmtNum(lt.net_available_kg) + ' كجم</strong></span>' +
                                            (lt.is_reserved ? (' <span class="f3d-reserved-pill">🔒 محجوز' + (lt.reserving_invoices && lt.reserving_invoices[0] ? (' باسم ' + esc(lt.reserving_invoices[0].customer_name)) : '') + '</span>') : '') +
                                        '</button>' +
                                        renderLotCartToggleBtnHtml(lt) +
                                    '</div>';
                                }).join("") +
                            '</div>' +
                        '</div>';
                }

                insSummary.innerHTML =
                    renderFreezerSaleCartCardHtml() +
                    renderCapacityWarningBannerHtml() +
                    buildFreezerSitemapHtml(null, "", false) +
                    '<div class="f3d-op-section">' +
                        '<div class="f3d-op-section-title"><span>📊 توزيع أنواع الأسماك في الثلاجات (اضغط على أي نوع لعرضه)</span><span class="badge badge-info">' + spList.length + ' نوع</span></div>' +
                        '<div class="f3d-bar-list">' + spBarsHtml + '</div>' +
                    '</div>' +
                    filteredSpHtml;

                insTree.innerHTML =
                    '<div class="f3d-freezer-grid">' +
                        (freezers.map(function (f) {
                            const stColor = f.state === "full" ? "#dc2626" : (f.state === "near" ? "#d97706" : "#059669");
                            const pct = Math.min(100, Math.max(0, Number(f.percent || 0)));
                            const spInFrz = {};
                            allFreezerLots.forEach(function (e) {
                                if (e.rootFreezerId === f.id && e.lot.species_name) spInFrz[e.lot.species_name] = true;
                            });
                            const spTags = Object.keys(spInFrz).slice(0, 4).map(function (sp) {
                                return '<span class="badge badge-secondary" style="font-size:0.7rem;">' + esc(sp) + '</span>';
                            }).join(" ");
                            return '<button type="button" class="f3d-frz-card f3d-tree-frz" data-nid="' + f.id + '">' +
                                '<div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;">' +
                                    '<strong style="font-size:1rem;color:#0f172a;">❄️ ' + esc(f.name) + '</strong>' +
                                    '<span class="badge ' + (f.state === "full" ? "badge-danger" : (f.state === "near" ? "badge-warning" : "badge-success")) + '">' + (f.capacity_kg ? (fmtNum(f.percent) + '% إشغال') : 'سعة مفتوحة') + '</span>' +
                                '</div>' +
                                (f.capacity_kg ? '<div style="width:100%;height:8px;border-radius:999px;background:#e2e8f0;overflow:hidden;"><div style="width:' + pct + '%;height:100%;background:' + stColor + ';border-radius:999px;"></div></div>' : '') +
                                '<div class="f3d-frz-metrics">' +
                                    '<div class="f3d-frz-metric">المستخدم<strong>' + fmtNum(f.total_used_kg || "0") + ' كجم</strong></div>' +
                                    '<div class="f3d-frz-metric">المحجوز<strong style="color:#b45309;">' + fmtNum(f.total_reserved_kg || "0") + ' كجم</strong></div>' +
                                    '<div class="f3d-frz-metric">المتبقي<strong style="color:' + stColor + ';">' + (f.remaining_kg !== null && f.remaining_kg !== undefined ? (fmtNum(f.remaining_kg) + ' كجم') : 'مفتوحة') + '</strong></div>' +
                                '</div>' +
                                (spTags ? ('<div style="display:flex;flex-wrap:wrap;gap:4px;">' + spTags + '</div>') : '<div class="muted" style="font-size:0.76rem;">لا توجد أصناف مخزنة حالياً</div>') +
                                '<div style="font-size:0.76rem;color:#0891b2;font-weight:800;">عرض الغرف والأرفف والمحتويات ←</div>' +
                            '</button>';
                        }).join("") || '<p class="muted">لا توجد فريزرات مفعلة.</p>') +
                    '</div>';

                insSummary.querySelectorAll(".f3d-species-bar-btn").forEach(function (btn) {
                    btn.addEventListener("click", function () {
                        const sp = btn.getAttribute("data-frz-sp") || "";
                        window.__f3dSelectedFreezerSpecies = (window.__f3dSelectedFreezerSpecies === sp) ? "" : sp;
                        renderDefaultOverview();
                    });
                });
                const clearSpBtn = document.getElementById("f3d-clear-frz-sp-btn");
                if (clearSpBtn) {
                    clearSpBtn.addEventListener("click", function () {
                        window.__f3dSelectedFreezerSpecies = "";
                        renderDefaultOverview();
                    });
                }
                insSummary.querySelectorAll(".f3d-tree-lot").forEach(function (b) {
                    b.addEventListener("click", function () {
                        const bid = Number(b.getAttribute("data-bid"));
                        const hit = allFreezerLots.find(function (e) { return e.lot.balance_id === bid; });
                        if (hit) { selectedLot = hit.lot; drawerMode = "lot"; syncUI(); }
                    });
                });
                insSummary.querySelectorAll(".f3d-warn-jump").forEach(function (b) {
                    b.addEventListener("click", function () { enterNode(Number(b.getAttribute("data-nid"))); });
                });
                insTree.querySelectorAll(".f3d-tree-frz").forEach(function (b) {
                    b.addEventListener("click", function () { enterNode(Number(b.getAttribute("data-nid"))); });
                });
                bindFreezerSaleCartEvents();
                bindFreezerSitemapEvents(insSummary);
                stripIntegerZerosInContainer(insSummary);
                stripIntegerZerosInContainer(insTree);
                return;
            }

            insTitle.textContent = "🏠 لوحة المصنع التشغيلية الموحدة";
            insBadge.textContent = freezers.length + " فريزرات رئيسية";
            insBadge.className = "badge badge-primary";
            const unreadCnt = unreadReportsCount();
            const baseCurSym = hudData.base_currency_code ? (" " + hudData.base_currency_code) : "";
            const ovPendingDisp = salesInvoices.filter(function (inv) {
                return inv.status === "APPROVED" && inv.items && inv.items.some(function (it) { return parseFloat(it.remaining_kg || "0") > 0.0005; });
            });
            const ovDrafts = salesInvoices.filter(function (inv) { return inv.status === "DRAFT"; });
            const ovPendingHtml = ovPendingDisp.slice(0, 3).map(function (inv) {
                const remSum = (inv.items || []).reduce(function (a, it) { return a + (parseFloat(it.remaining_kg || "0") || 0); }, 0);
                return '<div class="f3d-list-card is-reserved" style="padding:0.42rem 0.55rem;margin-bottom:0.3rem;display:flex;justify-content:space-between;align-items:center;gap:0.35rem;flex-wrap:wrap;">' +
                    '<div style="font-size:0.78rem;"><strong class="mono">' + esc(inv.invoice_number) + '</strong> &bull; <strong>🔒 ' + esc(inv.customer_name) + '</strong><br><span class="muted">متبقي للصرف: <strong>' + fmtNum(remSum.toFixed(3)) + ' كجم</strong></span></div>' +
                    '<button type="button" class="btn btn-sm btn-primary f3d-ov-open-inv" data-inv-id="' + inv.id + '" data-step="4" style="font-size:0.72rem;">صرف / طباعة ←</button>' +
                '</div>';
            }).join("");
            const ovDraftsHtml = ovDrafts.slice(0, 2).map(function (inv) {
                return '<div class="f3d-list-card" style="padding:0.42rem 0.55rem;margin-bottom:0.3rem;display:flex;justify-content:space-between;align-items:center;gap:0.35rem;flex-wrap:wrap;">' +
                    '<div style="font-size:0.78rem;"><strong class="mono">' + esc(inv.invoice_number) + '</strong> &bull; <strong>' + esc(inv.customer_name) + '</strong> (' + inv.items.length + ' بند)</div>' +
                    '<button type="button" class="btn btn-sm btn-teal f3d-ov-open-inv" data-inv-id="' + inv.id + '" data-step="2" style="font-size:0.72rem;">متابعة ←</button>' +
                '</div>';
            }).join("");
            const ovDispHtml = recentDispatches.slice(0, 3).map(function (d) {
                return '<div style="display:flex;justify-content:space-between;font-size:0.76rem;padding:0.25rem 0;border-bottom:1px dashed #e2e8f0;">' +
                    '<span><strong>' + esc(d.product_name || d.species_name) + '</strong> (<span class="mono">' + esc(d.lot_code) + '</span>) &larr; <strong>' + esc(d.customer_name) + '</strong></span>' +
                    '<strong class="mono">' + fmtNum(d.quantity_kg) + ' كجم</strong>' +
                '</div>';
            }).join("");

            const foregroundRegistersHtml =
                '<div class="f3d-op-section" style="border:1.5px solid #249DA0;background:#ffffff;">' +
                    '<div class="f3d-op-section-title"><span>📌 السجلات المهمة والمتابعة الفورية</span><span class="badge badge-primary">مباشر</span></div>' +
                    '<div style="display:flex;flex-wrap:wrap;gap:0.35rem;margin-bottom:0.5rem;">' +
                        '<button type="button" class="btn btn-sm btn-warning f3d-ov-reg-jump" data-stab="pending_dispatch">⏳ فواتير لم تُصرف (' + ovPendingDisp.length + ')</button>' +
                        '<button type="button" class="btn btn-sm btn-teal f3d-ov-reg-jump" data-stab="drafts">📝 المسودات (' + ovDrafts.length + ')</button>' +
                        '<button type="button" class="btn btn-sm btn-secondary f3d-ov-reg-jump" data-stab="dispatches">🚚 سجل الصرف (' + recentDispatches.length + ')</button>' +
                        '<button type="button" class="btn btn-sm btn-primary f3d-ov-reg-jump" data-stab="wizard">+ فاتورة جديدة</button>' +
                    '</div>' +
                    (ovPendingHtml ? ('<div style="font-size:0.76rem;font-weight:800;color:#92400e;margin-bottom:0.2rem;">⏳ بانتظار الصرف من الثلاجات:</div>' + ovPendingHtml) : '') +
                    (ovDraftsHtml ? ('<div style="font-size:0.76rem;font-weight:800;color:#0f766e;margin:0.3rem 0 0.2rem;">📝 فواتير مسودة مفتوحة:</div>' + ovDraftsHtml) : '') +
                    (ovDispHtml ? ('<div style="font-size:0.76rem;font-weight:800;color:#103B4A;margin:0.3rem 0 0.15rem;">🚚 أحدث حركات الصرف:</div>' + ovDispHtml) : '') +
                '</div>';

            function buildOverviewGraphsHtml() {
                const pDay = (periodStats && periodStats.day) || {};
                const pMonth = (periodStats && periodStats.month) || {};
                const pYear = (periodStats && periodStats.year) || {};
                const pAll = (periodStats && periodStats.all) || {};

                // 1) Sales Graph: Day / Month / Year (Local vs Export)
                const salesPeriods = [
                    { label: "اليوم", local: parseFloat(pDay.local_sales_base || "0") || 0, exp: parseFloat(pDay.export_sales_base || "0") || 0, tot: parseFloat(pDay.sales_base_total || "0") || 0 },
                    { label: "هذا الشهر", local: parseFloat(pMonth.local_sales_base || "0") || 0, exp: parseFloat(pMonth.export_sales_base || "0") || 0, tot: parseFloat(pMonth.sales_base_total || "0") || 0 },
                    { label: "هذه السنة", local: parseFloat(pYear.local_sales_base || "0") || 0, exp: parseFloat(pYear.export_sales_base || "0") || 0, tot: parseFloat(pYear.sales_base_total || "0") || 0 },
                ];
                const maxSalesVal = Math.max.apply(null, salesPeriods.map(function (s) { return Math.max(s.local, s.exp, s.tot); }).concat([1]));
                const salesBarsHtml = salesPeriods.map(function (s) {
                    const lPct = s.local > 0 ? Math.max(5, Math.round((s.local / maxSalesVal) * 100)) : 0;
                    const ePct = s.exp > 0 ? Math.max(5, Math.round((s.exp / maxSalesVal) * 100)) : 0;
                    return '<div class="f3d-grouped-row">' +
                        '<div class="f3d-grouped-head"><span>' + esc(s.label) + '</span><span class="mono">' + fmtNum(s.tot.toFixed(2)) + esc(baseCurSym) + '</span></div>' +
                        '<div class="f3d-bar-meta" style="font-size:0.73rem;"><span>محلي: ' + fmtNum(s.local.toFixed(2)) + esc(baseCurSym) + '</span><span>دولي (تصدير): ' + fmtNum(s.exp.toFixed(2)) + esc(baseCurSym) + '</span></div>' +
                        '<div class="f3d-bar-track" style="height:8px;"><div class="f3d-bar-fill" style="width:' + lPct + '%;background:linear-gradient(90deg,#0d9488,#2dd4bf);"></div></div>' +
                        '<div class="f3d-bar-track" style="height:8px;"><div class="f3d-bar-fill" style="width:' + ePct + '%;background:linear-gradient(90deg,#4f46e5,#818cf8);"></div></div>' +
                    '</div>';
                }).join("");

                // 2) Profit Graph: Month vs Year
                const profMonth = parseFloat(pMonth.estimated_profit_base || "0") || 0;
                const revMonth = parseFloat(pMonth.sales_base_total || "0") || 0;
                const profYear = parseFloat(pYear.estimated_profit_base || "0") || 0;
                const revYear = parseFloat(pYear.sales_base_total || "0") || 0;
                const maxProf = Math.max(Math.abs(profMonth), Math.abs(profYear), revMonth, revYear, 1);
                const profitCardsHtml = [
                    { label: "أرباح هذا الشهر", profit: profMonth, rev: revMonth, cost: parseFloat(pMonth.estimated_cost_base || "0") || 0 },
                    { label: "أرباح هذه السنة", profit: profYear, rev: revYear, cost: parseFloat(pYear.estimated_cost_base || "0") || 0 },
                ].map(function (pr) {
                    const pPct = pr.profit > 0 ? Math.max(5, Math.min(100, Math.round((pr.profit / maxProf) * 100))) : 0;
                    const margin = pr.rev > 0 ? Math.round((pr.profit / pr.rev) * 100) : 0;
                    const isPos = pr.profit >= 0;
                    return '<div class="f3d-grouped-row">' +
                        '<div class="f3d-grouped-head"><span>' + esc(pr.label) + '</span><span class="badge ' + (isPos ? "badge-success" : "badge-danger") + '">هامش ' + margin + '%</span></div>' +
                        '<div class="f3d-bar-meta" style="font-size:0.75rem;"><span>الربح: <strong style="color:' + (isPos ? "#047857" : "#dc2626") + ';">' + fmtNum(pr.profit.toFixed(2)) + esc(baseCurSym) + '</strong></span><span class="muted">إيراد: ' + fmtNum(pr.rev.toFixed(2)) + ' • تكلفة: ' + fmtNum(pr.cost.toFixed(2)) + '</span></div>' +
                        '<div class="f3d-bar-track" style="height:10px;"><div class="f3d-bar-fill" style="width:' + pPct + '%;background:' + (isPos ? "linear-gradient(90deg,#059669,#34d399)" : "#ef4444") + ';"></div></div>' +
                    '</div>';
                }).join("");

                // 3) Supplies Graph: Day / Month / Year
                const supPeriods = [
                    { label: "توريدات اليوم", kg: parseFloat(pDay.received_kg || "0") || 0, cnt: pDay.receiving_total || 0, color: "linear-gradient(90deg,#0284c7,#38bdf8)" },
                    { label: "توريدات الشهر", kg: parseFloat(pMonth.received_kg || "0") || 0, cnt: pMonth.receiving_total || 0, color: "linear-gradient(90deg,#0891b2,#22d3ee)" },
                    { label: "توريدات السنة", kg: parseFloat(pYear.received_kg || "0") || 0, cnt: pYear.receiving_total || 0, color: "linear-gradient(90deg,#0f766e,#14b8a6)" },
                ];
                const maxSupKg = Math.max.apply(null, supPeriods.map(function (s) { return s.kg; }).concat([1]));
                const supBarsHtml = supPeriods.map(function (s) {
                    const pct = s.kg > 0 ? Math.max(6, Math.round((s.kg / maxSupKg) * 100)) : 0;
                    return '<div class="f3d-bar-row">' +
                        '<div class="f3d-bar-meta"><span>🚛 ' + esc(s.label) + ' <span class="badge badge-secondary" style="font-size:0.68rem;">' + s.cnt + ' دفعة</span></span><span class="mono">' + fmtNum(s.kg.toFixed(3)) + ' كجم</span></div>' +
                        '<div class="f3d-bar-track"><div class="f3d-bar-fill" style="width:' + pct + '%;background:' + s.color + ';"></div></div>' +
                    '</div>';
                }).join("");

                // 4) Inventory Graph: Used (Free vs Reserved) + Remaining Capacity
                const usedKg = Math.max(0, parseFloat(treeData.total_used_kg || "0") || 0);
                const capKg = Math.max(0, parseFloat(treeData.total_capacity_kg || "0") || 0);
                const resKg = Math.max(0, parseFloat(hudData.total_reserved_kg || "0") || 0);
                const freeKg = Math.max(0, parseFloat(hudData.total_free_kg || "0") || 0);
                const occPct = capKg > 0 ? Math.min(100, Math.round((usedKg / capKg) * 100)) : 0;
                const freePct = capKg > 0 ? Math.min(100, Math.round((freeKg / capKg) * 100)) : (usedKg > 0 ? Math.round((freeKg / usedKg) * 100) : 0);
                const resPct = capKg > 0 ? Math.min(100 - freePct, Math.round((resKg / capKg) * 100)) : (usedKg > 0 ? 100 - freePct : 0);

                function makeDonutSvg(pct, strokeColor) {
                    const r = 36;
                    const c = 2 * Math.PI * r;
                    const dash = ((pct / 100) * c).toFixed(1);
                    return '<svg class="f3d-donut-svg" viewBox="0 0 96 96" aria-hidden="true">' +
                        '<circle cx="48" cy="48" r="' + r + '" fill="none" stroke="#e2e8f0" stroke-width="10"></circle>' +
                        '<circle cx="48" cy="48" r="' + r + '" fill="none" stroke="' + strokeColor + '" stroke-width="10" stroke-linecap="round" stroke-dasharray="' + dash + ' ' + c.toFixed(1) + '" transform="rotate(-90 48 48)"></circle>' +
                        '<text x="48" y="53" text-anchor="middle" font-size="16" font-weight="800" fill="#0f172a">' + pct + '%</text>' +
                    '</svg>';
                }

                // 5) Useful Insights: Top Selling Products & Top Customers
                const topProds = ((pAll.products_report && pAll.products_report.products) || []).slice().sort(function (a, b) {
                    return (parseFloat(b.sold_kg || "0") || 0) - (parseFloat(a.sold_kg || "0") || 0);
                }).slice(0, 4);
                const topCusts = (pAll.top_customers || []).slice(0, 4);

                return '<div class="f3d-bi-grid">' +
                    '<div class="f3d-bi-card">' +
                        '<div class="f3d-chart-head"><h3 class="f3d-chart-title">💰 إجمالي المبيعات (يوم / شهر / سنة)</h3><div class="f3d-bi-legend"><span><i class="f3d-bi-dot" style="background:#0d9488;"></i>محلي</span><span><i class="f3d-bi-dot" style="background:#4f46e5;"></i>دولي</span></div></div>' +
                        salesBarsHtml +
                    '</div>' +
                    '<div class="f3d-bi-card">' +
                        '<div class="f3d-chart-head"><h3 class="f3d-chart-title">📈 إجمالي الأرباح التقديرية (شهر / سنة)</h3><span class="badge badge-success">صافي تقديري</span></div>' +
                        profitCardsHtml +
                    '</div>' +
                    '<div class="f3d-bi-card">' +
                        '<div class="f3d-chart-head"><h3 class="f3d-chart-title">🚛 إجمالي التوريدات والاستلام (يوم / شهر / سنة)</h3><span class="badge badge-info">كجم</span></div>' +
                        '<div class="f3d-bar-list">' + supBarsHtml + '</div>' +
                    '</div>' +
                    '<div class="f3d-bi-card">' +
                        '<div class="f3d-chart-head"><h3 class="f3d-chart-title">❄️ إجمالي المخزون وإشغال الثلاجات</h3><span class="badge badge-primary">' + (hudData.lots_available || 0) + ' بالتة متاح</span></div>' +
                        '<div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;">' +
                            makeDonutSvg(occPct, occPct >= 85 ? "#f59e0b" : "#0891b2") +
                            '<div style="flex:1;min-width:170px;display:flex;flex-direction:column;gap:6px;">' +
                                '<div class="f3d-stack-bar">' +
                                    '<div style="width:' + freePct + '%;background:#059669;" title="متاح حر"></div>' +
                                    '<div style="width:' + resPct + '%;background:#f59e0b;" title="محجوز"></div>' +
                                '</div>' +
                                '<div style="font-size:0.78rem;">🟢 متاح حر: <strong>' + fmtNum(freeKg.toFixed(3)) + ' كجم</strong></div>' +
                                '<div style="font-size:0.78rem;">🟡 محجوز للعملاء: <strong style="color:#b45309;">' + fmtNum(resKg.toFixed(3)) + ' كجم</strong></div>' +
                                '<div style="font-size:0.78rem;">📦 السعة الكلية: <strong>' + (capKg > 0 ? (fmtNum(capKg.toFixed(3)) + ' كجم') : 'مفتوحة') + '</strong></div>' +
                            '</div>' +
                        '</div>' +
                    '</div>' +
                '</div>' +
                '<div class="f3d-insight-grid">' +
                    '<div class="f3d-bi-card">' +
                        '<div class="f3d-chart-head"><h3 class="f3d-chart-title">🏆 أكثر المنتجات مبيعاً واستهلاكاً</h3><span class="badge badge-primary">إجمالي</span></div>' +
                        (topProds.length ? topProds.map(function (pr) {
                            return '<div class="f3d-insight-row"><span><strong>' + esc(pr.product_name) + '</strong> <span class="muted">(' + esc(pr.top_country || "محلي") + ')</span></span><strong class="mono">' + fmtNum(pr.sold_kg || "0") + ' كجم</strong></div>';
                        }).join("") : '<p class="muted" style="font-size:0.8rem;margin:0;">لا توجد مبيعات مسجلة بعد.</p>') +
                    '</div>' +
                    '<div class="f3d-bi-card">' +
                        '<div class="f3d-chart-head"><h3 class="f3d-chart-title">👥 أعلى العملاء مبيعاً</h3><span class="badge badge-teal">تراكمي</span></div>' +
                        (topCusts.length ? topCusts.map(function (cu) {
                            return '<div class="f3d-insight-row"><span><strong>' + esc(cu.name) + '</strong> <span class="muted">(' + cu.invoices_count + ' فاتورة)</span></span><strong class="mono">' + fmtNum(cu.total_base) + esc(baseCurSym) + '</strong></div>';
                        }).join("") : '<p class="muted" style="font-size:0.8rem;margin:0;">لا توجد فواتير معتمدة بعد.</p>') +
                    '</div>' +
                '</div>';
            }

            insSummary.innerHTML =
                renderFreezerSaleCartCardHtml() +
                renderCapacityWarningBannerHtml() +
                buildOverviewGraphsHtml() +
                foregroundRegistersHtml +
                '<div class="f3d-overview-grid">' +
                    '<button type="button" class="f3d-overview-card f3d-jump-st" data-st="receiving" style="border-right-color:#0284c7;">' +
                        '<div class="f3d-overview-card-head"><span>🚛 1. الاستلام والشاحنات</span><span class="badge ' + ((hudData.receiving_active || 0) > 0 ? "badge-warning" : "badge-success") + '">' + (hudData.receiving_active || 0) + ' نشطة</span></div>' +
                        '<div class="f3d-overview-card-meta">المستلم: <strong>' + fmtNum(hudData.total_received_kg || "0") + ' كجم</strong> &bull; مكتملة: ' + (hudData.receiving_completed || 0) + '</div>' +
                    '</button>' +
                    '<button type="button" class="f3d-overview-card f3d-jump-st" data-st="qc" style="border-right-color:#0d9488;">' +
                        '<div class="f3d-overview-card-head"><span>🧪 2. الجودة والفرز</span><span class="badge badge-info">' + (hudData.eligible_inputs_count || 0) + ' متاح للإنتاج</span></div>' +
                        '<div class="f3d-overview-card-meta">المقبول: <strong>' + fmtNum(hudData.total_accepted_kg || "0") + ' كجم</strong> &bull; المرفوض: ' + fmtNum(hudData.total_rejected_kg || "0") + ' كجم</div>' +
                    '</button>' +
                    '<button type="button" class="f3d-overview-card f3d-jump-st" data-st="production" style="border-right-color:#7c3aed;">' +
                        '<div class="f3d-overview-card-head"><span>🏭 3. الإنتاج والتجميد</span><span class="badge ' + ((hudData.production_active || 0) > 0 ? "badge-warning" : "badge-primary") + '">' + (hudData.production_active || 0) + ' نشطة</span></div>' +
                        '<div class="f3d-overview-card-meta">الإنتاج: <strong>' + fmtNum(hudData.total_production_output_kg || "0") + ' كجم</strong> &bull; ' + (hudData.total_boxes_produced || 0) + ' صندوق</div>' +
                    '</button>' +
                    '<button type="button" class="f3d-overview-card f3d-jump-st" data-st="freezers" style="border-right-color:#176B75;">' +
                        '<div class="f3d-overview-card-head"><span>❄️ 4. الفريزرات والمخزون</span><span class="badge badge-success">' + (hudData.lots_available || 0) + ' بالتة متاح</span></div>' +
                        '<div class="f3d-overview-card-meta">المشغول: <strong>' + fmtNum(treeData.total_used_kg || "0") + ' كجم</strong> &bull; الحر: <strong>' + fmtNum(hudData.total_free_kg || "0") + ' كجم</strong> &bull; محجوز: ' + fmtNum(hudData.total_reserved_kg || "0") + '</div>' +
                    '</button>' +
                    '<button type="button" class="f3d-overview-card f3d-jump-st" data-st="sales" style="border-right-color:#059669;">' +
                        '<div class="f3d-overview-card-head"><span>🧾 5. المبيعات والطباعة</span><span class="badge ' + ((hudData.sales_pending_dispatch_items || 0) > 0 ? "badge-warning" : "badge-success") + '">' + (hudData.invoices_approved || 0) + ' معتمدة</span></div>' +
                        '<div class="f3d-overview-card-meta">بانتظار الصرف: <strong>' + (hudData.sales_pending_dispatch_items || 0) + ' بند</strong> &bull; مسودات: ' + (hudData.invoices_draft || 0) + ' &bull; خطوة بخطوة</div>' +
                    '</button>' +
                    '<button type="button" class="f3d-overview-card f3d-jump-st" data-st="accounts" style="border-right-color:#b45309;">' +
                        '<div class="f3d-overview-card-head"><span>📒 6 & 7. الحسابات والتقارير</span><span class="badge ' + (unreadCnt > 0 ? "badge-danger" : "badge-primary") + '">' + (unreadCnt > 0 ? (unreadCnt + ' إشعار 🔔') : 'مباشر') + '</span></div>' +
                        '<div class="f3d-overview-card-meta">مبيعات معتمدة: <strong>' + fmtNum(hudData.total_approved_base_purchased || "0") + esc(baseCurSym) + '</strong> &bull; باقي: <strong>' + fmtNum(hudData.total_approved_base_remaining || "0") + esc(baseCurSym) + '</strong></div>' +
                    '</button>' +
                '</div>';

            const treeCardsHtml = freezers.map(function (f) {
                return renderStorageUnitCardHtml(f, "f3d-tree-frz");
            }).join("") || '<p class="muted">لا توجد فريزرات أو غرف تبريد مفعلة.</p>';
            const quickFlowCardHtml =
                '<div class="f3d-op-section" style="margin-top:0.75rem;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:0.75rem;">' +
                    '<div class="f3d-op-section-title" style="margin-bottom:0.45rem;"><span>📈 ملخص التشغيل السريع</span><span class="badge badge-success">مباشر</span></div>' +
                    '<div style="display:grid;grid-template-columns:1fr 1fr;gap:0.45rem;font-size:0.78rem;">' +
                        '<div style="padding:0.45rem;border-radius:8px;background:#f8fafc;">الدفعات النشطة: <strong class="mono">' + ((hudData.receiving_active || 0) + (hudData.production_active || 0)) + '</strong></div>' +
                        '<div style="padding:0.45rem;border-radius:8px;background:#f8fafc;">البالتات المتاحة: <strong class="mono">' + (hudData.lots_available || 0) + '</strong></div>' +
                        '<div style="padding:0.45rem;border-radius:8px;background:#f8fafc;">فواتير معتمدة: <strong class="mono">' + (hudData.invoices_approved || 0) + '</strong></div>' +
                        '<div style="padding:0.45rem;border-radius:8px;background:#f8fafc;">الصناديق المنتجة: <strong class="mono">' + (hudData.total_boxes_produced || 0) + '</strong></div>' +
                    '</div>' +
                '</div>';
            insTree.innerHTML = treeCardsHtml + quickFlowCardHtml;

            insSummary.querySelectorAll(".f3d-warn-jump").forEach(function (b) {
                b.addEventListener("click", function () {
                    const nid = Number(b.getAttribute("data-nid"));
                    if (nid) enterNode(nid);
                });
            });
            insSummary.querySelectorAll(".f3d-jump-st").forEach(function (b) {
                b.addEventListener("click", function () {
                    const st = b.getAttribute("data-st");
                    focusStation(st, st);
                });
            });
            insSummary.querySelectorAll(".f3d-ov-reg-jump").forEach(function (b) {
                b.addEventListener("click", function () {
                    salesSubTab = b.getAttribute("data-stab") || "wizard";
                    if (salesSubTab === "wizard") { salesCreatingNew = true; salesWizardStep = 1; }
                    focusStation("sales", "sales");
                });
            });
            insSummary.querySelectorAll(".f3d-ov-open-inv").forEach(function (b) {
                b.addEventListener("click", function () {
                    selectedInvoiceId = Number(b.getAttribute("data-inv-id"));
                    salesCreatingNew = false;
                    salesSubTab = "wizard";
                    salesWizardStep = Number(b.getAttribute("data-step") || "4");
                    focusStation("sales", "sales");
                });
            });
            insTree.querySelectorAll(".f3d-tree-frz").forEach(function (b) {
                b.addEventListener("click", function () { enterNode(Number(b.getAttribute("data-nid"))); });
            });
            bindFreezerSaleCartEvents();
        }

        function syncUI() {
            const trail = getAncestors(currentNodeId);
            const activeBg = currentNodeId ? getRoomActiveBatchGroup(nodeById[currentNodeId]) : null;
            const parts = [];
            if (showAllProducts) {
                parts.push('<span class="freezer3d-crumb-btn is-active">📦 كل المنتجات</span>');
            } else if (trail.length) {
                trail.forEach(function (item, idx) {
                    if (idx > 0) parts.push('<span style="opacity:0.5;">/</span>');
                    if (idx === trail.length - 1 && !activeBg) {
                        parts.push('<span class="freezer3d-crumb-btn is-active">' + esc(item.name) + "</span>");
                    } else {
                        parts.push('<button type="button" class="freezer3d-crumb-btn" data-id="' + item.id + '">' + esc(item.name) + "</button>");
                    }
                });
                if (activeBg) {
                    parts.push('<span style="opacity:0.5;">/</span><span class="freezer3d-crumb-btn is-active">دفعة ' + esc(activeBg.batch_code) + "</span>");
                }
            }
            if (crumbsEl) {
                crumbsEl.innerHTML = parts.join(" ");
                crumbsEl.querySelectorAll("button.freezer3d-crumb-btn").forEach(function (btn) {
                    btn.addEventListener("click", function () {
                        const raw = btn.getAttribute("data-id");
                        if (raw === "root") focusStation("overview", null);
                        else enterNode(Number(raw));
                    });
                });
            }

            if (backBtn) backBtn.style.display = (currentNodeId !== null || showAllProducts || activeStation !== "overview") ? "inline-flex" : "none";
            if (addChildBtn) {
                const curNode = currentNodeId ? nodeById[currentNodeId] : null;
                if (curNode && curNode.allowed_child_types && curNode.allowed_child_types.length) {
                    addChildBtn.style.display = "inline-flex";
                    addChildBtn.href = curNode.create_child_url;
                } else {
                    addChildBtn.style.display = "none";
                }
            }
            if (viewBalancesBtn) {
                viewBalancesBtn.style.display = currentNodeId ? "inline-flex" : "none";
                if (currentNodeId && nodeById[currentNodeId]) viewBalancesBtn.href = nodeById[currentNodeId].balance_list_url;
            }
            if (allProductsBtn) {
                allProductsBtn.textContent = showAllProducts ? "🏠 نظرة عامة للمصنع" : "📦 كل المنتجات";
                allProductsBtn.classList.toggle("is-active-station", Boolean(showAllProducts));
            }

            if (drawerMode === "receiving") renderReceivingPanel();
            else if (drawerMode === "qc") renderQCPanel();
            else if (drawerMode === "production") renderProductionPanel();
            else if (drawerMode === "sales") renderSalesPanel();
            else if (drawerMode === "analytics") renderAnalyticsPanel();
            else if (drawerMode === "accounts") renderAccountsOfficePanel();
            else if (drawerMode === "sitemap") renderSitemapPanel();
            else if (drawerMode === "lot") renderLotInspector();
            else renderDefaultOverview();
            const gridEl = workspaceEl ? workspaceEl.querySelector(".f3d-workspace-grid") : null;
            if (gridEl) {
                const isVerticalPage = Boolean(
                    showAllProducts ||
                    activeStation === "overview" ||
                    activeStation === "freezers" ||
                    currentNodeId !== null ||
                    activeStation === "analytics" ||
                    activeStation === "accounts" ||
                    activeStation === "sitemap" ||
                    (activeStation === "receiving" && (rcvSubTab === "stats" || rcvSubTab === "invoices")) ||
                    (activeStation === "sales" && salesSubTab === "dispatches")
                );
                gridEl.classList.toggle("is-vertical-stack", isVerticalPage);
            }
            if (insTreeCol && insTree) {
                insTreeCol.style.display = insTree.innerHTML.trim() ? "" : "none";
            }
            stripIntegerZerosInContainer(insSummary);
            stripIntegerZerosInContainer(insTree);
            stripIntegerZerosInContainer(crumbsEl);
            stripIntegerZerosInContainer(notifPopupStackEl);
            if (footerUsedEl) footerUsedEl.textContent = fmtNum(treeData.total_used_kg || "0");
            if (footerCapEl) {
                footerCapEl.textContent = treeData.total_capacity_kg ? (fmtNum(treeData.total_capacity_kg) + " كجم") : "مفتوحة";
            }
            stationButtons.forEach(function (btn) {
                const isAct = !showAllProducts && (btn.getAttribute("data-station") === activeStation);
                btn.classList.toggle("is-active-station", isAct);
                if (!hasCanvas && isAct && btn.scrollIntoView) {
                    try { btn.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" }); } catch (_e) {}
                }
            });
            if (!hasCanvas && insSummary) {
                insSummary.classList.remove("f3d-panel-animate");
                void insSummary.offsetWidth;
                insSummary.classList.add("f3d-panel-animate");
            }
            const kpiRowEl = document.getElementById("f3d-kpi-row");
            if (kpiRowEl) {
                const baseCur = (hudData.base_currency && hudData.base_currency.symbol) ? (" " + hudData.base_currency.symbol) : " ر.ع";
                const pendingDispatch = Number(hudData.sales_pending_dispatch_items || 0);
                const nearFullCount = (treeData.near_or_full || []).length;
                const cards = [
                    {
                        st: "freezers",
                        icon: "❄️",
                        label: "المخزون المتاح الحر",
                        val: fmtNum(hudData.total_free_kg || "0") + " كجم",
                        sub: "مشغول: " + fmtNum(treeData.total_used_kg || "0") + " • محجوز: " + fmtNum(hudData.total_reserved_kg || "0"),
                        warn: nearFullCount > 0,
                    },
                    {
                        st: "sales",
                        icon: "🚚",
                        label: "فواتير بانتظار الصرف",
                        val: String(pendingDispatch) + " بند",
                        sub: "معتمدة: " + (hudData.invoices_approved || 0) + " • مسودات: " + (hudData.invoices_draft || 0),
                        warn: pendingDispatch > 0,
                    },
                    {
                        st: "production",
                        icon: "🏭",
                        label: "الاستلام والإنتاج النشط",
                        val: String((hudData.production_active || 0) + (hudData.receiving_active || 0)) + " دفعة",
                        sub: "إنتاج: " + fmtNum(hudData.total_production_output_kg || "0") + " كجم (" + (hudData.total_boxes_produced || 0) + " صندوق)",
                        warn: false,
                    },
                    {
                        st: "accounts",
                        icon: "💰",
                        label: "إجمالي المبيعات المعتمدة",
                        val: fmtNum(hudData.total_approved_base_purchased || "0") + baseCur,
                        sub: "المتبقي آجل: " + fmtNum(hudData.total_approved_base_remaining || "0") + baseCur,
                        warn: false,
                    },
                ];
                kpiRowEl.innerHTML = cards.map(function (c) {
                    return '<div role="button" tabindex="0" class="f3d-kpi-card' + (c.warn ? ' is-warn' : '') + '" data-kpi-st="' + c.st + '">' +
                        '<div class="f3d-kpi-top"><span class="f3d-kpi-label">' + esc(c.label) + '</span><span class="f3d-kpi-icon">' + c.icon + '</span></div>' +
                        '<div class="f3d-kpi-value">' + esc(c.val) + '</div>' +
                        '<div class="f3d-kpi-sub">' + esc(c.sub) + '</div>' +
                        '</div>';
                }).join("");
                kpiRowEl.querySelectorAll("[data-kpi-st]").forEach(function (btn) {
                    btn.addEventListener("click", function () {
                        focusStation(btn.getAttribute("data-kpi-st"), btn.getAttribute("data-kpi-st"));
                    });
                    btn.addEventListener("keydown", function (ev) {
                        if (ev.key === "Enter" || ev.key === " ") {
                            ev.preventDefault();
                            focusStation(btn.getAttribute("data-kpi-st"), btn.getAttribute("data-kpi-st"));
                        }
                    });
                });
                stripIntegerZerosInContainer(kpiRowEl);
            }
            const liveClockEl = document.getElementById("f3d-live-clock");
            if (liveClockEl) {
                try {
                    liveClockEl.textContent = new Date().toLocaleTimeString("ar-EG", { hour: "2-digit", minute: "2-digit" });
                } catch (_e) {
                    liveClockEl.textContent = "--:--";
                }
            }
            updateUnreadReportsBadge();
            syncWarningBubbles();
        }

        if (typeof MutationObserver !== "undefined") {
            let cleanScheduled = false;
            const obs = new MutationObserver(function () {
                if (cleanScheduled) return;
                cleanScheduled = true;
                window.requestAnimationFrame(function () {
                    cleanScheduled = false;
                    stripIntegerZerosInContainer(insSummary);
                    stripIntegerZerosInContainer(insTree);
                    stripIntegerZerosInContainer(crumbsEl);
                    stripIntegerZerosInContainer(notifPopupStackEl);
                });
            });
            [insSummary, insTree, crumbsEl, notifPopupStackEl].forEach(function (el) {
                if (el) obs.observe(el, { childList: true, subtree: true });
            });
        }

        stationButtons.forEach(function (btn) {
            btn.addEventListener("click", function () {
                const st = btn.getAttribute("data-station");
                focusStation(st, st === "freezers" ? "default" : st);
            });
        });

        if (backBtn) {
            backBtn.addEventListener("click", function () {
                if (showAllProducts) { showAllProducts = false; snapCamera(); syncUI(); return; }
                if (selectedBatchInNode) { enterNode(selectedBatchInNode.nodeId); return; }
                const cur = currentNodeId ? nodeById[currentNodeId] : null;
                if (cur && cur.parent_id && nodeById[cur.parent_id]) enterNode(cur.parent_id);
                else focusStation("overview", null);
            });
        }
        if (allProductsBtn) {
            allProductsBtn.addEventListener("click", function () {
                if (showAllProducts) focusStation("overview", null);
                else enterAllProductsOverhead();
            });
        }
        if (drawerToggleBtn && drawerEl) {
            drawerToggleBtn.addEventListener("click", function () { drawerEl.classList.toggle("is-open"); });
        }
        if (drawerCloseBtn && drawerEl) {
            drawerCloseBtn.addEventListener("click", function () { drawerEl.classList.remove("is-open"); });
        }
        if (camCycleBtn) {
            camCycleBtn.addEventListener("click", function () {
                camPresetIdx = (camPresetIdx + 1) % CAMERA_PRESETS.length;
                if (camModeLabelEl) camModeLabelEl.textContent = CAMERA_PRESETS[camPresetIdx].label;
                glideToPose();
            });
        }
        if (camZoomInBtn) {
            camZoomInBtn.addEventListener("click", function () {
                markCanvasActive(600);
                camPanOffset.zoom = clampZoom(camPanOffset.zoom - 0.16);
                glideToPose();
            });
        }
        if (camZoomOutBtn) {
            camZoomOutBtn.addEventListener("click", function () {
                markCanvasActive(600);
                camPanOffset.zoom = clampZoom(camPanOffset.zoom + 0.16);
                glideToPose();
            });
        }
        if (camResetBtn) {
            camResetBtn.addEventListener("click", function () {
                camPresetIdx = 0;
                camPanOffset = { x: 0, z: 0, zoom: 1 };
                if (camModeLabelEl) camModeLabelEl.textContent = CAMERA_PRESETS[0].label;
                glideToPose();
            });
        }

        if (clockEl && clockEl.dataset.serverNow) {
            let serverMs = Date.parse(clockEl.dataset.serverNow);
            if (!isNaN(serverMs)) {
                window.setInterval(function () {
                    serverMs += 1000;
                    const dt = new Date(serverMs);
                    clockEl.textContent = dt.toLocaleTimeString("en-GB", { timeZone: "Asia/Muscat", hour12: false });
                }, 1000);
            }
        }

        const splashEl = document.getElementById("ff-fishing-splash");
        const splashSkipBtn = document.getElementById("ff-splash-skip");
        const dismissSplash = function () {
            if (splashEl && !splashEl.classList.contains("is-done")) {
                splashEl.classList.add("is-done");
                glideToPose();
                window.setTimeout(function () {
                    if (splashEl.parentNode) splashEl.style.display = "none";
                }, 700);
            } else {
                glideToPose();
            }
        };
        if (splashSkipBtn) {
            splashSkipBtn.addEventListener("click", dismissSplash);
        }
        if (splashEl) {
            window.setTimeout(dismissSplash, 950);
        }

        if (!hasCanvas) {
            const sp = new URLSearchParams(window.location.search);
            const urlSt = sp.get("station");
            const urlRcvTab = sp.get("rcv_tab");
            if (urlRcvTab && ["new", "invoices", "stats"].indexOf(urlRcvTab) !== -1) {
                rcvSubTab = urlRcvTab;
            }
            if (urlSt === "products") {
                showAllProducts = true;
                activeStation = "overview";
                drawerMode = "default";
            } else {
                const allowedSt = ["overview", "receiving", "qc", "production", "freezers", "sales", "analytics", "accounts", "sitemap"];
                const initSt = allowedSt.indexOf(urlSt) !== -1 ? urlSt : "overview";
                activeStation = initSt;
                drawerMode = (initSt === "overview" || initSt === "freezers") ? "default" : initSt;
            }
        } else {
            snapCamera();
            cam.y += 7.5;
            cam.z -= 6.5;
            cam.pitch -= 0.08;
        }
        syncUI();
        syncQuickNotifButton();
        if (notifQuickBtn) {
            notifQuickBtn.addEventListener("click", activateOrTestNotifications);
        }
        if (initialNewlyTriggered && initialNewlyTriggered.length) {
            notifyDeliveredReports(initialNewlyTriggered);
        }
        if (hasCanvas) {
            window.requestAnimationFrame(renderFrame);
        }
        if (!splashEl) {
            glideToPose();
        }

        if (cfg.reportsCheckUrl) {
            window.setInterval(async function () {
                try {
                    const resp = await fetch(cfg.reportsCheckUrl);
                    const data = await resp.json();
                    if (!data.ok) return;
                    if (data.scheduled_reports) scheduledReports = data.scheduled_reports;
                    if (data.report_notifications) reportNotifications = data.report_notifications;
                    const kpiRowEl = document.getElementById("f3d-kpi-row");
            if (kpiRowEl) {
                const baseCur = (hudData.base_currency && hudData.base_currency.symbol) ? (" " + hudData.base_currency.symbol) : " ر.ع";
                const pendingDispatch = Number(hudData.sales_pending_dispatch_items || 0);
                const nearFullCount = (treeData.near_or_full || []).length;
                const cards = [
                    {
                        st: "freezers",
                        icon: "❄️",
                        label: "المخزون المتاح الحر",
                        val: fmtNum(hudData.total_free_kg || "0") + " كجم",
                        sub: "مشغول: " + fmtNum(treeData.total_used_kg || "0") + " • محجوز: " + fmtNum(hudData.total_reserved_kg || "0"),
                        warn: nearFullCount > 0,
                    },
                    {
                        st: "sales",
                        icon: "🚚",
                        label: "فواتير بانتظار الصرف",
                        val: String(pendingDispatch) + " بند",
                        sub: "معتمدة: " + (hudData.invoices_approved || 0) + " • مسودات: " + (hudData.invoices_draft || 0),
                        warn: pendingDispatch > 0,
                    },
                    {
                        st: "production",
                        icon: "🏭",
                        label: "الاستلام والإنتاج النشط",
                        val: String((hudData.production_active || 0) + (hudData.receiving_active || 0)) + " دفعة",
                        sub: "إنتاج: " + fmtNum(hudData.total_production_output_kg || "0") + " كجم (" + (hudData.total_boxes_produced || 0) + " صندوق)",
                        warn: false,
                    },
                    {
                        st: "accounts",
                        icon: "💰",
                        label: "إجمالي المبيعات المعتمدة",
                        val: fmtNum(hudData.total_approved_base_purchased || "0") + baseCur,
                        sub: "المتبقي آجل: " + fmtNum(hudData.total_approved_base_remaining || "0") + baseCur,
                        warn: false,
                    },
                ];
                kpiRowEl.innerHTML = cards.map(function (c) {
                    return '<div role="button" tabindex="0" class="f3d-kpi-card' + (c.warn ? ' is-warn' : '') + '" data-kpi-st="' + c.st + '">' +
                        '<div class="f3d-kpi-top"><span class="f3d-kpi-label">' + esc(c.label) + '</span><span class="f3d-kpi-icon">' + c.icon + '</span></div>' +
                        '<div class="f3d-kpi-value">' + esc(c.val) + '</div>' +
                        '<div class="f3d-kpi-sub">' + esc(c.sub) + '</div>' +
                        '</div>';
                }).join("");
                kpiRowEl.querySelectorAll("[data-kpi-st]").forEach(function (btn) {
                    btn.addEventListener("click", function () {
                        focusStation(btn.getAttribute("data-kpi-st"), btn.getAttribute("data-kpi-st"));
                    });
                    btn.addEventListener("keydown", function (ev) {
                        if (ev.key === "Enter" || ev.key === " ") {
                            ev.preventDefault();
                            focusStation(btn.getAttribute("data-kpi-st"), btn.getAttribute("data-kpi-st"));
                        }
                    });
                });
                stripIntegerZerosInContainer(kpiRowEl);
            }
            const liveClockEl = document.getElementById("f3d-live-clock");
            if (liveClockEl) {
                try {
                    liveClockEl.textContent = new Date().toLocaleTimeString("ar-EG", { hour: "2-digit", minute: "2-digit" });
                } catch (_e) {
                    liveClockEl.textContent = "--:--";
                }
            }
            updateUnreadReportsBadge();
            syncWarningBubbles();
                    if (data.newly_triggered && data.newly_triggered.length) {
                        notifyDeliveredReports(data.newly_triggered);
                        if (drawerMode === "analytics") renderAnalyticsPanel();
                    }
                } catch (_e) { /* ignore transient network polling errors */ }
            }, 10000);
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initFactory3D);
    } else {
        initFactory3D();
    }
})();
