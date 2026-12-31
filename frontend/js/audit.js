/**
 * Deep Value 4-Year Audit Modal.
 * Shows cash-generation durability, SBC dilution, solvency, asset backing,
 * active risk/value-trap flags, 4-year financial history, and recent catalysts/insiders.
 */
import { API_BASE, callbacks, state } from './state.js';
import { escapeHTML, safeUrl } from './utils.js';

let modalEls = null;
let currentAuditItem = null;

const RISK_META = {
    low: { icon: '🟢', label: 'Risco Baixo', cls: 'dv-risk-low' },
    moderate: { icon: '🟡', label: 'Risco Moderado', cls: 'dv-risk-moderate' },
    high: { icon: '🔴', label: 'Risco Alto', cls: 'dv-risk-high' },
};

const ARCH_META = {
    quality: '🏰 Quality on Sale',
    net_cash: '💰 Net-Cash',
    cannibal: '🔁 Cannibal',
    financial: '🏦 Financial',
    deep_value: '💎 Deep Value',
};

function fmtPct(v, dec = 2) {
    return typeof v === 'number' && Number.isFinite(v) ? `${v.toFixed(dec)}%` : '-';
}

function fmtNum(v, dec = 2) {
    return typeof v === 'number' && Number.isFinite(v) ? v.toFixed(dec) : '-';
}

function fmtCompact(v, isBr) {
    if (typeof v !== 'number' || !Number.isFinite(v)) return '-';
    const sym = isBr ? 'R$ ' : '$';
    const abs = Math.abs(v);
    const sign = v < 0 ? '-' : '';
    if (abs >= 1e9) return `${sign}${sym}${(abs / 1e9).toFixed(2)}B`;
    if (abs >= 1e6) return `${sign}${sym}${(abs / 1e6).toFixed(1)}M`;
    if (abs >= 1e3) return `${sign}${sym}${(abs / 1e3).toFixed(0)}K`;
    return `${sign}${sym}${abs.toFixed(0)}`;
}

