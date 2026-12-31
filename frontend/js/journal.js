/**
 * Conviction Thesis Journal & Wide-Universe Deep Value Scanner Modals.
 */
import { exportDataToCSV } from './csv.js';
import { API_BASE, callbacks, state } from './state.js';
import { escapeHTML, formatIsoDate, getAdminHeaders, parseCsvTickers, showToast } from './utils.js';

const SCANNER_INDICES = {
    BR: [
        { value: '', label: '📦 Todos no cache' },
        { value: 'IBOV', label: 'IBOV (Ibovespa)' },
        { value: 'SMLL', label: 'SMLL (Small Cap)' },
        { value: 'IDIV', label: 'IDIV (Dividendos)' },
        { value: 'IBRA', label: 'IBRA (Brasil Amplo)' },
        { value: 'IBRX', label: 'IBRX (Brasil 100)' },
        { value: 'MLCX', label: 'MLCX (MidLarge Cap)' },
        { value: 'UTIL', label: 'UTIL (Utilidade Pública)' },
        { value: 'IEEX', label: 'IEEX (Energia Elétrica)' },
        { value: 'IFNC', label: 'IFNC (Financeiro)' },
        { value: 'ICON', label: 'ICON (Consumo)' },
        { value: 'IMAT', label: 'IMAT (Materiais Básicos)' },
        { value: 'INDX', label: 'INDX (Industrial)' },
        { value: 'IMOB', label: 'IMOB (Imobiliário)' },
    ],
    US: [
        { value: '', label: '📦 Todos no cache' },
        { value: 'SP500', label: 'S&P 500 (SPY)' },
        { value: 'NDX', label: 'Nasdaq-100 (NDX)' },
        { value: 'DJI', label: 'Dow Jones 30 (DIA)' },
        { value: 'SPYV', label: 'S&P 500 Value (SPYV)' },
        { value: 'MDY', label: 'S&P 400 MidCap (MDY)' },
        { value: 'SPSM', label: 'S&P 600 SmallCap (SPSM)' },
        { value: 'SLYV', label: 'S&P 600 SmallCap Value (SLYV)' },
        { value: 'SDY', label: 'S&P Dividend Aristocrats (SDY)' },
        { value: 'SPYD', label: 'S&P 500 High Dividend (SPYD)' },
    ],
};

let jnEls = null;
let journalStatusFilter = '';
let cachedEntries = [];

let scEls = null;
let scannerPollTimer = null;
let cachedScanItems = [];
let scannerSort = { col: 'dv_rank', asc: true };
let scannerLastStaleCount = 0;

function fmtPct(v, dec = 2) {
    return typeof v === 'number' && Number.isFinite(v) ? `${v.toFixed(dec)}%` : '-';
}

function fmtNum(v, dec = 2) {
    return typeof v === 'number' && Number.isFinite(v) ? v.toFixed(dec) : '-';
}

function fmtPrice(v, market) {
    if (typeof v !== 'number' || !Number.isFinite(v)) return '-';
    return market === 'BR'
        ? v.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
        : v.toLocaleString('en-US', { style: 'currency', currency: 'USD' });
}

const ARCH_SHORT = {
    quality: '🏰 Quality',
    net_cash: '💰 Net-Cash',
    cannibal: '🔁 Cannibal',
    financial: '🏦 Fin',
    deep_value: '💎 DV',
};

function riskPill(tier) {
    if (tier === 'low') return '<span class="dv-risk-pill dv-risk-low">🟢 LOW</span>';
    if (tier === 'moderate') return '<span class="dv-risk-pill dv-risk-moderate">🟡 MOD</span>';
    if (tier === 'high') return '<span class="dv-risk-pill dv-risk-high">🔴 HIGH</span>';
    return '-';
}

// ============================================================
// Conviction Thesis Journal
// ============================================================

function resetJournalForm() {
    if (!jnEls) return;
    jnEls.id.value = '';
    if (jnEls.entryRisk) jnEls.entryRisk.value = '';
    jnEls.ticker.value = '';
    jnEls.market.value = 'BR';
    jnEls.status.value = 'active';
    jnEls.date.value = formatIsoDate(new Date());
    jnEls.entryPrice.value = '';
    jnEls.targetPrice.value = '';
    if (jnEls.exitPrice) jnEls.exitPrice.value = '';
    if (jnEls.exitDate) jnEls.exitDate.value = '';
    jnEls.entryFcf.value = '';
    jnEls.entryPio.value = '';
    jnEls.thesis.value = '';
    jnEls.catalyst.value = '';
    jnEls.kills.value = '';
    jnEls.outcome.value = '';
    if (jnEls.feedback) jnEls.feedback.textContent = '';
}

