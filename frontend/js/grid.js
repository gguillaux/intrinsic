/**
 * Valuation Donut Grid views for BR/US Stocks, US REITs, and BR FIIs.
 */
import { TAB_CONFIG, callbacks, dom, state } from './state.js';
import { escapeHTML, getConfigKeyForTab } from './utils.js';

export function applyViewMode() {
    const supportsGrid = TAB_CONFIG[state.currentTab]?.type === 'stock' || state.currentTab === 'us-reits' || state.currentTab === 'br-fiis';
    if (!supportsGrid || state.currentViewMode === 'table') {
        dom.tableContainer.style.display = 'block';
        if (dom.valuationGrid) dom.valuationGrid.style.display = 'none';
        if (dom.viewToggleBtn) {
            dom.viewToggleBtn.textContent = '\uD83C\uDF69 GRID';
            dom.viewToggleBtn.classList.remove('active');
        }
    } else {
        dom.tableContainer.style.display = 'none';
        if (dom.valuationGrid) {
            dom.valuationGrid.style.display = 'grid';
            renderValuationGrid(callbacks.getFilteredData());
        }
        if (dom.viewToggleBtn) {
            dom.viewToggleBtn.textContent = '\uD83D\uDCCA TABLE';
            dom.viewToggleBtn.classList.add('active');
        }
    }
}

