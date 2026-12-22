/**
 * Market Indices Explorer (BR & US): constituents table, interactive Chart.js
 * weight doughnut, non-destructive tab loader, and opt-in Settings append.
 */
import { API_BASE, callbacks, dom, state } from './state.js';
import { escapeHTML } from './utils.js';

export function initIndicesExplorer() {
// --- Market Indices Explorer (BR & US: Non-Destructive Tab Loader + Opt-In Add) ---
const idxMarketToggle = document.getElementById('index-market-toggle');
const idxMetaPill = document.getElementById('index-meta-pill');
const idxRefreshBtn = document.getElementById('index-refresh-btn');
const idxLoadTabBtn = document.getElementById('index-load-tab-btn');
const idxSearchInput = document.getElementById('index-search-input');
const idxAddSelectedBtn = document.getElementById('index-add-selected-btn');
const idxAddAllBtn = document.getElementById('index-add-all-btn');
const idxFeedback = document.getElementById('index-action-feedback');
const idxSelectAll = document.getElementById('index-select-all');
const idxTableBody = document.getElementById('indices-table-body');
const idxChartCard = document.getElementById('indices-chart-card');
const idxChartTitle = document.getElementById('indices-chart-title');
const idxChartStats = document.getElementById('indices-chart-stats');
const idxChartLegend = document.getElementById('indices-chart-legend');
const idxDoughnutCenter = document.getElementById('indices-doughnut-center');
let idxDoughnutChart = null;

const BR_INDEX_OPTIONS = [
    ['IBOV', 'IBOV (Ibovespa)'], ['IFIX', 'IFIX (FIIs)'], ['IDIV', 'IDIV (Dividendos)'],
    ['SMLL', 'SMLL (Small Cap)'], ['IBRA', 'IBRA (Brasil Amplo)'], ['IBRX', 'IBRX (Brasil 100)'],
    ['IBXL', 'IBXL (Brasil 50)'], ['ICO2', 'ICO2 (Carbono Eficiente)'], ['ICON', 'ICON (Consumo)'],
    ['IEEX', 'IEEX (Energia Elétrica)'], ['IFNC', 'IFNC (Financeiro)'], ['IGC', 'IGC (Governança Corp.)'],
    ['IGCT', 'IGCT (Governança Trade)'], ['IGCX', 'IGCX (Governança Diff.)'], ['IGNM', 'IGNM (Novo Mercado)'],
    ['IMAT', 'IMAT (Materiais Básicos)'], ['IMOB', 'IMOB (Imobiliário)'], ['INDX', 'INDX (Setor Industrial)'],
    ['ISEE', 'ISEE (Sustentabilidade)'], ['ITAG', 'ITAG (Tag Along Diff.)'], ['IVBX', 'IVBX (Índice Valor)'],
    ['MLCX', 'MLCX (MidLarge Cap)'], ['UTIL', 'UTIL (Utilidade Pública)'],
];
const US_INDEX_OPTIONS = [
    ['DJI', 'DJI (Dow Jones 30)'], ['NDX', 'NDX (Nasdaq-100)'], ['SP500', 'SP500 (S&P 500)'],
    ['SPYV', 'SPYV (S&P 500 Value)'], ['SPYG', 'SPYG (S&P 500 Growth)'], ['MDY', 'MDY (S&P 400 MidCap)'],
    ['SPSM', 'SPSM (S&P 600 SmallCap)'], ['SLYV', 'SLYV (S&P 600 SmallCap Value)'],
    ['SDY', 'SDY (Dividend Aristocrats)'], ['SPYD', 'SPYD (S&P 500 High Dividend)'],
    ['RWR', 'RWR (Dow Jones US REITs)'], ['XLRE', 'XLRE (S&P Real Estate)'],
    ['XLF', 'XLF (US Financials)'], ['XLK', 'XLK (US Technology)'], ['XLE', 'XLE (US Energy)'],
    ['XLU', 'XLU (US Utilities)'], ['XLV', 'XLV (US Healthcare)'],
    ['XLP', 'XLP (US Consumer Staples)'], ['XLI', 'XLI (US Industrials)'],
];

let idxState = {
    market: 'BR',
    index: 'IBOV',
    targetTab: 'br-stocks',
    constituents: [],
    selected: new Set(),
    sortCol: 'weight',
    sortAsc: false,
    chartTopN: 15,
};

function _cfgKeyForTargetTab(targetTab) {
    if (targetTab === 'br-fiis') return 'cfg_fiis';
    if (targetTab === 'us-stocks') return 'cfg_us';
    if (targetTab === 'us-reits') return 'cfg_reits';
    return 'cfg_br';
}

function _labelForTargetTab(targetTab) {
    if (targetTab === 'br-fiis') return 'BR FIIs';
    if (targetTab === 'us-stocks') return 'US Stocks';
    if (targetTab === 'us-reits') return 'US REITs';
    return 'BR Stocks';
}

if (idxMarketToggle) {
    idxMarketToggle.querySelectorAll('[data-idx-market]').forEach(btn => {
        btn.addEventListener('click', () => {
            const mkt = btn.dataset.idxMarket;
            if (mkt === idxState.market) return;
            idxState.market = mkt;
            idxMarketToggle.querySelectorAll('[data-idx-market]').forEach(b => {
                b.classList.toggle('active', b.dataset.idxMarket === mkt);
            });
            const opts = mkt === 'US' ? US_INDEX_OPTIONS : BR_INDEX_OPTIONS;
            if (dom.indexSelect) {
                dom.indexSelect.innerHTML = opts.map(([val, lbl]) => `<option value="${val}">${lbl}</option>`).join('');
            }
            loadIndexExplorer(opts[0][0], false);
        });
    });
}

function _getSavedTickerSet(cfgKey) {
    const raw = localStorage.getItem(cfgKey) || '';
    const set = new Set();
    raw.split(/[\r\n,;\t]+/).forEach(t => {
        const clean = t.trim().toUpperCase().replace(/\.SA$/, '');
        if (clean) set.add(clean);
    });
    return set;
}

function _appendToSettingsList(cfgKey, rawTickers) {
    const existingRaw = localStorage.getItem(cfgKey) || '';
    const list = [];
    const seen = new Set();
    existingRaw.split(/[\r\n,;\t]+/).forEach(t => {
        const c = t.trim().toUpperCase();
        if (c && !seen.has(c.replace(/\.SA$/, ''))) {
            seen.add(c.replace(/\.SA$/, ''));
            list.push(c);
        }
    });
    let added = 0;
    rawTickers.forEach(t => {
        const cleanNoSa = t.trim().toUpperCase().replace(/\.SA$/, '');
        if (cleanNoSa && !seen.has(cleanNoSa)) {
            seen.add(cleanNoSa);
            list.push(cleanNoSa);
            added++;
        }
    });
    localStorage.setItem(cfgKey, list.join(', '));
    return added;
}

function updateIdxActionButtons() {
    if (idxAddSelectedBtn) {
        const n = idxState.selected.size;
        idxAddSelectedBtn.textContent = `＋ Add selected (${n})`;
        idxAddSelectedBtn.disabled = n === 0;
        idxAddSelectedBtn.classList.toggle('active', n > 0);
    }
}

function renderIndexConstituents() {
    if (!idxTableBody) return;
    const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
    const savedSet = _getSavedTickerSet(cfgKey);
    const term = (idxSearchInput ? idxSearchInput.value : '').trim().toUpperCase();

    let rows = idxState.constituents.filter(c => !term || c.ticker.toUpperCase().includes(term));
    rows.sort((a, b) => {
        if (idxState.sortCol === 'ticker') {
            return idxState.sortAsc ? a.ticker.localeCompare(b.ticker) : b.ticker.localeCompare(a.ticker);
        }
        return idxState.sortAsc ? (a.weight - b.weight) : (b.weight - a.weight);
    });

    if (!rows.length) {
        idxTableBody.innerHTML = '<tr><td colspan="5" style="text-align:center; color:var(--text-secondary);">No constituents match filter.</td></tr>';
        updateIdxActionButtons();
        return;
    }

    idxTableBody.innerHTML = rows.map((c, i) => {
        const display = c.ticker.replace(/\.SA$/, '');
        const inList = savedSet.has(display);
        const checked = idxState.selected.has(display) ? 'checked' : '';
        return `<tr>
            <td><input type="checkbox" class="idx-row-cb" data-ticker="${escapeHTML(display)}" ${checked}></td>
            <td style="color:var(--text-secondary);">${i + 1}</td>
            <td style="font-weight:600;">${escapeHTML(display)}</td>
            <td>${Number(c.weight || 0).toFixed(3)}%</td>
            <td>${inList ? '<span class="news-watch-star">★ In my list</span>' : '<span style="color:var(--text-secondary);">—</span>'}</td>
        </tr>`;
    }).join('');

    idxTableBody.querySelectorAll('.idx-row-cb').forEach(cb => {
        cb.addEventListener('change', () => {
            const tk = cb.dataset.ticker;
            if (cb.checked) idxState.selected.add(tk);
            else idxState.selected.delete(tk);
            updateIdxActionButtons();
        });
    });
    updateIdxActionButtons();
    renderIndexDoughnut();
}

const IDX_PALETTE = [
    '#00ff9f', '#ff9900', '#38bdf8', '#f472b6', '#a78bfa',
    '#facc15', '#fb7185', '#2dd4bf', '#60a5fa', '#fb923c',
    '#4ade80', '#c084fc', '#22d3ee', '#f87171', '#a3e635',
    '#e879f9', '#34d399', '#fbbf24', '#818cf8', '#f43f5e',
];

function renderIndexDoughnut() {
    if (!idxChartCard || typeof Chart === 'undefined') return;
    const all = [...idxState.constituents].sort((a, b) => (b.weight || 0) - (a.weight || 0));
    if (!all.length) {
        idxChartCard.style.display = 'none';
        return;
    }
    idxChartCard.style.display = 'block';

    const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
    const savedSet = _getSavedTickerSet(cfgKey);
    const totalWeight = all.reduce((s, c) => s + Number(c.weight || 0), 0);
    const top10Weight = all.slice(0, 10).reduce((s, c) => s + Number(c.weight || 0), 0);
    const myCoverage = all.reduce((s, c) => {
        const sym = c.ticker.replace(/\.SA$/, '');
        return s + (savedSet.has(sym) ? Number(c.weight || 0) : 0);
    }, 0);

    if (idxChartTitle) idxChartTitle.textContent = `${idxState.index} WEIGHT DISTRIBUTION`;
    if (idxChartStats) {
        idxChartStats.textContent = `Top 10: ${top10Weight.toFixed(1)}% · ★ My list covers ${myCoverage.toFixed(1)}% of index`;
    }

    const topN = idxState.chartTopN;
    const slices = [];
    if (topN > 0 && all.length > topN) {
        all.slice(0, topN).forEach(c => {
            slices.push({ label: c.ticker.replace(/\.SA$/, ''), weight: Number(c.weight || 0), isOther: false });
        });
        const rest = all.slice(topN).reduce((s, c) => s + Number(c.weight || 0), 0);
        if (rest > 0) {
            slices.push({ label: `Others (${all.length - topN})`, weight: Number(rest.toFixed(3)), isOther: true });
        }
    } else {
        all.forEach(c => {
            slices.push({ label: c.ticker.replace(/\.SA$/, ''), weight: Number(c.weight || 0), isOther: false });
        });
    }

    const colors = slices.map((s, i) => s.isOther ? '#334155' : IDX_PALETTE[i % IDX_PALETTE.length]);
    const defaultCenterHtml = `<div class="idx-center-sym">${escapeHTML(idxState.index)}</div><div class="idx-center-val">${all.length} assets</div><div class="idx-center-sub">Top 10: ${top10Weight.toFixed(1)}%</div>`;
    if (idxDoughnutCenter) idxDoughnutCenter.innerHTML = defaultCenterHtml;

    if (idxDoughnutChart) {
        idxDoughnutChart.destroy();
        idxDoughnutChart = null;
    }
    const canvas = document.getElementById('indices-weight-doughnut');
    if (!canvas) return;
    idxDoughnutChart = new Chart(canvas.getContext('2d'), {
        type: 'doughnut',
        data: {
            labels: slices.map(s => s.label),
            datasets: [{
                data: slices.map(s => s.weight),
                backgroundColor: colors,
                borderColor: '#0a0e14',
                borderWidth: 1.5,
                hoverOffset: 8,
            }],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: '62%',
            plugins: {
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        label: (ctx) => {
                            const sl = slices[ctx.dataIndex];
                            const pct = totalWeight > 0 ? ((sl.weight / totalWeight) * 100).toFixed(2) : sl.weight.toFixed(2);
                            const star = (!sl.isOther && savedSet.has(sl.label)) ? ' ★' : '';
                            return ` ${sl.label}${star}: ${sl.weight.toFixed(3)}% (${pct}% share)`;
                        },
                    },
                },
            },
            onHover: (_evt, elements) => {
                canvas.style.cursor = elements.length ? 'pointer' : 'default';
                if (!idxDoughnutCenter) return;
                if (elements.length) {
                    const sl = slices[elements[0].index];
                    const star = (!sl.isOther && savedSet.has(sl.label)) ? ' ★' : '';
                    idxDoughnutCenter.innerHTML = `<div class="idx-center-sym">${escapeHTML(sl.label)}${star}</div><div class="idx-center-val">${sl.weight.toFixed(3)}%</div><div class="idx-center-sub">${sl.isOther ? 'Click to reset filter' : 'Click to filter table'}</div>`;
                } else {
                    idxDoughnutCenter.innerHTML = defaultCenterHtml;
                }
            },
            onClick: (_evt, elements) => {
                if (!elements.length || !idxSearchInput) return;
                const sl = slices[elements[0].index];
                if (sl.isOther || idxSearchInput.value.trim().toUpperCase() === sl.label) {
                    idxSearchInput.value = '';
                } else {
                    idxSearchInput.value = sl.label;
                }
                renderIndexConstituents();
            },
        },
    });

    if (idxChartLegend) {
        idxChartLegend.innerHTML = slices.map((sl, i) => {
            const star = (!sl.isOther && savedSet.has(sl.label)) ? '<span class="news-watch-star">★</span>' : '';
            return `<button type="button" class="idx-legend-item" data-legend-sym="${escapeHTML(sl.isOther ? '' : sl.label)}" title="Click to filter table">
                <span class="idx-legend-dot" style="background:${colors[i]};"></span>
                <span class="idx-legend-label">${escapeHTML(sl.label)} ${star}</span>
                <span class="idx-legend-val">${sl.weight.toFixed(2)}%</span>
            </button>`;
        }).join('');
        idxChartLegend.querySelectorAll('.idx-legend-item').forEach(btn => {
            btn.addEventListener('click', () => {
                if (!idxSearchInput) return;
                const sym = btn.dataset.legendSym;
                idxSearchInput.value = (!sym || idxSearchInput.value.trim().toUpperCase() === sym) ? '' : sym;
                renderIndexConstituents();
            });
        });
    }
}

