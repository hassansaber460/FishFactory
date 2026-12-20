/* Highcharts-inspired crisp SVG charting engine for أسماك الدقم الطيبة */
(function (global) {
    "use strict";

    const PALETTE = [
        "#54a8e8",
        "#0f766e",
        "#5ee173",
        "#fb923c",
        "#818cf8",
        "#f43f5e",
        "#eab308",
        "#334155"
    ];

    function esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function fmtShort(val) {
        const n = Number(val) || 0;
        if (Math.abs(n) >= 1000000) return (n / 1000000).toFixed(1).replace(/\.0$/, "") + "M";
        if (Math.abs(n) >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
        return Number.isInteger(n) ? String(n) : n.toFixed(1);
    }

    function polarToCartesian(cx, cy, r, angleDeg) {
        const rad = ((angleDeg - 90) * Math.PI) / 180.0;
        return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) };
    }

    function renderPieOrDonut(opts) {
        const title = opts.title || "";
        const subtitle = opts.subtitle || "";
        const isDonut = Boolean(opts.isDonut);
        const rawSlices = (opts.slices || []).filter(function (s) { return (Number(s.value) || 0) > 0; });

        if (!rawSlices.length) {
            return '<div class="duqm-chart-card"><div class="duqm-chart-hdr"><h4>' + esc(title) + '</h4>' +
                (subtitle ? '<p>' + esc(subtitle) + '</p>' : '') +
                '</div><div class="duqm-chart-empty">لا توجد بيانات كافية لعرض الرسم البياني حالياً.</div></div>';
        }

        const total = rawSlices.reduce(function (acc, s) { return acc + (Number(s.value) || 0); }, 0) || 1;
        const W = 620, H = 310, cx = 310, cy = 152;
        const R = 104, rIn = isDonut ? 46 : 0;

        let curAngle = 0;
        const paths = [];
        const callouts = [];
        const legendItems = [];

        rawSlices.forEach(function (sl, idx) {
            const val = Number(sl.value) || 0;
            const color = sl.color || PALETTE[idx % PALETTE.length];
            const sweep = (val / total) * 360;
            const endAngle = curAngle + sweep;
            const midAngle = curAngle + sweep / 2;
            const pct = Math.round((val / total) * 100);

            if (rawSlices.length === 1) {
                if (isDonut) {
                    paths.push('<circle cx="' + cx + '" cy="' + cy + '" r="' + ((R + rIn) / 2) + '" fill="none" stroke="' + color + '" stroke-width="' + (R - rIn) + '"><title>' + esc(sl.label) + ': ' + fmtShort(val) + ' (100%)</title></circle>');
                } else {
                    paths.push('<circle cx="' + cx + '" cy="' + cy + '" r="' + R + '" fill="' + color + '"><title>' + esc(sl.label) + ': ' + fmtShort(val) + ' (100%)</title></circle>');
                }
            } else {
                const p1 = polarToCartesian(cx, cy, R, curAngle);
                const p2 = polarToCartesian(cx, cy, R, endAngle);
                const largeArc = sweep > 180 ? 1 : 0;
                let d;
                if (isDonut) {
                    const i1 = polarToCartesian(cx, cy, rIn, endAngle);
                    const i2 = polarToCartesian(cx, cy, rIn, curAngle);
                    d = [
                        "M", p1.x.toFixed(2), p1.y.toFixed(2),
                        "A", R, R, 0, largeArc, 1, p2.x.toFixed(2), p2.y.toFixed(2),
                        "L", i1.x.toFixed(2), i1.y.toFixed(2),
                        "A", rIn, rIn, 0, largeArc, 0, i2.x.toFixed(2), i2.y.toFixed(2),
                        "Z"
                    ].join(" ");
                } else {
                    d = [
                        "M", cx, cy,
                        "L", p1.x.toFixed(2), p1.y.toFixed(2),
                        "A", R, R, 0, largeArc, 1, p2.x.toFixed(2), p2.y.toFixed(2),
                        "Z"
                    ].join(" ");
                }
                paths.push('<path class="duqm-pie-slice" d="' + d + '" fill="' + color + '" stroke="#ffffff" stroke-width="2"><title>' + esc(sl.label) + ': ' + fmtShort(val) + ' (' + pct + '%)</title></path>');
            }

            // Curved leader line & label
            const edgePt = polarToCartesian(cx, cy, R + 2, midAngle);
            const elbowPt = polarToCartesian(cx, cy, R + 22, midAngle);
            const isRightSide = elbowPt.x >= cx;
            const endX = elbowPt.x + (isRightSide ? 22 : -22);
            const textAnchor = isRightSide ? "start" : "end";
            const textX = endX + (isRightSide ? 5 : -5);

            callouts.push(
                '<path d="M ' + edgePt.x.toFixed(1) + ' ' + edgePt.y.toFixed(1) +
                ' Q ' + elbowPt.x.toFixed(1) + ' ' + elbowPt.y.toFixed(1) +
                ' ' + endX.toFixed(1) + ' ' + elbowPt.y.toFixed(1) +
                '" fill="none" stroke="' + color + '" stroke-width="1.35"/>' +
                '<text x="' + textX.toFixed(1) + '" y="' + (elbowPt.y + 4).toFixed(1) +
                '" text-anchor="' + textAnchor + '" fill="#1e293b" font-size="11.5" font-weight="700">' +
                esc(sl.label) + ' (' + pct + '%)</text>'
            );

            legendItems.push(
                '<span class="duqm-chart-leg-item"><span class="duqm-chart-dot" style="background:' + color + ';"></span>' +
                esc(sl.label) + ' (' + fmtShort(val) + ')</span>'
            );

            curAngle = endAngle;
        });

        return '<div class="duqm-chart-card">' +
            '<div class="duqm-chart-hdr"><h4>' + esc(title) + '</h4>' + (subtitle ? '<p>' + esc(subtitle) + '</p>' : '') + '</div>' +
            '<div class="duqm-chart-svg-wrap">' +
                '<svg viewBox="0 0 ' + W + ' ' + H + '" class="duqm-chart-svg" role="img" aria-label="' + esc(title) + '">' +
                    paths.join("") + callouts.join("") +
                '</svg>' +
            '</div>' +
            '<div class="duqm-chart-legend">' + legendItems.join("") + '</div>' +
        '</div>';
    }

    function renderGroupedColumns(opts) {
        const title = opts.title || "";
        const subtitle = opts.subtitle || "";
        const yTitle = opts.yTitle || "";
        const categories = opts.categories || [];
        const series = opts.series || [];

        if (!categories.length || !series.length) {
            return '<div class="duqm-chart-card"><div class="duqm-chart-hdr"><h4>' + esc(title) + '</h4>' +
                (subtitle ? '<p>' + esc(subtitle) + '</p>' : '') +
                '</div><div class="duqm-chart-empty">لا توجد بيانات كافية لعرض الرسم البياني حالياً.</div></div>';
        }

        let maxVal = 0;
        series.forEach(function (sr) {
            (sr.data || []).forEach(function (v) {
                const n = Number(v) || 0;
                if (n > maxVal) maxVal = n;
            });
        });
        if (maxVal <= 0) maxVal = 100;

        // Nice rounded ceiling
        const mag = Math.pow(10, Math.floor(Math.log10(maxVal)));
        const niceMax = Math.ceil((maxVal * 1.1) / mag) * mag;

        const W = 680, H = 300;
        const padL = 56, padR = 20, padT = 20, padB = 48;
        const plotW = W - padL - padR;
        const plotH = H - padT - padB;

        const gridLines = [];
        const steps = 5;
        for (let i = 0; i <= steps; i++) {
            const val = (niceMax / steps) * i;
            const y = padT + plotH - (i / steps) * plotH;
            gridLines.push(
                '<line x1="' + padL + '" y1="' + y.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + y.toFixed(1) + '" stroke="#e2e8f0" stroke-width="1"/>' +
                '<text x="' + (padL - 8) + '" y="' + (y + 4).toFixed(1) + '" text-anchor="end" fill="#64748b" font-size="10.5">' + fmtShort(val) + '</text>'
            );
        }

        const catCount = categories.length;
        const srCount = series.length;
        const groupW = plotW / catCount;
        const innerPad = Math.min(18, groupW * 0.22);
        const usableW = Math.max(8, groupW - innerPad * 2);
        const barW = Math.min(26, Math.max(6, (usableW - (srCount - 1) * 4) / srCount));
        const totalBarsW = srCount * barW + (srCount - 1) * 4;

        const barsSvg = [];
        const xLabelsSvg = [];

        categories.forEach(function (cat, cIdx) {
            const gx = padL + cIdx * groupW;
            const startX = gx + (groupW - totalBarsW) / 2;

            series.forEach(function (sr, sIdx) {
                const color = sr.color || PALETTE[sIdx % PALETTE.length];
                const val = Number((sr.data || [])[cIdx] || 0);
                const bh = Math.max(val > 0 ? 3 : 0, (val / niceMax) * plotH);
                const bx = startX + sIdx * (barW + 4);
                const by = padT + plotH - bh;
                barsSvg.push(
                    '<rect class="duqm-col-bar" x="' + bx.toFixed(1) + '" y="' + by.toFixed(1) +
                    '" width="' + barW.toFixed(1) + '" height="' + bh.toFixed(1) +
                    '" rx="3" fill="' + color + '"><title>' + esc(cat) + ' — ' + esc(sr.name) + ': ' + fmtShort(val) + '</title></rect>'
                );
            });

            if (cIdx > 0) {
                xLabelsSvg.push('<line x1="' + gx.toFixed(1) + '" y1="' + (padT + plotH) + '" x2="' + gx.toFixed(1) + '" y2="' + (padT + plotH + 5) + '" stroke="#cbd5e1"/>');
            }
            xLabelsSvg.push(
                '<text x="' + (gx + groupW / 2).toFixed(1) + '" y="' + (padT + plotH + 18) +
                '" text-anchor="middle" fill="#334155" font-size="11" font-weight="600">' + esc(cat) + '</text>'
            );
        });

        const legendHtml = series.map(function (sr, sIdx) {
            const color = sr.color || PALETTE[sIdx % PALETTE.length];
            return '<span class="duqm-chart-leg-item"><span class="duqm-chart-dot" style="background:' + color + ';"></span>' + esc(sr.name) + '</span>';
        }).join("");

        const yTitleSvg = yTitle
            ? '<text x="14" y="' + (padT + plotH / 2) + '" transform="rotate(-90 14 ' + (padT + plotH / 2) + ')" text-anchor="middle" fill="#64748b" font-size="11">' + esc(yTitle) + '</text>'
            : '';

        return '<div class="duqm-chart-card">' +
            '<div class="duqm-chart-hdr"><h4>' + esc(title) + '</h4>' + (subtitle ? '<p>' + esc(subtitle) + '</p>' : '') + '</div>' +
            '<div class="duqm-chart-svg-wrap">' +
                '<svg viewBox="0 0 ' + W + ' ' + H + '" class="duqm-chart-svg" role="img" aria-label="' + esc(title) + '">' +
                    yTitleSvg +
                    gridLines.join("") +
                    '<line x1="' + padL + '" y1="' + (padT + plotH) + '" x2="' + (W - padR) + '" y2="' + (padT + plotH) + '" stroke="#cbd5e1" stroke-width="1.2"/>' +
                    barsSvg.join("") +
                    xLabelsSvg.join("") +
                '</svg>' +
            '</div>' +
            '<div class="duqm-chart-legend">' + legendHtml + '</div>' +
        '</div>';
    }

    function renderRadialGaugeGrid(opts) {
        const cards = opts.cards || [];
        if (!cards.length) return "";

        const cardsHtml = cards.map(function (c) {
            const pct = Math.max(0, Math.min(100, Number(c.percent) || 0));
            const color = c.color || "#2563eb";
            const r = 42;
            const circ = 2 * Math.PI * r;
            const dash = ((pct / 100) * circ).toFixed(2);
            const gap = (circ - Number(dash)).toFixed(2);
            return '<div class="duqm-gauge-card">' +
                '<div class="duqm-gauge-ring-wrap">' +
                    '<svg width="112" height="112" viewBox="0 0 112 112" style="transform:rotate(-90deg);">' +
                        '<circle cx="56" cy="56" r="' + r + '" fill="none" stroke="#f1f5f9" stroke-width="8"/>' +
                        '<circle cx="56" cy="56" r="' + r + '" fill="none" stroke="' + color + '" stroke-width="8" stroke-linecap="round" stroke-dasharray="' + dash + ' ' + gap + '"/>' +
                    '</svg>' +
                    '<div class="duqm-gauge-center" style="color:' + color + ';">' + esc(c.centerText != null ? c.centerText : (Math.round(pct) + "%")) + '</div>' +
                '</div>' +
                '<div class="duqm-gauge-title" style="color:' + color + ';">' + esc(c.title || "") + '</div>' +
                '<div class="duqm-gauge-sub">' + esc(c.subtitle || "") + ' <span style="color:' + color + ';">&#x1F4C8;</span></div>' +
            '</div>';
        }).join("");

        return '<div class="duqm-gauge-grid">' + cardsHtml + '</div>';
    }

    global.DuqmCharts = {
        renderPieOrDonut: renderPieOrDonut,
        renderGroupedColumns: renderGroupedColumns,
        renderRadialGaugeGrid: renderRadialGaugeGrid,
        PALETTE: PALETTE
    };
})(window);
