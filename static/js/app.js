(function () {
    "use strict";

    function initIcons() {
        if (window.feather && typeof window.feather.replace === "function") {
            window.feather.replace({ width: 17, height: 17, "stroke-width": 2 });
        }
    }

    function initSidebarToggle() {
        const toggleBtn = document.getElementById("sidebar-toggle-btn");
        const backdrop = document.getElementById("sidebar-backdrop");
        if (!toggleBtn) return;

        function closeSidebar() {
            document.body.classList.remove("sidebar-open");
            if (window.innerWidth >= 1200) {
                document.body.classList.add("sidebar-collapsed");
                toggleBtn.setAttribute("aria-expanded", "false");
            } else {
                toggleBtn.setAttribute("aria-expanded", "false");
            }
        }

        toggleBtn.addEventListener("click", function () {
            if (window.innerWidth >= 1200) {
                const isCollapsed = document.body.classList.toggle("sidebar-collapsed");
                toggleBtn.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
            } else {
                const isOpen = document.body.classList.toggle("sidebar-open");
                toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
            }
        });

        if (backdrop) {
            backdrop.addEventListener("click", closeSidebar);
        }

        document.addEventListener("keydown", function (ev) {
            if (ev.key === "Escape" && document.body.classList.contains("sidebar-open")) {
                closeSidebar();
            }
        });

        window.addEventListener("resize", function () {
            if (window.innerWidth >= 1200 && document.body.classList.contains("sidebar-open")) {
                closeSidebar();
            }
        });
    }

    function initAlertDismiss() {
        document.addEventListener("click", function (ev) {
            const btn = ev.target.closest("[data-alert-close]");
            if (!btn) return;
            const alertEl = btn.closest(".alert");
            if (alertEl) {
                alertEl.remove();
            }
        });
    }

    function initDoubleSubmitGuard() {
        document.addEventListener("submit", function (ev) {
            const form = ev.target;
            if (!form || form.tagName !== "FORM") return;
            if ((form.getAttribute("method") || "get").toLowerCase() !== "post") return;
            if (form.dataset.submitted === "1") {
                ev.preventDefault();
                return;
            }
            form.dataset.submitted = "1";
            const submitBtns = form.querySelectorAll('button[type="submit"], input[type="submit"]');
            submitBtns.forEach(function (btn) {
                btn.dataset.originalText = btn.textContent;
                btn.style.opacity = "0.75";
            });
            window.setTimeout(function () {
                delete form.dataset.submitted;
                submitBtns.forEach(function (btn) {
                    btn.style.opacity = "";
                });
            }, 4000);
        });
    }

    function enhanceSearchableSelect(selectEl) {
        if (!selectEl || selectEl.disabled || selectEl.dataset.searchEnhanced === "1") return;
        const minOptions = selectEl.hasAttribute("data-searchable") ? 2 : 6;
        if (selectEl.options.length < minOptions) return;

        selectEl.dataset.searchEnhanced = "1";

        const wrap = document.createElement("div");
        wrap.className = "searchable-select-wrap";
        selectEl.parentNode.insertBefore(wrap, selectEl);

        const searchInput = document.createElement("input");
        searchInput.type = "search";
        searchInput.className = "searchable-select-input";
        searchInput.placeholder = "ابحث داخل القائمة...";
        searchInput.setAttribute("aria-label", "بحث داخل القائمة المنسدلة");

        wrap.appendChild(searchInput);
        wrap.appendChild(selectEl);

        const optionSnapshot = Array.from(selectEl.options).map(function (opt) {
            return {
                value: opt.value,
                text: opt.text,
                selected: opt.selected,
                disabled: opt.disabled,
            };
        });

        searchInput.addEventListener("input", function () {
            const query = searchInput.value.trim().toLowerCase();
            const currentValue = selectEl.value;
            selectEl.innerHTML = "";
            optionSnapshot.forEach(function (item) {
                if (
                    !query ||
                    item.value === "" ||
                    item.value === currentValue ||
                    item.text.toLowerCase().indexOf(query) !== -1
                ) {
                    const opt = document.createElement("option");
                    opt.value = item.value;
                    opt.text = item.text;
                    opt.disabled = item.disabled;
                    if (item.value === currentValue) {
                        opt.selected = true;
                    }
                    selectEl.appendChild(opt);
                }
            });
        });
    }

    function initSearchableSelects(root) {
        const scope = root || document;
        scope.querySelectorAll("select.form-select, select[data-searchable]").forEach(enhanceSearchableSelect);
    }

    function initResponsiveTables(root) {
        const scope = root || document;
        scope.querySelectorAll("table.data-table:not(.no-mobile-cards)").forEach(function (table) {
            const headerRow = table.querySelector("thead tr");
            if (!headerRow) return;
            const headers = Array.from(headerRow.children).map(function (th) {
                return th.textContent.trim();
            });
            if (!headers.length) return;

            let canCardTransform = true;
            const bodyRows = Array.from(table.querySelectorAll("tbody tr"));
            bodyRows.forEach(function (row) {
                const cells = Array.from(row.children);
                if (cells.length !== headers.length) {
                    canCardTransform = false;
                }
                cells.forEach(function (cell) {
                    if (cell.hasAttribute("colspan") || cell.hasAttribute("rowspan")) {
                        canCardTransform = false;
                    }
                });
            });

            if (!canCardTransform) return;

            bodyRows.forEach(function (row) {
                Array.from(row.children).forEach(function (cell, idx) {
                    if (!cell.hasAttribute("data-label") && headers[idx]) {
                        cell.setAttribute("data-label", headers[idx]);
                    }
                });
            });
            table.classList.add("mobile-cards");
        });
    }

    function fmtNum(val, decimals) {
        if (val == null || val === "") return "0";
        const s = decimals != null ? Number(val).toFixed(decimals) : String(val).trim();
        if (!/^-?\d+(\.\d+)?$/.test(s)) return s;
        if (s.indexOf(".") === -1) return s;
        return s.replace(/\.0+$/, "").replace(/(\.\d*[1-9])0+$/, "$1");
    }

    function stripIntZerosText(txt) {
        if (txt == null) return "";
        return String(txt)
            .replace(/(^|[^\d.])(\d+)\.0+(?=[^\d.]|$)/g, "$1$2")
            .replace(/(^|[^\d.])(\d+\.\d*[1-9])0+(?=[^\d.]|$)/g, "$1$2");
    }

    function formatDisplayIntegers(root) {
        const scope = root || document.querySelector("main") || document.body;
        if (!scope || !document.createTreeWalker) return;
        if (scope.querySelectorAll) {
            scope.querySelectorAll("option").forEach(function (opt) {
                if (opt.text && opt.text.indexOf(".") !== -1) {
                    const updatedOpt = stripIntZerosText(opt.text);
                    if (updatedOpt !== opt.text) opt.text = updatedOpt;
                }
            });
        }
        const skipTags = { INPUT: 1, TEXTAREA: 1, SELECT: 1, OPTION: 1, SCRIPT: 1, STYLE: 1 };
        const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT, null);
        let node;
        while ((node = walker.nextNode())) {
            const parent = node.parentElement;
            if (!parent || skipTags[parent.tagName] || parent.closest("[data-preserve-decimals]")) continue;
            const val = node.nodeValue;
            if (val && val.indexOf(".") !== -1) {
                const updated = stripIntZerosText(val);
                if (updated !== val) node.nodeValue = updated;
            }
        }
    }

    function cleanNumericInputs(root) {
        const scope = root || document;
        if (!scope || !scope.querySelectorAll) return;
        scope.querySelectorAll('input[type="number"]').forEach(function (inp) {
            if (inp.value && /^-?\d+(?:[.,]\d+)?$/.test(inp.value.trim())) {
                const normalized = inp.value.trim().replace(",", ".");
                if (/^-?\d+\.0+$/.test(normalized) || /^-?\d+\.\d*[1-9]0+$/.test(normalized)) {
                    inp.value = fmtNum(normalized);
                }
            }
        });
    }

    window.FishFactoryUI = {
        initIcons: initIcons,
        enhanceSelects: initSearchableSelects,
        refreshTables: initResponsiveTables,
        fmtNum: fmtNum,
        formatDisplayIntegers: formatDisplayIntegers,
        cleanNumericInputs: cleanNumericInputs,
    };

    document.addEventListener("click", function (ev) {
        const trg = ev.target.closest(".ff-action-trigger");
        if (trg) {
            ev.stopPropagation();
            const wrap = trg.closest(".ff-action-dropdown");
            const wasOpen = wrap && wrap.classList.contains("is-open");
            document.querySelectorAll(".ff-action-dropdown.is-open").forEach(function (d) {
                d.classList.remove("is-open");
                const t = d.querySelector(".ff-action-trigger");
                if (t) t.setAttribute("aria-expanded", "false");
            });
            if (wrap && !wasOpen) {
                wrap.classList.add("is-open");
                trg.setAttribute("aria-expanded", "true");
                const menu = wrap.querySelector(".ff-action-menu");
                if (menu) {
                    const rect = trg.getBoundingClientRect();
                    menu.style.position = "fixed";
                    menu.style.top = Math.min(window.innerHeight - 140, rect.bottom + 4) + "px";
                    menu.style.left = Math.max(8, rect.left) + "px";
                    menu.style.right = "auto";
                    menu.style.zIndex = "9999";
                }
            }
            return;
        }
        if (!ev.target.closest(".ff-action-menu")) {
            document.querySelectorAll(".ff-action-dropdown.is-open").forEach(function (d) {
                d.classList.remove("is-open");
                const t = d.querySelector(".ff-action-trigger");
                if (t) t.setAttribute("aria-expanded", "false");
            });
        }
    });

    document.addEventListener("DOMContentLoaded", function () {
        initIcons();
        initSidebarToggle();
        initAlertDismiss();
        initDoubleSubmitGuard();
        initSearchableSelects(document);
        initResponsiveTables(document);
        formatDisplayIntegers(document);
        cleanNumericInputs(document);

        document.addEventListener("blur", function (ev) {
            const target = ev.target;
            if (target && target.tagName === "INPUT" && target.type === "number" && target.value) {
                const norm = target.value.trim().replace(",", ".");
                if (/^-?\d+\.0+$/.test(norm) || /^-?\d+\.\d*[1-9]0+$/.test(norm)) {
                    target.value = fmtNum(norm);
                }
            }
        }, true);

        // Float Django warning alerts as corner bubbles (10s auto-dismiss, once per session)
        const warnAlerts = document.querySelectorAll(".alert.alert-warning");
        if (warnAlerts.length) {
            let shownMap = {};
            try {
                shownMap = JSON.parse(window.sessionStorage.getItem("ff_shown_notifs_v1") || "{}") || {};
            } catch (_e) {}
            let stack = document.getElementById("f3d-notif-popup-stack");
            if (!stack) {
                stack = document.createElement("div");
                stack.id = "ff-global-bubble-stack";
                stack.style.cssText = "position:fixed;bottom:1.2rem;left:1rem;z-index:1200;display:flex;flex-direction:column;gap:0.5rem;max-width:340px;width:calc(100vw - 2rem);";
                document.body.appendChild(stack);
            }
            warnAlerts.forEach(function (al) {
                if (al.closest("#f3d-workspace-panel")) return;
                const txt = (al.innerText || "").trim();
                if (!txt) return;
                const key = "gl_" + txt.slice(0, 80);
                if (shownMap[key]) {
                    al.style.display = "none";
                    return;
                }
                shownMap[key] = true;
                try { window.sessionStorage.setItem("ff_shown_notifs_v1", JSON.stringify(shownMap)); } catch (_e) {}
                const b = document.createElement("div");
                b.className = "f3d-bubble-alert is-warn";
                b.innerHTML = '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.4rem;">' +
                    '<div style="font-size:0.8rem;">' + al.innerHTML + '</div>' +
                    '<button type="button" class="btn btn-sm btn-secondary" style="padding:0.05rem 0.35rem;font-size:0.72rem;">×</button>' +
                '</div>';
                b.querySelector("button").addEventListener("click", function () { b.remove(); });
                stack.appendChild(b);
                al.style.display = "none";
                window.setTimeout(function () { if (b.parentNode) b.remove(); }, 10000);
            });
        }

        function initTableActionDropdowns(root) {
            const scope = root && root.querySelectorAll ? root : document;
            scope.querySelectorAll("table.data-table td .actions-bar").forEach(function (bar) {
                if (bar.dataset.ffDropdownInit === "1") return;
                const items = Array.prototype.slice.call(bar.children).filter(function (el) {
                    return el.tagName === "A" || el.tagName === "BUTTON" || el.tagName === "FORM";
                });
                if (items.length < 2) return;
                bar.dataset.ffDropdownInit = "1";

                const wrap = document.createElement("div");
                wrap.className = "ff-action-dropdown";

                const trigger = document.createElement("button");
                trigger.type = "button";
                trigger.className = "ff-action-trigger";
                trigger.setAttribute("aria-expanded", "false");
                trigger.innerHTML = '<span>⋮ إجراءات</span><span class="ff-action-caret">▾</span>';

                const menu = document.createElement("div");
                menu.className = "ff-action-menu";
                menu.setAttribute("role", "menu");

                items.forEach(function (item) {
                    if (item.tagName === "FORM") {
                        item.classList.add("ff-action-form");
                        const btn = item.querySelector("button, input[type='submit']");
                        if (btn) {
                            btn.classList.add("ff-action-item");
                            if (btn.classList.contains("btn-danger")) btn.classList.add("is-danger");
                        }
                        menu.appendChild(item);
                    } else {
                        item.classList.add("ff-action-item");
                        if (item.classList.contains("btn-danger")) item.classList.add("is-danger");
                        menu.appendChild(item);
                    }
                });

                trigger.addEventListener("click", function (ev) {
                    ev.stopPropagation();
                    const isOpen = wrap.classList.contains("is-open");
                    document.querySelectorAll(".ff-action-dropdown.is-open").forEach(function (d) {
                        d.classList.remove("is-open");
                        const t = d.querySelector(".ff-action-trigger");
                        if (t) t.setAttribute("aria-expanded", "false");
                    });
                    if (!isOpen) {
                        wrap.classList.add("is-open");
                        trigger.setAttribute("aria-expanded", "true");
                    }
                });

                wrap.appendChild(trigger);
                wrap.appendChild(menu);
                bar.innerHTML = "";
                bar.appendChild(wrap);
            });
        }

        if (!window.__ffDropdownListenersAdded) {
            window.__ffDropdownListenersAdded = true;
            document.addEventListener("click", function (ev) {
                if (ev.target && ev.target.closest(".ff-action-dropdown")) return;
                document.querySelectorAll(".ff-action-dropdown.is-open").forEach(function (d) {
                    d.classList.remove("is-open");
                    const t = d.querySelector(".ff-action-trigger");
                    if (t) t.setAttribute("aria-expanded", "false");
                });
            });
            document.addEventListener("keydown", function (ev) {
                if (ev.key === "Escape") {
                    document.querySelectorAll(".ff-action-dropdown.is-open").forEach(function (d) {
                        d.classList.remove("is-open");
                        const t = d.querySelector(".ff-action-trigger");
                        if (t) t.setAttribute("aria-expanded", "false");
                    });
                }
            });
        }

        initTableActionDropdowns(document);

        if (typeof MutationObserver !== "undefined" && document.body) {
            let scheduled = false;
            const obs = new MutationObserver(function (mutations) {
                const hasExternalMutation = mutations.some(function (m) {
                    const t = m.target && m.target.nodeType === 1 ? m.target : (m.target && m.target.parentElement);
                    return !t || !t.closest("#f3d-workspace-panel, #f3d-drawer, #f3d-notif-popup-stack");
                });
                if (!hasExternalMutation || scheduled) return;
                scheduled = true;
                window.requestAnimationFrame(function () {
                    scheduled = false;
                    formatDisplayIntegers(document);
                    cleanNumericInputs(document);
                    initTableActionDropdowns(document);
                });
            });
            obs.observe(document.body, { childList: true, subtree: true });
        }
    });
})();
