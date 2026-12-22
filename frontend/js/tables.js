/**
 * Table rendering, sorting, column-level filtering, and drag-and-reorder columns.
 */
import { NEWS_PAGE_SIZE, TAB_CONFIG, callbacks, dom, state } from './state.js';
import { debounce, escapeHTML, safeUrl } from './utils.js';

export function getExternalLinksHTML(ticker) {
    const cleanTicker = ticker.replace('.SA', '');
    const isBR = state.currentTab === 'br-stocks' || state.currentTab === 'br-fiis';
    const isUSReit = state.currentTab === 'us-reits';
    const isUSStock = state.currentTab === 'us-stocks';

    // Resolve asset type paths per tab
    let assetTypeSI, assetTypeI10;
    if (state.currentTab === 'br-fiis') { assetTypeSI = 'fundos-imobiliarios'; assetTypeI10 = 'fiis'; }
    else if (isUSReit)            { assetTypeSI = 'reits';               assetTypeI10 = 'reits'; }
    else if (isUSStock)           { assetTypeSI = 'acoes/eua';           assetTypeI10 = 'stocks'; }
    else                          { assetTypeSI = 'acoes';               assetTypeI10 = 'acoes'; }

    // SVG icons
    const siIcon = `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20V10"/><path d="M18 20V4"/><path d="M6 20v-4"/></svg>`;
    const i10Icon = `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>`;
    const tvIcon = `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/></svg>`;

    let links = '';
    if (isBR || isUSReit || isUSStock) {
        links += `<a href="https://statusinvest.com.br/${assetTypeSI}/${cleanTicker.toLowerCase()}" target="_blank" rel="noopener" class="ext-link ext-link-si" title="StatusInvest">${siIcon}</a>`;
        links += `<a href="https://investidor10.com.br/${assetTypeI10}/${cleanTicker.toLowerCase()}/" target="_blank" rel="noopener" class="ext-link ext-link-i10" title="Investidor10">${i10Icon}</a>`;
    }
    const tvExchange = isBR ? `BMFBOVESPA-${cleanTicker}` : cleanTicker;
    links += `<a href="https://www.tradingview.com/symbols/${tvExchange}/forecast/" target="_blank" rel="noopener" class="ext-link ext-link-tv" title="TradingView Forecast">${tvIcon}</a>`;
    links += `<button type="button" class="ext-link ext-link-val" data-val-ticker="${escapeHTML(ticker)}" title="Intrinsic Valuation (DCF / Justified P/B / DDM)">📐</button>`;
    links += `<button type="button" class="ext-link ext-link-chat" data-chat-ticker="${escapeHTML(ticker)}" title="Ask AI Analyst about ${escapeHTML(ticker)}">💬</button>`;
    return `<td class="links-cell">${links}</td>`;
}



export function getFilteredData() {
    const globalTerm = dom.searchInput.value.trim().toLowerCase();
    
    return state.currentData.filter(item => {
        // 0. News Type, Watchlist & Materiality Filters
        if (TAB_CONFIG[state.currentTab].type === 'news') {
            if (state.newsWatchOnly && !item.in_watchlist) return false;
            const cat = item.category || 'other';
            if (!state.activeNewsCategories.has(cat)) return false;
            if (state.selectedNewsTypes.size > 0) {
                const itemType = (item.parsedType || '').toLowerCase();
                const matched = Array.from(state.selectedNewsTypes).some(t => itemType.includes(t.toLowerCase()));
                if (!matched) return false;
            }
        }

        // 0b. Hide Mortgage REITs (mREITs) toggle for US REITs
        if (state.currentTab === 'us-reits' && state.hideMreits) {
            const seg = (item.segmento || item.industry || '').toLowerCase();
            if (seg.includes('mortgage')) return false;
        }

        // 1. Global Search Filter
        if (globalTerm) {
            let searchStr = '';
            if (TAB_CONFIG[state.currentTab].type === 'news') {
                searchStr = `${item.parsedDate} ${item.parsedTime} ${item.parsedAsset} ${item.parsedHeadline} ${item.parsedType}`.toLowerCase();
            } else {
                searchStr = Object.values(item).join(' ').toLowerCase();
            }
            if (!searchStr.includes(globalTerm)) {
                return false;
            }
        }

        // 2. Column-specific Header Filters
        for (const [col, filterVal] of Object.entries(state.activeFilters)) {
            if (!filterVal || filterVal.trim() === '') continue;

            const term = filterVal.trim();
            const termLower = term.toLowerCase();
            
            if (col === 'ticker') {
                const name = (item.name || '').toLowerCase();
                const ticker = (item.ticker || '').toLowerCase();
                if (!ticker.includes(termLower) && !name.includes(termLower)) {
                    return false;
                }
                continue;
            }

            const val = item[col];
            if (val === null || val === undefined) {
                return false;
            }

            // Numeric comparison
            const numVal = parseFloat(val);
            if (!isNaN(numVal)) {
                const firstChar = term[0];
                if (firstChar === '>' || firstChar === '<' || firstChar === '=') {
                    let op = '';
                    let targetStr = term;
                    if (term.startsWith('>=') || term.startsWith('<=')) {
                        op = term.substring(0, 2);
                        targetStr = term.substring(2);
                    } else {
                        op = term.substring(0, 1);
                        targetStr = term.substring(1);
                    }

                    const targetNum = parseFloat(targetStr);
                    if (!isNaN(targetNum)) {
                        if (op === '>') { if (numVal <= targetNum) return false; }
                        else if (op === '<') { if (numVal >= targetNum) return false; }
                        else if (op === '>=') { if (numVal < targetNum) return false; }
                        else if (op === '<=') { if (numVal > targetNum) return false; }
                        else if (op === '=') { if (numVal !== targetNum) return false; }
                        continue;
                    }
                }
            }

            // Default string matching
            const valStr = String(val).toLowerCase();
            if (!valStr.includes(termLower)) {
                return false;
            }
        }

        return true;
    });
}