function populateJournalForm(entry) {
    jnEls.id.value = entry.id || '';
    if (jnEls.entryRisk) jnEls.entryRisk.value = entry.entry_risk_tier || '';
    jnEls.ticker.value = (entry.ticker || '').replace('.SA', '');
    jnEls.market.value = entry.market || 'BR';
    jnEls.status.value = entry.status || 'active';
    jnEls.date.value = entry.entry_date || formatIsoDate(new Date());
    jnEls.entryPrice.value = entry.entry_price ?? '';
    jnEls.targetPrice.value = entry.target_price ?? '';
    if (jnEls.exitPrice) jnEls.exitPrice.value = entry.exit_price ?? '';
    if (jnEls.exitDate) jnEls.exitDate.value = entry.exit_date || '';
    jnEls.entryFcf.value = entry.entry_fcf_ev ?? '';
    jnEls.entryPio.value = entry.entry_piotroski ?? '';
    jnEls.thesis.value = entry.thesis || '';
    jnEls.catalyst.value = entry.catalyst || '';
    jnEls.kills.value = entry.kill_switches || '';
    jnEls.outcome.value = entry.outcome_notes || '';
    jnEls.ticker.focus();
}

function renderJournal(data) {
    const entries = Array.isArray(data.entries) ? data.entries : [];
    cachedEntries = entries;
    const s = data.summary || {};

    const kpis = `
        <div class="val-kpi-grid" style="margin-bottom:0.85rem;">
            <div class="val-kpi-card"><div class="val-kpi-label">Total Teses</div><div class="val-kpi-val">${s.total ?? 0}</div></div>
            <div class="val-kpi-card"><div class="val-kpi-label">Ativas</div><div class="val-kpi-val good-metric">${s.active ?? 0}</div></div>
            <div class="val-kpi-card"><div class="val-kpi-label">Win Rate</div><div class="val-kpi-val ${s.win_rate_pct >= 50 ? 'good-metric' : (s.win_rate_pct != null ? 'bad-metric' : '')}">${s.win_rate_pct != null ? `${s.win_rate_pct.toFixed(1)}%` : '-'}</div></div>
            <div class="val-kpi-card"><div class="val-kpi-label">Retorno Médio</div><div class="val-kpi-val ${s.avg_return_pct > 0 ? 'good-metric' : (s.avg_return_pct < 0 ? 'bad-metric' : '')}">${s.avg_return_pct != null ? `${s.avg_return_pct > 0 ? '+' : ''}${s.avg_return_pct.toFixed(2)}%` : '-'}</div></div>
            ${(s.alerts_count || 0) > 0 ? `<div class="val-kpi-card"><div class="val-kpi-label">Alertas</div><div class="val-kpi-val" style="color:var(--accent);">🔔 ${s.alerts_count}</div></div>` : ''}
        </div>
    `;

    if (!entries.length) {
        jnEls.body.innerHTML = `${kpis}<p style="font-size:0.8rem;color:var(--text-secondary);text-align:center;padding:1.2rem;">Nenhuma tese registrada ainda. Use o formulário acima ou clique em <strong>📓 Salvar Tese</strong> no modal de Auditoria.</p>`;
        return;
    }

    const rows = entries.map(e => {
        const retCls = e.return_pct > 0 ? 'good-metric' : (e.return_pct < 0 ? 'bad-metric' : '');
        const retTxt = e.return_pct != null ? `${e.return_pct > 0 ? '+' : ''}${e.return_pct.toFixed(2)}%` : '-';
        const upTxt = e.upside_to_target_pct != null ? `${e.upside_to_target_pct > 0 ? '+' : ''}${e.upside_to_target_pct.toFixed(1)}%` : '-';
        const snapMeta = [
            e.entry_fcf_ev != null ? `FCF/EV ${e.entry_fcf_ev.toFixed(1)}%` : null,
            e.entry_piotroski != null ? `F ${e.entry_piotroski}/9` : null,
            e.entry_risk_tier ? e.entry_risk_tier.toUpperCase() : null,
        ].filter(Boolean).join(' · ');

        const alertsHtml = Array.isArray(e.alerts) && e.alerts.length
            ? `<div>${e.alerts.map(a => `<span class="journal-alert-chip journal-alert-${escapeHTML(a.code || '')}">${escapeHTML(a.label || '')}</span>`).join('')}</div>`
            : '';

        return `
            <tr>
                <td>
                    <strong>${escapeHTML(e.ticker)}</strong>
                    <div style="font-size:0.68rem;color:var(--text-secondary);">${escapeHTML(e.entry_date || '-')} · ${e.days_held ?? 0}d</div>
                    ${alertsHtml}
                </td>
                <td><span class="journal-status-pill journal-status-${escapeHTML(e.status)}">${escapeHTML(e.status.replace('_', ' '))}</span></td>
                <td>${escapeHTML(fmtPrice(e.entry_price, e.market))}</td>
                <td>${(e.status === 'closed_win' || e.status === 'closed_loss') && e.exit_price != null
                    ? `${escapeHTML(fmtPrice(e.exit_price, e.market))}<div style="font-size:0.64rem;color:var(--text-secondary);">Saída ${escapeHTML(e.exit_date || '')}</div>`
                    : escapeHTML(fmtPrice(e.current_price, e.market))}</td>
                <td class="${retCls}"><strong>${escapeHTML(retTxt)}</strong></td>
                <td>${escapeHTML(fmtPrice(e.target_price, e.market))}<div style="font-size:0.66rem;color:var(--text-secondary);">${escapeHTML(upTxt)}</div></td>
                <td style="font-size:0.7rem;color:var(--text-secondary);">${escapeHTML(snapMeta || '-')}</td>
                <td style="max-width:280px;font-size:0.72rem;white-space:normal;">
                    ${e.thesis ? `<div><strong>Tese:</strong> ${escapeHTML(e.thesis)}</div>` : ''}
                    ${e.catalyst ? `<div style="color:var(--accent);"><strong>Cat.:</strong> ${escapeHTML(e.catalyst)}</div>` : ''}
                    ${e.kill_switches ? `<div style="color:var(--c-orange);"><strong>Kill:</strong> ${escapeHTML(e.kill_switches)}</div>` : ''}
                    ${e.outcome_notes ? `<div style="color:var(--text-secondary);"><strong>Nota:</strong> ${escapeHTML(e.outcome_notes)}</div>` : ''}
                </td>
                <td style="white-space:nowrap;">
                    <button type="button" class="news-filter-pill" data-jn-edit="${e.id}" title="Edit thesis">✎</button>
                    <button type="button" class="news-filter-pill" data-jn-del="${e.id}" title="Delete thesis">🗑</button>
                </td>
            </tr>
        `;
    }).join('');

    jnEls.body.innerHTML = `
        ${kpis}
        <div class="table-container">
            <table class="proventos-table">
                <thead>
                    <tr>
                        <th>Ticker</th>
                        <th>Status</th>
                        <th>Entrada</th>
                        <th>Atual</th>
                        <th>Retorno</th>
                        <th>Alvo (Upside)</th>
                        <th>Snapshot</th>
                        <th>Tese / Catalisador / Kill Switch</th>
                        <th>Ações</th>
                    </tr>
                </thead>
                <tbody>${rows}</tbody>
            </table>
        </div>
    `;
}

