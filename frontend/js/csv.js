/**
 * CSV export module — respects the user's custom dragged column order per tab.
 */
import { state } from './state.js';

const escapeCSV = (val) => {
    if (val === null || val === undefined) return '';
    let str = String(val);
    if (str.includes(';') || str.includes('"') || str.includes('\n')) {
        str = '"' + str.replace(/"/g, '""') + '"';
    }
    return str;
};

const STOCK_COLS = [
    { key: 'final_rank',     header: 'Rank',               get: it => it.final_rank },
    { key: 'ticker',         header: 'Ticker',             get: it => it.ticker, extra: [{ header: 'Name', get: it => it.name || 'Unknown' }] },
    { key: 'price',          header: 'Price',              get: it => it.price },
    { key: 'peg',            header: 'PEG',                get: it => it.peg, extra: [{ header: 'PEG Source', get: it => it.peg_source }, { header: 'EPS CAGR (%)', get: it => it.eps_cagr }] },
    { key: 'p_fcf',          header: 'P/FCF',              get: it => it.p_fcf },
    { key: 'pe',             header: 'P/E',                get: it => it.pe },
    { key: 'p_a',            header: 'P/A',                get: it => it.p_a },
    { key: 'eps',            header: 'EPS',                get: it => it.eps },
    { key: 'earnings_yield', header: 'E/P (%)',            get: it => it.earnings_yield },
    { key: 'debt_ebit',      header: 'Net Debt/EBITDA',    get: it => it.debt_ebit },
    { key: 'roic',           header: 'ROIC (%)',           get: it => it.roic },
    { key: 'roe',            header: 'ROE (%)',            get: it => it.roe },
    { key: 'net_margin',     header: 'Net Margin (%)',     get: it => it.net_margin },
    { key: 'dividend_yield', header: 'Dividend Yield (%)', get: it => it.dividend_yield },
    { key: 'magic_rank',     header: 'Magic Rank',         get: it => it.magic_rank, extra: [
        { header: 'Magic Variant', get: it => it.magic_variant },
        { header: 'DV Rank', get: it => it.dv_rank },
        { header: 'DV Pass', get: it => it.dv_pass },
        { header: 'Risk Tier', get: it => it.risk_tier },
        { header: 'FCF/EV (%)', get: it => it.fcf_ev },
        { header: 'FCF/EV 3y (%)', get: it => it.fcf_ev_3y },
        { header: 'Owner Earnings/EV (%)', get: it => it.owner_earnings_ev },
        { header: 'Shareholder Yield (%)', get: it => it.shareholder_yield },
        { header: 'Piotroski F-Score', get: it => it.piotroski_score },
        { header: 'Altman Z', get: it => it.altman_z },
        { header: 'ADTV', get: it => it.adtv },
        { header: 'DV Archetype', get: it => it.dv_archetype },
        { header: 'Q×V Score', get: it => it.qv_score },
        { header: 'Quality Score', get: it => it.quality_score },
        { header: 'Value Score', get: it => it.value_score },
        { header: 'Gross Profitability (%)', get: it => it.gross_profitability },
        { header: 'Margin 4y Avg (%)', get: it => it.margin_4y_avg },
        { header: 'Margin 4y Min (%)', get: it => it.margin_4y_min },
        { header: 'Normalized FCF/EV (%)', get: it => it.normalized_fcf_ev },
        { header: 'Rev DCF Implied g (%)', get: it => it.implied_fcf_growth },
        { header: 'Revenue CAGR 3y (%)', get: it => it.revenue_cagr_3y },
        { header: 'Data Completeness (%)', get: it => it.data_completeness },
        { header: 'Risk Flags', get: it => Array.isArray(it.risk_flags) ? it.risk_flags.join(' | ') : '' },
    ] },
];

const BR_FII_COLS = [
    { key: 'final_rank',     header: 'Rank',               get: it => it.final_rank },
    { key: 'ticker',         header: 'Ticker',             get: it => it.ticker, extra: [{ header: 'Name', get: it => it.name || 'Unknown' }, { header: 'Segmento', get: it => it.segmento }] },
    { key: 'price',          header: 'Price',              get: it => it.price },
    { key: 'ceiling_price',  header: 'Ceiling Price',      get: it => it.ceiling_price },
    { key: 'dividend_yield', header: 'Dividend Yield (%)', get: it => it.dividend_yield },
    { key: 'ffo_yield',      header: 'FFO Yield (%)',      get: it => it.ffo_yield },
    { key: 'p_vpa',          header: 'P/VP',               get: it => it.p_vpa },
    { key: 'dy_cagr',        header: 'Div. CAGR (3y) (%)', get: it => it.dy_cagr },
    { key: 'min_52w',        header: 'Min 52W',            get: it => it.min_52w },
    { key: 'max_52w',        header: 'Max 52W',            get: it => it.max_52w },
    { key: 'val_12m',        header: 'Val. (12M) (%)',     get: it => it.val_12m },
    { key: 'vp_cota',        header: 'VP/Cota',            get: it => it.vp_cota },
    { key: 'liquidez',       header: 'Liquidez (R$)',      get: it => it.liquidez },
    { key: 'vacancia',       header: 'Vacância (%)',       get: it => it.vacancia },
    { key: 'sharpe_ratio',   header: 'Sharpe Ratio',       get: it => it.sharpe_ratio },
];

const US_REIT_COLS = [
    { key: 'final_rank',     header: 'Rank',               get: it => it.final_rank },
    { key: 'ticker',         header: 'Ticker',             get: it => it.ticker, extra: [{ header: 'Name', get: it => it.name || 'Unknown' }, { header: 'Segmento', get: it => it.segmento }] },
    { key: 'price',          header: 'Price',              get: it => it.price },
    { key: 'dividend_yield', header: 'Dividend Yield (%)', get: it => it.dividend_yield },
    { key: 'p_ffo',          header: 'P/FFO',              get: it => it.p_ffo },
    { key: 'ffo_yield',      header: 'FFO Yield (%)',      get: it => it.ffo_yield },
    { key: 'ffo_payout',     header: 'FFO Payout (%)',     get: it => it.ffo_payout },
    { key: 'p_fcf',          header: 'P/FCF',              get: it => it.p_fcf },
    { key: 'p_vpa',          header: 'P/VPA',              get: it => it.p_vpa },
    { key: 'p_a',            header: 'P/A',                get: it => it.p_a },
    { key: 'dy_cagr',        header: 'Div. CAGR (3y) (%)', get: it => it.dy_cagr },
    { key: 'debt_ebit',      header: 'Net Debt/EBITDA',    get: it => it.debt_ebit },
    { key: 'roe',            header: 'ROE (%)',            get: it => it.roe },
    { key: 'val_12m',        header: 'Val. (12M) (%)',     get: it => it.val_12m },
];

function applySavedColumnOrder(cols) {
    let saved = null;
    try {
        saved = JSON.parse(localStorage.getItem(`col_order_${state.currentTab}`)) || null;
    } catch { /* ignore */ }
    if (!Array.isArray(saved) || !saved.length) return cols;

    const byKey = new Map(cols.map(c => [c.key, c]));
    const ordered = [];
    saved.forEach(k => {
        if (byKey.has(k)) {
            ordered.push(byKey.get(k));
            byKey.delete(k);
        }
    });
    byKey.forEach(c => ordered.push(c));
    return ordered;
}

export function exportDataToCSV(data, type) {
    if (!data || data.length === 0) return;

    let baseCols;
    if (type === 'stock') baseCols = STOCK_COLS;
    else if (type === 'reit') baseCols = state.currentTab === 'br-fiis' ? BR_FII_COLS : US_REIT_COLS;
    else return;

    const cols = applySavedColumnOrder(baseCols);
    const flatCols = [];
    cols.forEach(c => {
        flatCols.push({ header: c.header, get: c.get });
        if (c.extra) c.extra.forEach(ex => flatCols.push(ex));
    });

    let csvContent = flatCols.map(c => c.header).join(';') + '\n';
    data.forEach(item => {
        csvContent += flatCols.map(c => escapeCSV(c.get(item))).join(';') + '\n';
    });

    const blob = new Blob(['\uFEFF' + csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.setAttribute('href', url);
    link.setAttribute('download', `${state.currentTab}_export_${new Date().toISOString().split('T')[0]}.csv`);
    link.style.display = 'none';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
}