// ---- FII Valuation Grid (P/VP, DY, DY CAGR, Sharpe) ----
export function renderFiiValuationGrid(data) {
    if (!dom.valuationGrid) return;

    // Destroy previous Chart.js instances
    donutChartInstances.forEach(c => c.destroy());
    donutChartInstances = [];

    // Sort by P/VP ascending (lowest = best relative value)
    const sorted = [...data].sort((a, b) => {
        const pvpA = (a.p_vpa != null && a.p_vpa > 0) ? a.p_vpa : Infinity;
        const pvpB = (b.p_vpa != null && b.p_vpa > 0) ? b.p_vpa : Infinity;
        if (pvpA !== pvpB) return pvpA - pvpB;
        const dyA = (a.dividend_yield != null) ? a.dividend_yield : -Infinity;
        const dyB = (b.dividend_yield != null) ? b.dividend_yield : -Infinity;
        return dyB - dyA; // higher DY as tiebreaker
    });

    dom.valuationGrid.innerHTML = sorted.map((item, idx) => {
        const hasData = (item.p_vpa != null) || (item.dividend_yield != null && item.dividend_yield > 0);
        const isDeepValue = item.p_vpa != null && item.p_vpa > 0 && item.p_vpa < 1.0;
        const deepClass = isDeepValue ? 'deep-value-card' : '';

        const pvpValClass = item.p_vpa != null ? (item.p_vpa > 0 && item.p_vpa < 1.0 ? 'deep-value' : (item.p_vpa > 1.2 ? 'overvalued' : '')) : '';
        const dyValClass = item.dividend_yield != null ? (item.dividend_yield > 6 ? 'deep-value' : '') : '';
        const ffoValClass = item.ffo_yield != null ? (item.ffo_yield > 6 ? 'deep-value' : (item.ffo_yield < 0 ? 'overvalued' : '')) : '';
        const dyCagrClass = item.dy_cagr != null ? (item.dy_cagr > 0 ? 'deep-value' : (item.dy_cagr < 0 ? 'overvalued' : '')) : '';
        const sharpeClass = item.sharpe_ratio != null ? (item.sharpe_ratio > 0 ? 'deep-value' : 'overvalued') : '';

        const pvpDisplay = item.p_vpa != null ? `${item.p_vpa.toFixed(2)}x` : '-';
        const dyDisplay = item.dividend_yield != null ? `${item.dividend_yield.toFixed(2)}%` : '-';
        const ffoDisplay = item.ffo_yield != null ? `${item.ffo_yield.toFixed(2)}%` : '-';
        const dyCagrDisplay = item.dy_cagr != null ? `${item.dy_cagr.toFixed(2)}%` : '-';
        const sharpeDisplay = item.sharpe_ratio != null ? `${item.sharpe_ratio.toFixed(2)}` : '-';
        const ceilingDisplay = item.ceiling_price != null ? `R$ ${item.ceiling_price.toFixed(2)}` : '-';
        let name = item.name ? escapeHTML(item.name) : 'Unknown';
        if (item.segmento) {
            name += ` • ${escapeHTML(item.segmento)}`;
        }

        let rankBadge = '';
        if (item.final_rank) {
            let icon = '';
            if (item.final_rank === 1) icon = '\uD83C\uDFC6';
            else if (item.final_rank === 2) icon = '\uD83C\uDFC5';
            else if (item.final_rank === 3) icon = '\uD83E\uDD49';
            rankBadge = `<span class="valuation-card-rank">#${item.final_rank} ${icon}</span>`;
        }

        return `
            <div class="valuation-card ${deepClass}" data-idx="${idx}" data-ticker="${item.ticker}">
                <div class="valuation-card-header">
                    <div>
                        <div class="valuation-card-ticker">${item.ticker}</div>
                        <div class="valuation-card-name">${name}</div>
                    </div>
                    <div class="valuation-card-actions">
                        ${rankBadge}
                        <button class="valuation-card-dismiss" data-ticker="${item.ticker}" title="Remove ${escapeHTML(item.ticker)}">✕</button>
                    </div>
                </div>
                <div class="valuation-card-body">
                    ${hasData ? `
                        <div class="valuation-donut-container">
                            <canvas id="donut-${idx}" width="130" height="130"></canvas>
                            <div class="valuation-donut-center">${item.price != null ? 'R$' + item.price.toFixed(2) : '-'}</div>
                        </div>
                    ` : `
                        <div class="valuation-no-data">No valuation data</div>
                    `}
                    <div class="valuation-metrics">
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">P/VP</span>
                            <span class="valuation-metric-value ${pvpValClass}">${pvpDisplay}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">Div Yield</span>
                            <span class="valuation-metric-value ${dyValClass}">${dyDisplay}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">FFO Yield</span>
                            <span class="valuation-metric-value ${ffoValClass}">${ffoDisplay}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">Div CAGR 3Y</span>
                            <span class="valuation-metric-value ${dyCagrClass}">${dyCagrDisplay}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">Sharpe</span>
                            <span class="valuation-metric-value ${sharpeClass}">${sharpeDisplay}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">Ceiling</span>
                            <span class="valuation-metric-value">${ceilingDisplay}</span>
                        </div>
                    </div>
                </div>
                <div class="valuation-card-legend">
                    <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#22c55e"></span> Div CAGR</span>
                    <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#f59e0b"></span> Div Yield</span>
                    <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#3b82f6"></span> Sharpe</span>
                    <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#c084fc"></span> P/VP</span>
                </div>
            </div>
        `;
    }).join('');

    // Create Chart.js donut charts — four concentric rings for FII metrics
    // Outer: DY CAGR (growth), 2nd: Div Yield (income), 3rd: Sharpe (risk-adjusted), Inner: P/VP (valuation)
    sorted.forEach((item, idx) => {
        const canvas = document.getElementById(`donut-${idx}`);
        if (!canvas) return;

        // DY CAGR: higher is better, benchmark at 15%
        const dyCagrRatio = (item.dy_cagr != null && item.dy_cagr > 0)
            ? Math.min(item.dy_cagr / 15, 1) : 0;

        // Dividend Yield: higher is better, benchmark at 10%
        const dyRatio = (item.dividend_yield != null && item.dividend_yield > 0)
            ? Math.min(item.dividend_yield / 10, 1) : 0;

        // Sharpe Ratio: higher is better, clamped to [0, 2]
        const sharpeRatio = (item.sharpe_ratio != null && item.sharpe_ratio > 0)
            ? Math.min(item.sharpe_ratio / 2, 1) : 0;

        // P/VP: lower is better, inverted (1/p_vpa), capped at 1
        const pvpRatio = (item.p_vpa != null && item.p_vpa > 0)
            ? Math.min(1 / item.p_vpa, 1) : 0;

        const chart = new Chart(canvas.getContext('2d'), {
            type: 'doughnut',
            data: {
                labels: ['Value', 'Remaining'],
                datasets: [
                    {
                        // Outer ring — DY CAGR
                        label: 'DY CAGR',
                        data: [dyCagrRatio, 1 - dyCagrRatio],
                        backgroundColor: ['#22c55e', '#3a3a3a'],
                        borderColor: ['#16a34a', '#2a2a2a'],
                        borderWidth: 1,
                        hoverBorderWidth: 2,
                        hoverBorderColor: ['#4ade80', '#555'],
                        weight: 1,
                    },
                    {
                        // 2nd ring — Dividend Yield
                        label: 'Div Yield',
                        data: [dyRatio, 1 - dyRatio],
                        backgroundColor: ['#f59e0b', '#3a3a3a'],
                        borderColor: ['#d97706', '#2a2a2a'],
                        borderWidth: 1,
                        hoverBorderWidth: 2,
                        hoverBorderColor: ['#fbbf24', '#555'],
                        weight: 1,
                    },
                    {
                        // 3rd ring — Sharpe Ratio
                        label: 'Sharpe',
                        data: [sharpeRatio, 1 - sharpeRatio],
                        backgroundColor: ['#3b82f6', '#3a3a3a'],
                        borderColor: ['#2563eb', '#2a2a2a'],
                        borderWidth: 1,
                        hoverBorderWidth: 2,
                        hoverBorderColor: ['#60a5fa', '#555'],
                        weight: 1,
                    },
                    {
                        // Inner ring — P/VP (inverted, lower is better)
                        label: 'P/VP',
                        data: [pvpRatio, 1 - pvpRatio],
                        backgroundColor: ['#c084fc', '#3a3a3a'],
                        borderColor: ['#a855f7', '#2a2a2a'],
                        borderWidth: 1,
                        hoverBorderWidth: 2,
                        hoverBorderColor: ['#d8b4fe', '#555'],
                        weight: 1,
                    }
                ]
            },
            options: {
                responsive: false,
                cutout: '30%',
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        backgroundColor: '#1a1a1a',
                        titleFont: { family: 'Fira Code', size: 11 },
                        bodyFont: { family: 'Fira Code', size: 11 },
                        borderColor: '#333',
                        borderWidth: 1,
                        callbacks: {
                            title: function(tooltipItems) {
                                const dsIdx = tooltipItems[0].datasetIndex;
                                const titles = ['DY CAGR 3Y', 'Dividend Yield', 'Sharpe Ratio', 'P/VP (inverted)'];
                                return titles[dsIdx] || '';
                            },
                            label: function(ctx) {
                                if (ctx.dataIndex === 1) return ' Remaining';
                                const pct = (ctx.raw * 100).toFixed(1);
                                const labels = ['DY CAGR', 'Div Yield', 'Sharpe', 'P/VP'];
                                return ` ${labels[ctx.datasetIndex]}: ${pct}% fill`;
                            }
                        }
                    }
                },
                animation: {
                    animateRotate: true,
                    duration: 800
                }
            }
        });
        donutChartInstances.push(chart);
    });

    // Attach dismiss handlers
    dom.valuationGrid.querySelectorAll('.valuation-card-dismiss').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            const ticker = btn.dataset.ticker;
            const card = btn.closest('.valuation-card');
            if (card) {
                card.classList.add('removing');
                setTimeout(() => excludeFromGrid(ticker), 350);
            }
        });
    });
}