async function loadJournal() {
    if (!jnEls) return;
    jnEls.body.innerHTML = '<p style="font-size:0.8rem;color:var(--text-secondary);">Loading journal...</p>';
    const qs = journalStatusFilter ? `?status=${encodeURIComponent(journalStatusFilter)}` : '';
    try {
        const resp = await fetch(`${API_BASE}/journal${qs}`);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        renderJournal(data);
    } catch (err) {
        jnEls.body.innerHTML = `<p class="bad-metric" style="font-size:0.8rem;">Failed to load journal: ${escapeHTML(err.message)}</p>`;
    }
}

export function openJournalWithTicker(item = null) {
    if (!jnEls || !jnEls.backdrop) return;
    jnEls.backdrop.style.display = 'flex';
    resetJournalForm();
    if (item && item.ticker) {
        const isBr = String(item.ticker).toUpperCase().endsWith('.SA');
        jnEls.ticker.value = String(item.ticker).toUpperCase().replace('.SA', '');
        jnEls.market.value = isBr ? 'BR' : 'US';
        if (item.price != null) jnEls.entryPrice.value = Number(item.price).toFixed(2);
        if (item.target_price != null && jnEls.targetPrice) jnEls.targetPrice.value = Number(item.target_price).toFixed(2);
        const fcf = item.fcf_ev != null ? item.fcf_ev : item.fcf_ev_3y;
        if (fcf != null) jnEls.entryFcf.value = Number(fcf).toFixed(2);
        if (item.piotroski_score != null) jnEls.entryPio.value = item.piotroski_score;
        if (jnEls.entryRisk && item.risk_tier) jnEls.entryRisk.value = item.risk_tier;
    }
    loadJournal();
}

