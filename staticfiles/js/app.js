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
            toggleBtn.setAttribute("aria-expanded", "false");
        }

        toggleBtn.addEventListener("click", function () {
            const isOpen = document.body.classList.toggle("sidebar-open");
            toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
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

    window.FishFactoryUI = {
        initIcons: initIcons,
        enhanceSelects: initSearchableSelects,
        refreshTables: initResponsiveTables,
    };

    document.addEventListener("DOMContentLoaded", function () {
        initIcons();
        initSidebarToggle();
        initAlertDismiss();
        initDoubleSubmitGuard();
        initSearchableSelects(document);
        initResponsiveTables(document);
    });
})();
