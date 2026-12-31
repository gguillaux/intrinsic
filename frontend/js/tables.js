/**
 * Table rendering, sorting, column-level filtering, and drag-and-reorder columns.
 */
import { NEWS_PAGE_SIZE, TAB_CONFIG, callbacks, dom, state } from './state.js';
import { debounce, escapeHTML, safeUrl, showToast } from './utils.js';

function getExternalLinksHTML(ticker) {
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
    if (isBR && state.currentTab === 'br-stocks' || isUSStock) {
        links += `<button type="button" class="ext-link ext-link-audit" data-audit-ticker="${escapeHTML(ticker)}" title="Deep Value Audit (4Y Cash &amp; Risk)">🛡️</button>`;
    }
    links += `<button type="button" class="ext-link ext-link-val" data-val-ticker="${escapeHTML(ticker)}" title="Intrinsic Valuation (DCF / Justified P/B / DDM)">📐</button>`;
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

        // 0c. BR FII type filter (Tijolo / Papel / FoF)
        if (state.currentTab === 'br-fiis' && state.fiiTypeFilter && state.fiiTypeFilter !== 'all') {
            if ((item.fii_type || 'tijolo') !== state.fiiTypeFilter) return false;
        }

        // 0d. Deep Value SAFE ONLY filter for stocks
        if ((state.currentTab === 'br-stocks' || state.currentTab === 'us-stocks') && state.dvSafeOnly) {
            if (item.dv_pass !== true) return false;
        }

        // 1. Global Search Filter
        if (globalTerm) {
            let searchStr = '';
            if (TAB_CONFIG[state.currentTab].type === 'news') {
                searchStr = `${item.parsedDate} ${item.parsedTime} ${item.parsedAsset} ${item.parsedHeadline} ${item.parsedType}`.toLowerCase();
            } else {
                searchStr = Object.values(item)
                    .filter(v => typeof v === 'string' || typeof v === 'number')
                    .join(' ')
                    .toLowerCase();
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
        const strat = state.stockStrategy || 'default';
        if (strat === 'quality_value') {
            dom.tableHeaderRow.innerHTML = `
                <th style="width:28px;" title="Compare up to 4 stocks">⚖</th>
                <th data-sort="final_rank">DV Rank${getIcon('final_rank')}</th>
                <th data-sort="ticker">Ticker / Name${getIcon('ticker')}</th>
                <th data-sort="price">Price${getIcon('price')}</th>
                <th data-sort="qv_score" title="Geometric Quality × Value composite (0..100)">Q×V${getIcon('qv_score')}</th>
                <th data-sort="quality_score" title="Business quality score (0..100): ROIC spread, Novy-Marx GP/A, 4y margin stability, FCF durability, balance sheet & accruals">Qualidade${getIcon('quality_score')}</th>
                <th data-sort="value_score" title="Valuation cheapness score (0..100): cycle-normalized FCF/EV, EBIT/EV, Reverse DCF, organic SH Yield & asset cushion">Preço (Val)${getIcon('value_score')}</th>
                <th data-sort="roic">ROIC${getIcon('roic')}</th>
                <th data-sort="gross_profitability" title="Novy-Marx Gross Profit / Total Assets (%)">Gross Prof.${getIcon('gross_profitability')}</th>
                <th data-sort="margin_4y_min" title="4Y Operating Margin average (worst year)">Margem 4a (mín)${getIcon('margin_4y_min')}</th>
                <th data-sort="normalized_fcf_ev" title="Cycle-aware winsorized FCF/EV">FCF Norm/EV${getIcon('normalized_fcf_ev')}</th>
                <th data-sort="ebit_ev" title="EBIT / Enterprise Value">EBIT/EV${getIcon('ebit_ev')}</th>
                <th data-sort="implied_fcf_growth" title="Lightweight Reverse DCF implied 5y FCF CAGR">Rev. DCF g${getIcon('implied_fcf_growth')}</th>
                <th data-sort="piotroski_score" title="Piotroski F-Score (0..9)">F-Score${getIcon('piotroski_score')}</th>
                <th data-sort="debt_ebit" title="Net Debt / EBITDA">Dív/EBITDA${getIcon('debt_ebit')}</th>
                <th>Links</th>
            `;
            dom.tableFilterRow.innerHTML = `
                <th></th>
                <th>${getFilterInput('dv_rank')}</th>
                <th>${getFilterInput('ticker')}</th>
                <th>${getFilterInput('price')}</th>
                <th>${getFilterInput('qv_score')}</th>
                <th>${getFilterInput('quality_score')}</th>
                <th>${getFilterInput('value_score')}</th>
                <th>${getFilterInput('roic')}</th>
                <th>${getFilterInput('gross_profitability')}</th>
                <th>${getFilterInput('margin_4y_min')}</th>
                <th>${getFilterInput('normalized_fcf_ev')}</th>
                <th>${getFilterInput('ebit_ev')}</th>
                <th>${getFilterInput('implied_fcf_growth')}</th>
                <th>${getFilterInput('piotroski_score')}</th>
                <th>${getFilterInput('debt_ebit')}</th>
                <th></th>
            `;
        } else if (strat === 'deep_value') {
            dom.tableHeaderRow.innerHTML = `
                <th style="width:28px;" title="Compare up to 4 stocks">⚖</th>
                <th data-sort="final_rank">DV Rank${getIcon('final_rank')}</th>
                <th data-sort="ticker">Ticker / Name${getIcon('ticker')}</th>
                <th data-sort="price">Price${getIcon('price')}</th>
                <th data-sort="fcf_ev" title="TTM Free Cash Flow / Enterprise Value">FCF/EV${getIcon('fcf_ev')}</th>
                <th data-sort="fcf_ev_3y" title="3Y avg annual FCF / EV">FCF 3a${getIcon('fcf_ev_3y')}</th>
                <th data-sort="fcf_consistency" title="Positive FCF years">Consist.${getIcon('fcf_consistency')}</th>
                <th data-sort="owner_earnings_ev" title="(FCF - SBC) / EV">Owner E/EV${getIcon('owner_earnings_ev')}</th>
                <th data-sort="ebit_ev" title="EBIT / Enterprise Value">EBIT/EV${getIcon('ebit_ev')}</th>
                <th data-sort="implied_fcf_growth" title="Lightweight Reverse DCF implied 5y FCF CAGR">Rev. DCF g${getIcon('implied_fcf_growth')}</th>
                <th data-sort="shareholder_yield" title="Dividends + Net Buybacks / Market Cap">SH Yield${getIcon('shareholder_yield')}</th>
                <th data-sort="roic">ROIC${getIcon('roic')}</th>
                <th data-sort="piotroski_score" title="Piotroski F-Score (0..9)">F-Score${getIcon('piotroski_score')}</th>
                <th data-sort="debt_ebit" title="Net Debt / EBITDA">Dív/EBITDA${getIcon('debt_ebit')}</th>
                <th data-sort="adtv" title="Average Daily Trading Volume">ADTV${getIcon('adtv')}</th>
                <th>Links</th>
            `;
            dom.tableFilterRow.innerHTML = `
                <th></th>
                <th>${getFilterInput('dv_rank')}</th>
                <th>${getFilterInput('ticker')}</th>
                <th>${getFilterInput('price')}</th>
                <th>${getFilterInput('fcf_ev')}</th>
                <th>${getFilterInput('fcf_ev_3y')}</th>
                <th>${getFilterInput('fcf_consistency')}</th>
                <th>${getFilterInput('owner_earnings_ev')}</th>
                <th>${getFilterInput('ebit_ev')}</th>
                <th>${getFilterInput('implied_fcf_growth')}</th>
                <th>${getFilterInput('shareholder_yield')}</th>
                <th>${getFilterInput('roic')}</th>
                <th>${getFilterInput('piotroski_score')}</th>
                <th>${getFilterInput('debt_ebit')}</th>
                <th>${getFilterInput('adtv')}</th>
                <th></th>
            `;
        } else if (strat === 'acquirer') {
            dom.tableHeaderRow.innerHTML = `
                <th style="width:28px;" title="Compare up to 4 stocks">⚖</th>
                <th data-sort="final_rank">DV Rank${getIcon('final_rank')}</th>
                <th data-sort="ticker">Ticker / Name${getIcon('ticker')}</th>
                <th data-sort="price">Price${getIcon('price')}</th>
                <th data-sort="ebit_ev" title="EBIT / Enterprise Value">EBIT/EV${getIcon('ebit_ev')}</th>
                <th data-sort="fcf_ev" title="TTM Free Cash Flow / EV">FCF/EV${getIcon('fcf_ev')}</th>
                <th data-sort="owner_earnings_ev" title="(FCF - SBC) / EV">Owner E/EV${getIcon('owner_earnings_ev')}</th>
                <th data-sort="net_cash_pct_mcap" title="(Cash - Total Debt) / Market Cap">Net Cash %${getIcon('net_cash_pct_mcap')}</th>
                <th data-sort="p_tbv" title="Price / Tangible Book Value">P/TBV${getIcon('p_tbv')}</th>
                <th data-sort="implied_fcf_growth" title="Lightweight Reverse DCF implied 5y FCF CAGR">Rev. DCF g${getIcon('implied_fcf_growth')}</th>
                <th data-sort="roic">ROIC${getIcon('roic')}</th>
                <th data-sort="piotroski_score" title="Piotroski F-Score (0..9)">F-Score${getIcon('piotroski_score')}</th>
                <th data-sort="debt_ebit" title="Net Debt / EBITDA">Dív/EBITDA${getIcon('debt_ebit')}</th>
                <th data-sort="adtv" title="Average Daily Trading Volume">ADTV${getIcon('adtv')}</th>
                <th>Links</th>
            `;
            dom.tableFilterRow.innerHTML = `
                <th></th>
                <th>${getFilterInput('dv_rank')}</th>
                <th>${getFilterInput('ticker')}</th>
                <th>${getFilterInput('price')}</th>
                <th>${getFilterInput('ebit_ev')}</th>
                <th>${getFilterInput('fcf_ev')}</th>
                <th>${getFilterInput('owner_earnings_ev')}</th>
                <th>${getFilterInput('net_cash_pct_mcap')}</th>
                <th>${getFilterInput('p_tbv')}</th>
                <th>${getFilterInput('implied_fcf_growth')}</th>
                <th>${getFilterInput('roic')}</th>
                <th>${getFilterInput('piotroski_score')}</th>
                <th>${getFilterInput('debt_ebit')}</th>
                <th>${getFilterInput('adtv')}</th>
                <th></th>
            `;
        } else {
            dom.tableHeaderRow.innerHTML = `
                <th style="width:28px;" title="Compare up to 4 stocks">⚖</th>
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
                <th></th>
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
        }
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

const colOrderStorageKey = () => (
    TAB_CONFIG[state.currentTab]?.type === 'stock'
        ? `col_order_${state.currentTab}_${state.stockStrategy || 'default'}`
        : `col_order_${state.currentTab}`
);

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
    let col = state.currentSort.column;
    if (
        col === 'final_rank'
        && (state.currentTab === 'br-stocks' || state.currentTab === 'us-stocks')
        && state.stockStrategy
        && state.stockStrategy !== 'default'
    ) {
        col = 'dv_rank';
    }
    state.currentData.sort((a, b) => {
        let valA = a[col];
        let valB = b[col];
        
        if (valA === null || valA === undefined) return state.currentSort.asc ? 1 : -1;
        if (valB === null || valB === undefined) return state.currentSort.asc ? -1 : 1;
        
        if (typeof valA === 'string') valA = valA.toLowerCase();
        if (typeof valB === 'string') valB = valB.toLowerCase();
        
        if (valA < valB) return state.currentSort.asc ? -1 : 1;
        if (valA > valB) return state.currentSort.asc ? 1 : -1;
        return 0;
    });
}

function updateTableStatusBar(filtered, total, type) {
    if (!dom.tableStatusBar || !dom.tableStatusText) return;
    if (type !== 'stock' && type !== 'reit' && type !== 'news') {
        dom.tableStatusBar.style.display = 'none';
        return;
    }
    dom.tableStatusBar.style.display = 'flex';
    const arr = Array.isArray(filtered) ? filtered : [];
    let summary = `Exibindo ${arr.length} de ${total}`;
    if (type === 'stock' && arr.length) {
        const low = arr.filter(x => x.risk_tier === 'low').length;
        const mod = arr.filter(x => x.risk_tier === 'moderate').length;
        const high = arr.filter(x => x.risk_tier === 'high').length;
        const passing = arr.filter(x => x.dv_pass === true).length;
        if (low || mod || high) {
            summary += ` · DV Pass: ${passing} · 🟢 ${low} · 🟡 ${mod} · 🔴 ${high}`;
        }
    }
    const activeColFilters = Object.values(state.activeFilters || {}).filter(v => v && v.trim() !== '').length;
    const hasSearch = Boolean(dom.searchInput && dom.searchInput.value.trim() !== '');
    const hasSafe = type === 'stock' && state.dvSafeOnly;
    const activeCount = activeColFilters + (hasSearch ? 1 : 0) + (hasSafe ? 1 : 0);
    if (activeCount > 0) summary += ` · ${activeCount} filtro(s) ativo(s)`;
    dom.tableStatusText.textContent = summary;

    if (dom.clearFiltersBtn) {
        dom.clearFiltersBtn.style.display = activeCount > 0 ? 'inline-block' : 'none';
    }
    if (dom.compareOpenBtn) {
        const cmpCount = type === 'stock' ? state.selectedCompareTickers.size : 0;
        dom.compareOpenBtn.style.display = cmpCount > 0 ? 'inline-block' : 'none';
        dom.compareOpenBtn.textContent = `⚖️ Comparar (${cmpCount})`;
    }
}

export function renderTableBody(data, type) {
    updateTableStatusBar(data, state.currentData.length, type);
    if (!data || data.length === 0) {
        let cols = 17;
        if (type === 'stock' && (state.stockStrategy === 'deep_value' || state.stockStrategy === 'quality_value')) cols = 16;
        else if (type === 'stock' && state.stockStrategy === 'acquirer') cols = 15;
        else if (type === 'reit' && state.currentTab !== 'br-fiis') cols = 15;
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
                <td style="white-space:nowrap">${escapeHTML(item.parsedDate || '-')}</td>
                <td style="white-space:nowrap">${escapeHTML(item.parsedTime || '-')}</td>
                <td style="white-space:nowrap; color:var(--text-secondary)">${watchStar}${assetHtml}${instTag}</td>
                <td class="news-context-cell" style="white-space:nowrap"${ctxTip}>${escapeHTML(item.parsedContext || '-')}</td>
                <td class="${reactionClass}" style="white-space:nowrap">${reactionHtml}</td>
                <td><a href="${safeUrl(item.link)}" target="_blank" rel="noopener noreferrer" style="color:var(--text-primary); text-decoration:underline;">${escapeHTML(item.parsedHeadline || '-')}</a>${corrTag}${proventoBadge}${insiderBadge}</td>
                <td style="white-space:nowrap"><span class="news-cat-chip ${catInfo.cls}">${catInfo.icon} ${catInfo.label}</span> <span style="color:var(--accent)">${escapeHTML(item.parsedType || '-')}</span></td>
            </tr>`;
        }

        // Normal stock/reit parsing
        let nameSub = escapeHTML(item.name ? item.name : 'Unknown');
        if (state.currentTab === 'br-fiis') {
            if (item.segmento) nameSub += ` • ${escapeHTML(item.segmento)}`;
            if (item.fii_type) {
                const lbl = item.fii_type === 'hibrido' ? 'Híbrido' : item.fii_type;
                nameSub += ` <span class="fii-type-tag">${escapeHTML(lbl)}</span>`;
            }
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

            const isDvStrategy = state.stockStrategy && state.stockStrategy !== 'default' && item.dv_rank != null;
            const rankDisplayVal = isDvStrategy
                ? item.dv_rank
                : (state.sectorRankMode && item.sector_rank != null ? item.sector_rank : item.final_rank);
            let rankSub = '';
            let rankTitle = '';
            if (isDvStrategy) {
                const flagsText = Array.isArray(item.risk_flags) && item.risk_flags.length
                    ? ` | Flags: ${item.risk_flags.join(', ')}`
                    : '';
                const failText = (!item.dv_pass && item.dv_fail_reason) ? ` (${item.dv_fail_reason})` : '';
                const qvMeta = item.qv_score != null ? ` | Q×V ${item.qv_score.toFixed(1)} (Q ${item.quality_score != null ? item.quality_score.toFixed(1) : '-'} · V ${item.value_score != null ? item.value_score.toFixed(1) : '-'})` : '';
                rankTitle = `DV Rank #${item.dv_rank} (score: ${item.dv_score ?? '-'})${qvMeta}${item.dv_pass ? ' · PASS' : ` · FAIL${failText}`}${flagsText}`;
                rankSub = `<div style="font-size:0.6rem;color:${item.dv_pass ? 'var(--accent)' : 'var(--c-orange)'};">${item.dv_pass ? 'DV' : '✗ FAIL'}</div>`;
            } else if (state.sectorRankMode && item.sector) {
                rankSub = `<div style="font-size:0.62rem;color:var(--text-secondary);">${escapeHTML(item.sector)}</div>`;
            }

            const ARCH_ICON = { quality: '🏰', net_cash: '💰', cannibal: '🔁', financial: '🏦', deep_value: '💎' };
            const archParts = [];
            if (item.dv_archetype) archParts.push(`Arquétipo: ${item.dv_archetype}`);
            if (item.qv_score != null) archParts.push(`Q×V: ${item.qv_score.toFixed(1)}`);
            if (item.quality_score != null) archParts.push(`Qualidade: ${item.quality_score.toFixed(1)}`);
            if (item.value_score != null) archParts.push(`Valor: ${item.value_score.toFixed(1)}`);
            if (item.implied_fcf_growth != null) archParts.push(`Rev. DCF g: ${item.implied_fcf_growth.toFixed(1)}%`);
            if (item.data_completeness != null) archParts.push(`Cobertura: ${item.data_completeness}%`);
            const archBadge = (item.dv_pass && item.dv_archetype && ARCH_ICON[item.dv_archetype])
                ? ` <span class="dv-arch-pill" title="${escapeHTML(archParts.join(' · '))}">${ARCH_ICON[item.dv_archetype]}</span>`
                : '';

            const riskParts = [];
            if (item.risk_tier) riskParts.push(`Risk: ${String(item.risk_tier).toUpperCase()}`);
            if (item.fcf_ev != null) riskParts.push(`FCF/EV: ${item.fcf_ev.toFixed(1)}%`);
            if (item.fcf_consistency) riskParts.push(`FCF: ${item.fcf_consistency}`);
            if (item.piotroski_score != null) riskParts.push(`Piotroski: ${item.piotroski_score}/9`);
            if (Array.isArray(item.risk_flags) && item.risk_flags.length) riskParts.push(`Flags: ${item.risk_flags.join(', ')}`);
            let riskPillHtml = '';
            if (item.risk_tier === 'low') {
                riskPillHtml = ` <span class="dv-risk-pill dv-risk-low" title="${escapeHTML(riskParts.join(' · '))}">🟢</span>`;
            } else if (item.risk_tier === 'moderate') {
                riskPillHtml = ` <span class="dv-risk-pill dv-risk-moderate" title="${escapeHTML(riskParts.join(' · '))}">🟡</span>`;
            } else if (item.risk_tier === 'high') {
                riskPillHtml = ` <span class="dv-risk-pill dv-risk-high" title="${escapeHTML(riskParts.join(' · '))}">🔴</span>`;
            }

            const qualityParts = [];
            if (item.piotroski_score != null) qualityParts.push(`Piotroski F-Score: ${item.piotroski_score}/9`);
            if (item.altman_z != null) qualityParts.push(`Altman Z: ${item.altman_z}`);
            if (item.cash_conversion != null) qualityParts.push(`FCF/NI: ${item.cash_conversion}%`);
            const qualityWarn = (item.altman_z != null && item.altman_z < 1.8) || (item.cash_conversion != null && item.cash_conversion < 50);
            const qualityBadge = (!riskPillHtml && qualityParts.length)
                ? ` <span title="${escapeHTML(qualityParts.join(' · '))}" style="font-size:0.68rem;color:${qualityWarn ? 'var(--c-orange)' : 'var(--accent)'};">${qualityWarn ? '⚠' : '●'}</span>`
                : '';

            const tkUpper = String(item.ticker || '').toUpperCase();
            const tkClean = tkUpper.replace('.SA', '');
            const pfBadge = (state.portfolioTickers.has(tkUpper) || state.portfolioTickers.has(tkClean))
                ? ` <span title="In Portfolio" style="font-size:0.72rem;">💼</span>` : '';
            const jnBadge = (state.journalTickers.has(tkUpper) || state.journalTickers.has(tkClean))
                ? ` <span title="Active/Watching Thesis in Journal" style="font-size:0.72rem;">📓</span>` : '';

            const isChecked = state.selectedCompareTickers.has(tkUpper) ? 'checked' : '';
            const cmpCell = `<td style="text-align:center;"><input type="checkbox" class="cmp-checkbox" data-cmp-ticker="${escapeHTML(item.ticker)}" ${isChecked} title="Select to compare (max 4)"></td>`;
            const strat = state.stockStrategy || 'default';

            if (strat === 'quality_value') {
                const qvCls = item.qv_score >= 70 ? 'good-metric' : (item.qv_score != null && item.qv_score < 45 ? 'bad-metric' : '');
                const qCls = item.quality_score >= 70 ? 'good-metric' : (item.quality_score != null && item.quality_score < 45 ? 'bad-metric' : '');
                const vCls = item.value_score >= 65 ? 'good-metric' : (item.value_score != null && item.value_score < 45 ? 'bad-metric' : '');
                const gpCls = item.gross_profitability >= 30 ? 'good-metric' : (item.gross_profitability != null && item.gross_profitability < 10 ? 'bad-metric' : '');
                const mrgCls = item.margin_4y_min < 0 ? 'bad-metric' : (item.margin_4y_min >= 10 ? 'good-metric' : '');
                const mrgTxt = item.margin_4y_avg != null
                    ? `${item.margin_4y_avg.toFixed(1)}% (${item.margin_4y_min != null ? item.margin_4y_min.toFixed(1) + '%' : '-'})`
                    : '-';
                const mrgTip = item.margin_stability != null
                    ? `Estabilidade 4a: ${(item.margin_stability * 100).toFixed(0)}% · Anos >0: ${item.margin_positive_years ?? '-'}`
                    : '';
                const fcfNCls = item.normalized_fcf_ev > 8 ? 'good-metric' : (item.normalized_fcf_ev <= 0 ? 'bad-metric' : '');
                const ebitCls = item.ebit_ev > 10 ? 'good-metric' : (item.ebit_ev <= 0 ? 'bad-metric' : '');
                const revDcfCls = (item.implied_fcf_growth != null && item.implied_fcf_growth <= 0) ? 'good-metric' : (item.implied_fcf_growth > 12 ? 'bad-metric' : '');
                const pioCls = item.piotroski_score >= 7 ? 'good-metric' : (item.piotroski_score != null && item.piotroski_score < 5 ? 'bad-metric' : '');

                rowHTML += `<tr class="${rankClass}">
                    ${cmpCell}
                    <td style="font-size: 1.05rem; text-align: center;"${rankTitle ? ` title="${escapeHTML(rankTitle)}"` : ''}>${rankDisplayVal || '-'} ${rankIcon}${rankSub}</td>
                    <td class="ticker-cell clickable" data-row-ticker="${escapeHTML(item.ticker)}" title="Click to open Deep Value Audit">
                        ${escapeHTML(item.ticker)}${riskPillHtml}${archBadge}${qualityBadge}${pfBadge}${jnBadge}
                        <span class="name-sub">${nameSub}</span>
                    </td>
                    <td>${formatCurrency(item.price)}</td>
                    <td class="${qvCls}"><strong>${item.qv_score != null ? item.qv_score.toFixed(1) : '-'}</strong></td>
                    <td class="${qCls}">${item.quality_score != null ? item.quality_score.toFixed(1) : '-'}</td>
                    <td class="${vCls}">${item.value_score != null ? item.value_score.toFixed(1) : '-'}</td>
                    <td class="${roicClass}">${formatPercent(item.roic)}</td>
                    <td class="${gpCls}">${formatPercent(item.gross_profitability)}</td>
                    <td class="${mrgCls}"${mrgTip ? ` title="${escapeHTML(mrgTip)}"` : ''}>${escapeHTML(mrgTxt)}</td>
                    <td class="${fcfNCls}">${formatPercent(item.normalized_fcf_ev)}</td>
                    <td class="${ebitCls}">${formatPercent(item.ebit_ev)}</td>
                    <td class="${revDcfCls}">${item.implied_fcf_growth != null ? `${item.implied_fcf_growth.toFixed(1)}%` : '-'}</td>
                    <td class="${pioCls}">${item.piotroski_score != null ? `${item.piotroski_score}/9` : '-'}</td>
                    <td class="${debtEbitClass}">${formatNumber(item.debt_ebit)}</td>
                    ${getExternalLinksHTML(item.ticker)}
                </tr>`;
            } else if (strat === 'deep_value') {
                const fcfEvCls = item.fcf_ev > 8 ? 'good-metric' : (item.fcf_ev <= 0 ? 'bad-metric' : '');
                const fcf3Cls = item.fcf_ev_3y > 7 ? 'good-metric' : (item.fcf_ev_3y <= 0 ? 'bad-metric' : '');
                const oeCls = item.owner_earnings_ev > 7 ? 'good-metric' : (item.owner_earnings_ev <= 0 ? 'bad-metric' : '');
                const ebitCls = item.ebit_ev > 10 ? 'good-metric' : (item.ebit_ev <= 0 ? 'bad-metric' : '');
                const revDcfCls = (item.implied_fcf_growth != null && item.implied_fcf_growth <= 0) ? 'good-metric' : (item.implied_fcf_growth > 12 ? 'bad-metric' : '');
                const shCls = item.shareholder_yield > 6 ? 'good-metric' : (item.shareholder_yield < 0 ? 'bad-metric' : '');
                const pioCls = item.piotroski_score >= 7 ? 'good-metric' : (item.piotroski_score != null && item.piotroski_score < 5 ? 'bad-metric' : '');

                rowHTML += `<tr class="${rankClass}">
                    ${cmpCell}
                    <td style="font-size: 1.05rem; text-align: center;"${rankTitle ? ` title="${escapeHTML(rankTitle)}"` : ''}>${rankDisplayVal || '-'} ${rankIcon}${rankSub}</td>
                    <td class="ticker-cell clickable" data-row-ticker="${escapeHTML(item.ticker)}" title="Click to open Deep Value Audit">
                        ${escapeHTML(item.ticker)}${riskPillHtml}${archBadge}${qualityBadge}${pfBadge}${jnBadge}
                        <span class="name-sub">${nameSub}</span>
                    </td>
                    <td>${formatCurrency(item.price)}</td>
                    <td class="${fcfEvCls}">${formatPercent(item.fcf_ev)}</td>
                    <td class="${fcf3Cls}">${formatPercent(item.fcf_ev_3y)}</td>
                    <td>${escapeHTML(item.fcf_consistency || '-')}</td>
                    <td class="${oeCls}">${formatPercent(item.owner_earnings_ev)}</td>
                    <td class="${ebitCls}">${formatPercent(item.ebit_ev)}</td>
                    <td class="${revDcfCls}">${item.implied_fcf_growth != null ? `${item.implied_fcf_growth.toFixed(1)}%` : '-'}</td>
                    <td class="${shCls}">${formatPercent(item.shareholder_yield)}</td>
                    <td class="${roicClass}">${formatPercent(item.roic)}</td>
                    <td class="${pioCls}">${item.piotroski_score != null ? `${item.piotroski_score}/9` : '-'}</td>
                    <td class="${debtEbitClass}">${formatNumber(item.debt_ebit)}</td>
                    <td>${formatLiquidity(item.adtv)}</td>
                    ${getExternalLinksHTML(item.ticker)}
                </tr>`;
            } else if (strat === 'acquirer') {
                const ebitCls = item.ebit_ev > 10 ? 'good-metric' : (item.ebit_ev <= 0 ? 'bad-metric' : '');
                const fcfEvCls = item.fcf_ev > 8 ? 'good-metric' : (item.fcf_ev <= 0 ? 'bad-metric' : '');
                const oeCls = item.owner_earnings_ev > 7 ? 'good-metric' : (item.owner_earnings_ev <= 0 ? 'bad-metric' : '');
                const ncCls = item.net_cash_pct_mcap > 15 ? 'good-metric' : (item.net_cash_pct_mcap < -50 ? 'bad-metric' : '');
                const tbvCls = (item.p_tbv != null && item.p_tbv > 0 && item.p_tbv <= 1.2) ? 'good-metric' : (item.p_tbv > 4 ? 'bad-metric' : '');
                const revDcfCls = (item.implied_fcf_growth != null && item.implied_fcf_growth <= 0) ? 'good-metric' : (item.implied_fcf_growth > 12 ? 'bad-metric' : '');
                const pioCls = item.piotroski_score >= 7 ? 'good-metric' : (item.piotroski_score != null && item.piotroski_score < 5 ? 'bad-metric' : '');

                rowHTML += `<tr class="${rankClass}">
                    ${cmpCell}
                    <td style="font-size: 1.05rem; text-align: center;"${rankTitle ? ` title="${escapeHTML(rankTitle)}"` : ''}>${rankDisplayVal || '-'} ${rankIcon}${rankSub}</td>
                    <td class="ticker-cell clickable" data-row-ticker="${escapeHTML(item.ticker)}" title="Click to open Deep Value Audit">
                        ${escapeHTML(item.ticker)}${riskPillHtml}${archBadge}${qualityBadge}${pfBadge}${jnBadge}
                        <span class="name-sub">${nameSub}</span>
                    </td>
                    <td>${formatCurrency(item.price)}</td>
                    <td class="${ebitCls}">${formatPercent(item.ebit_ev)}</td>
                    <td class="${fcfEvCls}">${formatPercent(item.fcf_ev)}</td>
                    <td class="${oeCls}">${formatPercent(item.owner_earnings_ev)}</td>
                    <td class="${ncCls}">${formatPercent(item.net_cash_pct_mcap)}</td>
                    <td class="${tbvCls}">${formatNumber(item.p_tbv)}</td>
                    <td class="${revDcfCls}">${item.implied_fcf_growth != null ? `${item.implied_fcf_growth.toFixed(1)}%` : '-'}</td>
                    <td class="${roicClass}">${formatPercent(item.roic)}</td>
                    <td class="${pioCls}">${item.piotroski_score != null ? `${item.piotroski_score}/9` : '-'}</td>
                    <td class="${debtEbitClass}">${formatNumber(item.debt_ebit)}</td>
                    <td>${formatLiquidity(item.adtv)}</td>
                    ${getExternalLinksHTML(item.ticker)}
                </tr>`;
            } else {
                rowHTML += `<tr class="${rankClass}">
                    ${cmpCell}
                    <td style="font-size: 1.1rem; text-align: center;"${rankTitle ? ` title="${escapeHTML(rankTitle)}"` : ''}>${rankDisplayVal || '-'} ${rankIcon}${rankSub}</td>
                    <td class="ticker-cell clickable" data-row-ticker="${escapeHTML(item.ticker)}" title="Click to open Deep Value Audit">
                        ${escapeHTML(item.ticker)}${riskPillHtml}${archBadge}${qualityBadge}${pfBadge}${jnBadge}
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
            }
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

            const tkUpper = String(item.ticker || '').toUpperCase();
            const tkClean = tkUpper.replace('.SA', '');
            const pfBadge = (state.portfolioTickers.has(tkUpper) || state.portfolioTickers.has(tkClean))
                ? ` <span title="In Portfolio" style="font-size:0.72rem;">💼</span>` : '';
            const jnBadge = (state.journalTickers.has(tkUpper) || state.journalTickers.has(tkClean))
                ? ` <span title="Active/Watching Thesis in Journal" style="font-size:0.72rem;">📓</span>` : '';

            rowHTML += `
            <td class="ticker-cell clickable" data-row-ticker="${escapeHTML(item.ticker)}" title="Click to open Intrinsic Valuation">
                ${escapeHTML(item.ticker)}${pfBadge}${jnBadge}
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
                    <td class="${dyClass}" ${dyTitle ? `title="${escapeHTML(dyTitle)}"` : ''}>${formatPercent(item.dividend_yield)}</td>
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
}

export function initTableEvents() {
    if (!dom.tableBody) return;
    dom.tableBody.addEventListener('change', (e) => {
        const cmpBox = e.target.closest('.cmp-checkbox');
        if (!cmpBox) return;
        const tk = String(cmpBox.dataset.cmpTicker || '').toUpperCase();
        if (!tk) return;
        if (cmpBox.checked) {
            if (state.selectedCompareTickers.size >= 4) {
                cmpBox.checked = false;
                showToast('Selecione no máximo 4 ações para comparar.', 'error');
                return;
            }
            state.selectedCompareTickers.add(tk);
        } else {
            state.selectedCompareTickers.delete(tk);
        }
        updateTableStatusBar(getFilteredData(), state.currentData.length, TAB_CONFIG[state.currentTab]?.type);
    });
    dom.tableBody.addEventListener('click', (e) => {
        if (e.target.closest('.cmp-checkbox')) return;
        const auditBtn = e.target.closest('.ext-link-audit');
        if (auditBtn) {
            e.stopPropagation();
            const t = auditBtn.dataset.auditTicker;
            const item = state.currentData.find(r => String(r.ticker || '').toUpperCase() === String(t || '').toUpperCase()) || null;
            callbacks.openAuditModal(t, item);
            return;
        }
        const valBtn = e.target.closest('.ext-link-val');
        if (valBtn) {
            e.stopPropagation();
            callbacks.openValuationModal(valBtn.dataset.valTicker, 'auto');
            return;
        }
        const showAllBtn = e.target.closest('#news-show-all-btn');
        if (showAllBtn) {
            state.newsShowAll = true;
            renderTableBody(getFilteredData(), TAB_CONFIG[state.currentTab].type);
            return;
        }
        const assetLink = e.target.closest('.news-asset-link');
        if (assetLink) {
            e.preventDefault();
            const asset = assetLink.dataset.asset;
            const targetTab = assetLink.dataset.targetTab || 'br-stocks';
            callbacks.openTickerDrawer(asset, targetTab);
            return;
        }
        const tickerCell = e.target.closest('.ticker-cell.clickable');
        if (tickerCell) {
            const t = tickerCell.dataset.rowTicker;
            if (!t) return;
            const tabType = TAB_CONFIG[state.currentTab]?.type;
            if (tabType === 'stock') {
                const item = state.currentData.find(r => String(r.ticker || '').toUpperCase() === String(t).toUpperCase()) || null;
                callbacks.openAuditModal(t, item);
            } else if (tabType === 'reit') {
                callbacks.openValuationModal(t, 'auto');
            }
        }
    });
}