export function initJournalModal() {
    jnEls = {
        backdrop: document.getElementById('journal-modal'),
        openBtn: document.getElementById('journal-btn'),
        closeBtn: document.getElementById('journal-close-btn'),
        form: document.getElementById('journal-form'),
        body: document.getElementById('journal-body'),
        feedback: document.getElementById('journal-feedback'),
        resetBtn: document.getElementById('jn-reset-btn'),
        id: document.getElementById('jn-id'),
        entryRisk: document.getElementById('jn-entry-risk'),
        ticker: document.getElementById('jn-ticker'),
        market: document.getElementById('jn-market'),
        status: document.getElementById('jn-status'),
        date: document.getElementById('jn-date'),
        entryPrice: document.getElementById('jn-entry-price'),
        targetPrice: document.getElementById('jn-target-price'),
        exitPrice: document.getElementById('jn-exit-price'),
        exitDate: document.getElementById('jn-exit-date'),
        entryFcf: document.getElementById('jn-entry-fcf'),
        entryPio: document.getElementById('jn-entry-pio'),
        thesis: document.getElementById('jn-thesis'),
        catalyst: document.getElementById('jn-catalyst'),
        kills: document.getElementById('jn-kills'),
        outcome: document.getElementById('jn-outcome'),
    };
    if (!jnEls.backdrop) return;

    callbacks.openJournalWithTicker = openJournalWithTicker;

    if (jnEls.openBtn) {
        jnEls.openBtn.addEventListener('click', () => openJournalWithTicker(null));
    }
    if (jnEls.closeBtn) {
        jnEls.closeBtn.addEventListener('click', () => { jnEls.backdrop.style.display = 'none'; });
    }
    jnEls.backdrop.addEventListener('click', (e) => {
        if (e.target === jnEls.backdrop) jnEls.backdrop.style.display = 'none';
    });
    if (jnEls.resetBtn) {
        jnEls.resetBtn.addEventListener('click', resetJournalForm);
    }

    jnEls.backdrop.querySelectorAll('[data-journal-status]').forEach(btn => {
        btn.addEventListener('click', () => {
            journalStatusFilter = btn.dataset.journalStatus || '';
            jnEls.backdrop.querySelectorAll('[data-journal-status]').forEach(b => b.classList.toggle('active', b === btn));
            loadJournal();
        });
    });

    if (jnEls.form) {
        jnEls.form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const numOrNull = (val) => val !== '' && val != null && !isNaN(parseFloat(val)) ? parseFloat(val) : null;
            const intOrNull = (val) => val !== '' && val != null && !isNaN(parseInt(val, 10)) ? parseInt(val, 10) : null;
            const payload = {
                id: intOrNull(jnEls.id.value),
                ticker: jnEls.ticker.value.trim().toUpperCase(),
                market: jnEls.market.value,
                status: jnEls.status.value,
                entry_date: jnEls.date.value || formatIsoDate(new Date()),
                entry_price: numOrNull(jnEls.entryPrice.value),
                target_price: numOrNull(jnEls.targetPrice.value),
                exit_price: jnEls.exitPrice ? numOrNull(jnEls.exitPrice.value) : null,
                exit_date: jnEls.exitDate && jnEls.exitDate.value ? jnEls.exitDate.value : null,
                entry_fcf_ev: numOrNull(jnEls.entryFcf.value),
                entry_piotroski: intOrNull(jnEls.entryPio.value),
                entry_risk_tier: jnEls.entryRisk && jnEls.entryRisk.value ? jnEls.entryRisk.value : null,
                thesis: jnEls.thesis.value.trim(),
                catalyst: jnEls.catalyst.value.trim(),
                kill_switches: jnEls.kills.value.trim(),
                outcome_notes: jnEls.outcome.value.trim(),
            };
            try {
                const resp = await fetch(`${API_BASE}/journal`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', ...getAdminHeaders() },
                    body: JSON.stringify(payload),
                });
                const body = await resp.json().catch(() => ({}));
                if (!resp.ok) throw new Error(body.detail || `HTTP ${resp.status}`);
                resetJournalForm();
                jnEls.feedback.textContent = '✓ Saved!';
                await loadJournal();
                callbacks.refreshUserBadges();
            } catch (err) {
                jnEls.feedback.textContent = `✗ ${err.message}`;
            }
        });
    }

    if (jnEls.body) {
        jnEls.body.addEventListener('click', async (e) => {
            const editBtn = e.target.closest('[data-jn-edit]');
            if (editBtn) {
                const id = parseInt(editBtn.dataset.jnEdit, 10);
                const found = cachedEntries.find(x => x.id === id);
                if (found) populateJournalForm(found);
                return;
            }
            const delBtn = e.target.closest('[data-jn-del]');
            if (delBtn) {
                const id = parseInt(delBtn.dataset.jnDel, 10);
                try {
                    const resp = await fetch(`${API_BASE}/journal/${id}`, {
                        method: 'DELETE',
                        headers: { ...getAdminHeaders() },
                    });
                    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
                    await loadJournal();
                    callbacks.refreshUserBadges();
                } catch (err) {
                    if (jnEls.feedback) jnEls.feedback.textContent = `✗ ${err.message}`;
                }
            }
        });
    }
}

// ============================================================
// Wide-Universe Deep Value Scanner
// ============================================================

function populateScannerIndices(market) {
    if (!scEls || !scEls.indexSelect) return;
    const opts = SCANNER_INDICES[market] || SCANNER_INDICES.BR;
    scEls.indexSelect.innerHTML = opts.map(o => `<option value="${o.value}">${escapeHTML(o.label)}</option>`).join('');
}

function updateScannerProgress(status) {
    if (!scEls || !scEls.progressWrap) return;
    if (!status || (!status.total && !status.running)) {
        scEls.progressWrap.style.display = 'none';
        return;
    }
    scEls.progressWrap.style.display = 'block';
    const pct = status.total > 0 ? Math.min(100, Math.round((status.processed / status.total) * 100)) : 0;
    const label = status.running
        ? `Scanning ${status.index || ''} (${status.market || ''}): ${status.processed}/${status.total} (ok: ${status.succeeded}, fail: ${status.failed})`
        : (status.error
            ? `Scan error: ${status.error}`
            : `Last scan ${status.index || ''} (${status.market || ''}): ${status.succeeded}/${status.total} cached, ${status.failed} failed`);
    scEls.progressText.textContent = label;
    scEls.progressPct.textContent = `${pct}%`;
    scEls.progressBar.style.width = `${pct}%`;
}

