(function () {
    "use strict";

    function initFactory3D() {
        const canvas = document.getElementById("factory3d-canvas");
        const dataEl = document.getElementById("freezer-3d-data");
        const hudEl = document.getElementById("factory-hud-data");
        const trucksEl = document.getElementById("receiving-trucks-data");
        const transfersEl = document.getElementById("recent-transfers-data");
        const suppliersEl = document.getElementById("active-suppliers-data");
        const locsEl = document.getElementById("transfer-locations-data");
        const configEl = document.getElementById("cold3d-config");
        const csrfInput = document.getElementById("f3d-csrf-token");
        if (!canvas || !dataEl) return;

        let treeData = JSON.parse(dataEl.textContent || "{}");
        let hudData = hudEl ? JSON.parse(hudEl.textContent || "{}") : {};
        let receivingTrucks = trucksEl ? JSON.parse(trucksEl.textContent || "[]") : [];
        let recentTransfers = transfersEl ? JSON.parse(transfersEl.textContent || "[]") : [];
        let activeSuppliers = suppliersEl ? JSON.parse(suppliersEl.textContent || "[]") : [];
        let transferLocations = locsEl ? JSON.parse(locsEl.textContent || "[]") : [];
        const cfg = configEl ? JSON.parse(configEl.textContent || "{}") : {};
        const csrfToken = csrfInput ? csrfInput.value : "";

        let freezers = treeData.freezers || [];
        let nodeById = {};
        let allFreezerLots = [];

        function rebuildIndexes() {
            freezers = treeData.freezers || [];
            nodeById = {};
            allFreezerLots = [];
            function walk(list) {
                (list || []).forEach(function (n) {
                    nodeById[n.id] = n;
                    (n.direct_lots || []).forEach(function (lot) {
                        allFreezerLots.push({
                            lot: lot,
                            locationCode: n.code,
                            locationName: n.name,
                        });
                    });
                    walk(n.children);
                });
            }
            walk(freezers);
        }
        rebuildIndexes();

        // UI Elements
        const ctx = canvas.getContext("2d");
        const crumbsEl = document.getElementById("f3d-breadcrumbs");
        const backBtn = document.getElementById("f3d-back-btn");
        const quickReceiveBtn = document.getElementById("f3d-quick-receive-btn");
        const allProductsBtn = document.getElementById("f3d-all-products-btn");
        const locationHudEl = document.getElementById("f3d-location-hud");
        const hoverTipEl = document.getElementById("f3d-hover-tip");
        const liveToastEl = document.getElementById("f3d-live-toast");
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

        let currentNodeId = null;
        let showAllProducts = false;
        let drawerMode = "default"; // "default" | "lot" | "truck" | "receive_form"
        let selectedLot = null;
        let selectedTruck = null;
        let hoveredHit = null;
        let openingNodeId = null;

        const cam = { x: 0, y: 1.9, z: 2.8, yaw: 0, pitch: -0.04 };
        let targetGlide = null;

        // Animations: fans, frost, truck arrival, active forklift product transfer
        let fanAngle = 0;
        let timeSec = 0;
        let truckArrivalAnim = 1; // 0..1 when new truck drives in
        let activeTransferAnim = null; // { startTime, duration, label, fromX, fromZ, toX, toZ }
        const doorOpenMap = {};
        const frostParticles = [];
        for (let i = 0; i < 40; i++) {
            frostParticles.push({
                x: (Math.random() - 0.5) * 16,
                y: 0.3 + Math.random() * 4.2,
                z: 1.5 + Math.random() * 19,
                r: 0.025 + Math.random() * 0.034,
                speed: 0.24 + Math.random() * 0.42,
                drift: (Math.random() - 0.5) * 0.25,
            });
        }

        let hitRegions = [];
        let toastTimer = null;

        function showToast(msg) {
            if (!liveToastEl || !msg) return;
            liveToastEl.textContent = msg;
            liveToastEl.style.display = "block";
            if (toastTimer) window.clearTimeout(toastTimer);
            toastTimer = window.setTimeout(function () {
                liveToastEl.style.display = "none";
            }, 4500);
        }

        function esc(val) {
            const d = document.createElement("div");
            d.textContent = val == null ? "" : String(val);
            return d.innerHTML;
        }

        function applyServerState(state) {
            if (!state) return;
            if (state.freezer_tree) treeData = state.freezer_tree;
            if (state.factory_hud) hudData = state.factory_hud;
            if (state.receiving_trucks) receivingTrucks = state.receiving_trucks;
            if (state.recent_transfers) recentTransfers = state.recent_transfers;
            if (state.active_suppliers) activeSuppliers = state.active_suppliers;
            if (state.transfer_locations) transferLocations = state.transfer_locations;
            rebuildIndexes();

            if (footerUsedEl) footerUsedEl.textContent = treeData.total_used_kg || "0.000";
            if (footerCapEl) {
                footerCapEl.textContent = treeData.total_capacity_kg ? (treeData.total_capacity_kg + " كجم") : "مفتوحة";
            }
            if (currentNodeId !== null && !nodeById[currentNodeId]) {
                currentNodeId = null;
            }
            if (selectedLot) {
                const updated = allFreezerLots.find(function (e) {
                    return e.lot.balance_id === selectedLot.balance_id;
                });
                selectedLot = updated ? updated.lot : null;
                if (!selectedLot && drawerMode === "lot") drawerMode = "default";
            }
            syncUI();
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
            const rect = canvas.parentElement.getBoundingClientRect();
            const cssW = rect.width || window.innerWidth || 1024;
            const cssH = rect.height || window.innerHeight || 700;
            return {
                cssW: cssW,
                cssH: cssH,
                isPhone: cssW < 640,
                isTablet: cssW >= 640 && cssW < 1050,
                isPortrait: cssW < cssH,
            };
        }

        function computeRoomBounds(node) {
            const vm = getViewportMode();
            const children = node ? (node.children || []) : [];
            const lots = node ? (node.direct_lots || []) : [];
            let lotCols;
            if (vm.isPhone) {
                lotCols = Math.min(Math.max(lots.length, 1), 2);
            } else if (vm.isTablet) {
                lotCols = children.length ? Math.min(Math.max(lots.length, 1), 2) : Math.min(Math.max(lots.length, 1), 3);
            } else {
                lotCols = children.length ? Math.min(Math.max(lots.length, 1), 3) : Math.min(Math.max(lots.length, 1), 4);
            }
            const lotRows = Math.max(1, Math.ceil(lots.length / lotCols));
            const childRows = Math.max(1, children.length);
            const maxRows = vm.isPhone ? (lotRows + (children.length && lots.length ? childRows : 0)) : Math.max(lotRows, childRows);
            const roomW = vm.isPhone ? 8.6 : (vm.isTablet ? 15.0 : 17.5);
            const roomLen = Math.max(12.0, 4.8 + maxRows * 3.3);
            return { roomW: roomW, roomLen: roomLen, lotCols: lotCols, maxRows: maxRows, vm: vm };
        }

        function computeAllProductsBounds() {
            const vm = getViewportMode();
            const maxCols = vm.isPhone ? 2 : (vm.isTablet ? 3 : 4);
            const cols = Math.min(Math.max(allFreezerLots.length, 1), maxCols);
            const rows = Math.max(1, Math.ceil(allFreezerLots.length / cols));
            const roomW = vm.isPhone ? 8.6 : (vm.isTablet ? 14.5 : 18.0);
            const roomLen = Math.max(11.5, 4.2 + rows * 3.2);
            const stepX = vm.isPhone ? 3.2 : (vm.isTablet ? 3.45 : 3.7);
            return { roomW: roomW, roomLen: roomLen, cols: cols, stepX: stepX, vm: vm };
        }

        function cameraPoseForState() {
            const vm = getViewportMode();
            if (showAllProducts) {
                const b = computeAllProductsBounds();
                const midZ = b.roomLen * 0.5;
                const baseH = Math.max(10.0, 7.0 + b.roomLen * 0.42);
                const height = vm.isPhone ? baseH * 1.08 : baseH;
                return { x: 0, y: height, z: midZ - height * 0.39, yaw: 0, pitch: -1.16 };
            }
            if (currentNodeId === null) {
                const cols = vm.isPhone ? 1 : Math.min(freezers.length, 3);
                const rows = Math.max(1, Math.ceil(freezers.length / cols));
                return {
                    x: 0,
                    y: (vm.isPhone ? 2.25 : 2.15) + (rows - 1) * 0.25,
                    z: vm.isPhone ? (1.2 - (rows - 1) * 1.1) : (freezers.length <= 1 ? 1.5 : (0.6 - (rows - 1) * 1.1)),
                    yaw: 0,
                    pitch: vm.isPhone ? -0.07 : -0.055,
                };
            }
            const node = nodeById[currentNodeId];
            const b = computeRoomBounds(node);
            const phoneLift = vm.isPhone ? 1.55 : (vm.isTablet ? 0.55 : 0);
            return {
                x: 0,
                y: 4.45 + phoneLift + Math.max(0, b.maxRows - 2) * 0.55,
                z: -1.4 - (vm.isPhone ? 1.5 : 0) - Math.max(0, b.maxRows - 2) * 0.72,
                yaw: 0,
                pitch: -0.35 - (vm.isPhone ? 0.08 : 0) - Math.max(0, b.maxRows - 2) * 0.025,
            };
        }

        function snapCamera() {
            const p = cameraPoseForState();
            cam.x = p.x;
            cam.y = p.y;
            cam.z = p.z;
            cam.yaw = p.yaw;
            cam.pitch = p.pitch;
        }

        function enterNode(nodeId, doorPos) {
            showAllProducts = false;
            selectedLot = null;
            selectedTruck = null;
            drawerMode = "default";
            if (doorPos && nodeId !== null && currentNodeId === null) {
                openingNodeId = nodeId;
                targetGlide = {
                    x: doorPos.x,
                    y: 1.85,
                    z: doorPos.z,
                    yaw: 0,
                    pitch: -0.04,
                    speed: 0.16,
                    onDone: function () {
                        openingNodeId = null;
                        currentNodeId = nodeId;
                        snapCamera();
                        syncUI();
                    },
                };
            } else {
                openingNodeId = null;
                currentNodeId = nodeId;
                snapCamera();
                syncUI();
            }
        }

        function enterAllProductsOverhead() {
            openingNodeId = null;
            targetGlide = null;
            currentNodeId = null;
            showAllProducts = true;
            selectedLot = null;
            selectedTruck = null;
            drawerMode = "default";
            snapCamera();
            syncUI();
        }

        // ------------------------------------------------------------------
        // 3D Geometry & Projection Math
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
            return {
                x: w * 0.5 + p.x * scale,
                y: h * 0.5 - p.y * scale,
                z: p.z,
                scale: scale,
            };
        }

        let framePolys = [];
        let frameSprites = [];

        function pushQuad(v0, v1, v2, v3, fill, stroke, hitTag, cullBackface, depthBias) {
            const camPts = [
                toCamSpace(v0[0], v0[1], v0[2]),
                toCamSpace(v1[0], v1[1], v1[2]),
                toCamSpace(v2[0], v2[1], v2[2]),
                toCamSpace(v3[0], v3[1], v3[2]),
            ];
            let allBehind = true;
            for (let i = 0; i < 4; i++) {
                if (camPts[i].z >= Z_NEAR) {
                    allBehind = false;
                    break;
                }
            }
            if (allBehind) return;
            const clipped = clipPolyNear(camPts);
            if (clipped.length < 3) return;
            let distSum = 0;
            for (let i = 0; i < clipped.length; i++) {
                const p = clipped[i];
                distSum += p.x * p.x + p.y * p.y + p.z * p.z;
            }
            framePolys.push({
                pts: clipped,
                depth: distSum / clipped.length + (depthBias || 0),
                fill: fill,
                stroke: stroke || null,
                hitTag: hitTag || null,
                cullBackface: !!cullBackface,
            });
        }

        function pushBox(cx, yBottom, cz, w, h, d, colors, hitTag) {
            const hw = w * 0.5;
            const hd = d * 0.5;
            const y0 = yBottom;
            const y1 = yBottom + h;
            const x0 = cx - hw, x1 = cx + hw;
            const z0 = cz - hd, z1 = cz + hd;

            pushQuad([x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], colors.front, colors.stroke, hitTag, true);
            pushQuad([x1, y0, z1], [x0, y0, z1], [x0, y1, z1], [x1, y1, z1], colors.back || colors.side, colors.stroke, hitTag, true);
            pushQuad([x0, y0, z1], [x0, y0, z0], [x0, y1, z0], [x0, y1, z1], colors.side, colors.stroke, hitTag, true);
            pushQuad([x1, y0, z0], [x1, y0, z1], [x1, y1, z1], [x1, y1, z0], colors.side, colors.stroke, hitTag, true);
            pushQuad([x0, y1, z0], [x1, y1, z0], [x1, y1, z1], [x0, y1, z1], colors.top, colors.stroke, hitTag, true);
        }

        function pushLabel(wx, wy, wz, text, opts) {
            const c = toCamSpace(wx, wy, wz);
            if (c.z < 0.45) return;
            frameSprites.push({
                kind: "label",
                cam: c,
                depth: c.x * c.x + c.y * c.y + c.z * c.z - 0.5,
                text: text,
                opts: opts || {},
            });
        }

        function pushFan(wx, wy, wz, radius, color) {
            const c = toCamSpace(wx, wy, wz);
            if (c.z < 0.45) return;
            frameSprites.push({
                kind: "fan",
                cam: c,
                depth: c.x * c.x + c.y * c.y + c.z * c.z - 0.5,
                radius: radius,
                color: color || "#67e8f9",
            });
        }

        function stateColors(state) {
            if (state === "full") return { beacon: "#ef4444", fill: "#dc2626", badgeBg: "#7f1d1d" };
            if (state === "near") return { beacon: "#f59e0b", fill: "#d97706", badgeBg: "#78350f" };
            return { beacon: "#22d3ee", fill: "#0e7490", badgeBg: "#083344" };
        }

        // ------------------------------------------------------------------
        // Low-Poly 3D Actors: Supplier Truck, Factory Workers & Forklift
        // ------------------------------------------------------------------
        function drawSupplierTruck(tx, tz, truck, isPhone) {
            const hit = { kind: "truck", truck: truck };
            const isSel = selectedTruck && selectedTruck.id === truck.id;
            const isHov = hoveredHit && hoveredHit.kind === "truck" && hoveredHit.truck.id === truck.id;
            const strokeCol = (isSel || isHov) ? "#ffffff" : "rgba(224,242,254,0.65)";

            // Wheels
            [[-0.78, -0.85], [0.78, -0.85], [-0.78, 0.95], [0.78, 0.95]].forEach(function (wOff) {
                pushBox(tx + wOff[0], 0, tz + wOff[1], 0.24, 0.48, 0.48, {
                    front: "#0f172a", side: "#020617", top: "#334155", stroke: "#475569",
                }, hit);
            });

            // Truck Chassis
            pushBox(tx, 0.34, tz + 0.05, 1.56, 0.18, 2.75, {
                front: "#1e293b", side: "#0f172a", top: "#334155", stroke: strokeCol,
            }, hit);

            // Rear Refrigerated Cargo Box (White / Teal Trim)
            pushBox(tx, 0.52, tz + 0.45, 1.62, 1.35, 1.85, {
                front: "#e2e8f0", side: "#cbd5e1", top: "#f8fafc", stroke: strokeCol,
            }, hit);
            pushBox(tx, 0.85, tz + 0.45, 1.65, 0.22, 1.86, {
                front: "#0f767e", side: "#0b4f56", top: "#15a39b",
            }, hit);

            // Front Cab (Teal Metallic) with Windshield & Supplier Inside!
            pushBox(tx, 0.52, tz - 0.88, 1.48, 0.62, 0.85, {
                front: "#0e7490", side: "#083344", top: "#22d3ee", stroke: strokeCol,
            }, hit);
            // Cab Upper Roof Frame
            pushBox(tx, 1.48, tz - 0.82, 1.42, 0.12, 0.72, {
                front: "#155e75", side: "#083344", top: "#38bdf8", stroke: strokeCol,
            }, hit);
            // Translucent Windshield Glass Frame
            pushQuad(
                [tx - 0.65, 1.05, tz - 1.31],
                [tx + 0.65, 1.05, tz - 1.31],
                [tx + 0.65, 1.48, tz - 1.2],
                [tx - 0.65, 1.48, tz - 1.2],
                "rgba(125, 211, 252, 0.34)",
                "#bae6fd",
                hit
            );
            // Driver / Supplier Sitting Inside the Cab!
            pushBox(tx - 0.25, 0.88, tz - 0.9, 0.36, 0.34, 0.28, {
                front: "#14b8a6", side: "#0f767e", top: "#2dd4bf",
            }, hit);
            pushBox(tx - 0.25, 1.22, tz - 0.9, 0.24, 0.24, 0.24, {
                front: "#fed7aa", side: "#fdba74", top: "#78350f",
            }, hit);

            // Headlights & License Plate Bar
            pushBox(tx - 0.52, 0.62, tz - 1.32, 0.22, 0.14, 0.06, {
                front: "#fef08a", side: "#eab308", top: "#ffffff",
            }, hit);
            pushBox(tx + 0.52, 0.62, tz - 1.32, 0.22, 0.14, 0.06, {
                front: "#fef08a", side: "#eab308", top: "#ffffff",
            }, hit);

            // Floating Plate Number Badge on Cargo Box
            pushLabel(tx, 1.98, tz + 0.3, "عربية: " + truck.plate_display, {
                bg: "rgba(15, 118, 126, 0.95)",
                border: "#5eead4",
                color: "#ffffff",
                sub: "المورّد: " + truck.supplier_name + (isPhone ? "" : (" (" + truck.batch_code + ")")),
                hitTag: hit,
                compactMobile: isPhone,
            });
        }

        function drawWorker(wx, wz, coatColor, hatColor, phase, labelText) {
            const bob = Math.abs(Math.sin(timeSec * 3.5 + phase)) * 0.06;
            const swing = Math.sin(timeSec * 3.5 + phase) * 0.12;
            // Boots / Legs
            pushBox(wx - 0.1, 0, wz, 0.14, 0.52, 0.16, {
                front: "#1e293b", side: "#0f172a", top: "#334155",
            });
            pushBox(wx + 0.1, 0, wz + swing * 0.3, 0.14, 0.52, 0.16, {
                front: "#1e293b", side: "#0f172a", top: "#334155",
            });
            // Torso (Factory Coat)
            pushBox(wx, 0.52 + bob, wz, 0.42, 0.56, 0.24, {
                front: coatColor || "#f1f5f9", side: "#cbd5e1", top: "#ffffff", stroke: "rgba(148,163,184,0.5)",
            });
            // Head + Safety Helmet
            pushBox(wx, 1.08 + bob, wz, 0.24, 0.24, 0.24, {
                front: "#fed7aa", side: "#fdba74", top: "#fed7aa",
            });
            pushBox(wx, 1.28 + bob, wz, 0.28, 0.14, 0.28, {
                front: hatColor || "#14b8a6", side: "#0f767e", top: hatColor || "#2dd4bf",
            });
            if (labelText) {
                pushLabel(wx, 1.72 + bob, wz, labelText, {
                    bg: "rgba(7, 37, 48, 0.88)",
                    border: "#38bdf8",
                    color: "#e0f2fe",
                });
            }
        }

        function drawForklift(fx, fz, hasCargo, cargoText) {
            // Wheels
            [[-0.45, -0.45], [0.45, -0.45], [-0.45, 0.45], [0.45, 0.45]].forEach(function (wOff) {
                pushBox(fx + wOff[0], 0, fz + wOff[1], 0.18, 0.32, 0.32, {
                    front: "#0f172a", side: "#020617", top: "#334155",
                });
            });
            // Yellow Forklift Body
            pushBox(fx, 0.24, fz - 0.1, 0.92, 0.52, 1.15, {
                front: "#f59e0b", side: "#d97706", top: "#fbbf24", stroke: "#fef3c7",
            });
            // Roll Cage + Operator
            pushBox(fx, 0.76, fz - 0.2, 0.4, 0.38, 0.3, {
                front: "#0f767e", side: "#083344", top: "#15a39b",
            });
            pushBox(fx, 1.14, fz - 0.2, 0.24, 0.24, 0.24, {
                front: "#fed7aa", side: "#fdba74", top: "#fbbf24",
            });
            pushBox(fx, 1.44, fz - 0.15, 0.84, 0.08, 0.9, {
                front: "#1e293b", side: "#0f172a", top: "#334155",
            });
            // Front Mast & Forks
            pushBox(fx - 0.28, 0.2, fz + 0.52, 0.1, 1.45, 0.1, {
                front: "#334155", side: "#1e293b", top: "#64748b",
            });
            pushBox(fx + 0.28, 0.2, fz + 0.52, 0.1, 1.45, 0.1, {
                front: "#334155", side: "#1e293b", top: "#64748b",
            });
            pushBox(fx - 0.24, 0.18, fz + 0.88, 0.12, 0.06, 0.7, {
                front: "#94a3b8", side: "#64748b", top: "#cbd5e1",
            });
            pushBox(fx + 0.24, 0.18, fz + 0.88, 0.12, 0.06, 0.7, {
                front: "#94a3b8", side: "#64748b", top: "#cbd5e1",
            });

            if (hasCargo) {
                pushBox(fx, 0.24, fz + 0.92, 0.85, 0.55, 0.78, {
                    front: "#15a39b", side: "#0f767e", top: "#2dd4bf", stroke: "#ffffff",
                });
                if (cargoText) {
                    pushLabel(fx, 1.28, fz + 0.92, cargoText, {
                        bg: "rgba(180, 83, 9, 0.95)",
                        border: "#fcd34d",
                        color: "#ffffff",
                    });
                }
            }
        }

        // ------------------------------------------------------------------
        // Scene A: Factory Corridor (Truck + Workers + Forklift + FREEZERs)
        // ------------------------------------------------------------------
        function buildFactoryCorridorScene() {
            const vm = getViewportMode();
            const hallW = 21;
            const hallH = 6.2;
            const hallLen = 25;

            const tile = 2.625;
            for (let z = -3; z < hallLen; z += tile) {
                for (let x = -hallW / 2; x < hallW / 2; x += tile) {
                    const isAisle = x >= -3.8 && x <= 3.8;
                    const shade = ((Math.round(x / tile) + Math.round(z / tile)) % 2 === 0);
                    const floorColor = isAisle
                        ? (shade ? "#133a4b" : "#103242")
                        : (shade ? "#1a2f3d" : "#162936");
                    pushQuad(
                        [x, 0, z],
                        [x + tile, 0, z],
                        [x + tile, 0, z + tile],
                        [x, 0, z + tile],
                        floorColor,
                        "rgba(103, 232, 249, 0.08)",
                        null,
                        false,
                        50000
                    );
                }
            }

            pushQuad([-3.85, 0.01, -3], [-3.68, 0.01, -3], [-3.68, 0.01, 22], [-3.85, 0.01, 22], "#f59e0b", null, null, false, 49000);
            pushQuad([3.68, 0.01, -3], [3.85, 0.01, -3], [3.85, 0.01, 22], [3.68, 0.01, 22], "#f59e0b", null, null, false, 49000);

            for (let z = -3; z < hallLen; z += 5) {
                pushQuad([-hallW / 2, 0, z], [-hallW / 2, 0, z + 5], [-hallW / 2, hallH, z + 5], [-hallW / 2, hallH, z], "#0c2230", "rgba(125,211,252,0.12)", null, false, 45000);
                pushQuad([hallW / 2, 0, z + 5], [hallW / 2, 0, z], [hallW / 2, hallH, z], [hallW / 2, hallH, z + 5], "#0c2230", "rgba(125,211,252,0.12)", null, false, 45000);
                pushQuad([-hallW / 2 + 0.02, 0, z], [-hallW / 2 + 0.02, 0, z + 5], [-hallW / 2 + 0.02, 0.45, z + 5], [-hallW / 2 + 0.02, 0.45, z], "#0f767e", null, null, false, 44000);
                pushQuad([hallW / 2 - 0.02, 0, z + 5], [hallW / 2 - 0.02, 0, z], [hallW / 2 - 0.02, 0.45, z], [hallW / 2 - 0.02, 0.45, z + 5], "#0f767e", null, null, false, 44000);
            }
            pushQuad([-hallW / 2, 0, hallLen], [hallW / 2, 0, hallLen], [hallW / 2, hallH, hallLen], [-hallW / 2, hallH, hallLen], "#081924", "rgba(125,211,252,0.18)", null, false, 46000);

            for (let z = 1; z < hallLen; z += 4.6) {
                pushBox(0, hallH - 0.35, z, hallW, 0.35, 0.25, {
                    front: "#133548", side: "#0c2533", top: "#1c4b66", stroke: "rgba(186,230,253,0.18)",
                });
                pushBox(-3.5, hallH - 0.42, z, 1.5, 0.08, 0.35, { front: "#e0f2fe", side: "#7dd3fc", top: "#ffffff" });
                pushBox(3.5, hallH - 0.42, z, 1.5, 0.08, 0.35, { front: "#e0f2fe", side: "#7dd3fc", top: "#ffffff" });
            }

            // Receiving Dock + Supplier Truck!
            if (receivingTrucks.length) {
                const leadTruck = receivingTrucks[0];
                if (truckArrivalAnim < 1) {
                    truckArrivalAnim = Math.min(1, truckArrivalAnim + 0.035);
                }
                const targetZ = vm.isPhone ? 5.6 : 5.4;
                const startZ = targetZ - 4.2;
                const curZ = startZ + (targetZ - startZ) * truckArrivalAnim;
                const truckX = vm.isPhone ? -1.45 : -5.6;
                drawSupplierTruck(truckX, curZ, leadTruck, vm.isPhone);
            } else {
                const recHit = { kind: "receive_gate" };
                pushBox(vm.isPhone ? -1.6 : -6.2, 0, 5.4, 2.6, 1.05, 3.2, {
                    front: "#1c4e63", side: "#123849", top: "#296d87", stroke: "rgba(125,211,252,0.45)",
                }, recHit);
                pushLabel(vm.isPhone ? -1.6 : -6.2, 2.0, 5.4, "+ بوابة الاستلام (اضغط لاستقبال مورد)", {
                    bg: "rgba(7, 37, 48, 0.92)", border: "#15a39b", hitTag: recHit, compactMobile: vm.isPhone,
                });
            }

            // Side Factory Stations & Workers inside the hall
            if (!vm.isPhone) {
                pushBox(-8.2, 0, 11.2, 2.8, 1.1, 3.6, {
                    front: "#1d4b6a", side: "#13344a", top: "#2563eb", stroke: "rgba(147,197,253,0.3)",
                });
                pushLabel(-8.2, 2.15, 11.2, "الإنتاج والتجهيز (" + (hudData.production_active || 0) + " دفعة)", {
                    bg: "rgba(11, 54, 70, 0.9)", border: "#38bdf8",
                });

                pushBox(8.2, 0, 6.2, 2.8, 1.08, 4.0, {
                    front: "#145344", side: "#0d3b30", top: "#147d5c", stroke: "rgba(110,231,183,0.35)",
                });
                pushLabel(8.2, 2.15, 6.2, "المبيعات والتصدير (" + (hudData.invoices_approved || 0) + " معتمدة)", {
                    bg: "rgba(12, 59, 46, 0.9)", border: "#34d399",
                });

                // Factory Workers at Processing & Receiving
                drawWorker(-4.0, 6.4, "#f8fafc", "#14b8a6", 0.4, "عامل استلام");
                if ((hudData.production_active || 0) > 0) {
                    drawWorker(-6.2, 11.0, "#f8fafc", "#38bdf8", 2.1, "عامل إنتاج");
                }
                drawWorker(6.1, 7.2, "#f8fafc", "#34d399", 4.0, null);
            } else {
                drawWorker(1.8, 5.8, "#f8fafc", "#14b8a6", 0.4, null);
            }

            // Animated Forklift carrying transferred product or patrolling near Freezers!
            if (activeTransferAnim) {
                const elapsed = timeSec - activeTransferAnim.startTime;
                const progress = Math.min(1, elapsed / activeTransferAnim.duration);
                const fx = activeTransferAnim.fromX + (activeTransferAnim.toX - activeTransferAnim.fromX) * progress;
                const fz = activeTransferAnim.fromZ + (activeTransferAnim.toZ - activeTransferAnim.fromZ) * progress;
                drawForklift(fx, fz, true, activeTransferAnim.label);
                if (progress >= 1) {
                    activeTransferAnim = null;
                }
            } else {
                const patrolX = (vm.isPhone ? 1.5 : 2.3) + Math.sin(timeSec * 0.55) * (vm.isPhone ? 0.55 : 1.15);
                const patrolZ = vm.isPhone ? 7.6 : 7.8;
                drawForklift(patrolX, patrolZ, recentTransfers.length > 0, null);
            }

            // FREEZER CHAMBERS ONLY
            if (!freezers.length) {
                pushLabel(0, 2.3, 9.5, "لا توجد فريزرات (FREEZER) مسجلة بعد", {
                    bg: "rgba(127, 29, 29, 0.92)", border: "#f87171",
                });
                return;
            }

            const count = freezers.length;
            const cols = vm.isPhone ? 1 : Math.min(count, 3);
            const spacingX = cols === 2 ? 5.2 : 4.8;
            const spacingZ = 5.2;
            const baseZ = 10.8;

            freezers.forEach(function (fz, idx) {
                const col = idx % cols;
                const row = Math.floor(idx / cols);
                const cx = (col - (cols - 1) * 0.5) * spacingX;
                const cz = baseZ + row * spacingZ;

                const doorW = cols >= 3 ? 3.8 : 4.4;
                const doorH = 3.85;
                const depth = 3.5;
                const frontZ = cz - depth * 0.5;
                const sc = stateColors(fz.state);
                const isHov = hoveredHit && hoveredHit.kind === "node" && hoveredHit.node.id === fz.id;
                const isOpening = openingNodeId === fz.id;

                const targetOpen = (isHov || isOpening) ? 1 : 0;
                const curOpen = doorOpenMap[fz.id] || 0;
                doorOpenMap[fz.id] = curOpen + (targetOpen - curOpen) * 0.16;
                const openOffset = doorOpenMap[fz.id] * (doorW * 0.24);

                const hit = {
                    kind: "node",
                    node: fz,
                    enterPos: { x: cx, z: frontZ + 0.5 },
                };

                pushBox(cx - doorW * 0.45, 0, cz, doorW * 0.12, doorH, depth, {
                    front: "#184e68", side: "#0f3547", top: "#226787", stroke: isHov ? "#67e8f9" : "rgba(165,243,252,0.38)",
                }, hit);
                pushBox(cx + doorW * 0.45, 0, cz, doorW * 0.12, doorH, depth, {
                    front: "#184e68", side: "#0f3547", top: "#226787", stroke: isHov ? "#67e8f9" : "rgba(165,243,252,0.38)",
                }, hit);
                pushBox(cx, doorH - 0.55, cz, doorW, 0.55, depth, {
                    front: "#1e5d7a", side: "#123c50", top: "#287699", stroke: isHov ? "#67e8f9" : "rgba(165,243,252,0.45)",
                }, hit);

                pushQuad(
                    [cx - doorW * 0.38, 0, cz + depth * 0.45],
                    [cx + doorW * 0.38, 0, cz + depth * 0.45],
                    [cx + doorW * 0.38, doorH - 0.55, cz + depth * 0.45],
                    [cx - doorW * 0.38, doorH - 0.55, cz + depth * 0.45],
                    "#062534",
                    "rgba(103,232,249,0.28)",
                    hit
                );

                const leafW = doorW * 0.38;
                pushBox(cx - leafW * 0.5 - openOffset, 0.02, frontZ + 0.06, leafW, doorH - 0.65, 0.16, {
                    front: "#266e8d", side: "#16485e", top: "#3889ab", stroke: isHov ? "#67e8f9" : "rgba(224,242,254,0.52)",
                }, hit);
                pushBox(cx + leafW * 0.5 + openOffset, 0.02, frontZ + 0.06, leafW, doorH - 0.65, 0.16, {
                    front: "#266e8d", side: "#16485e", top: "#3889ab", stroke: isHov ? "#67e8f9" : "rgba(224,242,254,0.52)",
                }, hit);

                pushBox(cx - 0.16 - openOffset, 1.32, frontZ - 0.05, 0.08, 0.62, 0.08, {
                    front: "#e2e8f0", side: "#94a3b8", top: "#f8fafc",
                }, hit);
                pushBox(cx + 0.16 + openOffset, 1.32, frontZ - 0.05, 0.08, 0.62, 0.08, {
                    front: "#e2e8f0", side: "#94a3b8", top: "#f8fafc",
                }, hit);

                pushBox(cx, doorH, frontZ + 0.35, 0.35, 0.25, 0.35, {
                    front: sc.beacon, side: sc.fill, top: "#ffffff",
                }, hit);

                pushFan(cx - doorW * 0.26, doorH - 0.28, frontZ - 0.05, 0.22, "#67e8f9");
                pushFan(cx + doorW * 0.26, doorH - 0.28, frontZ - 0.05, 0.22, "#67e8f9");

                const pctStr = fz.percent !== null ? fz.percent + "%" : "مفتوحة";
                const tempStr = (fz.temperature_min !== null || fz.temperature_max !== null)
                    ? " | " + (fz.temperature_min || "") + "°C"
                    : "";
                pushLabel(
                    cx,
                    doorH + 0.72,
                    frontZ,
                    fz.code + " — " + fz.name + " (" + pctStr + tempStr + ") | " + fz.total_used_kg + " كجم",
                    {
                        bg: isHov ? "#0e7490" : sc.badgeBg,
                        border: isHov ? "#ffffff" : sc.beacon,
                        sub: "اضغط للدخول جوه الفريزر • " + fz.children_count + " تقسيم / " + fz.total_lots_count + " لوط",
                        hitTag: hit,
                    }
                );
            });
        }

        // Helper to draw a compact 3D fish product pallet cleanly visible
        function drawOverheadLotPallet(px, pz, lot, extraLocationTag, labelLift) {
            const isSel = selectedLot && selectedLot.balance_id === lot.balance_id;
            const isHov = hoveredHit && hoveredHit.kind === "lot" && hoveredHit.lot.balance_id === lot.balance_id;
            const hit = { kind: "lot", lot: lot };

            pushBox(px, 0, pz, 1.85, 0.16, 1.65, {
                front: "#1e3a8a", side: "#172554", top: "#2563eb", stroke: "rgba(147,197,253,0.5)",
            }, hit);

            const layers = Math.min(Math.max(Math.ceil((lot.box_count || 1) / 10), 1), 2);
            const boxFill = lot.status === "AVAILABLE" ? "#0f767e" : (lot.status === "QUARANTINE" ? "#b45309" : "#991b1b");
            const boxTop = lot.status === "AVAILABLE" ? "#15a39b" : (lot.status === "QUARANTINE" ? "#f59e0b" : "#ef4444");
            const boxStroke = (isSel || isHov) ? "#ffffff" : "rgba(224,242,254,0.55)";

            for (let ly = 0; ly < layers; ly++) {
                const yB = 0.16 + ly * 0.36;
                pushBox(px - 0.42, yB, pz, 0.76, 0.32, 1.32, {
                    front: boxFill, side: "#0a4b52", top: boxTop, stroke: boxStroke,
                }, hit);
                pushBox(px + 0.42, yB, pz, 0.76, 0.32, 1.32, {
                    front: boxFill, side: "#0a4b52", top: boxTop, stroke: boxStroke,
                }, hit);
            }

            if (lot.has_separate_box) {
                const topY = 0.16 + layers * 0.36;
                pushBox(px, topY, pz, 0.8, 0.28, 0.8, {
                    front: "#d97706", side: "#92400e", top: "#fbbf24", stroke: "#fef3c7",
                }, hit);
            }

            const lblY = 0.72 + layers * 0.36 + (lot.has_separate_box ? 0.28 : 0) + (labelLift || 0);
            const vm = getViewportMode();
            const subLine = vm.isPhone
                ? (lot.lot_code + " • " + lot.box_count + " ص")
                : (extraLocationTag
                    ? (extraLocationTag + " • " + lot.lot_code + " (" + lot.box_count + " صندوق)")
                    : (lot.lot_code + " • " + lot.box_count + " صندوق"));
            pushLabel(px, lblY, pz, lot.species_name + " • " + lot.quantity_kg + " كجم", {
                bg: isSel ? "#0f767e" : "rgba(3, 20, 30, 0.94)",
                border: (isSel || isHov) ? "#ffffff" : (lot.has_separate_box ? "#fbbf24" : "#5eead4"),
                sub: subLine,
                hitTag: hit,
                compactMobile: true,
            });
        }

        // ------------------------------------------------------------------
        // Scene B: Walk-In Freezer Interior (with Worker & Active Forklift)
        // ------------------------------------------------------------------
        function buildOverheadRoomScene(node) {
            const children = node.children || [];
            const lots = node.direct_lots || [];
            const b = computeRoomBounds(node);
            const roomW = b.roomW;
            const roomLen = b.roomLen;
            const wallH = 5.4;
            const vm = b.vm;

            const tile = 2.5;
            for (let z = -1; z < roomLen; z += tile) {
                for (let x = -roomW / 2; x < roomW / 2; x += tile) {
                    const shade = ((Math.round(x / tile) + Math.round(z / tile)) % 2 === 0);
                    pushQuad(
                        [x, 0, z],
                        [x + tile, 0, z],
                        [x + tile, 0, z + tile],
                        [x, 0, z + tile],
                        shade ? "#0c3144" : "#0a2838",
                        "rgba(186, 230, 253, 0.16)",
                        null,
                        false,
                        50000
                    );
                }
            }

            for (let z = -1; z < roomLen; z += 4.2) {
                const zEnd = Math.min(roomLen, z + 4.2);
                pushQuad([-roomW / 2, 0, z], [-roomW / 2, 0, zEnd], [-roomW / 2, wallH, zEnd], [-roomW / 2, wallH, z], "#124259", "rgba(224,242,254,0.22)", null, false, 45000);
                pushQuad([roomW / 2, 0, zEnd], [roomW / 2, 0, z], [roomW / 2, wallH, z], [roomW / 2, wallH, zEnd], "#124259", "rgba(224,242,254,0.22)", null, false, 45000);
                pushQuad([-roomW / 2 + 0.03, 0, z], [-roomW / 2 + 0.03, 0, zEnd], [-roomW / 2 + 0.03, 0.35, zEnd], [-roomW / 2 + 0.03, 0.35, z], "#38bdf8", null, null, false, 44000);
                pushQuad([roomW / 2 - 0.03, 0, zEnd], [roomW / 2 - 0.03, 0, z], [roomW / 2 - 0.03, 0.35, z], [roomW / 2 - 0.03, 0.35, zEnd], "#38bdf8", null, null, false, 44000);
            }
            pushQuad([-roomW / 2, 0, roomLen], [roomW / 2, 0, roomLen], [roomW / 2, wallH, roomLen], [-roomW / 2, wallH, roomLen], "#0a2d3f", "rgba(186,230,253,0.28)", null, false, 46000);

            for (let z = 4.5; z < roomLen - 0.5; z += 5.5) {
                pushBox(0, wallH - 0.65, z, 5.2, 0.6, 0.95, {
                    front: "#1d5d7a", side: "#113d52", top: "#2b7fa6", stroke: "rgba(224,242,254,0.45)",
                });
                pushQuad(
                    [-2.1, wallH - 0.65, z - 0.45],
                    [2.1, wallH - 0.65, z - 0.45],
                    [3.2, 1.8, z - 1.6],
                    [-3.2, 1.8, z - 1.6],
                    "rgba(186, 230, 253, 0.07)",
                    null,
                    null,
                    false,
                    12000
                );
                pushFan(-1.55, wallH - 0.35, z - 0.48, 0.27, "#a5f3fc");
                pushFan(0, wallH - 0.35, z - 0.48, 0.27, "#a5f3fc");
                pushFan(1.55, wallH - 0.35, z - 0.48, 0.27, "#a5f3fc");
            }

            const pctStr = node.percent !== null ? node.percent + "%" : "مفتوحة";
            const tempStr = (node.temperature_min !== null || node.temperature_max !== null)
                ? (" | " + (node.temperature_min || "") + "°C")
                : "";
            pushBox(0, 2.55, roomLen - 0.14, 6.8, 1.55, 0.14, {
                front: "#041824", side: "#0b3145", top: "#155e75", stroke: "#67e8f9",
            });
            pushLabel(0, 3.35, roomLen - 0.24, node.code + " — " + node.name + " (" + node.type_label + tempStr + ")", {
                bg: "rgba(3, 20, 30, 0.96)",
                border: "#67e8f9",
                sub: "المجموع: " + node.total_used_kg + " كجم | مباشر هنا: " + node.direct_used_kg + " كجم | الإشغال: " + pctStr,
            });

            if (!vm.isPhone && children.length && lots.length) {
                pushQuad([-3.55, 0.02, 0.5], [-3.42, 0.02, 0.5], [-3.42, 0.02, roomLen - 0.5], [-3.55, 0.02, roomLen - 0.5], "#38bdf8", null, null, false, 49000);
            }

            if (children.length) {
                const cx = vm.isPhone ? 0 : (lots.length ? -6.0 : 0);
                children.forEach(function (child, idx) {
                    const cz = (vm.isPhone ? 3.2 : 3.6) + idx * 3.6;
                    const bw = vm.isPhone ? 4.0 : (lots.length ? 3.5 : 4.4);
                    const bd = 2.4;
                    const bh = 2.55;
                    const sc = stateColors(child.state);
                    const isHov = hoveredHit && hoveredHit.kind === "node" && hoveredHit.node.id === child.id;
                    const hit = { kind: "node", node: child };

                    pushBox(cx, 0, cz, bw, bh, bd, {
                        front: "#1c5773", side: "#113a4f", top: "#226c8f", stroke: isHov ? "#67e8f9" : "rgba(186,230,253,0.48)",
                    }, hit);

                    const fillH = Math.max(0.25, ((child.percent || 35) / 100) * 1.75);
                    pushBox(cx, 0.15, cz - bd * 0.5 - 0.04, bw * 0.55, fillH, 0.08, {
                        front: sc.fill, side: sc.beacon, top: sc.beacon, stroke: sc.beacon,
                    }, hit);

                    pushFan(cx, bh - 0.3, cz - bd * 0.5 - 0.05, 0.18, "#67e8f9");
                    pushLabel(cx, bh + 0.55, cz - 0.2, child.code + " — " + child.name, {
                        bg: isHov ? "#0e7490" : sc.badgeBg,
                        border: isHov ? "#ffffff" : sc.beacon,
                        sub: child.type_label + " • " + child.total_used_kg + " كجم (" + child.total_lots_count + " لوط) — اضغط للدخول",
                        hitTag: hit,
                    });
                });
            }

            if (lots.length) {
                const cols = b.lotCols;
                const stepX = vm.isPhone ? 3.25 : (children.length ? 3.35 : 3.25);
                const startX = (vm.isPhone || !children.length) ? -((cols - 1) * stepX) * 0.5 : -1.45;
                const baseLotZ = (vm.isPhone && children.length) ? (3.6 + children.length * 3.5) : 2.8;

                lots.forEach(function (lot, idx) {
                    const col = idx % cols;
                    const row = Math.floor(idx / cols);
                    const px = startX + col * stepX;
                    const pz = baseLotZ + row * 3.35;
                    const lift = (col % 2) * 0.36;
                    drawOverheadLotPallet(px, pz, lot, null, lift);
                });
            } else if (!children.length) {
                pushLabel(0, 1.8, roomLen * 0.45, "لا توجد منتجات أو تقسيمات داخل " + node.code + " حالياً", {
                    bg: "rgba(6, 46, 54, 0.92)", border: "rgba(94,234,212,0.5)",
                });
            }

            // Inside-the-Freezer Forklift / Worker animating product transfers!
            if (activeTransferAnim) {
                const elapsed = timeSec - activeTransferAnim.startTime;
                const progress = Math.min(1, elapsed / activeTransferAnim.duration);
                const startPosX = vm.isPhone ? 1.8 : 2.5;
                const endPosX = children.length ? (vm.isPhone ? 0 : -5.0) : -2.5;
                const fx = startPosX + (endPosX - startPosX) * progress;
                const fz = 2.6 + progress * 2.4;
                drawForklift(fx, fz, true, activeTransferAnim.label);
                if (progress >= 1) {
                    activeTransferAnim = null;
                }
            } else if (!vm.isPhone) {
                drawWorker(roomW * 0.5 - 1.4, 3.2, "#e0f2fe", "#38bdf8", 1.2, "مراقب التبريد");
            }
        }

        function buildAllProductsOverheadScene() {
            const b = computeAllProductsBounds();
            const roomW = b.roomW;
            const roomLen = b.roomLen;
            const cols = b.cols;

            const tile = 2.91;
            for (let z = 0; z < roomLen; z += tile) {
                for (let x = -roomW / 2; x < roomW / 2; x += tile) {
                    const shade = ((Math.round(x / tile) + Math.round(z / tile)) % 2 === 0);
                    pushQuad(
                        [x, 0, z],
                        [x + tile, 0, z],
                        [x + tile, 0, z + tile],
                        [x, 0, z + tile],
                        shade ? "#0c2d3e" : "#0a2534",
                        "rgba(165, 243, 252, 0.14)",
                        null,
                        false,
                        50000
                    );
                }
            }

            if (!allFreezerLots.length) {
                pushLabel(0, 1.6, roomLen * 0.45, "لا توجد منتجات مخزنة في الفريزرات حالياً", {
                    bg: "rgba(6, 46, 54, 0.9)", border: "rgba(94,234,212,0.5)",
                });
                return;
            }

            const stepX = b.stepX;
            allFreezerLots.forEach(function (entry, idx) {
                const col = idx % cols;
                const row = Math.floor(idx / cols);
                const px = (col - (cols - 1) * 0.5) * stepX;
                const pz = 2.6 + row * 3.1;
                drawOverheadLotPallet(px, pz, entry.lot, entry.locationCode, (col % 2) * 0.34);
            });
        }

        // ------------------------------------------------------------------
        // Frame Render
        // ------------------------------------------------------------------
        function resizeCanvas() {
            const rect = canvas.parentElement.getBoundingClientRect();
            const dpr = Math.min(window.devicePixelRatio || 1, 2);
            const targetW = Math.max(320, Math.floor(rect.width * dpr));
            const targetH = Math.max(360, Math.floor(rect.height * dpr));
            if (canvas.width !== targetW || canvas.height !== targetH) {
                canvas.width = targetW;
                canvas.height = targetH;
            }
            return { w: canvas.width, h: canvas.height, dpr: dpr };
        }

        function drawFrame() {
            const dims = resizeCanvas();
            const w = dims.w;
            const h = dims.h;
            const dpr = dims.dpr;
            const isPhone = (w / dpr) < 640;
            const aspect = w / h;
            const focal = aspect < 1.15 ? Math.min(h * 1.0, w * 1.44) : h * 1.05;

            timeSec += 0.016;
            fanAngle += 0.14;

            if (targetGlide) {
                const s = targetGlide.speed || 0.16;
                cam.x += (targetGlide.x - cam.x) * s;
                cam.y += (targetGlide.y - cam.y) * s;
                cam.z += (targetGlide.z - cam.z) * s;
                cam.yaw += (targetGlide.yaw - cam.yaw) * s;
                cam.pitch += (targetGlide.pitch - cam.pitch) * s;
                if (Math.hypot(targetGlide.x - cam.x, targetGlide.y - cam.y, targetGlide.z - cam.z) < 0.28) {
                    const done = targetGlide.onDone;
                    targetGlide = null;
                    if (done) done();
                }
            }

            const bgGrad = ctx.createLinearGradient(0, 0, 0, h);
            bgGrad.addColorStop(0, "#041621");
            bgGrad.addColorStop(0.55, "#0a2a3b");
            bgGrad.addColorStop(1, "#061b26");
            ctx.fillStyle = bgGrad;
            ctx.fillRect(0, 0, w, h);

            framePolys = [];
            frameSprites = [];

            if (showAllProducts) {
                buildAllProductsOverheadScene();
            } else if (currentNodeId === null) {
                buildFactoryCorridorScene();
            } else if (nodeById[currentNodeId]) {
                buildOverheadRoomScene(nodeById[currentNodeId]);
            }

            framePolys.sort(function (a, b) { return b.depth - a.depth; });
            hitRegions = [];

            for (let i = 0; i < framePolys.length; i++) {
                const poly = framePolys[i];
                const screenPts = [];
                for (let j = 0; j < poly.pts.length; j++) {
                    screenPts.push(projectCam(poly.pts[j], w, h, focal));
                }

                if (poly.cullBackface && screenPts.length >= 3) {
                    const ax = screenPts[1].x - screenPts[0].x;
                    const ay = screenPts[1].y - screenPts[0].y;
                    const bx = screenPts[2].x - screenPts[0].x;
                    const by = screenPts[2].y - screenPts[0].y;
                    if (ax * by - ay * bx >= 0) continue;
                }

                ctx.beginPath();
                for (let j = 0; j < screenPts.length; j++) {
                    if (j === 0) ctx.moveTo(screenPts[j].x, screenPts[j].y);
                    else ctx.lineTo(screenPts[j].x, screenPts[j].y);
                }
                ctx.closePath();
                ctx.fillStyle = poly.fill;
                ctx.fill();
                if (poly.stroke) {
                    ctx.strokeStyle = poly.stroke;
                    ctx.lineWidth = Math.max(1, dpr);
                    ctx.stroke();
                }
                if (poly.hitTag) {
                    hitRegions.push({ pts: screenPts, tag: poly.hitTag });
                }
            }

            ctx.save();
            for (let i = 0; i < frostParticles.length; i++) {
                const fp = frostParticles[i];
                fp.y -= fp.speed * 0.015;
                fp.x += Math.sin(timeSec + i) * fp.drift * 0.012;
                if (fp.y < 0.2) fp.y = 4.2;
                const cp = toCamSpace(fp.x, fp.y, fp.z);
                if (cp.z > 0.5) {
                    const sp = projectCam(cp, w, h, focal);
                    const rad = Math.max(1.2 * dpr, fp.r * sp.scale);
                    ctx.beginPath();
                    ctx.arc(sp.x, sp.y, rad, 0, Math.PI * 2);
                    ctx.fillStyle = (currentNodeId || showAllProducts) ? "rgba(224, 242, 254, 0.48)" : "rgba(165, 243, 252, 0.26)";
                    ctx.fill();
                }
            }
            ctx.restore();

            frameSprites.sort(function (a, b) { return b.depth - a.depth; });
            ctx.save();
            for (let i = 0; i < frameSprites.length; i++) {
                const spItem = frameSprites[i];
                const sp = projectCam(spItem.cam, w, h, focal);
                if (sp.x < -220 || sp.x > w + 220 || sp.y < -120 || sp.y > h + 120) continue;

                if (spItem.kind === "fan") {
                    const r = Math.max(6 * dpr, Math.min(28 * dpr, spItem.radius * sp.scale));
                    ctx.save();
                    ctx.translate(sp.x, sp.y);
                    ctx.beginPath();
                    ctx.arc(0, 0, r, 0, Math.PI * 2);
                    ctx.fillStyle = "rgba(4, 20, 30, 0.88)";
                    ctx.fill();
                    ctx.strokeStyle = spItem.color;
                    ctx.lineWidth = Math.max(1.2, dpr);
                    ctx.stroke();

                    ctx.rotate(fanAngle);
                    for (let b = 0; b < 4; b++) {
                        ctx.rotate(Math.PI * 0.5);
                        ctx.beginPath();
                        ctx.ellipse(r * 0.45, 0, r * 0.36, r * 0.16, 0.25, 0, Math.PI * 2);
                        ctx.fillStyle = spItem.color;
                        ctx.fill();
                    }
                    ctx.restore();
                } else if (spItem.kind === "label") {
                    const isNarrow = isPhone;
                    const minF = isNarrow ? 9.5 * dpr : 12 * dpr;
                    const maxF = isNarrow ? 11.5 * dpr : 15.5 * dpr;
                    const fontSize = Math.round(Math.max(minF, Math.min(maxF, (sp.scale / 46) * 12.2 * dpr)));
                    ctx.font = "700 " + fontSize + "px 'Cairo', 'Tajawal', sans-serif";
                    const mainW = ctx.measureText(spItem.text).width;
                    let subW = 0;
                    const subFontSize = Math.round(fontSize * 0.82);
                    if (spItem.opts.sub) {
                        ctx.font = "600 " + subFontSize + "px 'Cairo', 'Tajawal', sans-serif";
                        subW = ctx.measureText(spItem.opts.sub).width;
                    }
                    const padX = (isNarrow ? 6 : 10) * dpr;
                    const maxAllowedBoxW = (isNarrow && spItem.opts.compactMobile)
                        ? Math.min(w * 0.45, 178 * dpr)
                        : (w - 16 * dpr);
                    const boxW = Math.min(Math.max(mainW, subW) + padX * 2, maxAllowedBoxW);
                    const boxH = spItem.opts.sub ? (fontSize + subFontSize + 13 * dpr) : (fontSize + 11 * dpr);
                    const bx = Math.max(8 * dpr, Math.min(w - boxW - 8 * dpr, sp.x - boxW * 0.5));
                    const by = sp.y - boxH * 0.5;

                    ctx.fillStyle = spItem.opts.bg || "rgba(7, 37, 48, 0.92)";
                    ctx.strokeStyle = spItem.opts.border || "#38bdf8";
                    ctx.lineWidth = 1.4 * dpr;
                    ctx.beginPath();
                    if (typeof ctx.roundRect === "function") {
                        ctx.roundRect(bx, by, boxW, boxH, 8 * dpr);
                    } else {
                        ctx.rect(bx, by, boxW, boxH);
                    }
                    ctx.fill();
                    ctx.stroke();

                    const textCenterX = bx + boxW * 0.5;
                    ctx.fillStyle = spItem.opts.color || "#ffffff";
                    ctx.textAlign = "center";
                    ctx.textBaseline = "middle";
                    ctx.font = "700 " + fontSize + "px 'Cairo', 'Tajawal', sans-serif";
                    ctx.fillText(spItem.text, textCenterX, spItem.opts.sub ? by + fontSize * 0.8 + 4 * dpr : sp.y, boxW - 10 * dpr);
                    if (spItem.opts.sub) {
                        ctx.fillStyle = "#bae6fd";
                        ctx.font = "600 " + subFontSize + "px 'Cairo', 'Tajawal', sans-serif";
                        ctx.fillText(spItem.opts.sub, textCenterX, by + boxH - subFontSize * 0.75 - 4 * dpr, boxW - 10 * dpr);
                    }
                    if (spItem.opts.hitTag) {
                        const hitPad = 6 * dpr;
                        hitRegions.push({
                            pts: [
                                { x: bx - hitPad, y: by - hitPad },
                                { x: bx + boxW + hitPad, y: by - hitPad },
                                { x: bx + boxW + hitPad, y: by + boxH + hitPad },
                                { x: bx - hitPad, y: by + boxH + hitPad },
                            ],
                            tag: spItem.opts.hitTag,
                        });
                    }
                }
            }
            ctx.restore();

            window.requestAnimationFrame(drawFrame);
        }

        // ------------------------------------------------------------------
        // Click Hit Testing
        // ------------------------------------------------------------------
        function pointInPoly(px, py, pts) {
            let inside = false;
            for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
                const xi = pts[i].x, yi = pts[i].y;
                const xj = pts[j].x, yj = pts[j].y;
                const intersect = ((yi > py) !== (yj > py)) &&
                    (px < (xj - xi) * (py - yi) / ((yj - yi) || 1e-6) + xi);
                if (intersect) inside = !inside;
            }
            return inside;
        }

        function hitTestClient(clientX, clientY) {
            const rect = canvas.getBoundingClientRect();
            const scaleX = canvas.width / rect.width;
            const scaleY = canvas.height / rect.height;
            const cx = (clientX - rect.left) * scaleX;
            const cy = (clientY - rect.top) * scaleY;
            for (let i = hitRegions.length - 1; i >= 0; i--) {
                if (pointInPoly(cx, cy, hitRegions[i].pts)) {
                    return hitRegions[i].tag;
                }
            }
            return null;
        }

        canvas.addEventListener("mousemove", function (ev) {
            const hit = hitTestClient(ev.clientX, ev.clientY);
            hoveredHit = hit;
            canvas.style.cursor = hit ? "pointer" : "default";
            if (hoverTipEl) {
                if (hit && hit.kind === "node") {
                    hoverTipEl.textContent = hit.node.code + " — " + hit.node.name + " (اضغط للدخول)";
                    hoverTipEl.style.display = "block";
                } else if (hit && hit.kind === "lot") {
                    hoverTipEl.textContent = hit.lot.lot_code + " • " + hit.lot.species_name + " (" + hit.lot.quantity_kg + " كجم)";
                    hoverTipEl.style.display = "block";
                } else if (hit && hit.kind === "truck") {
                    hoverTipEl.textContent = "عربية: " + hit.truck.plate_display + " • المورّد: " + hit.truck.supplier_name;
                    hoverTipEl.style.display = "block";
                } else if (hit && hit.kind === "receive_gate") {
                    hoverTipEl.textContent = "اضغط لتسجيل دفعة استلام جديدة بوصول عربية المورّد";
                    hoverTipEl.style.display = "block";
                } else {
                    hoverTipEl.style.display = "none";
                }
            }
        });

        canvas.addEventListener("mouseleave", function () {
            hoveredHit = null;
            if (hoverTipEl) hoverTipEl.style.display = "none";
        });

        canvas.addEventListener("click", function (ev) {
            const hit = hitTestClient(ev.clientX, ev.clientY);
            if (!hit) return;
            if (hit.kind === "node") {
                enterNode(hit.node.id, hit.enterPos);
            } else if (hit.kind === "lot") {
                selectedLot = hit.lot;
                selectedTruck = null;
                drawerMode = "lot";
                openDrawer();
                renderInspector();
            } else if (hit.kind === "truck") {
                selectedTruck = hit.truck;
                selectedLot = null;
                drawerMode = "truck";
                openDrawer();
                renderInspector();
            } else if (hit.kind === "receive_gate") {
                drawerMode = "receive_form";
                selectedLot = null;
                selectedTruck = null;
                openDrawer();
                renderInspector();
            }
        });

        function openDrawer() {
            if (drawerEl) drawerEl.classList.add("is-open");
        }
        function closeDrawer() {
            if (drawerEl) drawerEl.classList.remove("is-open");
        }
        if (drawerToggleBtn) {
            drawerToggleBtn.addEventListener("click", function () {
                if (drawerEl) drawerEl.classList.toggle("is-open");
            });
        }
        if (drawerCloseBtn) drawerCloseBtn.addEventListener("click", closeDrawer);

        if (quickReceiveBtn) {
            quickReceiveBtn.addEventListener("click", function () {
                drawerMode = "receive_form";
                selectedLot = null;
                selectedTruck = null;
                openDrawer();
                renderInspector();
            });
        }

        if (backBtn) {
            backBtn.addEventListener("click", function () {
                if (showAllProducts) {
                    enterNode(null, null);
                    return;
                }
                if (!currentNodeId) return;
                const curr = nodeById[currentNodeId];
                enterNode(curr && curr.parent_id && nodeById[curr.parent_id] ? curr.parent_id : null, null);
            });
        }

        if (allProductsBtn) {
            allProductsBtn.addEventListener("click", function () {
                if (showAllProducts) enterNode(null, null);
                else enterAllProductsOverhead();
            });
        }

        // ------------------------------------------------------------------
        // HUD / Breadcrumbs / Inspector & In-Scene Forms
        // ------------------------------------------------------------------
        function renderBreadcrumbs() {
            if (!crumbsEl) return;
            crumbsEl.innerHTML = "";
            const rootBtn = document.createElement("button");
            rootBtn.type = "button";
            rootBtn.className = "freezer3d-crumb-btn" + (currentNodeId === null && !showAllProducts ? " is-current" : "");
            rootBtn.textContent = "صالة المصنع";
            rootBtn.addEventListener("click", function () { enterNode(null, null); });
            crumbsEl.appendChild(rootBtn);

            if (showAllProducts) {
                const sep = document.createElement("span");
                sep.textContent = "/";
                sep.style.color = "#67e8f9";
                crumbsEl.appendChild(sep);
                const allChip = document.createElement("button");
                allChip.type = "button";
                allChip.className = "freezer3d-crumb-btn is-current";
                allChip.textContent = "كل المنتجات (" + allFreezerLots.length + ")";
                crumbsEl.appendChild(allChip);
            } else {
                const trail = getAncestors(currentNodeId);
                trail.forEach(function (n, idx) {
                    const sep = document.createElement("span");
                    sep.textContent = "/";
                    sep.style.color = "#67e8f9";
                    crumbsEl.appendChild(sep);

                    const btn = document.createElement("button");
                    btn.type = "button";
                    btn.className = "freezer3d-crumb-btn" + (idx === trail.length - 1 ? " is-current" : "");
                    btn.textContent = n.code + " — " + n.name;
                    btn.addEventListener("click", function () { enterNode(n.id, null); });
                    crumbsEl.appendChild(btn);
                });
            }

            if (backBtn) backBtn.style.display = (currentNodeId !== null || showAllProducts) ? "inline-flex" : "none";
            if (allProductsBtn) {
                allProductsBtn.textContent = showAllProducts ? "صالة المصنع" : "كل المنتجات";
            }

            const currNode = currentNodeId ? nodeById[currentNodeId] : null;
            if (locationHudEl) {
                if (showAllProducts) {
                    locationHudEl.textContent = "كل المنتجات في الفريزرات (" + allFreezerLots.length + " لوط)";
                } else if (currNode) {
                    locationHudEl.textContent = "داخل " + currNode.code + " (" + currNode.name + ")";
                } else {
                    locationHudEl.textContent = "صالة المصنع — اضغط على الشاحنة للاستلام أو الثلاجة للدخول";
                }
            }
            if (addChildBtn) {
                if (!showAllProducts && currNode && currNode.allowed_child_types && currNode.allowed_child_types.length) {
                    addChildBtn.href = currNode.create_child_url;
                    addChildBtn.style.display = "inline-flex";
                } else {
                    addChildBtn.style.display = "none";
                }
            }
            if (viewBalancesBtn) {
                if (!showAllProducts && currNode) {
                    viewBalancesBtn.href = currNode.balance_list_url;
                    viewBalancesBtn.style.display = "inline-flex";
                } else {
                    viewBalancesBtn.style.display = "none";
                }
            }
        }

        function formatErrors(errorsObj) {
            if (!errorsObj) return "تعذر تنفيذ العملية.";
            const msgs = [];
            Object.keys(errorsObj).forEach(function (k) {
                const list = Array.isArray(errorsObj[k]) ? errorsObj[k] : [errorsObj[k]];
                list.forEach(function (m) { msgs.push(String(m)); });
            });
            return msgs.join(" ");
        }

        function renderReceiveForm() {
            insTitle.textContent = "استلام دفعة جديدة (عربية مورّد)";
            insBadge.textContent = "استلام";
            insBadge.className = "badge badge-primary";

            let supOpts = '<option value="">-- اختر المورّد --</option>';
            activeSuppliers.forEach(function (s) {
                supOpts += '<option value="' + s.id + '">' + esc(s.name) + ' (' + esc(s.code) + ')</option>';
            });

            const nowLocal = cfg.defaultReceivedAt || "";
            const suggestedCode = "RCV-" + new Date().toISOString().slice(2, 10).replace(/-/g, "") + "-" + String(Math.floor(100 + Math.random() * 899));

            insSummary.innerHTML =
                '<div id="f3d-receive-errors" class="alert alert-error" style="display:none; margin-bottom:0.7rem;"><div class="alert-body" id="f3d-receive-err-text"></div></div>' +
                '<form id="f3d-receive-form" style="display:flex; flex-direction:column; gap:0.65rem;">' +
                '  <div><label class="form-label" for="rec-supplier">المورّد *</label>' +
                '    <select id="rec-supplier" name="supplier" class="form-select" required>' + supOpts + '</select></div>' +
                '  <div><label class="form-label" for="rec-vehicle">رقم العربية / المركبة</label>' +
                '    <input id="rec-vehicle" name="vehicle_number" type="text" class="form-control" placeholder="مثال: أ ب ج 1234"></div>' +
                '  <div><label class="form-label" for="rec-code">رقم دفعة الاستلام *</label>' +
                '    <input id="rec-code" name="batch_code" type="text" dir="ltr" class="form-control" value="' + esc(suggestedCode) + '" required></div>' +
                '  <div><label class="form-label" for="rec-date">تاريخ الاستلام *</label>' +
                '    <input id="rec-date" name="received_at" type="datetime-local" class="form-control" value="' + esc(nowLocal) + '" required></div>' +
                '  <div><label class="form-label" for="rec-note">رقم إذن التسليم (اختياري)</label>' +
                '    <input id="rec-note" name="delivery_note_no" type="text" dir="ltr" class="form-control"></div>' +
                '  <div class="actions-bar" style="margin-top:0.4rem;">' +
                '    <button type="submit" id="rec-submit-btn" class="btn btn-primary btn-sm">وصول الشاحنة وتسجيل الدفعة</button>' +
                '    <button type="button" id="rec-cancel-btn" class="btn btn-secondary btn-sm">إلغاء</button>' +
                '  </div>' +
                '</form>';

            document.getElementById("rec-cancel-btn").addEventListener("click", function () {
                drawerMode = "default";
                renderInspector();
            });

            document.getElementById("f3d-receive-form").addEventListener("submit", function (ev) {
                ev.preventDefault();
                const errBox = document.getElementById("f3d-receive-errors");
                const errText = document.getElementById("f3d-receive-err-text");
                const submitBtn = document.getElementById("rec-submit-btn");
                errBox.style.display = "none";
                submitBtn.disabled = true;

                const fd = new FormData(ev.target);
                fd.append("csrfmiddlewaretoken", csrfToken);

                fetch(cfg.receiveUrl, {
                    method: "POST",
                    body: fd,
                    headers: { "X-CSRFToken": csrfToken },
                })
                .then(function (r) { return r.json().then(function (d) { return { status: r.status, data: d }; }); })
                .then(function (res) {
                    submitBtn.disabled = false;
                    if (!res.data || !res.data.ok) {
                        errText.textContent = formatErrors(res.data && res.data.errors);
                        errBox.style.display = "block";
                        return;
                    }
                    // Drive the 3D truck in from outside the gate!
                    currentNodeId = null;
                    showAllProducts = false;
                    truckArrivalAnim = 0;
                    applyServerState(res.data.state);
                    selectedTruck = receivingTrucks[0] || null;
                    drawerMode = selectedTruck ? "truck" : "default";
                    snapCamera();
                    renderInspector();
                    showToast(res.data.message || "وصلت شاحنة المورّد!");
                })
                .catch(function () {
                    submitBtn.disabled = false;
                    errText.textContent = "حدث خطأ في الاتصال أثناء تسجيل دفعة الاستلام.";
                    errBox.style.display = "block";
                });
            });
        }

        function renderInspector() {
            if (!insSummary || !insTree) return;
            const currNode = currentNodeId ? nodeById[currentNodeId] : null;

            if (drawerMode === "receive_form") {
                renderReceiveForm();
            } else if (drawerMode === "truck" && selectedTruck) {
                const t = selectedTruck;
                insTitle.textContent = "شاحنة المورّد: " + t.supplier_name;
                insBadge.textContent = t.status_label;
                insBadge.className = "badge " + (t.status === "COMPLETED" ? "badge-success" : "badge-warning");
                insSummary.innerHTML =
                    '<div class="detail-grid">' +
                    '  <div class="detail-item"><div class="detail-label">رقم العربية / المركبة</div><div class="detail-value mono"><strong>' + esc(t.plate_display) + '</strong></div></div>' +
                    '  <div class="detail-item"><div class="detail-label">المورّد</div><div class="detail-value">' + esc(t.supplier_name) + ' (<span class="mono">' + esc(t.supplier_code) + '</span>)</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">رقم دفعة الاستلام</div><div class="detail-value mono">' + esc(t.batch_code) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">تاريخ الوصول</div><div class="detail-value mono">' + esc(t.received_at) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">فحوصات الجودة</div><div class="detail-value mono">' + esc(t.inspections_count) + ' فحص مسجل</div></div>' +
                    '</div>' +
                    '<div class="actions-bar" style="margin-top:0.85rem;">' +
                    (t.status !== "COMPLETED" ? '<a href="' + esc(t.inspect_url) + '" class="btn btn-sm btn-primary">+ فحص الجودة</a>' : '') +
                    '  <a href="' + esc(t.detail_url) + '" class="btn btn-sm btn-teal">بطاقة دفعة الاستلام</a>' +
                    '  <button type="button" id="ins-new-truck-btn" class="btn btn-sm btn-outline">+ استلام عربية جديدة</button>' +
                    '  <button type="button" id="ins-back-default" class="btn btn-sm btn-secondary">رجوع</button>' +
                    '</div>';
                document.getElementById("ins-new-truck-btn").addEventListener("click", function () {
                    drawerMode = "receive_form";
                    renderInspector();
                });
                document.getElementById("ins-back-default").addEventListener("click", function () {
                    drawerMode = "default";
                    selectedTruck = null;
                    renderInspector();
                });
            } else if ((drawerMode === "lot" || selectedLot) && selectedLot) {
                const l = selectedLot;
                insTitle.textContent = l.species_name + " (" + l.size_name + " / " + l.grade_name + ")";
                insBadge.textContent = l.status_label;
                insBadge.className = "badge " + (l.status === "AVAILABLE" ? "badge-success" : (l.status === "QUARANTINE" ? "badge-warning" : "badge-danger"));

                const boxRange = (l.min_box_weight || l.max_box_weight)
                    ? (" | مرن: " + (l.min_box_weight || "—") + "–" + (l.max_box_weight || "—") + " كجم")
                    : "";

                let sepHtml = "";
                if (l.separate_boxes && l.separate_boxes.length) {
                    sepHtml = '<div class="alert alert-warning" style="margin-top:0.65rem; padding:0.55rem 0.7rem;"><div class="alert-body" style="font-size:0.8rem;">';
                    l.separate_boxes.forEach(function (sb) {
                        sepHtml += '<div><strong>صندوق منفصل #' + esc(sb.box_number) + ':</strong> <span class="mono">' + esc(sb.weight_kg) + ' كجم</span>' + (sb.notes ? ' — ' + esc(sb.notes) : '') + '</div>';
                    });
                    sepHtml += '</div></div>';
                }

                let supHtml = "—";
                if (l.suppliers && l.suppliers.length) {
                    supHtml = l.suppliers.map(function (s) {
                        return esc(s.supplier_name) + ' (<span class="mono">' + esc(s.receiving_code) + '</span>)';
                    }).join("، ");
                }

                // Target locations for Live Transfer (exclude current location)
                const curLocObj = transferLocations.find(function (tl) { return tl.code === l.location_code; });
                const curLocId = curLocObj ? curLocObj.id : null;
                let destOpts = '<option value="">-- اختر الثلاجة / القسم الوجهة --</option>';
                transferLocations.forEach(function (tl) {
                    if (tl.id !== curLocId) {
                        destOpts += '<option value="' + tl.id + '" data-code="' + esc(tl.code) + '">' + esc(tl.path_label) + ' (' + esc(tl.type_label) + ')</option>';
                    }
                });

                insSummary.innerHTML =
                    '<div class="detail-grid">' +
                    '  <div class="detail-item"><div class="detail-label">كود المنتج واللوط</div><div class="detail-value mono"><strong>' + esc(l.product_code) + '</strong> | ' + esc(l.lot_code) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">الموقع الحالي</div><div class="detail-value" style="font-size:0.82rem;">' + esc(l.location_path) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">الرصيد المتاح هنا</div><div class="detail-value mono" style="color:var(--teal-dark); font-size:1.05rem;"><strong>' + esc(l.quantity_kg) + ' كجم</strong></div></div>' +
                    '  <div class="detail-item"><div class="detail-label">إجمالي إنتاج اللوط</div><div class="detail-value mono">' + esc(l.quantity_produced) + ' كجم</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">الصناديق</div><div class="detail-value mono">' + esc(l.box_count) + ' صندوق (قياسي: ' + esc(l.standard_boxes_count) + ')</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">وزن الصندوق</div><div class="detail-value mono">' + esc(l.net_weight_per_box) + ' كجم' + esc(boxRange) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">بدء التجميد الفعلي</div><div class="detail-value mono">' + esc(l.freezing_started_at) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">انتهاء التجميد المتوقع</div><div class="detail-value mono">' + esc(l.expected_freezing_ended_at) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">انتهاء التجميد الفعلي</div><div class="detail-value mono">' + esc(l.freezing_ended_at) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">الإنتاج والصلاحية</div><div class="detail-value mono">' + esc(l.produced_at) + ' &larr; ' + esc(l.expiry_date) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">دفعة الإنتاج</div><div class="detail-value mono">' + esc(l.batch_code) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">مصدر الاستلام والمورد</div><div class="detail-value" style="font-size:0.8rem;">' + supHtml + '</div></div>' +
                    (l.notes ? '<div class="detail-item" style="grid-column:1 / -1;"><div class="detail-label">ملاحظات التعبئة</div><div class="detail-value">' + esc(l.notes) + '</div></div>' : '') +
                    '</div>' + sepHtml +
                    '<div style="margin-top:0.85rem; padding:0.75rem; border:1px solid var(--border); border-radius:10px; background:var(--surface-muted);">' +
                    '  <div style="font-size:0.84rem; font-weight:800; color:var(--navy); margin-bottom:0.45rem;">نقل المنتج الآن (يتحرك بالرافعة 3D)</div>' +
                    '  <div id="f3d-xfer-errors" class="alert alert-error" style="display:none; margin-bottom:0.5rem;"><div class="alert-body" id="f3d-xfer-err-text"></div></div>' +
                    '  <form id="f3d-transfer-form" style="display:flex; flex-direction:column; gap:0.5rem;">' +
                    '    <input type="hidden" name="stock_lot" value="' + l.lot_id + '">' +
                    (curLocId ? '<input type="hidden" name="from_location" value="' + curLocId + '">' : '') +
                    '    <select id="xfer-to" name="to_location" class="form-select" required>' + destOpts + '</select>' +
                    '    <div style="display:flex; gap:0.45rem;">' +
                    '      <input id="xfer-qty" name="quantity" type="number" step="0.001" min="0.001" max="' + esc(l.quantity_kg) + '" value="' + esc(l.quantity_kg) + '" class="form-control" style="flex:1;" required>' +
                    '      <button type="submit" id="xfer-submit-btn" class="btn btn-sm btn-teal">نقل بالرافعة &larr;</button>' +
                    '    </div>' +
                    '  </form>' +
                    '</div>' +
                    '<div class="actions-bar" style="margin-top:0.8rem;">' +
                    '  <a href="' + esc(l.lot_url) + '" class="btn btn-sm btn-primary">بطاقة اللوط</a>' +
                    '  <a href="' + esc(l.batch_url) + '" class="btn btn-sm btn-outline">دفعة الإنتاج</a>' +
                    '  <a href="' + esc(l.product_url) + '" class="btn btn-sm btn-outline">بطاقة المنتج</a>' +
                    '  <button type="button" id="ins-back-to-room" class="btn btn-sm btn-secondary">رجوع</button>' +
                    '</div>';

                document.getElementById("ins-back-to-room").addEventListener("click", function () {
                    selectedLot = null;
                    drawerMode = "default";
                    renderInspector();
                });

                document.getElementById("f3d-transfer-form").addEventListener("submit", function (ev) {
                    ev.preventDefault();
                    const errBox = document.getElementById("f3d-xfer-errors");
                    const errText = document.getElementById("f3d-xfer-err-text");
                    const submitBtn = document.getElementById("xfer-submit-btn");
                    const toSel = document.getElementById("xfer-to");
                    const toCode = toSel.options[toSel.selectedIndex] ? (toSel.options[toSel.selectedIndex].getAttribute("data-code") || "الوجهة") : "الوجهة";
                    const qtyVal = document.getElementById("xfer-qty").value;
                    errBox.style.display = "none";
                    submitBtn.disabled = true;

                    const fd = new FormData(ev.target);
                    fd.append("csrfmiddlewaretoken", csrfToken);

                    fetch(cfg.transferUrl, {
                        method: "POST",
                        body: fd,
                        headers: { "X-CSRFToken": csrfToken },
                    })
                    .then(function (r) { return r.json().then(function (d) { return { status: r.status, data: d }; }); })
                    .then(function (res) {
                        submitBtn.disabled = false;
                        if (!res.data || !res.data.ok) {
                            errText.textContent = formatErrors(res.data && res.data.errors);
                            errBox.style.display = "block";
                            return;
                        }
                        // Trigger Live 3D Forklift Movement Animation!
                        activeTransferAnim = {
                            startTime: timeSec,
                            duration: 3.4,
                            label: "نقل " + qtyVal + " كجم → " + toCode,
                            fromX: -2.4,
                            fromZ: 7.4,
                            toX: 2.6,
                            toZ: 9.8,
                        };
                        applyServerState(res.data.state);
                        showToast(res.data.message || "تم تنفيذ النقل بالرافعة!");
                    })
                    .catch(function () {
                        submitBtn.disabled = false;
                        errText.textContent = "حدث خطأ في الاتصال أثناء نقل الكمية.";
                        errBox.style.display = "block";
                    });
                });
            } else if (currNode) {
                const n = currNode;
                insTitle.textContent = n.code + " — " + n.name;
                insBadge.textContent = n.type_label;
                insBadge.className = "badge " + (n.state === "full" ? "badge-danger" : (n.state === "near" ? "badge-warning" : "badge-success"));

                let html =
                    '<div class="detail-grid">' +
                    '  <div class="detail-item"><div class="detail-label">المسار</div><div class="detail-value" style="font-size:0.82rem;">' + esc(n.path_label) + '</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">الإجمالي شامل الأبناء</div><div class="detail-value mono"><strong>' + esc(n.total_used_kg) + ' كجم</strong></div></div>' +
                    '  <div class="detail-item"><div class="detail-label">المباشر هنا</div><div class="detail-value mono">' + esc(n.direct_used_kg) + ' كجم (' + n.direct_lots_count + ' لوط)</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">السعة / المتبقي</div><div class="detail-value mono">' + esc(n.capacity_kg || "مفتوحة") + ' / ' + esc(n.remaining_kg !== null ? n.remaining_kg + " كجم" : "—") + '</div></div>' +
                    '</div>' +
                    '<div class="actions-bar" style="margin-top:0.65rem;">' +
                    (n.allowed_child_types && n.allowed_child_types.length ? '<a href="' + esc(n.create_child_url) + '" class="btn btn-sm btn-teal">+ إضافة تقسيم</a>' : '') +
                    '  <a href="' + esc(n.balance_list_url) + '" class="btn btn-sm btn-outline">الأرصدة</a>' +
                    '</div>';

                if (n.children && n.children.length) {
                    html += '<div style="margin-top:0.75rem;"><div class="detail-label" style="margin-bottom:0.35rem;">الأبناء (اضغط للدخول):</div>';
                    n.children.forEach(function (c) {
                        html +=
                            '<div style="display:flex; justify-content:space-between; align-items:center; padding:0.35rem 0.5rem; border:1px solid var(--border); border-radius:7px; margin-bottom:0.3rem; font-size:0.8rem;">' +
                            '  <span><strong class="mono">' + esc(c.code) + '</strong> — ' + esc(c.name) + '</span>' +
                            '  <button type="button" class="btn btn-sm btn-teal ins-enter-sub" data-id="' + c.id + '">دخول (' + esc(c.total_used_kg) + ' كجم)</button>' +
                            '</div>';
                    });
                    html += '</div>';
                }

                if (n.direct_lots && n.direct_lots.length) {
                    html += '<div style="margin-top:0.75rem;"><div class="detail-label" style="margin-bottom:0.35rem;">المنتجات بالداخل:</div>';
                    n.direct_lots.forEach(function (l, i) {
                        html +=
                            '<div style="display:flex; justify-content:space-between; align-items:center; padding:0.35rem 0.5rem; border:1px solid var(--border); border-radius:7px; margin-bottom:0.3rem; font-size:0.78rem;">' +
                            '  <span><strong class="mono">' + esc(l.lot_code) + '</strong> — ' + esc(l.species_name) + ' (' + esc(l.quantity_kg) + ' كجم)</span>' +
                            '  <button type="button" class="btn btn-sm btn-outline ins-lot-pick" data-idx="' + i + '">تفاصيل</button>' +
                            '</div>';
                    });
                    html += '</div>';
                }

                insSummary.innerHTML = html;
                insSummary.querySelectorAll(".ins-enter-sub").forEach(function (b) {
                    b.addEventListener("click", function () {
                        enterNode(parseInt(b.getAttribute("data-id"), 10), null);
                    });
                });
                insSummary.querySelectorAll(".ins-lot-pick").forEach(function (b) {
                    b.addEventListener("click", function () {
                        selectedLot = n.direct_lots[parseInt(b.getAttribute("data-idx"), 10)];
                        drawerMode = "lot";
                        renderInspector();
                    });
                });
            } else {
                insTitle.textContent = showAllProducts ? "كل المنتجات في الفريزرات" : "إدارة المصنع المباشرة";
                insBadge.textContent = showAllProducts ? (allFreezerLots.length + " لوط") : (freezers.length + " فريزر");
                insBadge.className = "badge badge-primary";
                let html =
                    '<div class="detail-grid" style="margin-bottom:0.75rem;">' +
                    '  <div class="detail-item"><div class="detail-label">المخزون الكلي</div><div class="detail-value mono">' + esc(treeData.total_used_kg) + ' كجم</div></div>' +
                    '  <div class="detail-item"><div class="detail-label">السعة المعلنة</div><div class="detail-value mono">' + esc(treeData.total_capacity_kg ? treeData.total_capacity_kg + " كجم" : "مفتوحة") + '</div></div>' +
                    '</div>' +
                    '<div class="actions-bar" style="margin-bottom:0.75rem;">' +
                    '  <button type="button" id="ins-open-receive-btn" class="btn btn-sm btn-primary">+ استلام دفعة جديدة (عربية مورّد)</button>' +
                    '  <a href="' + esc(cfg.transferPageUrl || "/inventory/movements/transfer/") + '" class="btn btn-sm btn-teal">نقل مخزون</a>' +
                    '</div>';

                if (receivingTrucks.length) {
                    html += '<div style="margin-bottom:0.75rem;"><div class="detail-label" style="margin-bottom:0.35rem;">شاحنات الاستلام الحالية:</div>';
                    receivingTrucks.forEach(function (t, idx) {
                        html +=
                            '<div style="display:flex; justify-content:space-between; align-items:center; padding:0.4rem 0.55rem; border:1px solid var(--border); border-radius:8px; margin-bottom:0.35rem; font-size:0.79rem;">' +
                            '  <div><strong>' + esc(t.supplier_name) + '</strong> <span class="mono">[' + esc(t.plate_display) + ']</span></div>' +
                            '  <button type="button" class="btn btn-sm btn-outline ins-truck-pick" data-idx="' + idx + '">عرض</button>' +
                            '</div>';
                    });
                    html += '</div>';
                }

                freezers.forEach(function (fz) {
                    html +=
                        '<div style="display:flex; justify-content:space-between; align-items:center; padding:0.45rem 0.6rem; border:1px solid var(--border); border-radius:8px; margin-bottom:0.4rem;">' +
                        '  <div><strong class="mono">' + esc(fz.code) + '</strong> — ' + esc(fz.name) +
                        '  <div style="font-size:0.74rem; color:var(--text-muted);">' + esc(fz.total_used_kg) + ' كجم &bull; ' + fz.children_count + ' تقسيم / ' + fz.total_lots_count + ' لوط</div></div>' +
                        '  <button type="button" class="btn btn-sm btn-teal ins-enter-sub" data-id="' + fz.id + '">دخول</button>' +
                        '</div>';
                });
                insSummary.innerHTML = html;

                const recBtn = document.getElementById("ins-open-receive-btn");
                if (recBtn) {
                    recBtn.addEventListener("click", function () {
                        drawerMode = "receive_form";
                        renderInspector();
                    });
                }
                insSummary.querySelectorAll(".ins-truck-pick").forEach(function (b) {
                    b.addEventListener("click", function () {
                        selectedTruck = receivingTrucks[parseInt(b.getAttribute("data-idx"), 10)];
                        drawerMode = "truck";
                        renderInspector();
                    });
                });
                insSummary.querySelectorAll(".ins-enter-sub").forEach(function (b) {
                    b.addEventListener("click", function () {
                        enterNode(parseInt(b.getAttribute("data-id"), 10), { x: 0, z: 9.0 });
                    });
                });
            }

            function buildTreeUl(nodes) {
                if (!nodes || !nodes.length) return null;
                const ul = document.createElement("ul");
                ul.className = "tree3d-list";
                nodes.forEach(function (n) {
                    const li = document.createElement("li");
                    const btn = document.createElement("button");
                    btn.type = "button";
                    btn.className = "tree3d-node-btn" + (currentNodeId === n.id ? " is-active" : "");
                    btn.innerHTML =
                        '<span><span class="mono">' + esc(n.code) + '</span> ' + esc(n.name) + ' <small style="color:var(--text-muted);">(' + esc(n.type_label) + ')</small></span>' +
                        '<span class="mono" style="font-size:0.74rem;">' + esc(n.total_used_kg) + ' كجم</span>';
                    btn.addEventListener("click", function () { enterNode(n.id, null); });
                    li.appendChild(btn);
                    const subUl = buildTreeUl(n.children);
                    if (subUl) li.appendChild(subUl);
                    ul.appendChild(li);
                });
                return ul;
            }
            insTree.innerHTML = "";
            const rootUl = buildTreeUl(freezers);
            if (rootUl) insTree.appendChild(rootUl);
        }

        function syncUI() {
            renderBreadcrumbs();
            renderInspector();
        }

        if (clockEl) {
            const sIso = clockEl.getAttribute("data-server-now");
            let offsetMs = 0;
            if (sIso) {
                const p = Date.parse(sIso);
                if (!isNaN(p)) offsetMs = p - Date.now();
            }
            const pad = function (n) { return String(n).padStart(2, "0"); };
            function updateClock() {
                const now = new Date(Date.now() + offsetMs);
                clockEl.textContent = pad(now.getHours()) + ":" + pad(now.getMinutes()) + ":" + pad(now.getSeconds());
            }
            updateClock();
            window.setInterval(updateClock, 1000);
        }

        window.addEventListener("resize", function () {
            if (!targetGlide) snapCamera();
        });

        snapCamera();
        syncUI();
        window.requestAnimationFrame(drawFrame);
    }

    document.addEventListener("DOMContentLoaded", initFactory3D);
})();