function attachFilterListeners() {
    const filterInputs = document.querySelectorAll('.header-filter-input');
    filterInputs.forEach(input => {
        input.addEventListener('input', debounce((e) => {
            const col = input.dataset.col;
            state.activeFilters[col] = input.value;
            renderTableBody(getFilteredData(), TAB_CONFIG[state.currentTab].type);
        }, 300));
        input.addEventListener('click', (e) => e.stopPropagation());
        input.addEventListener('mousedown', (e) => e.stopPropagation());
    });
}

export function renderTableHeaders(type) {
    const getIcon = (col) => {
        if (state.currentSort.column !== col) return '';
        return state.currentSort.asc ? ' <span class="sort-icon">▲</span>' : ' <span class="sort-icon">▼</span>';
    };

    const getFilterInput = (col) => {
        const val = state.activeFilters[col] || '';
        return `<input type="text" class="header-filter-input" data-col="${col}" value="${escapeHTML(val)}" placeholder="Filter..">`;
    };

    if (type === 'stock') {
        dom.tableHeaderRow.innerHTML = `
            <th data-sort="final_rank">Rank${getIcon('final_rank')}</th>
            <th data-sort="ticker">Ticker / Name${getIcon('ticker')}</th>
            <th data-sort="price">Price${getIcon('price')}</th>
            <th data-sort="peg">PEG${getIcon('peg')}</th>
            <th data-sort="p_fcf">P/FCF${getIcon('p_fcf')}</th>
            <th data-sort="pe">P/E${getIcon('pe')}</th>
            <th data-sort="p_a">P/A${getIcon('p_a')}</th>
            <th data-sort="eps">EPS${getIcon('eps')}</th>
            <th data-sort="earnings_yield" title="Earnings Yield (EPS / Price)">E/P (%)${getIcon('earnings_yield')}</th>
            <th data-sort="debt_ebit" title="Net Debt / EBITDA">Net Debt/EBITDA${getIcon('debt_ebit')}</th>
            <th data-sort="roic">ROIC${getIcon('roic')}</th>
            <th data-sort="roe">ROE${getIcon('roe')}</th>
            <th data-sort="net_margin">Net Mrg${getIcon('net_margin')}</th>
            <th data-sort="dividend_yield">Div. Yield${getIcon('dividend_yield')}</th>
            <th data-sort="magic_rank" title="Joel Greenblatt's Magic Formula. Laranja = variante financeira (E/P + ROE)">Magic${getIcon('magic_rank')}</th>
            <th>Links</th>
        `;

        dom.tableFilterRow.innerHTML = `
            <th>${getFilterInput('final_rank')}</th>
            <th>${getFilterInput('ticker')}</th>
            <th>${getFilterInput('price')}</th>
            <th>${getFilterInput('peg')}</th>
            <th>${getFilterInput('p_fcf')}</th>
            <th>${getFilterInput('pe')}</th>
            <th>${getFilterInput('p_a')}</th>
            <th>${getFilterInput('eps')}</th>
            <th>${getFilterInput('earnings_yield')}</th>
            <th>${getFilterInput('debt_ebit')}</th>
            <th>${getFilterInput('roic')}</th>
            <th>${getFilterInput('roe')}</th>
            <th>${getFilterInput('net_margin')}</th>
            <th>${getFilterInput('dividend_yield')}</th>
            <th>${getFilterInput('magic_rank')}</th>
            <th></th>
        `;
    } else if (type === 'reit') {
        if (state.currentTab === 'br-fiis') {
            dom.tableHeaderRow.innerHTML = `
                <th data-sort="final_rank">Rank${getIcon('final_rank')}</th>
                <th data-sort="ticker">Ticker / Name${getIcon('ticker')}</th>
                <th data-sort="price">Price${getIcon('price')}</th>
                <th data-sort="ceiling_price">Ceiling Price${getIcon('ceiling_price')}</th>
                <th data-sort="dividend_yield">Div. Yield${getIcon('dividend_yield')}</th>
                <th data-sort="ffo_yield">FFO Yield${getIcon('ffo_yield')}</th>
                <th data-sort="p_vpa">P/VP${getIcon('p_vpa')}</th>
                <th data-sort="dy_cagr">Div. CAGR(3y)${getIcon('dy_cagr')}</th>
                <th data-sort="min_52w">Min 52W${getIcon('min_52w')}</th>
                <th data-sort="max_52w">Max 52W${getIcon('max_52w')}</th>
                <th data-sort="val_12m">Val.(12M)${getIcon('val_12m')}</th>
                <th data-sort="vp_cota">VP/Cota${getIcon('vp_cota')}</th>
                <th data-sort="liquidez">Liquidez${getIcon('liquidez')}</th>
                <th data-sort="vacancia">Vacância${getIcon('vacancia')}</th>
                <th data-sort="sharpe_ratio">Sharpe Ratio${getIcon('sharpe_ratio')}</th>
                <th>Links</th>
            `;

            dom.tableFilterRow.innerHTML = `
                <th>${getFilterInput('final_rank')}</th>
                <th>${getFilterInput('ticker')}</th>
                <th>${getFilterInput('price')}</th>
                <th>${getFilterInput('ceiling_price')}</th>
                <th>${getFilterInput('dividend_yield')}</th>
                <th>${getFilterInput('ffo_yield')}</th>
                <th>${getFilterInput('p_vpa')}</th>
                <th>${getFilterInput('dy_cagr')}</th>
                <th>${getFilterInput('min_52w')}</th>
                <th>${getFilterInput('max_52w')}</th>
                <th>${getFilterInput('val_12m')}</th>
                <th>${getFilterInput('vp_cota')}</th>
                <th>${getFilterInput('liquidez')}</th>
                <th>${getFilterInput('vacancia')}</th>
                <th>${getFilterInput('sharpe_ratio')}</th>
                <th></th>
            `;
        } else {
            dom.tableHeaderRow.innerHTML = `
                <th data-sort="final_rank">Rank${getIcon('final_rank')}</th>
                <th data-sort="ticker">Ticker / Name${getIcon('ticker')}</th>
                <th data-sort="price">Price${getIcon('price')}</th>
                <th data-sort="dividend_yield">Div. Yield${getIcon('dividend_yield')}</th>
                <th data-sort="p_ffo">P/FFO${getIcon('p_ffo')}</th>
                <th data-sort="ffo_yield">FFO Yield${getIcon('ffo_yield')}</th>
                <th data-sort="ffo_payout">FFO Payout${getIcon('ffo_payout')}</th>
                <th data-sort="p_fcf">P/FCF${getIcon('p_fcf')}</th>
                <th data-sort="p_vpa">P/VPA${getIcon('p_vpa')}</th>
                <th data-sort="p_a">P/A${getIcon('p_a')}</th>
                <th data-sort="dy_cagr">Div. CAGR(3y)${getIcon('dy_cagr')}</th>
                <th data-sort="debt_ebit">Net Debt/EBITDA${getIcon('debt_ebit')}</th>
                <th data-sort="roe">ROE${getIcon('roe')}</th>
                <th data-sort="val_12m">Val.(12M)${getIcon('val_12m')}</th>
                <th>Links</th>
            `;

            dom.tableFilterRow.innerHTML = `
                <th>${getFilterInput('final_rank')}</th>
                <th>${getFilterInput('ticker')}</th>
                <th>${getFilterInput('price')}</th>
                <th>${getFilterInput('dividend_yield')}</th>
                <th>${getFilterInput('p_ffo')}</th>
                <th>${getFilterInput('ffo_yield')}</th>
                <th>${getFilterInput('ffo_payout')}</th>
                <th>${getFilterInput('p_fcf')}</th>
                <th>${getFilterInput('p_vpa')}</th>
                <th>${getFilterInput('p_a')}</th>
                <th>${getFilterInput('dy_cagr')}</th>
                <th>${getFilterInput('debt_ebit')}</th>
                <th>${getFilterInput('roe')}</th>
                <th>${getFilterInput('val_12m')}</th>
                <th></th>
            `;
        }
    } else if (type === 'news') {
        dom.tableHeaderRow.innerHTML = `
            <th data-sort="parsedDate">Date${getIcon('parsedDate')}</th>
            <th data-sort="parsedTime">Time${getIcon('parsedTime')}</th>
            <th data-sort="parsedAsset">Asset${getIcon('parsedAsset')}</th>
            <th data-sort="parsedContext">Context${getIcon('parsedContext')}</th>
            <th data-sort="reactionPct">Reaction${getIcon('reactionPct')}</th>
            <th data-sort="parsedHeadline">Headline${getIcon('parsedHeadline')}</th>
            <th data-sort="parsedType">Type${getIcon('parsedType')}</th>
        `;

        dom.tableFilterRow.innerHTML = `
            <th>${getFilterInput('parsedDate')}</th>
            <th>${getFilterInput('parsedTime')}</th>
            <th>${getFilterInput('parsedAsset')}</th>
            <th>${getFilterInput('parsedContext')}</th>
            <th>${getFilterInput('reactionPct')}</th>
            <th>${getFilterInput('parsedHeadline')}</th>
            <th>${getFilterInput('parsedType')}</th>
        `;
    } else {
        dom.tableHeaderRow.innerHTML = '';
        dom.tableFilterRow.innerHTML = '';
    }
    applyColumnOrder();
    attachSortListeners();
    attachFilterListeners();
    attachColumnDragListeners();
}