function stopScannerPoll() {
    if (scannerPollTimer) {
        clearInterval(scannerPollTimer);
        scannerPollTimer = null;
    }
}

async function pollScannerStatus() {
    try {
        const resp = await fetch(`${API_BASE}/scanner/status`);
        if (!resp.ok) return;
        const st = await resp.json();
        updateScannerProgress(st);
        if (!st.running) {
            stopScannerPoll();
            if (scEls.startBtn) scEls.startBtn.disabled = false;
            loadScannerResults();
        }
    } catch {
        stopScannerPoll();
        if (scEls.startBtn) scEls.startBtn.disabled = false;
    }
}

function startScannerPolling() {
    stopScannerPoll();
    scannerPollTimer = setInterval(pollScannerStatus, 2000);
}

function renderScannerTable(market) {
    const staleBanner = scannerLastStaleCount > 0
        ? `<div class="scanner-stale-banner">⚠ ${scannerLastStaleCount} ativo(s) em cache antigo (sem métricas novas como ADTV/CapEx/Sloan) — clique em <strong>▶ Start Scan</strong> para atualizar automaticamente.</div>`
        : '';
    if (!cachedScanItems.length) {
        scEls.body.innerHTML = `${staleBanner}<p style="font-size:0.8rem;color:var(--text-secondary);text-align:center;padding:1.4rem;">Nenhum ativo encontrado para estes filtros no cache. Clique em <strong>▶ Start Scan</strong> ou relaxe os filtros.</p>`;
        return;
    }

    const sorted = [...cachedScanItems].sort((a, b) => {
        let va = a[scannerSort.col];
        let vb = b[scannerSort.col];
        if (va == null) return 1;
        if (vb == null) return -1;
        if (typeof va === 'string') va = va.toLowerCase();
        if (typeof vb === 'string') vb = vb.toLowerCase();
        if (va < vb) return scannerSort.asc ? -1 : 1;
        if (va > vb) return scannerSort.asc ? 1 : -1;
        return 0;
    });

    const arrow = (col) => scannerSort.col === col ? (scannerSort.asc ? ' ▲' : ' ▼') : '';
    const rows = sorted.map(it => {
        const tkU = String(it.ticker || '').toUpperCase();
        const chk = state.selectedCompareTickers.has(tkU) ? 'checked' : '';
        return `
        <tr>
            <td style="text-align:center;"><input type="checkbox" class="sc-cmp-checkbox" data-sc-cmp="${escapeHTML(it.ticker)}" ${chk} title="Compare (max 4)"></td>
            <td style="text-align:center;"><strong>#${it.dv_rank ?? '-'}</strong></td>
            <td class="ticker-cell clickable" data-sc-audit="${escapeHTML(it.ticker)}">
                ${escapeHTML(it.ticker)}
                <span class="name-sub">${escapeHTML(it.name || '')}</span>
            </td>
            <td>${it.dv_archetype && ARCH_SHORT[it.dv_archetype] ? `<span class="dv-arch-pill">${escapeHTML(ARCH_SHORT[it.dv_archetype])}</span>` : '-'}</td>
            <td>${riskPill(it.risk_tier)}</td>
            <td class="${it.qv_score >= 70 ? 'good-metric' : (it.qv_score != null && it.qv_score < 45 ? 'bad-metric' : '')}"><strong>${escapeHTML(fmtNum(it.qv_score, 1))}</strong></td>
            <td class="${it.quality_score >= 70 ? 'good-metric' : (it.quality_score != null && it.quality_score < 45 ? 'bad-metric' : '')}">${escapeHTML(fmtNum(it.quality_score, 1))}</td>
            <td class="${it.value_score >= 65 ? 'good-metric' : (it.value_score != null && it.value_score < 45 ? 'bad-metric' : '')}">${escapeHTML(fmtNum(it.value_score, 1))}</td>
            <td>${escapeHTML(fmtPrice(it.price, market))}</td>
            <td class="${it.fcf_ev > 8 ? 'good-metric' : (it.fcf_ev <= 0 ? 'bad-metric' : '')}">${escapeHTML(fmtPct(it.fcf_ev))}</td>
            <td class="${it.fcf_ev_3y > 7 ? 'good-metric' : ''}">${escapeHTML(fmtPct(it.fcf_ev_3y))}</td>
            <td>${escapeHTML(it.fcf_consistency || '-')}</td>
            <td class="${it.owner_earnings_ev > 7 ? 'good-metric' : ''}">${escapeHTML(fmtPct(it.owner_earnings_ev))}</td>
            <td class="${it.ebit_ev > 10 ? 'good-metric' : ''}">${escapeHTML(fmtPct(it.ebit_ev))}</td>
            <td class="${it.implied_fcf_growth != null && it.implied_fcf_growth <= 0 ? 'good-metric' : (it.implied_fcf_growth > 12 ? 'bad-metric' : '')}">${escapeHTML(fmtPct(it.implied_fcf_growth, 1))}</td>
            <td class="${it.shareholder_yield > 5 ? 'good-metric' : ''}">${escapeHTML(fmtPct(it.shareholder_yield))}</td>
            <td class="${it.piotroski_score >= 7 ? 'good-metric' : (it.piotroski_score != null && it.piotroski_score < 5 ? 'bad-metric' : '')}">${it.piotroski_score != null ? `${it.piotroski_score}/9` : '-'}</td>
            <td class="${it.debt_ebit != null && it.debt_ebit < 2 ? 'good-metric' : (it.debt_ebit > 3 ? 'bad-metric' : '')}">${escapeHTML(fmtNum(it.debt_ebit))}</td>
            <td style="white-space:nowrap;">
                <button type="button" class="ext-link ext-link-audit" data-sc-audit="${escapeHTML(it.ticker)}" title="Deep Value Audit">🛡️</button>
                <button type="button" class="ext-link ext-link-val" data-sc-val="${escapeHTML(it.ticker)}" title="Intrinsic Valuation">📐</button>
                <button type="button" class="ext-link" data-sc-jn="${escapeHTML(it.ticker)}" title="Save Thesis">📓</button>
                <button type="button" class="ext-link" data-sc-watch="${escapeHTML(it.ticker)}" title="Add to Watchlist">＋</button>
            </td>
        </tr>`;
    }).join('');

    scEls.body.innerHTML = `
        ${staleBanner}
        <div style="display:flex;justify-content:flex-end;margin-bottom:0.35rem;">
            <button type="button" id="sc-compare-btn" class="news-filter-pill active" style="display:${state.selectedCompareTickers.size >= 2 ? 'inline-block' : 'none'};">⚖️ Comparar (${state.selectedCompareTickers.size})</button>
        </div>
        <div class="table-container">
            <table class="proventos-table">
                <thead>
                    <tr>
                        <th style="width:28px;">⚖</th>
                        <th class="scanner-sortable" data-sc-sort="dv_rank">DV Rank${arrow('dv_rank')}</th>
                        <th class="scanner-sortable" data-sc-sort="ticker">Ticker${arrow('ticker')}</th>
                        <th class="scanner-sortable" data-sc-sort="dv_archetype">Arquétipo${arrow('dv_archetype')}</th>
                        <th class="scanner-sortable" data-sc-sort="risk_tier">Risk${arrow('risk_tier')}</th>
                        <th class="scanner-sortable" data-sc-sort="qv_score" title="Quality × Value composite">Q×V${arrow('qv_score')}</th>
                        <th class="scanner-sortable" data-sc-sort="quality_score" title="Quality Score (0..100)">Qual.${arrow('quality_score')}</th>
                        <th class="scanner-sortable" data-sc-sort="value_score" title="Value Score (0..100)">Val.${arrow('value_score')}</th>
                        <th class="scanner-sortable" data-sc-sort="price">Preço${arrow('price')}</th>
                        <th class="scanner-sortable" data-sc-sort="fcf_ev">FCF/EV${arrow('fcf_ev')}</th>
                        <th class="scanner-sortable" data-sc-sort="fcf_ev_3y">FCF 3a${arrow('fcf_ev_3y')}</th>
                        <th>Consist.</th>
                        <th class="scanner-sortable" data-sc-sort="owner_earnings_ev">Owner E/EV${arrow('owner_earnings_ev')}</th>
                        <th class="scanner-sortable" data-sc-sort="ebit_ev">EBIT/EV${arrow('ebit_ev')}</th>
                        <th class="scanner-sortable" data-sc-sort="implied_fcf_growth">Rev. DCF g${arrow('implied_fcf_growth')}</th>
                        <th class="scanner-sortable" data-sc-sort="shareholder_yield">SH Yield${arrow('shareholder_yield')}</th>
                        <th class="scanner-sortable" data-sc-sort="piotroski_score">F-Score${arrow('piotroski_score')}</th>
                        <th class="scanner-sortable" data-sc-sort="debt_ebit">Dív/EBITDA${arrow('debt_ebit')}</th>
                        <th>Ações</th>
                    </tr>
                </thead>
                <tbody>${rows}</tbody>
            </table>
        </div>
    `;
}