document.querySelectorAll('[data-idx-top]').forEach(btn => {
    btn.addEventListener('click', () => {
        idxState.chartTopN = Number(btn.dataset.idxTop);
        document.querySelectorAll('[data-idx-top]').forEach(b => b.classList.toggle('active', b === btn));
        renderIndexDoughnut();
    });
});

async function loadIndexExplorer(indexName, forceRefresh = false) {
    if (!idxTableBody) return;
    const idx = (indexName || 'IBOV').toUpperCase();
    idxState.index = idx;
    idxState.selected.clear();
    if (idxSelectAll) idxSelectAll.checked = false;
    if (idxFeedback) idxFeedback.textContent = '';
    if (idxMetaPill) idxMetaPill.textContent = `Loading ${idx}...`;
    idxTableBody.innerHTML = `<tr><td colspan="5" style="text-align:center; color:var(--text-secondary);">Fetching ${escapeHTML(idx)} composition...</td></tr>`;

    try {
        const url = `${API_BASE}/indices/${encodeURIComponent(idx)}${forceRefresh ? '?refresh=true' : ''}`;
        const resp = await fetch(url);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();

        idxState.targetTab = data.target_tab || (idx === 'IFIX' ? 'br-fiis' : 'br-stocks');
        idxState.constituents = data.constituents || [];
        state.currentExplorerIndex = {
            index: idxState.index,
            market: idxState.market,
            targetTab: idxState.targetTab,
            constituents: idxState.constituents,
        };
        callbacks.notifyChatContextChanged();

        const tabLabel = _labelForTargetTab(idxState.targetTab);
        const capNote = (data.market === 'US' && data.count > 100) ? `Top 100 of ${idx}` : idx;
        if (idxLoadTabBtn) idxLoadTabBtn.textContent = `▶ Load ${capNote} in ${tabLabel}`;
        if (idxAddAllBtn) idxAddAllBtn.textContent = `＋ Add all to my ${tabLabel} list`;
        const dtStr = data.last_updated ? String(data.last_updated).replace('T', ' ').slice(0, 16) : '';
        if (idxMetaPill) idxMetaPill.textContent = `${data.count} constituents${dtStr ? ` · updated ${dtStr}` : ''}`;

        renderIndexConstituents();
    } catch (err) {
        if (idxMetaPill) idxMetaPill.textContent = 'Error';
        idxTableBody.innerHTML = `<tr><td colspan="5" class="bad-metric" style="text-align:center;">${escapeHTML(err.message)}</td></tr>`;
    }
}