// --- Column drag & reorder (persisted per tab in localStorage) ---

const colOrderStorageKey = () => `col_order_${state.currentTab}`;

function getSavedColOrder() {
    try { return JSON.parse(localStorage.getItem(colOrderStorageKey())) || null; }
    catch { return null; }
}

function getColumnPermutation() {
    const saved = getSavedColOrder();
    if (!saved || state.originalColKeys.length === 0) return null;
    const ordered = saved.filter(k => state.originalColKeys.includes(k));
    state.originalColKeys.forEach(k => { if (!ordered.includes(k)) ordered.push(k); });
    return ordered.map(k => state.originalColKeys.indexOf(k));
}

function permuteRow(row, perm) {
    const cells = Array.from(row.children);
    // Skip colspan rows (loading / no data / error messages)
    if (cells.length !== perm.length) return;
    row.append(...perm.map(i => cells[i]));
}

// Called right after headers are rebuilt in their original (hard-coded) order.
function applyColumnOrder() {
    const ths = Array.from(dom.tableHeaderRow.children);
    state.originalColKeys = ths.map((th, i) => th.dataset.sort || th.textContent.trim() || `col_${i}`);
    ths.forEach((th, i) => { th.dataset.colKey = state.originalColKeys[i]; });
    const perm = getColumnPermutation();
    if (!perm) return;
    permuteRow(dom.tableHeaderRow, perm);
    permuteRow(dom.tableFilterRow, perm);
}

// Called right after body rows are rebuilt in their original order.
function applyColumnOrderToBody() {
    const perm = getColumnPermutation();
    if (!perm) return;
    dom.tableBody.querySelectorAll('tr').forEach(tr => permuteRow(tr, perm));
}