async function loadScannerResults() {
    if (!scEls) return;
    const params = new URLSearchParams();
    const market = scEls.marketSelect.value || 'BR';
    params.set('market', market);
    if (scEls.indexSelect.value) params.set('index', scEls.indexSelect.value);
    params.set('strategy', scEls.strategySelect.value || 'deep_value');
    if (scEls.passingCheck.checked) params.set('only_passing', 'true');
    if (scEls.riskSelect.value) params.set('max_risk', scEls.riskSelect.value);
    if (scEls.minFcf.value !== '') params.set('min_fcf_ev', scEls.minFcf.value);
    if (scEls.minPio.value !== '') params.set('min_piotroski', scEls.minPio.value);
    if (scEls.minAdtv && scEls.minAdtv.value !== '') params.set('min_adtv', scEls.minAdtv.value);
    if (scEls.minQuality && scEls.minQuality.value !== '') params.set('min_quality_score', scEls.minQuality.value);
    if (scEls.archetypeSelect && scEls.archetypeSelect.value) params.set('archetype', scEls.archetypeSelect.value);
    if (scEls.dedupeCheck) params.set('dedupe_classes', scEls.dedupeCheck.checked ? 'true' : 'false');
    params.set('limit', '150');

    scEls.body.innerHTML = '<p style="font-size:0.8rem;color:var(--text-secondary);">Querying cached universe...</p>';
    try {
        const resp = await fetch(`${API_BASE}/scanner/results?${params.toString()}`);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        cachedScanItems = Array.isArray(data.items) ? data.items : [];
        scannerLastStaleCount = data.stale_schema_count || 0;
        if (scEls.subtitle) {
            scEls.subtitle.textContent = `Scanned in cache: ${data.total_scanned ?? 0} · DV Pass: ${data.passing_count ?? 0} · Showing: ${data.returned_count ?? 0}`;
        }
        renderScannerTable(market);
    } catch (err) {
        scEls.body.innerHTML = `<p class="bad-metric" style="font-size:0.8rem;">Scanner query failed: ${escapeHTML(err.message)}</p>`;
    }
}