export function renderValuationGrid(data) {
    if (!dom.valuationGrid) return;

    // Dispatch to FII-specific renderer
    if (state.currentTab === 'br-fiis') {
        renderFiiValuationGrid(data);
        return;
    }

    // Destroy previous Chart.js instances
    donutChartInstances.forEach(c => c.destroy());
    donutChartInstances = [];

    // Sort by deep value: lowest positive P/E first (more earnings per market cap)
    const sorted = [...data].sort((a, b) => {
        const peA = (a.pe != null && a.pe > 0) ? a.pe : Infinity;
        const peB = (b.pe != null && b.pe > 0) ? b.pe : Infinity;
        if (peA !== peB) return peA - peB;
        const psA = (a.p_s != null && a.p_s > 0) ? a.p_s : Infinity;
        const psB = (b.p_s != null && b.p_s > 0) ? b.p_s : Infinity;
        return psA - psB;
    });

    const formatMktCap = (val) => {
        if (val == null) return '-';
        if (val >= 1e12) return `${(val / 1e12).toFixed(2)} T`;
        if (val >= 1e9) return `${(val / 1e9).toFixed(2)} B`;
        if (val >= 1e6) return `${(val / 1e6).toFixed(0)} M`;
        return val.toLocaleString();
    };

    dom.valuationGrid.innerHTML = sorted.map((item, idx) => {
        const hasData = item.market_cap && ((item.pe && item.pe > 0) || (item.p_s && item.p_s > 0));
        const isDeepValue = item.pe != null && item.pe > 0 && item.pe <= 10;
        const deepClass = isDeepValue ? 'deep-value-card' : '';
        const peValClass = item.pe != null ? (item.pe > 0 && item.pe <= 10 ? 'deep-value' : (item.pe > 25 || item.pe < 0 ? 'overvalued' : '')) : '';
        const psValClass = item.p_s != null ? (item.p_s > 0 && item.p_s <= 1 ? 'deep-value' : (item.p_s > 5 ? 'overvalued' : '')) : '';

        const peDisplay = item.pe != null ? `${item.pe.toFixed(2)}x` : '-';
        const psDisplay = item.p_s != null ? `${item.p_s.toFixed(2)}x` : '-';
        const name = item.name ? escapeHTML(item.name) : 'Unknown';

        let rankBadge = '';
        if (item.final_rank) {
            let icon = '';
            if (item.final_rank === 1) icon = '\uD83C\uDFC6';
            else if (item.final_rank === 2) icon = '\uD83C\uDFC5';
            else if (item.final_rank === 3) icon = '\uD83E\uDD49';
            rankBadge = `<span class="valuation-card-rank">#${item.final_rank} ${icon}</span>`;
        }

        return `
            <div class="valuation-card ${deepClass}" data-idx="${idx}" data-ticker="${item.ticker}">
                <div class="valuation-card-header">
                    <div>
                        <div class="valuation-card-ticker">${item.ticker}</div>
                        <div class="valuation-card-name">${name}</div>
                    </div>
                    <div class="valuation-card-actions">
                        ${rankBadge}
                        <button class="valuation-card-dismiss" data-ticker="${item.ticker}" title="Remove ${escapeHTML(item.ticker)}">✕</button>
                    </div>
                </div>
                <div class="valuation-card-body">
                    ${hasData ? `
                        <div class="valuation-donut-container">
                            <canvas id="donut-${idx}" width="130" height="130"></canvas>
                            <div class="valuation-donut-center">${formatMktCap(item.market_cap)}</div>
                        </div>
                    ` : `
                        <div class="valuation-no-data">No valuation data</div>
                    `}
                    <div class="valuation-metrics">
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">P/E ratio</span>
                            <span class="valuation-metric-value ${peValClass}">${peDisplay}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">P/S ratio</span>
                            <span class="valuation-metric-value ${psValClass}">${psDisplay}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">P/FCF${item.fx_pair ? ` <span style="color:var(--accent); font-size:0.75rem;" title="Convertido via câmbio: ${escapeHTML(item.fx_pair)} (taxa: ${item.fx_rate})">($)</span>` : ''}</span>
                            <span class="valuation-metric-value ${item.p_fcf != null ? (item.p_fcf > 0 && item.p_fcf <= 15 ? 'deep-value' : (item.p_fcf > 30 || item.p_fcf < 0 ? 'overvalued' : '')) : ''}">${item.p_fcf != null ? item.p_fcf.toFixed(2) + 'x' : '-'}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">P/NWC</span>
                            <span class="valuation-metric-value ${item.p_nwc != null ? (item.p_nwc > 0 && item.p_nwc <= 1.5 ? 'deep-value' : (item.p_nwc > 10 || item.p_nwc < 0 ? 'overvalued' : '')) : ''}">${item.p_nwc != null ? item.p_nwc.toFixed(2) + 'x' : '-'}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">E/P (EY)</span>
                            <span class="valuation-metric-value ${item.earnings_yield != null ? (item.earnings_yield >= 8 ? 'deep-value' : (item.earnings_yield < 0 ? 'overvalued' : '')) : ''}">${item.earnings_yield != null ? item.earnings_yield.toFixed(2) + '%' : '-'}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">Magic Rank${item.magic_variant === 'financial' ? ' <span style="color:var(--accent); font-size:0.75rem;" title="Variante financeira: E/P + ROE">(Fin)</span>' : ''}</span>
                            <span class="valuation-metric-value ${item.magic_variant === 'financial' ? 'magic-financial' : ''}">${item.magic_rank != null ? '#' + item.magic_rank : '-'}</span>
                        </div>
                        <div class="valuation-metric-row">
                            <span class="valuation-metric-label">Price</span>
                            <span class="valuation-metric-value">${item.price != null ? (state.currentTab === 'br-stocks' ? 'R$ ' : '$') + item.price.toFixed(2) : '-'}</span>
                        </div>
                    </div>
                </div>
                <div class="valuation-card-legend">
                    <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#3a3a3a"></span> Market Cap</span>
                    <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#2ec4b6"></span> Net Income</span>
                    <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#5b8bf5"></span> Revenue</span>
                    <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#c084fc"></span> FCF</span>
                    <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#f59e0b"></span> NWC</span>
                </div>
            </div>
        `;
    }).join('');

    // Create Chart.js donut charts — four concentric rings
    // Outer ring: Revenue vs Market Cap (P/S ratio)
    // 2nd ring: Net Income vs Market Cap (P/E ratio)
    // 3rd ring: Free Cash Flow vs Market Cap (P/FCF ratio)
    // Inner ring: Net Working Capital vs Market Cap (P/NWC ratio)
    sorted.forEach((item, idx) => {
        const canvas = document.getElementById(`donut-${idx}`);
        if (!canvas) return;

        const marketCap = item.market_cap;
        if (!marketCap) return;

        const netIncome = (item.pe && item.pe > 0) ? marketCap / item.pe : 0;
        const revenue = (item.p_s && item.p_s > 0) ? marketCap / item.p_s : 0;
        const fcf = (item.p_fcf && item.p_fcf > 0) ? marketCap / item.p_fcf : 0;
        const nwc = (item.p_nwc && item.p_nwc > 0) ? marketCap / item.p_nwc : 0;

        // Each ring shows its value as a proportion of market cap
        const netIncomeRatio = netIncome > 0 ? Math.min(netIncome / marketCap, 1) : 0;
        const revenueRatio = revenue > 0 ? Math.min(revenue / marketCap, 1) : 0;
        const fcfRatio = fcf > 0 ? Math.min(fcf / marketCap, 1) : 0;
        const nwcRatio = nwc > 0 ? Math.min(nwc / marketCap, 1) : 0;

        const chart = new Chart(canvas.getContext('2d'), {
            type: 'doughnut',
            data: {
                labels: ['Value', 'Market Cap'],
                datasets: [
                    {
                        // Outer ring — Revenue (P/S)
                        label: 'Revenue',
                        data: [revenueRatio, 1 - revenueRatio],
                        backgroundColor: ['#5b8bf5', '#3a3a3a'],
                        borderColor: ['#4a7ae0', '#2a2a2a'],
                        borderWidth: 1,
                        hoverBorderWidth: 2,
                        hoverBorderColor: ['#6fa0ff', '#555'],
                        weight: 1,
                    },
                    {
                        // 2nd ring — Net Income (P/E)
                        label: 'Net Income',
                        data: [netIncomeRatio, 1 - netIncomeRatio],
                        backgroundColor: ['#2ec4b6', '#3a3a3a'],
                        borderColor: ['#24a89a', '#2a2a2a'],
                        borderWidth: 1,
                        hoverBorderWidth: 2,
                        hoverBorderColor: ['#3ed8c8', '#555'],
                        weight: 1,
                    },
                    {
                        // 3rd ring — Free Cash Flow (P/FCF)
                        label: 'FCF',
                        data: [fcfRatio, 1 - fcfRatio],
                        backgroundColor: ['#c084fc', '#3a3a3a'],
                        borderColor: ['#a855f7', '#2a2a2a'],
                        borderWidth: 1,
                        hoverBorderWidth: 2,
                        hoverBorderColor: ['#d8b4fe', '#555'],
                        weight: 1,
                    },
                    {
                        // Inner ring — Net Working Capital (P/NWC)
                        label: 'NWC',
                        data: [nwcRatio, 1 - nwcRatio],
                        backgroundColor: ['#f59e0b', '#3a3a3a'],
                        borderColor: ['#d97706', '#2a2a2a'],
                        borderWidth: 1,
                        hoverBorderWidth: 2,
                        hoverBorderColor: ['#fbbf24', '#555'],
                        weight: 1,
                    }
                ]
            },
            options: {
                responsive: false,
                cutout: '30%',
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        backgroundColor: '#1a1a1a',
                        titleFont: { family: 'Fira Code', size: 11 },
                        bodyFont: { family: 'Fira Code', size: 11 },
                        borderColor: '#333',
                        borderWidth: 1,
                        callbacks: {
                            title: function(tooltipItems) {
                                const dsIdx = tooltipItems[0].datasetIndex;
                                const titles = ['P/S (Revenue)', 'P/E (Net Income)', 'P/FCF (Free Cash Flow)', 'P/NWC (Net Working Capital)'];
                                return titles[dsIdx] || '';
                            },
                            label: function(ctx) {
                                if (ctx.dataIndex === 1) return ' Market Cap (remaining)';
                                const pct = (ctx.raw * 100).toFixed(1);
                                const labels = ['Revenue', 'Net Income', 'FCF', 'NWC'];
                                return ` ${labels[ctx.datasetIndex]}: ${pct}% of Mkt Cap`;
                            }
                        }
                    }
                },
                animation: {
                    animateRotate: true,
                    duration: 800
                }
            }
        });
        donutChartInstances.push(chart);
    });

    // Attach dismiss handlers
    dom.valuationGrid.querySelectorAll('.valuation-card-dismiss').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            const ticker = btn.dataset.ticker;
            const card = btn.closest('.valuation-card');
            if (card) {
                card.classList.add('removing');
                setTimeout(() => excludeFromGrid(ticker), 350);
            }
        });
    });
}


export function excludeFromGrid(ticker) {
    // Remove from state.currentData
    state.currentData = state.currentData.filter(item => item.ticker !== ticker);

    // Persist to localStorage config
    const configKey = getConfigKeyForTab(state.currentTab);
    if (configKey) {
        const hasExisting = localStorage.getItem(configKey);
        if (hasExisting) {
            const remaining = state.currentData.map(item => {
                // BR assets store tickers without .SA suffix
                if (state.currentTab === 'br-stocks' || state.currentTab === 'br-fiis') return item.ticker.replace('.SA', '');
                return item.ticker;
            });
            localStorage.setItem(configKey, remaining.join(','));
        }
    }

    // Re-render grid
    renderValuationGrid(callbacks.getFilteredData());
}