function attachColumnDragListeners() {
    let draggedKey = null;
    const ths = Array.from(dom.tableHeaderRow.children);
    ths.forEach(th => {
        th.draggable = true;
        th.title = th.title ? `${th.title} — drag to reorder` : 'Drag to reorder';
        th.addEventListener('dragstart', (e) => {
            draggedKey = th.dataset.colKey;
            th.classList.add('col-dragging');
            e.dataTransfer.effectAllowed = 'move';
            e.dataTransfer.setData('text/plain', draggedKey);
        });
        th.addEventListener('dragend', () => {
            th.classList.remove('col-dragging');
            ths.forEach(h => h.classList.remove('col-drop-before', 'col-drop-after'));
        });
        th.addEventListener('dragover', (e) => {
            if (!draggedKey || th.dataset.colKey === draggedKey) return;
            e.preventDefault();
            const rect = th.getBoundingClientRect();
            const after = e.clientX > rect.left + rect.width / 2;
            th.classList.toggle('col-drop-after', after);
            th.classList.toggle('col-drop-before', !after);
        });
        th.addEventListener('dragleave', () => th.classList.remove('col-drop-before', 'col-drop-after'));
        th.addEventListener('drop', (e) => {
            e.preventDefault();
            const targetKey = th.dataset.colKey;
            const after = th.classList.contains('col-drop-after');
            if (!draggedKey || targetKey === draggedKey) return;
            const order = Array.from(dom.tableHeaderRow.children).map(h => h.dataset.colKey).filter(k => k !== draggedKey);
            order.splice(order.indexOf(targetKey) + (after ? 1 : 0), 0, draggedKey);
            localStorage.setItem(colOrderStorageKey(), JSON.stringify(order));
            draggedKey = null;
            const type = TAB_CONFIG[state.currentTab].type;
            renderTableHeaders(type);
            renderTableBody(getFilteredData(), type);
        });
        // Double-click a header to restore the default column order for this tab
        th.addEventListener('dblclick', () => {
            localStorage.removeItem(colOrderStorageKey());
            const type = TAB_CONFIG[state.currentTab].type;
            renderTableHeaders(type);
            renderTableBody(getFilteredData(), type);
        });
    });
}

let _sortClickTimer = null;

function attachSortListeners() {
    const headers = document.querySelectorAll('th[data-sort]');
    headers.forEach(th => {
        th.style.cursor = 'pointer';
        th.addEventListener('click', () => {
            if (_sortClickTimer) clearTimeout(_sortClickTimer);
            const column = th.dataset.sort;
            _sortClickTimer = setTimeout(() => {
                _sortClickTimer = null;
                if (state.currentSort.column === column) {
                    state.currentSort.asc = !state.currentSort.asc;
                } else {
                    state.currentSort.column = column;
                    state.currentSort.asc = true;
                }
                sortData();
                renderTableHeaders(TAB_CONFIG[state.currentTab].type);
                renderTableBody(getFilteredData(), TAB_CONFIG[state.currentTab].type);
            }, 220);
        });
        th.addEventListener('dblclick', () => {
            if (_sortClickTimer) {
                clearTimeout(_sortClickTimer);
                _sortClickTimer = null;
            }
        });
    });
}

export function sortData() {
    if (!state.currentSort.column) return;
    state.currentData.sort((a, b) => {
        let valA = a[state.currentSort.column];
        let valB = b[state.currentSort.column];
        
        if (valA === null || valA === undefined) return state.currentSort.asc ? 1 : -1;
        if (valB === null || valB === undefined) return state.currentSort.asc ? -1 : 1;
        
        if (typeof valA === 'string') valA = valA.toLowerCase();
        if (typeof valB === 'string') valB = valB.toLowerCase();
        
        if (valA < valB) return state.currentSort.asc ? -1 : 1;
        if (valA > valB) return state.currentSort.asc ? 1 : -1;
        return 0;
    });
}