export function initScannerModal() {
    scEls = {
        backdrop: document.getElementById('scanner-modal'),
        openBtn: document.getElementById('scanner-open-btn'),
        closeBtn: document.getElementById('scanner-close-btn'),
        subtitle: document.getElementById('scanner-subtitle'),
        marketSelect: document.getElementById('scanner-market-select'),
        indexSelect: document.getElementById('scanner-index-select'),
        forceCheck: document.getElementById('scanner-force-check'),
        startBtn: document.getElementById('scanner-start-btn'),
        strategySelect: document.getElementById('scanner-strategy-select'),
        riskSelect: document.getElementById('scanner-risk-select'),
        minFcf: document.getElementById('scanner-min-fcf'),
        minPio: document.getElementById('scanner-min-pio'),
        minAdtv: document.getElementById('scanner-min-adtv'),
        minQuality: document.getElementById('scanner-min-quality'),
        archetypeSelect: document.getElementById('scanner-archetype-select'),
        dedupeCheck: document.getElementById('scanner-dedupe-check'),
        passingCheck: document.getElementById('scanner-passing-check'),
        filterBtn: document.getElementById('scanner-filter-btn'),
        exportBtn: document.getElementById('scanner-export-btn'),
        progressWrap: document.getElementById('scanner-progress-wrap'),
        progressText: document.getElementById('scanner-progress-text'),
        progressPct: document.getElementById('scanner-progress-pct'),
        progressBar: document.getElementById('scanner-progress-bar'),
        body: document.getElementById('scanner-body'),
    };
    if (!scEls.backdrop) return;

    populateScannerIndices('BR');

    if (scEls.openBtn) {
        scEls.openBtn.addEventListener('click', () => {
            scEls.backdrop.style.display = 'flex';
            pollScannerStatus();
            loadScannerResults();
        });
    }
    if (scEls.closeBtn) {
        scEls.closeBtn.addEventListener('click', () => {
            stopScannerPoll();
            scEls.backdrop.style.display = 'none';
        });
    }
    scEls.backdrop.addEventListener('click', (e) => {
        if (e.target === scEls.backdrop) {
            stopScannerPoll();
            scEls.backdrop.style.display = 'none';
        }
    });
    scEls.marketSelect.addEventListener('change', () => {
        populateScannerIndices(scEls.marketSelect.value);
        loadScannerResults();
    });
    scEls.indexSelect.addEventListener('change', () => loadScannerResults());
    scEls.strategySelect.addEventListener('change', () => loadScannerResults());
    scEls.riskSelect.addEventListener('change', () => loadScannerResults());
    if (scEls.archetypeSelect) scEls.archetypeSelect.addEventListener('change', () => loadScannerResults());
    if (scEls.dedupeCheck) scEls.dedupeCheck.addEventListener('change', () => loadScannerResults());
    scEls.passingCheck.addEventListener('change', () => loadScannerResults());
    if (scEls.minAdtv) scEls.minAdtv.addEventListener('change', () => loadScannerResults());
    if (scEls.minQuality) scEls.minQuality.addEventListener('change', () => loadScannerResults());
    if (scEls.filterBtn) scEls.filterBtn.addEventListener('click', () => loadScannerResults());
    if (scEls.exportBtn) {
        scEls.exportBtn.addEventListener('click', () => {
            if (!cachedScanItems.length) return;
            exportDataToCSV(cachedScanItems, 'stock');
        });
    }

    if (scEls.startBtn) {
        scEls.startBtn.addEventListener('click', async () => {
            scEls.startBtn.disabled = true;
            try {
                const targetIdx = scEls.indexSelect.value || (scEls.marketSelect.value === 'US' ? 'SP500' : 'IBOV');
                if (!scEls.indexSelect.value) {
                    showToast(`Escaneando índice padrão ${targetIdx}...`, 'info');
                }
                const resp = await fetch(`${API_BASE}/scanner/start`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', ...getAdminHeaders() },
                    body: JSON.stringify({
                        market: scEls.marketSelect.value,
                        index: targetIdx,
                        force: Boolean(scEls.forceCheck.checked),
                    }),
                });
                const st = await resp.json().catch(() => ({}));
                if (!resp.ok) throw new Error(st.detail || `HTTP ${resp.status}`);
                updateScannerProgress(st);
                if (st.running) {
                    startScannerPolling();
                } else {
                    scEls.startBtn.disabled = false;
                    loadScannerResults();
                }
            } catch (err) {
                scEls.startBtn.disabled = false;
                scEls.progressWrap.style.display = 'block';
                scEls.progressText.textContent = `Error: ${err.message}`;
            }
        });
    }

    if (scEls.body) {
        scEls.body.addEventListener('change', (e) => {
            const cmp = e.target.closest('.sc-cmp-checkbox');
            if (!cmp) return;
            const tk = String(cmp.dataset.scCmp || '').toUpperCase();
            if (cmp.checked) {
                if (state.selectedCompareTickers.size >= 4) {
                    cmp.checked = false;
                    showToast('Selecione no máximo 4 ações para comparar.', 'error');
                    return;
                }
                state.selectedCompareTickers.add(tk);
            } else {
                state.selectedCompareTickers.delete(tk);
            }
            const btn = document.getElementById('sc-compare-btn');
            if (btn) {
                btn.style.display = state.selectedCompareTickers.size >= 2 ? 'inline-block' : 'none';
                btn.textContent = `⚖️ Comparar (${state.selectedCompareTickers.size})`;
            }
        });
        scEls.body.addEventListener('click', (e) => {
            const sortTh = e.target.closest('th[data-sc-sort]');
            if (sortTh) {
                const col = sortTh.dataset.scSort;
                if (scannerSort.col === col) scannerSort.asc = !scannerSort.asc;
                else scannerSort = {
                    col,
                    asc: (col === 'dv_rank' || col === 'ticker' || col === 'debt_ebit' || col === 'implied_fcf_growth'),
                };
                renderScannerTable(scEls.marketSelect.value || 'BR');
                return;
            }
            if (e.target.closest('#sc-compare-btn')) {
                const sel = cachedScanItems.filter(it => state.selectedCompareTickers.has(String(it.ticker || '').toUpperCase()));
                if (sel.length < 2) {
                    showToast('Selecione pelo menos 2 ações do scanner para comparar.', 'error');
                    return;
                }
                callbacks.openCompareModal(sel);
                return;
            }
            const auditBtn = e.target.closest('[data-sc-audit]');
            if (auditBtn) {
                const t = auditBtn.dataset.scAudit;
                const it = cachedScanItems.find(x => x.ticker === t) || { ticker: t };
                scEls.backdrop.style.display = 'none';
                callbacks.openAuditModal(t, it);
                return;
            }
            const valBtn = e.target.closest('[data-sc-val]');
            if (valBtn) {
                scEls.backdrop.style.display = 'none';
                callbacks.openValuationModal(valBtn.dataset.scVal, 'auto');
                return;
            }
            const jnBtn = e.target.closest('[data-sc-jn]');
            if (jnBtn) {
                const t = jnBtn.dataset.scJn;
                const it = cachedScanItems.find(x => x.ticker === t) || { ticker: t };
                scEls.backdrop.style.display = 'none';
                callbacks.openJournalWithTicker(it);
                return;
            }
            const watchBtn = e.target.closest('[data-sc-watch]');
            if (watchBtn) {
                const rawTicker = String(watchBtn.dataset.scWatch || '').trim().toUpperCase();
                const isBr = rawTicker.endsWith('.SA');
                const key = isBr ? 'cfg_br' : 'cfg_us';
                const clean = isBr ? rawTicker.replace('.SA', '') : rawTicker;
                const existing = parseCsvTickers(localStorage.getItem(key) || '');
                if (!existing.includes(clean)) {
                    existing.push(clean);
                    localStorage.setItem(key, existing.join(','));
                    watchBtn.textContent = '✓';
                    watchBtn.title = `Added ${clean} to ${key}`;
                } else {
                    watchBtn.textContent = '✓';
                    watchBtn.title = `${clean} is already in ${key}`;
                }
            }
        });
    }
}