if (idxRefreshBtn) {
    idxRefreshBtn.addEventListener('click', () => loadIndexExplorer(dom.indexSelect ? dom.indexSelect.value : idxState.index, true));
}
if (idxSearchInput) {
    idxSearchInput.addEventListener('input', () => renderIndexConstituents());
}
if (idxSelectAll) {
    idxSelectAll.addEventListener('change', () => {
        idxTableBody.querySelectorAll('.idx-row-cb').forEach(cb => {
            cb.checked = idxSelectAll.checked;
            if (cb.checked) idxState.selected.add(cb.dataset.ticker);
            else idxState.selected.delete(cb.dataset.ticker);
        });
        updateIdxActionButtons();
    });
}
document.querySelectorAll('[data-idx-sort]').forEach(th => {
    th.addEventListener('click', () => {
        const col = th.dataset.idxSort;
        if (idxState.sortCol === col) idxState.sortAsc = !idxState.sortAsc;
        else { idxState.sortCol = col; idxState.sortAsc = col === 'ticker'; }
        document.querySelectorAll('[data-idx-sort] .idx-sort-ind').forEach(s => { s.textContent = ''; });
        const ind = th.querySelector('.idx-sort-ind');
        if (ind) ind.textContent = idxState.sortAsc ? '▲' : '▼';
        renderIndexConstituents();
    });
});
if (idxLoadTabBtn) {
    idxLoadTabBtn.addEventListener('click', () => {
        const target = idxState.targetTab || 'br-stocks';
        state.tempIndexOverride[target] = idxState.index;
        dom.navItems.forEach(n => n.classList.toggle('active', n.dataset.tab === target));
        state.currentTab = target;
        callbacks.loadTabData(target);
    });
}
if (idxAddSelectedBtn) {
    idxAddSelectedBtn.addEventListener('click', () => {
        if (idxState.selected.size === 0) return;
        const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
        const tabLabel = _labelForTargetTab(idxState.targetTab);
        const added = _appendToSettingsList(cfgKey, Array.from(idxState.selected));
        if (idxFeedback) idxFeedback.textContent = added > 0 ? `Added ${added} new ticker(s) to ${tabLabel}` : `All selected tickers are already in ${tabLabel}`;
        idxState.selected.clear();
        if (idxSelectAll) idxSelectAll.checked = false;
        renderIndexConstituents();
    });
}
if (idxAddAllBtn) {
    idxAddAllBtn.addEventListener('click', () => {
        if (!idxState.constituents.length) return;
        const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
        const tabLabel = _labelForTargetTab(idxState.targetTab);
        const added = _appendToSettingsList(cfgKey, idxState.constituents.map(c => c.ticker));
        if (idxFeedback) idxFeedback.textContent = added > 0 ? `Added ${added} new ticker(s) to ${tabLabel}` : `All ${idxState.index} tickers are already in ${tabLabel}`;
        renderIndexConstituents();
    });
}

    callbacks.loadIndexExplorer = loadIndexExplorer;
}