function fmtShares(v) {
    if (typeof v !== 'number' || !Number.isFinite(v)) return '-';
    const abs = Math.abs(v);
    if (abs >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
    if (abs >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
    if (abs >= 1e3) return `${(v / 1e3).toFixed(0)}K`;
    return String(Math.round(v));
}

function renderAuditContent(item) {
    const isBr = String(item.ticker || '').toUpperCase().endsWith('.SA');
    const risk = RISK_META[item.risk_tier] || { icon: '⚪', label: 'N/A', cls: '' };
    const passBadge = item.dv_pass
        ? `<span class="dv-risk-pill dv-risk-low">✓ DV PASS</span>`
        : `<span class="dv-risk-pill dv-risk-high" title="${escapeHTML(item.dv_fail_reason || '')}">✗ ${escapeHTML(item.dv_fail_reason || 'DV FAIL')}</span>`;
    const archBadge = item.dv_archetype && ARCH_META[item.dv_archetype]
        ? ` <span class="dv-arch-pill">${escapeHTML(ARCH_META[item.dv_archetype])}</span>`
        : '';

    modalEls.title.innerHTML = `🛡️ Deep Value Audit — ${escapeHTML(item.ticker)} <span class="dv-risk-pill ${risk.cls}">${risk.icon} ${risk.label}</span> ${passBadge}${archBadge}`;
    modalEls.subtitle.textContent = `${item.name || item.ticker}${item.sector ? ` · ${item.sector}` : ''}${item.dv_rank != null ? ` · DV Rank #${item.dv_rank}` : ''}${item.data_completeness != null ? ` · Cobertura: ${item.data_completeness}%` : ''}`;

    const flags = Array.isArray(item.risk_flags) ? item.risk_flags : [];
    const flagsHtml = flags.length
        ? flags.map(f => `<span class="audit-flag-chip">⚠ ${escapeHTML(f)}</span>`).join('')
        : `<span class="audit-flag-chip audit-flag-ok">✓ Nenhuma red flag automática detectada</span>`;

    const kpis = [
        ['Q×V Score', fmtNum(item.qv_score, 1), item.qv_score >= 70 ? 'good-metric' : (item.qv_score != null && item.qv_score < 45 ? 'bad-metric' : '')],
        ['Quality Score', fmtNum(item.quality_score, 1), item.quality_score >= 70 ? 'good-metric' : (item.quality_score != null && item.quality_score < 45 ? 'bad-metric' : '')],
        ['Value Score', fmtNum(item.value_score, 1), item.value_score >= 65 ? 'good-metric' : (item.value_score != null && item.value_score < 45 ? 'bad-metric' : '')],
        ['Gross Prof. (GP/A)', fmtPct(item.gross_profitability, 1), item.gross_profitability >= 30 ? 'good-metric' : (item.gross_profitability != null && item.gross_profitability < 10 ? 'bad-metric' : '')],
        ['Margem Op. 4a (mín)', item.margin_4y_avg != null ? `${fmtPct(item.margin_4y_avg, 1)} (${fmtPct(item.margin_4y_min, 1)})` : '-', item.margin_4y_min < 0 ? 'bad-metric' : (item.margin_4y_min >= 10 ? 'good-metric' : '')],
        ['Estab. Margem 4a', fmtNum(item.margin_stability), item.margin_stability >= 0.75 ? 'good-metric' : (item.margin_stability != null && item.margin_stability < 0.35 ? 'bad-metric' : '')],
        ['FCF Norm./EV', fmtPct(item.normalized_fcf_ev), item.normalized_fcf_ev > 8 ? 'good-metric' : (item.normalized_fcf_ev <= 0 ? 'bad-metric' : '')],
        ['FCF/EV (TTM)', fmtPct(item.fcf_ev), item.fcf_ev > 8 ? 'good-metric' : (item.fcf_ev <= 0 ? 'bad-metric' : '')],
        ['FCF/EV (3a)', fmtPct(item.fcf_ev_3y), item.fcf_ev_3y > 7 ? 'good-metric' : (item.fcf_ev_3y <= 0 ? 'bad-metric' : '')],
        ['Consist. FCF', item.fcf_consistency || '-', item.fcf_total_years >= 3 && item.fcf_positive_years === item.fcf_total_years ? 'good-metric' : (item.fcf_total_years >= 3 && item.fcf_positive_years < 3 ? 'bad-metric' : '')],
        ['Owner Earn./EV', fmtPct(item.owner_earnings_ev), item.owner_earnings_ev > 7 ? 'good-metric' : (item.owner_earnings_ev <= 0 ? 'bad-metric' : '')],
        ['SBC % FCF', fmtPct(item.sbc_pct_fcf, 1), item.sbc_pct_fcf > 40 ? 'bad-metric' : (item.sbc_pct_fcf != null && item.sbc_pct_fcf < 15 ? 'good-metric' : '')],
        ['Shareholder Yld', fmtPct(item.shareholder_yield), item.shareholder_yield > 6 ? 'good-metric' : (item.shareholder_yield < 0 ? 'bad-metric' : '')],
        ['Diluição 3a/ano', fmtPct(item.share_dilution_3y), item.share_dilution_3y > 2 ? 'bad-metric' : (item.share_dilution_3y < 0 ? 'good-metric' : '')],
        ['Cobertura Juros', item.interest_coverage != null ? `${fmtNum(item.interest_coverage)}x` : '-', item.interest_coverage >= 6 ? 'good-metric' : (item.interest_coverage != null && item.interest_coverage < 4 ? 'bad-metric' : '')],
        ['Liq. Corrente', item.current_ratio != null ? `${fmtNum(item.current_ratio)}x` : '-', item.current_ratio >= 1.5 ? 'good-metric' : (item.current_ratio != null && item.current_ratio < 1.1 ? 'bad-metric' : '')],
        ['P/TBV', fmtNum(item.p_tbv), item.p_tbv > 0 && item.p_tbv <= 1.2 ? 'good-metric' : ''],
        ['Caixa Líq/MCap', fmtPct(item.net_cash_pct_mcap), item.net_cash_pct_mcap > 10 ? 'good-metric' : (item.net_cash_pct_mcap < -50 ? 'bad-metric' : '')],
        ['Piotroski', item.piotroski_score != null ? `${item.piotroski_score}/9` : '-', item.piotroski_score >= 7 ? 'good-metric' : (item.piotroski_score != null && item.piotroski_score < 5 ? 'bad-metric' : '')],
        ['Altman Z', fmtNum(item.altman_z), item.altman_z >= 3 ? 'good-metric' : (item.altman_z != null && item.altman_z < 1.8 ? 'bad-metric' : '')],
        ['Cash Conv.', fmtPct(item.cash_conversion, 1), item.cash_conversion >= 90 ? 'good-metric' : (item.cash_conversion != null && item.cash_conversion < 60 ? 'bad-metric' : '')],
        ['Liquidez (ADTV)', fmtCompact(item.adtv, isBr), item.adtv != null && item.adtv < (isBr ? 500000 : 1000000) ? 'bad-metric' : ''],
        ['CapEx / D&A', item.capex_to_da != null ? `${fmtNum(item.capex_to_da)}x` : '-', item.capex_to_da != null && item.capex_to_da < 0.7 ? 'bad-metric' : (item.capex_to_da >= 1.0 ? 'good-metric' : '')],
        ['Estab. FCF (3a)', fmtNum(item.fcf_stability), item.fcf_stability != null && item.fcf_stability < 0.25 ? 'bad-metric' : (item.fcf_stability >= 0.7 ? 'good-metric' : '')],
        ['Dív. CP / Caixa', item.st_debt_to_cash != null ? `${fmtNum(item.st_debt_to_cash)}x` : '-', item.st_debt_to_cash != null && item.st_debt_to_cash > 1.0 ? 'bad-metric' : ''],
        ['Sloan Accruals', fmtPct(item.sloan_accruals, 2), item.sloan_accruals != null && item.sloan_accruals > 10 ? 'bad-metric' : (item.sloan_accruals != null && item.sloan_accruals <= 0 ? 'good-metric' : '')],
        ['CAGR Receita 3a', fmtPct(item.revenue_cagr_3y, 1), item.revenue_cagr_3y != null && item.revenue_cagr_3y < -5 ? 'bad-metric' : (item.revenue_cagr_3y > 5 ? 'good-metric' : '')],
        ['Δ Margem Op.', item.op_margin_delta != null ? `${item.op_margin_delta > 0 ? '+' : ''}${fmtNum(item.op_margin_delta, 1)}pp` : '-', item.op_margin_delta != null && item.op_margin_delta < -4 ? 'bad-metric' : (item.op_margin_delta > 1 ? 'good-metric' : '')],
        ['Rev. DCF g (5a)', fmtPct(item.implied_fcf_growth, 1), item.implied_fcf_growth != null && item.implied_fcf_growth <= 0 ? 'good-metric' : (item.implied_fcf_growth > 12 ? 'bad-metric' : '')],
        ['Cobertura Dados', item.data_completeness != null ? `${item.data_completeness}%` : '-', item.data_completeness >= 80 ? 'good-metric' : (item.data_completeness != null && item.data_completeness < 60 ? 'bad-metric' : '')],
    ];

    const checklist = Array.isArray(item.dv_checklist) ? item.dv_checklist : [];
    const chkScore = checklist.filter(c => c.passed === true).length;
    const checklistHtml = checklist.length
        ? `<div class="audit-section-title">Checklist Pré-Compra (${chkScore}/${checklist.length})</div>
           <div class="audit-checklist-grid">
               ${checklist.map(c => {
                   const cls = c.passed === true ? 'pass' : (c.passed === false ? 'fail' : 'na');
                   const icon = c.passed === true ? '✓' : (c.passed === false ? '✗' : '—');
                   return `<div class="audit-check-item ${cls}">
                       <div class="audit-check-label">${icon} ${escapeHTML(c.label)}</div>
                       <div class="audit-check-detail">${escapeHTML(c.detail || '')}</div>
                   </div>`;
               }).join('')}
           </div>`
        : '';

    const kpiHtml = kpis.map(([label, val, cls]) => `
        <div class="val-kpi-card">
            <div class="val-kpi-label">${escapeHTML(label)}</div>
            <div class="val-kpi-val ${cls}">${escapeHTML(val)}</div>
        </div>
    `).join('');

    const hist = Array.isArray(item.history_4y) ? item.history_4y : [];
    const histHtml = hist.length
        ? `<table class="proventos-table">
            <thead>
                <tr>
                    <th>Ano</th>
                    <th>Receita</th>
                    <th>Margem Op.</th>
                    <th>FCF</th>
                    <th>SBC</th>
                    <th>Dívida Líq.</th>
                    <th>Ações</th>
                </tr>
            </thead>
            <tbody>
                ${hist.map(r => `
                    <tr>
                        <td><strong>${escapeHTML(r.year)}</strong></td>
                        <td>${escapeHTML(fmtCompact(r.revenue, isBr))}</td>
                        <td>${escapeHTML(fmtPct(r.operating_margin, 1))}</td>
                        <td class="${r.fcf > 0 ? 'good-metric' : (r.fcf < 0 ? 'bad-metric' : '')}">${escapeHTML(fmtCompact(r.fcf, isBr))}</td>
                        <td>${escapeHTML(fmtCompact(r.sbc, isBr))}</td>
                        <td>${escapeHTML(fmtCompact(r.net_debt, isBr))}</td>
                        <td>${escapeHTML(fmtShares(r.shares))}</td>
                    </tr>
                `).join('')}
            </tbody>
        </table>`
        : `<p style="font-size:0.78rem;color:var(--text-secondary);">Histórico anual de 4 anos ainda não disponível para este ativo (tente atualizar o cache).</p>`;

    modalEls.body.innerHTML = `
        <div class="audit-flags-list">${flagsHtml}</div>
        ${checklistHtml}
        <div class="val-kpi-grid">${kpiHtml}</div>
        <div class="audit-section-title">Histórico 4 Anos (Caixa, Margem, SBC &amp; Diluição)</div>
        <div class="table-container">${histHtml}</div>
        <div class="audit-section-title">Catalisadores, Filings &amp; Insiders (90 dias)</div>
        <div id="audit-catalysts" class="audit-catalyst-list">
            <div style="font-size:0.74rem;color:var(--text-secondary);">Carregando histórico de eventos...</div>
        </div>
    `;
}

async function loadAuditCatalysts(ticker) {
    const container = document.getElementById('audit-catalysts');
    if (!container) return;
    const isBr = String(ticker || '').toUpperCase().endsWith('.SA');
    const clean = String(ticker || '').toUpperCase().replace('.SA', '');
    const root = isBr ? clean.slice(0, 4) : clean;
    const market = isBr ? 'BR' : 'US';

    try {
        const resp = await fetch(`${API_BASE}/news/ticker/${encodeURIComponent(root)}?days=90&market=${market}`);
        if (!resp.ok) throw new Error('unavailable');
        const payload = await resp.json();
        if (!container.isConnected) return;

        const parts = [];
        const ins = payload.insider_summary;
        if (ins && (ins.buy_count > 0 || ins.sell_count > 0)) {
            parts.push(`<div class="audit-catalyst-item">
                <span><strong>Insider Form 4 (90d):</strong> 🟢 ${ins.buy_count || 0} compra(s) · 🟠 ${ins.sell_count || 0} venda(s)</span>
                <span style="color:var(--text-secondary);">${ins.net_value_usd != null ? `$${Number(ins.net_value_usd).toLocaleString('en-US', { maximumFractionDigits: 0 })}` : ''}</span>
            </div>`);
        }

        const items = Array.isArray(payload.items) ? payload.items : [];
        const highlights = items.filter(it => ['material', 'insider', 'proventos'].includes(it.category)).slice(0, 8);
        const shown = highlights.length ? highlights : items.slice(0, 6);

        shown.forEach(it => {
            const dt = String(it.published_at || '').slice(0, 10);
            const title = it.title || it.headline || '-';
            const badge = it.category ? `[${String(it.category).toUpperCase()}] ` : '';
            parts.push(`<div class="audit-catalyst-item">
                <a href="${safeUrl(it.link)}" target="_blank" rel="noopener noreferrer" style="color:var(--text-primary);text-decoration:underline;flex:1;">${escapeHTML(badge + title)}</a>
                <span style="color:var(--text-secondary);white-space:nowrap;">${escapeHTML(dt)}</span>
            </div>`);
        });

        container.innerHTML = parts.length
            ? parts.join('')
            : `<div style="font-size:0.74rem;color:var(--text-secondary);">Nenhum evento registrado nos últimos 90 dias.</div>`;
    } catch {
        if (container.isConnected) {
            container.innerHTML = `<div style="font-size:0.74rem;color:var(--text-secondary);">Não foi possível carregar eventos recentes.</div>`;
        }
    }
}

export function openAuditModal(ticker, itemOverride = null) {
    if (!modalEls || !modalEls.backdrop) return;
    const norm = String(ticker || '').trim().toUpperCase();
    const item = itemOverride || state.currentData.find(r => String(r.ticker || '').toUpperCase() === norm) || { ticker: norm };
    currentAuditItem = item;
    modalEls.backdrop.style.display = 'flex';
    renderAuditContent(item);
    loadAuditCatalysts(item.ticker || norm);
}

function closeAuditModal() {
    if (modalEls && modalEls.backdrop) modalEls.backdrop.style.display = 'none';
}

export function initAuditModal() {
    modalEls = {
        backdrop: document.getElementById('audit-modal'),
        title: document.getElementById('audit-modal-title'),
        subtitle: document.getElementById('audit-modal-subtitle'),
        body: document.getElementById('audit-modal-body'),
        closeBtn: document.getElementById('audit-close-btn'),
        journalBtn: document.getElementById('audit-journal-btn'),
        valBtn: document.getElementById('audit-val-btn'),
    };
    if (!modalEls.backdrop) return;

    callbacks.openAuditModal = openAuditModal;

    if (modalEls.closeBtn) modalEls.closeBtn.addEventListener('click', closeAuditModal);
    modalEls.backdrop.addEventListener('click', (e) => {
        if (e.target === modalEls.backdrop) closeAuditModal();
    });
    if (modalEls.journalBtn) {
        modalEls.journalBtn.addEventListener('click', () => {
            if (!currentAuditItem) return;
            closeAuditModal();
            callbacks.openJournalWithTicker(currentAuditItem);
        });
    }
    if (modalEls.valBtn) {
        modalEls.valBtn.addEventListener('click', () => {
            if (!currentAuditItem) return;
            closeAuditModal();
            callbacks.openValuationModal(currentAuditItem.ticker, 'auto');
        });
    }
}

// ============================================================
// Side-by-Side Comparison Modal (2 to 4 stocks)
// ============================================================

let cmpEls = null;

export function openCompareModal(items) {
    if (!cmpEls || !cmpEls.backdrop || !Array.isArray(items) || items.length < 2) return;
    const list = items.slice(0, 4);

    const rowsSpec = [
        { label: 'Arquétipo', fmt: x => (x.dv_archetype && ARCH_META[x.dv_archetype]) ? ARCH_META[x.dv_archetype] : '-' },
        { label: 'Risco', fmt: x => RISK_META[x.risk_tier] ? `${RISK_META[x.risk_tier].icon} ${RISK_META[x.risk_tier].label}` : '-' },
        { label: 'Checklist Pré-Compra', key: '_chk', dir: 'max', fmt: x => Array.isArray(x.dv_checklist) ? `${x.dv_checklist.filter(c => c.passed === true).length}/${x.dv_checklist.length}` : '-' },
        { label: 'Q×V Score', key: 'qv_score', dir: 'max', fmt: x => fmtNum(x.qv_score, 1) },
        { label: 'Quality Score', key: 'quality_score', dir: 'max', fmt: x => fmtNum(x.quality_score, 1) },
        { label: 'Value Score', key: 'value_score', dir: 'max', fmt: x => fmtNum(x.value_score, 1) },
        { label: 'Gross Profitability (GP/A)', key: 'gross_profitability', dir: 'max', fmt: x => fmtPct(x.gross_profitability, 1) },
        { label: 'Margem Op. 4a (mín)', key: 'margin_4y_min', dir: 'max', fmt: x => fmtPct(x.margin_4y_min, 1) },
        { label: 'FCF Normalizado/EV', key: 'normalized_fcf_ev', dir: 'max', fmt: x => fmtPct(x.normalized_fcf_ev) },
        { label: 'FCF/EV (TTM)', key: 'fcf_ev', dir: 'max', fmt: x => fmtPct(x.fcf_ev) },
        { label: 'FCF/EV (3a)', key: 'fcf_ev_3y', dir: 'max', fmt: x => fmtPct(x.fcf_ev_3y) },
        { label: 'Consistência FCF', fmt: x => x.fcf_consistency || '-' },
        { label: 'Owner Earnings/EV', key: 'owner_earnings_ev', dir: 'max', fmt: x => fmtPct(x.owner_earnings_ev) },
        { label: 'EBIT/EV', key: 'ebit_ev', dir: 'max', fmt: x => fmtPct(x.ebit_ev) },
        { label: 'Rev. DCF g (5a)', key: 'implied_fcf_growth', dir: 'min', fmt: x => fmtPct(x.implied_fcf_growth, 1) },
        { label: 'ROIC', key: 'roic', dir: 'max', fmt: x => fmtPct(x.roic) },
        { label: 'Shareholder Yield', key: 'shareholder_yield', dir: 'max', fmt: x => fmtPct(x.shareholder_yield) },
        { label: 'Diluição 3a/ano', key: 'share_dilution_3y', dir: 'min', fmt: x => fmtPct(x.share_dilution_3y) },
        { label: 'P/TBV', key: 'p_tbv', dir: 'min', fmt: x => fmtNum(x.p_tbv) },
        { label: 'Caixa Líq. % MCap', key: 'net_cash_pct_mcap', dir: 'max', fmt: x => fmtPct(x.net_cash_pct_mcap) },
        { label: 'Piotroski F-Score', key: 'piotroski_score', dir: 'max', fmt: x => x.piotroski_score != null ? `${x.piotroski_score}/9` : '-' },
        { label: 'Altman Z', key: 'altman_z', dir: 'max', fmt: x => fmtNum(x.altman_z) },
        { label: 'Dív. Líq./EBITDA', key: 'debt_ebit', dir: 'min', fmt: x => fmtNum(x.debt_ebit) },
        { label: 'ADTV', key: 'adtv', dir: 'max', fmt: x => fmtCompact(x.adtv, String(x.ticker || '').toUpperCase().endsWith('.SA')) },
    ];

    const enriched = list.map(it => ({
        ...it,
        _chk: Array.isArray(it.dv_checklist) ? it.dv_checklist.filter(c => c.passed === true).length : null,
    }));

    const headCols = enriched.map(it => `<th><strong>${escapeHTML(it.ticker)}</strong><div style="font-size:0.65rem;color:var(--text-secondary);font-weight:400;">${escapeHTML(it.name || '')}</div></th>`).join('');
    const bodyRows = rowsSpec.map(spec => {
        let bestVal = null;
        if (spec.key && spec.dir) {
            const nums = enriched.map(x => x[spec.key]).filter(v => typeof v === 'number' && Number.isFinite(v));
            if (nums.length >= 2) {
                bestVal = spec.dir === 'max' ? Math.max(...nums) : Math.min(...nums);
            }
        }
        const tds = enriched.map(it => {
            const val = spec.key ? it[spec.key] : null;
            const isBest = bestVal !== null && typeof val === 'number' && val === bestVal;
            return `<td class="${isBest ? 'compare-best' : ''}">${escapeHTML(spec.fmt(it))}</td>`;
        }).join('');
        return `<tr><td>${escapeHTML(spec.label)}</td>${tds}</tr>`;
    }).join('');

    cmpEls.body.innerHTML = `
        <div class="table-container">
            <table class="proventos-table compare-table">
                <thead><tr><th>Métrica</th>${headCols}</tr></thead>
                <tbody>${bodyRows}</tbody>
            </table>
        </div>
    `;
    cmpEls.backdrop.style.display = 'flex';
}

export function initCompareModal() {
    cmpEls = {
        backdrop: document.getElementById('compare-modal'),
        body: document.getElementById('compare-modal-body'),
        closeBtn: document.getElementById('compare-close-btn'),
        clearBtn: document.getElementById('compare-clear-btn'),
    };
    if (!cmpEls.backdrop) return;

    callbacks.openCompareModal = openCompareModal;

    if (cmpEls.closeBtn) cmpEls.closeBtn.addEventListener('click', () => { cmpEls.backdrop.style.display = 'none'; });
    cmpEls.backdrop.addEventListener('click', (e) => {
        if (e.target === cmpEls.backdrop) cmpEls.backdrop.style.display = 'none';
    });
    if (cmpEls.clearBtn) {
        cmpEls.clearBtn.addEventListener('click', () => {
            state.selectedCompareTickers.clear();
            cmpEls.backdrop.style.display = 'none';
            document.querySelectorAll('.cmp-checkbox, .sc-cmp-checkbox').forEach(cb => { cb.checked = false; });
            const btn = document.getElementById('compare-open-btn');
            if (btn) btn.style.display = 'none';
            const scBtn = document.getElementById('sc-compare-btn');
            if (scBtn) scBtn.style.display = 'none';
        });
    }
}