export function renderTableBody(data, type) {
    if (!data || data.length === 0) {
        let cols = 17;
        if (type === 'reit' && state.currentTab !== 'br-fiis') cols = 15;
        else if (type === 'news') cols = 7;
        dom.tableBody.innerHTML = `<tr><td colspan="${cols}" style="text-align:center; color: var(--text-secondary)">NO DATA FOUND_</td></tr>`;
        return;
    }

    const formatCurrency = (val) => {
        if (val == null) return '-';
        const isBr = state.currentTab === 'br-stocks' || state.currentTab === 'br-fiis';
        const loc = isBr ? 'pt-BR' : 'en-US';
        const cur = isBr ? 'BRL' : 'USD';
        return val.toLocaleString(loc, { style: 'currency', currency: cur });
    };
    const formatNumber = (val, dec=2) => val != null ? val.toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec }) : '-';
    const formatPercent = (val) => typeof val === 'number' ? `${val.toFixed(2)}%` : '-';
    const formatLarge = (val) => {
        if (val == null) return '-';
        if (val >= 1e9) return `$${(val / 1e9).toFixed(2)}B`;
        if (val >= 1e6) return `$${(val / 1e6).toFixed(2)}M`;
        return formatCurrency(val);
    };
    const formatLiquidity = (val) => {
        if (val == null) return '-';
        const isBr = state.currentTab === 'br-stocks' || state.currentTab === 'br-fiis';
        if (isBr) {
            return val.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL', maximumFractionDigits: 0 });
        }
        return formatLarge(val);
    };

    const NEWS_CAT_BADGE = {
        material: { icon: '🔴', label: 'Material', cls: 'cat-material' },
        insider: { icon: '🟢', label: 'Insider', cls: 'cat-insider' },
        proventos: { icon: '🟡', label: 'Proventos', cls: 'cat-proventos' },
        routine: { icon: '⚪', label: 'Routine', cls: 'cat-routine' },
        other: { icon: '•', label: 'Other', cls: 'cat-other' },
    };

    const renderSlice = (type === 'news' && !state.newsShowAll && data.length > NEWS_PAGE_SIZE)
        ? data.slice(0, NEWS_PAGE_SIZE)
        : data;

    const rows = renderSlice.map(item => {
        if (type === 'news') {
            const catInfo = NEWS_CAT_BADGE[item.category] || NEWS_CAT_BADGE.other;
            const watchStar = item.in_watchlist ? '<span class="news-watch-star" title="In your watchlist / active index">★</span> ' : '';
            const instTag = (item.instrument && item.instrument !== 'stock')
                ? ` <span class="news-inst-tag">${escapeHTML(item.instrument.replace('_', '/').toUpperCase())}</span>`
                : '';
            const corrTag = item.is_correction ? ' <span class="news-inst-tag" title="Corrected filing">(C)</span>' : '';
            const targetTab = (item.market === 'US' || state.currentNewsMarket === 'US')
                ? 'us-stocks'
                : ((item.instrument === 'fii' || (item.metrics && item.metrics.ticker && item.metrics.ticker.includes('11')))
                    ? 'br-fiis' : 'br-stocks');
            const assetText = escapeHTML(item.parsedAsset || '-');
            const assetHtml = (item.parsedAsset && item.parsedAsset !== '-')
                ? `<a href="#" class="news-asset-link" data-asset="${assetText}" data-target-tab="${targetTab}" title="Open ${assetText} in ${targetTab}">${assetText}</a>`
                : '-';

            let reactionHtml = '-';
            let reactionClass = '';
            if (item.reactionPct != null) {
                const sign = item.reactionPct > 0 ? '+' : '';
                reactionClass = item.reactionPct > 0 ? 'good-metric' : (item.reactionPct < 0 ? 'bad-metric' : '');
                const liveBadge = item.reaction && item.reaction.is_live ? ' <span class="news-live-tag">LIVE</span>' : '';
                const rTip = item.reaction && item.reaction.ticker ? ` title="Raw price move for ${escapeHTML(item.reaction.ticker)}"` : '';
                reactionHtml = `<span${rTip}>${sign}${item.reactionPct.toFixed(2)}%</span>${liveBadge}`;
            }

            const ctxTip = item.contextTooltip ? ` title="${escapeHTML(item.contextTooltip)}"` : '';
            let proventoBadge = '';
            if (item.provento && item.provento.value_net != null) {
                const p = item.provento;
                const fmtD = (iso) => iso ? iso.split('-').reverse().slice(0, 2).join('/') : '-';
                const yld = p.yield_pct != null ? ` · ${Number(p.yield_pct).toFixed(2)}%` : '';
                const netTag = p.kind === 'JCP' ? ' líq' : '';
                proventoBadge = `<div class="news-provento-badge">💰 R$ ${Number(p.value_net).toFixed(4).replace(/0+$/, '').replace(/\.$/, '')}${netTag} · com ${fmtD(p.data_com)} · pag ${fmtD(p.pay_date)}${yld}</div>`;
            }
            let insiderBadge = '';
            if (item.insider && (item.insider.action === 'BUY' || item.insider.action === 'LARGE_SELL')) {
                const ins = item.insider;
                const valStr = ins.value_usd != null ? ` $${Number(ins.value_usd).toLocaleString('en-US', { maximumFractionDigits: 0 })}` : '';
                const roleStr = ins.insider_role ? ` · ${escapeHTML(ins.insider_role)}` : '';
                const isBuy = ins.action === 'BUY';
                insiderBadge = `<div class="${isBuy ? 'news-insider-buy-badge' : 'news-insider-sell-badge'}">${isBuy ? '🟢 OPEN-MARKET BUY' : '🟠 LARGE SELL'}${valStr}${roleStr} (${escapeHTML(ins.insider_name || '')})</div>`;
            }
            return `<tr class="${item.in_watchlist ? 'news-watch' : ''}">
                <td style="white-space:nowrap">${item.parsedDate || '-'}</td>
                <td style="white-space:nowrap">${item.parsedTime || '-'}</td>
                <td style="white-space:nowrap; color:var(--text-secondary)">${watchStar}${assetHtml}${instTag}</td>
                <td class="news-context-cell" style="white-space:nowrap"${ctxTip}>${escapeHTML(item.parsedContext || '-')}</td>
                <td class="${reactionClass}" style="white-space:nowrap">${reactionHtml}</td>
                <td><a href="${safeUrl(item.link)}" target="_blank" rel="noopener noreferrer" style="color:var(--text-primary); text-decoration:underline;">${escapeHTML(item.parsedHeadline || '-')}</a>${corrTag}${proventoBadge}${insiderBadge}</td>
                <td style="white-space:nowrap"><span class="news-cat-chip ${catInfo.cls}">${catInfo.icon} ${catInfo.label}</span> <span style="color:var(--accent)">${escapeHTML(item.parsedType || '-')}</span></td>
            </tr>`;
        }

        // Normal stock/reit parsing
        let nameSub = escapeHTML(item.name ? item.name : 'Unknown');
        if (state.currentTab === 'br-fiis' && item.segmento) {
            nameSub += ` • ${escapeHTML(item.segmento)}`;
        } else if (state.currentTab === 'us-reits') {
            const seg = item.segmento || '';
            if (seg) {
                nameSub += ` • ${escapeHTML(seg)}`;
            }
            const segLower = (seg || item.industry || '').toLowerCase();
            if (segLower.includes('mortgage')) {
                nameSub += ` <span class="mreit-tag" title="Mortgage REIT (mREIT) — debt/interest-rate sensitive">mREIT</span>`;
            }
        }
        let rowHTML = "";

        if (type === 'stock') {
            const fcfClass = (item.p_fcf > 0 && item.p_fcf <= 15) ? 'good-metric' : ((item.p_fcf < 0 || item.p_fcf > 30) ? 'bad-metric' : '');
            const peClass = (item.pe > 0 && item.pe <= 15) ? 'good-metric' : ((item.pe < 0 || item.pe > 25) ? 'bad-metric' : '');
            const pegClass = (item.peg > 0 && item.peg <= 1) ? 'good-metric' : ((item.peg < 0 || item.peg > 2) ? 'bad-metric' : '');
            const dyClass = (item.dividend_yield > 5) ? 'good-metric' : '';
            const debtEbitClass = item.debt_ebit < 3 && item.debt_ebit !== null ? 'good-metric' : (item.debt_ebit > 5 ? 'bad-metric' : '');
            const roicClass = item.roic > 10 ? 'good-metric' : '';
            const roeClass = item.roe > 15 ? 'good-metric' : '';
            const marginClass = item.net_margin > 10 ? 'good-metric' : '';

            let rankIcon = '';
            let rankClass = '';
            if (item.final_rank === 1) { rankIcon = '🏆'; rankClass = 'rank-1'; }
            else if (item.final_rank === 2) { rankIcon = '🏅'; rankClass = 'rank-2'; }
            else if (item.final_rank === 3) { rankIcon = '🥉'; rankClass = 'rank-3'; }
            else if (item.final_rank === 4) { rankIcon = '🎖️'; rankClass = 'rank-4'; }
            else if (item.final_rank === 5) { rankIcon = '🌟'; rankClass = 'rank-5'; }

            const isFinMagic = item.magic_variant === 'financial';
            const magicClass = isFinMagic ? 'magic-financial' : '';
            const magicDisplay = item.magic_rank != null ? `#${item.magic_rank}` : '-';
            const magicTooltip = item.magic_rank != null 
                ? (isFinMagic 
                    ? `Magic Rank: #${item.magic_rank} (Variante financeira: E/P + ROE)`
                    : `Magic Rank: #${item.magic_rank}`)
                : '';

            let pegDisplay = '-';
            let pegTooltip = '';
            if (item.peg != null) {
                const sourceTag = item.peg_source === 'yahoo' ? `<span style="font-size:0.75rem; vertical-align:super; opacity:0.8; margin-left:1px;" title="Source: Yahoo analyst forward estimates">ʸ</span>` : '';
                pegDisplay = `${formatNumber(item.peg)}${sourceTag}`;
                if (item.peg_source === 'computed') {
                    pegTooltip = `PEG: ${formatNumber(item.peg)} = P/E (${formatNumber(item.pe)}) ÷ EPS CAGR (${formatPercent(item.eps_cagr)})\nSource: In-house calculation (annual financials)`;
                } else if (item.peg_source === 'yahoo') {
                    pegTooltip = `PEG: ${formatNumber(item.peg)}\nSource: Yahoo Finance (analyst forward estimates)`;
                } else {
                    pegTooltip = `PEG: ${formatNumber(item.peg)}`;
                }
            } else {
                if (item.peg_reason === 'non_positive_growth') {
                    pegTooltip = `PEG unavailable: Non-positive EPS growth (${item.eps_cagr != null ? formatPercent(item.eps_cagr) : '≤ 0%'})`;
                } else if (item.peg_reason === 'negative_or_missing_pe') {
                    pegTooltip = `PEG unavailable: Negative or missing P/E (${formatNumber(item.pe)})`;
                } else if (item.peg_reason === 'insufficient_history') {
                    pegTooltip = 'PEG unavailable: Insufficient annual EPS history (needs ≥ 2 years)';
                } else if (item.peg_reason === 'growth_near_zero' || item.peg_reason === 'growth_too_small') {
                    pegTooltip = 'PEG unavailable: EPS growth near zero';
                } else {
                    pegTooltip = 'PEG unavailable: Missing data';
                }
            }

            let fcfDisplay = item.p_fcf !== null && item.p_fcf !== undefined ? item.p_fcf.toFixed(2) : '-';
            let fcfTitle = '';
            if (item.fx_pair) {
                const fxTag = `<span style="font-size:0.75rem; vertical-align:super; opacity:0.85; margin-left:2px; font-weight:bold; color:var(--accent);" title="Convertido via câmbio: ${escapeHTML(item.fx_pair)} (taxa: ${item.fx_rate})">$</span>`;
                fcfDisplay = `${fcfDisplay}${fxTag}`;
                fcfTitle = `P/FCF normalizado via câmbio: ${item.fx_pair} (taxa: ${item.fx_rate})`;
            }

            const eyClass = (item.earnings_yield != null && item.earnings_yield >= 8) ? 'good-metric' : (item.earnings_yield != null && item.earnings_yield < 0 ? 'bad-metric' : '');

            rowHTML += `<tr class="${rankClass}">
                <td style="font-size: 1.1rem; text-align: center;">${item.final_rank || '-'} ${rankIcon}</td>
                <td class="ticker-cell">
                    ${item.ticker}
                    <span class="name-sub">${nameSub}</span>
                </td>
                <td>${formatCurrency(item.price)}</td>
                <td class="${pegClass}" title="${escapeHTML(pegTooltip)}">${pegDisplay}</td>
                <td class="${fcfClass}" ${fcfTitle ? `title="${escapeHTML(fcfTitle)}"` : ''}>${fcfDisplay}</td>
                <td class="${peClass}">${formatNumber(item.pe)}</td>
                <td class="${(item.p_a != null && item.p_a < 1) ? 'good-metric' : (item.p_a != null && item.p_a > 3 ? 'bad-metric' : '')}">${formatNumber(item.p_a)}</td>
                <td class="${(item.eps != null && item.eps > 0) ? 'good-metric' : (item.eps != null && item.eps < 0 ? 'bad-metric' : '')}">${formatNumber(item.eps)}</td>
                <td class="${eyClass}" title="Earnings Yield: EPS / Price">${formatPercent(item.earnings_yield)}</td>
                <td class="${debtEbitClass}">${formatNumber(item.debt_ebit)}</td>
                <td class="${roicClass}">${formatPercent(item.roic)}</td>
                <td class="${roeClass}">${formatPercent(item.roe)}</td>
                <td class="${marginClass}">${formatPercent(item.net_margin)}</td>
                <td class="${dyClass}">${formatPercent(item.dividend_yield)}</td>
                <td class="${magicClass}" style="text-align: center; font-weight: 600;" title="${escapeHTML(magicTooltip)}">${magicDisplay}</td>
                ${getExternalLinksHTML(item.ticker)}
            </tr>`;
        } else if (type === 'reit') {
            let rankIcon = '';
            let rankClass = '';
            if (item.final_rank === 1) { rankIcon = '🏆'; rankClass = 'rank-1'; }
            else if (item.final_rank === 2) { rankIcon = '🏅'; rankClass = 'rank-2'; }
            else if (item.final_rank === 3) { rankIcon = '🥉'; rankClass = 'rank-3'; }
            else if (item.final_rank === 4) { rankIcon = '🎖️'; rankClass = 'rank-4'; }
            else if (item.final_rank === 5) { rankIcon = '🌟'; rankClass = 'rank-5'; }

            rowHTML += `<tr class="${rankClass}">`;
            rowHTML += `<td style="font-size: 1.1rem; text-align: center;">${item.final_rank || '-'} ${rankIcon}</td>`;

            let priceStyle = '';
            if (state.currentTab === 'br-fiis' && item.ceiling_price && item.price < item.ceiling_price) {
                priceStyle = 'color: #00FF9F;';
            }

            rowHTML += `
            <td class="ticker-cell">
                ${item.ticker}
                <span class="name-sub">${nameSub}</span>
            </td>
            <td style="${priceStyle}">${formatCurrency(item.price)}</td>
            `;
            if (state.currentTab === 'br-fiis') {
                const isDyExceedingFfo = (item.dividend_yield != null && item.ffo_yield != null && item.ffo_yield > 0 && item.dividend_yield > (item.ffo_yield * 1.1));
                let dyClass = '';
                let dyTitle = '';
                if (isDyExceedingFfo) {
                    dyClass = 'warning-metric';
                    dyTitle = item.ffo_payout ? `Atenção: DY > FFO Yield (Payout: ${item.ffo_payout}%)` : 'Atenção: Dividend Yield maior que a geração de FFO';
                } else if (item.dividend_yield > 6) {
                    dyClass = 'good-metric';
                }

                const ffoClass = (item.ffo_yield != null && item.ffo_yield > 6) ? 'good-metric' : (item.ffo_yield != null && item.ffo_yield < 0 ? 'bad-metric' : '');
                const pVpaClass = (item.p_vpa < 1 && item.p_vpa > 0) ? 'good-metric' : (item.p_vpa > 1.2 ? 'bad-metric' : '');
                const colorVal12m = item.val_12m > 0 ? "good-metric" : (item.val_12m < 0 ? "bad-metric" : "");

                rowHTML += `
                    <td>${item.ceiling_price !== null && item.ceiling_price !== undefined ? formatCurrency(item.ceiling_price) : '-'}</td>
                    <td class="${dyClass}" ${dyTitle ? `title="${dyTitle}"` : ''}>${formatPercent(item.dividend_yield)}</td>
                    <td class="${ffoClass}">${formatPercent(item.ffo_yield)}</td>
                    <td class="${pVpaClass}">${formatNumber(item.p_vpa)}</td>
                    <td class="${item.dy_cagr > 0 ? 'good-metric' : (item.dy_cagr < 0 ? 'bad-metric' : '')}">${formatPercent(item.dy_cagr)}</td>
                    <td>${item.min_52w !== null && item.min_52w !== undefined ? formatCurrency(item.min_52w) : '-'}</td>
                    <td>${item.max_52w !== null && item.max_52w !== undefined ? formatCurrency(item.max_52w) : '-'}</td>
                    <td class="${colorVal12m}">${formatPercent(item.val_12m)}</td>
                    <td>${item.vp_cota !== null && item.vp_cota !== undefined ? formatCurrency(item.vp_cota) : '-'}</td>
                    <td>${formatLiquidity(item.liquidez)}</td>
                    <td>${item.vacancia !== null && item.vacancia !== undefined ? formatPercent(item.vacancia) : '-'}</td>
                    <td class="${item.sharpe_ratio !== null ? (item.sharpe_ratio > 0 ? 'good-metric' : 'bad-metric') : ''}">${item.sharpe_ratio !== null ? formatNumber(item.sharpe_ratio) : '-'}</td>
                    ${getExternalLinksHTML(item.ticker)}
                `;
            } else {
                const isYieldTrap = item.dividend_yield != null && item.dividend_yield > 14;
                const isUncoveredPayout = item.ffo_payout != null && item.ffo_payout > 100;
                let dyClass = '';
                let dyTitle = '';
                let dyDisplay = formatPercent(item.dividend_yield);
                if (isYieldTrap) {
                    dyClass = 'yield-trap-metric';
                    dyTitle = isUncoveredPayout
                        ? `Possible Yield Trap: DY > 14% and FFO Payout ${item.ffo_payout.toFixed(1)}% (> 100%)`
                        : 'Possible Yield Trap: DY > 14%';
                    dyDisplay = `${dyDisplay} ⚠`;
                } else if (item.dividend_yield != null && item.dividend_yield > 5) {
                    dyClass = 'good-metric';
                }

                const pFfoClass = (item.p_ffo != null && item.p_ffo > 0 && item.p_ffo <= 15)
                    ? 'good-metric'
                    : ((item.p_ffo != null && (item.p_ffo > 25 || item.p_ffo < 0)) ? 'bad-metric' : '');
                const ffoYieldClass = (item.ffo_yield != null && item.ffo_yield > 6)
                    ? 'good-metric'
                    : ((item.ffo_yield != null && item.ffo_yield < 0) ? 'bad-metric' : '');

                let payoutClass = '';
                let payoutTitle = '';
                let payoutDisplay = formatPercent(item.ffo_payout);
                if (isUncoveredPayout) {
                    payoutClass = 'yield-trap-metric';
                    payoutTitle = 'Uncovered dividend: FFO Payout > 100%';
                    payoutDisplay = `${payoutDisplay} ⚠`;
                } else if (item.ffo_payout != null && item.ffo_payout > 0 && item.ffo_payout <= 85) {
                    payoutClass = 'good-metric';
                }

                const pFcfClass = (item.p_fcf != null && item.p_fcf > 0 && item.p_fcf <= 15)
                    ? 'good-metric'
                    : ((item.p_fcf != null && (item.p_fcf > 25 || item.p_fcf < 0)) ? 'bad-metric' : '');
                const pVpaClass = (item.p_vpa != null && item.p_vpa < 1 && item.p_vpa > 0)
                    ? 'good-metric'
                    : ((item.p_vpa != null && item.p_vpa > 1.2) ? 'bad-metric' : '');
                const paClass = (item.p_a != null && item.p_a < 1)
                    ? 'good-metric'
                    : ((item.p_a != null && item.p_a > 3) ? 'bad-metric' : '');
                const dyCagrClass = (item.dy_cagr != null && item.dy_cagr > 0)
                    ? 'good-metric'
                    : ((item.dy_cagr != null && item.dy_cagr < 0) ? 'bad-metric' : '');
                const debtEbitClass = (item.debt_ebit != null && item.debt_ebit >= 0 && item.debt_ebit < 5)
                    ? 'good-metric'
                    : ((item.debt_ebit != null && item.debt_ebit > 8) ? 'bad-metric' : '');
                const roeClass = (item.roe != null && item.roe > 10)
                    ? 'good-metric'
                    : ((item.roe != null && item.roe < 0) ? 'bad-metric' : '');
                const val12mClass = (item.val_12m != null && item.val_12m > 0)
                    ? 'good-metric'
                    : ((item.val_12m != null && item.val_12m < 0) ? 'bad-metric' : '');

                rowHTML += `
                    <td class="${dyClass}"${dyTitle ? ` title="${escapeHTML(dyTitle)}"` : ''}>${dyDisplay}</td>
                    <td class="${pFfoClass}" title="Price / FFO (approx. Net Income + D&amp;A)">${formatNumber(item.p_ffo)}</td>
                    <td class="${ffoYieldClass}" title="FFO Yield: FFO per share / Price">${formatPercent(item.ffo_yield)}</td>
                    <td class="${payoutClass}"${payoutTitle ? ` title="${escapeHTML(payoutTitle)}"` : ''}>${payoutDisplay}</td>
                    <td class="${pFcfClass}">${formatNumber(item.p_fcf)}</td>
                    <td class="${pVpaClass}">${formatNumber(item.p_vpa)}</td>
                    <td class="${paClass}">${formatNumber(item.p_a)}</td>
                    <td class="${dyCagrClass}">${formatPercent(item.dy_cagr)}</td>
                    <td class="${debtEbitClass}">${formatNumber(item.debt_ebit)}</td>
                    <td class="${roeClass}">${formatPercent(item.roe)}</td>
                    <td class="${val12mClass}">${formatPercent(item.val_12m)}</td>
                    ${getExternalLinksHTML(item.ticker)}
                `;
            }
        }
        return rowHTML + `</tr>`;
    }).join('');

    let html = rows;
    if (type === 'news' && !state.newsShowAll && data.length > NEWS_PAGE_SIZE) {
        html += `<tr class="news-pagination-row"><td colspan="7" style="text-align:center; padding: 0.75rem;"><button type="button" id="news-show-all-btn" class="news-filter-pill active">Showing ${NEWS_PAGE_SIZE} of ${data.length} filings — Show all</button></td></tr>`;
    }
    dom.tableBody.innerHTML = html;
    applyColumnOrderToBody();
    dom.tableBody.querySelectorAll('.ext-link-val').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            callbacks.openValuationModal(btn.dataset.valTicker, 'auto');
        });
    });
    dom.tableBody.querySelectorAll('.ext-link-chat').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            callbacks.openChatWithTicker(btn.dataset.chatTicker);
        });
    });
    if (type === 'news') {
        const showAllBtn = document.getElementById('news-show-all-btn');
        if (showAllBtn) {
            showAllBtn.addEventListener('click', () => {
                state.newsShowAll = true;
                renderTableBody(data, type);
            });
        }
        dom.tableBody.querySelectorAll('.news-asset-link').forEach(link => {
            link.addEventListener('click', (e) => {
                e.preventDefault();
                const asset = link.dataset.asset;
                const targetTab = link.dataset.targetTab || 'br-stocks';
                callbacks.openTickerDrawer(asset, targetTab);
            });
        });
    }
    callbacks.notifyChatContextChanged();
}

