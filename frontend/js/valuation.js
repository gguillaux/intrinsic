/**
 * Intrinsic Valuation Modal (Two-Stage FCFF DCF, Justified P/B, Gordon DDM + 2D sensitivity).
 */
import { API_BASE, callbacks } from './state.js';
import { escapeHTML } from './utils.js';

let valModal, valModalTitle, valModalSubtitle, valModalBody, valModelSelect, valCloseBtn;
let valCurrentTicker = null;
let valLastData = null;
let valHistoryChart = null;

export function initValuationModal() {
    valModal = document.getElementById('valuation-modal');
    valModalTitle = document.getElementById('val-modal-title');
    valModalSubtitle = document.getElementById('val-modal-subtitle');
    valModalBody = document.getElementById('val-modal-body');
    valModelSelect = document.getElementById('val-model-select');
    valCloseBtn = document.getElementById('val-close-btn');
    const valAuditBtn = document.getElementById('val-audit-btn');
    const valJournalBtn = document.getElementById('val-journal-btn');

    if (valAuditBtn) {
        valAuditBtn.addEventListener('click', () => {
            if (!valCurrentTicker) return;
            valModal.style.display = 'none';
            callbacks.openAuditModal(valCurrentTicker);
        });
    }
    if (valJournalBtn) {
        valJournalBtn.addEventListener('click', () => {
            if (!valCurrentTicker) return;
            valModal.style.display = 'none';
            callbacks.openJournalWithTicker({
                ticker: (valLastData && valLastData.ticker) || valCurrentTicker,
                price: valLastData ? valLastData.current_price : null,
                target_price: valLastData ? valLastData.fair_value_base : null,
            });
        });
    }
    if (valCloseBtn) valCloseBtn.addEventListener('click', () => { valModal.style.display = 'none'; });
    if (valModal) {
        valModal.addEventListener('click', (e) => {
            if (e.target === valModal) valModal.style.display = 'none';
        });
    }
    if (valModelSelect) {
        valModelSelect.addEventListener('change', () => {
            if (valCurrentTicker) openValuationModal(valCurrentTicker, valModelSelect.value);
        });
    }

    callbacks.openValuationModal = openValuationModal;
}

export async function openValuationModal(ticker, model = 'auto', overrides = null) {
    if (!valModal || !ticker) return;
    valCurrentTicker = ticker;
    if (valModelSelect && !overrides) valModelSelect.value = model;
    valModalTitle.textContent = `📐 ${ticker} — Intrinsic Valuation`;
    valModalSubtitle.textContent = 'Computing valuation with live financials & macro rates...';
    valModalBody.innerHTML = '<div style="padding:1.5rem; color:var(--text-secondary);">Running valuation model...</div>';
    valModal.style.display = 'flex';

    try {
        const params = new URLSearchParams({ model });
        const lsNtnb = parseFloat(localStorage.getItem('cfg_ntnb') || '');
        const lsSpread = parseFloat(localStorage.getItem('cfg_spread') || '');
        const lsSelic = parseFloat(localStorage.getItem('cfg_selic') || '');
        const lsIpca = parseFloat(localStorage.getItem('cfg_ipca') || '');
        if (!isNaN(lsNtnb)) params.set('ntnb', lsNtnb);
        if (!isNaN(lsSpread)) params.set('spread', lsSpread);
        if (!isNaN(lsSelic)) params.set('selic', lsSelic);
        if (!isNaN(lsIpca)) params.set('ipca', lsIpca);
        if (overrides) {
            if (overrides.wacc != null && !isNaN(overrides.wacc)) params.set('wacc', overrides.wacc);
            if (overrides.growth != null && !isNaN(overrides.growth)) params.set('growth', overrides.growth);
            if (overrides.terminal_g != null && !isNaN(overrides.terminal_g)) params.set('terminal_g', overrides.terminal_g);
        }
        const resp = await fetch(`${API_BASE}/valuation/${encodeURIComponent(ticker)}?${params.toString()}`);
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
        valLastData = data;

        const curSym = data.currency === 'BRL' ? 'R$' : '$';
        const fmtP = (v) => (v != null ? `${curSym} ${Number(v).toFixed(2)}` : '-');
        const mos = Number(data.margin_of_safety_pct || 0);
        const mosCls = mos >= 0 ? 'good-metric' : 'bad-metric';
        const mosSign = mos > 0 ? '+' : '';
        const macroInfo = data.macro ? `${data.macro.rf_source}: ${data.macro.rf_pct}%` : '';

        valModalTitle.textContent = `📐 ${data.ticker} — ${data.company_name || ''}`;
        valModalSubtitle.textContent = `${data.model_label} · ${macroInfo}${data.tv_share_pct != null ? ` · TV Share: ${data.tv_share_pct}%` : ''}`;

        const warnHtml = (data.warnings || []).length
            ? `<div class="val-warning-box">⚠️ ${data.warnings.map(w => escapeHTML(w)).join(' ')}</div>`
            : '';

        const a = data.assumptions || {};
        const cc = data.cross_checks || {};
        const discLabel = data.model === 'justified_pb' ? 'Cost of Equity Ke (%)' : (data.model === 'ddm' ? 'Discount Rate (%)' : 'WACC (%)');
        const growLabel = data.model === 'justified_pb' ? 'Normalized ROE (%)' : (data.model === 'ddm' ? 'Div Growth (%)' : '5y FCF Growth (%)');

        const sens = data.sensitivity;
        let sensHtml = '';
        if (sens && sens.rows && sens.rows.length) {
            const headCols = sens.col_headers.map(h => `<th>${escapeHTML(h)}</th>`).join('');
            const bodyRows = sens.rows.map(r => {
                const cells = r.values.map(v => {
                    if (v == null) return '<td style="color:var(--text-secondary)">—</td>';
                    const cls = v >= data.current_price ? 'val-cell-good' : 'val-cell-bad';
                    return `<td class="${cls}">${fmtP(v)}</td>`;
                }).join('');
                return `<tr><th>${escapeHTML(r.label)}</th>${cells}</tr>`;
            }).join('');
            sensHtml = `
                <div style="margin-top:1rem;">
                    <div style="font-size:0.78rem; color:var(--text-secondary); margin-bottom:0.4rem;">
                        2D SENSITIVITY (${escapeHTML(sens.row_label)} ↓ × ${escapeHTML(sens.col_label)} →) vs Current ${fmtP(data.current_price)}
                    </div>
                    <table class="proventos-table val-sens-table">
                        <thead><tr><th>${escapeHTML(sens.row_label)} \\ ${escapeHTML(sens.col_label)}</th>${headCols}</tr></thead>
                        <tbody>${bodyRows}</tbody>
                    </table>
                </div>`;
        }

        valModalBody.innerHTML = `
            ${warnHtml}
            <div class="val-kpi-grid">
                <div class="val-kpi-card"><div class="val-kpi-label">Current Price</div><div class="val-kpi-val">${fmtP(data.current_price)}</div></div>
                <div class="val-kpi-card"><div class="val-kpi-label">Bear (P20)</div><div class="val-kpi-val">${fmtP(data.fair_value_bear)}</div></div>
                <div class="val-kpi-card val-kpi-base"><div class="val-kpi-label">Base Fair Value</div><div class="val-kpi-val">${fmtP(data.fair_value_base)}</div></div>
                <div class="val-kpi-card"><div class="val-kpi-label">Bull (P80)</div><div class="val-kpi-val">${fmtP(data.fair_value_bull)}</div></div>
                <div class="val-kpi-card"><div class="val-kpi-label">Margin of Safety</div><div class="val-kpi-val ${mosCls}">${mosSign}${mos.toFixed(1)}%</div></div>
            </div>
            <div class="val-crosschecks">
                <span>Graham Number: <strong>${fmtP(cc.graham_number)}</strong></span>
                <span>Bazin Ceiling (6%): <strong>${fmtP(cc.bazin_price)}</strong></span>
                ${(data.fair_value_bear != null && data.current_price > 0) ? `<span>MoS Bear (P20): <strong class="${data.fair_value_bear >= data.current_price ? 'good-metric' : 'bad-metric'}">${(((data.fair_value_bear - data.current_price) / data.current_price) * 100).toFixed(1)}%</strong></span>` : ''}
                ${data.implied_growth_pct != null ? `<span>Reverse DCF (Implied 5y FCF Growth): <strong>${Number(data.implied_growth_pct).toFixed(1)}%/yr</strong></span>` : ''}
                ${a.justified_pb != null ? `<span>Justified P/B: <strong>${a.justified_pb}x</strong></span>` : ''}
            </div>
            <div class="val-assumptions-bar">
                <label>${discLabel}<input type="number" step="0.1" id="val-inp-wacc" value="${a.wacc_pct ?? ''}"></label>
                <label>${growLabel}<input type="number" step="0.1" id="val-inp-growth" value="${a.growth_pct ?? ''}"></label>
                ${data.model !== 'ddm' ? `<label>Terminal g (%)<input type="number" step="0.1" id="val-inp-termg" value="${a.terminal_g_pct ?? ''}"></label>` : ''}
                <button type="button" id="val-recalc-btn" class="btn btn-primary" style="align-self:flex-end; padding:0.4rem 0.8rem;">RECALCULATE</button>
            </div>
            ${sensHtml}
            <div id="val-history-wrap" class="val-history-wrap" style="display: none;">
                <canvas id="val-history-chart"></canvas>
            </div>
        `;

        // Load daily snapshot history sparkline if >= 2 snapshots exist
        fetch(`${API_BASE}/history/${encodeURIComponent(data.ticker)}?days=180`)
            .then(r => (r.ok ? r.json() : null))
            .then(hist => {
                if (!hist || !Array.isArray(hist.snapshots) || hist.snapshots.length < 2) return;
                if (typeof Chart === 'undefined') return;
                const wrap = document.getElementById('val-history-wrap');
                const canvas = document.getElementById('val-history-chart');
                if (!wrap || !canvas) return;
                const metricKey = data.model === 'dcf' ? 'pe' : 'p_vpa';
                const valid = hist.snapshots.filter(s => s[metricKey] != null);
                if (valid.length < 2) return;
                wrap.style.display = 'block';
                if (valHistoryChart) { valHistoryChart.destroy(); valHistoryChart = null; }
                valHistoryChart = new Chart(canvas.getContext('2d'), {
                    type: 'line',
                    data: {
                        labels: valid.map(s => s.snap_date),
                        datasets: [{
                            label: metricKey === 'pe' ? 'Historical P/E' : 'Historical P/VP',
                            data: valid.map(s => s[metricKey]),
                            borderColor: '#00ff9f',
                            borderWidth: 1.5,
                            pointRadius: 2,
                            fill: false,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: { legend: { display: true, labels: { color: '#9ca3af', font: { size: 10 } } } },
                        scales: {
                            x: { ticks: { color: '#9ca3af', font: { size: 9 }, maxTicksLimit: 6 } },
                            y: { ticks: { color: '#9ca3af', font: { size: 9 } }, grid: { color: 'rgba(255,255,255,0.06)' } },
                        },
                    },
                });
            })
            .catch(() => {});

        const recalcBtn = document.getElementById('val-recalc-btn');
        if (recalcBtn) {
            recalcBtn.addEventListener('click', () => {
                const w = parseFloat(document.getElementById('val-inp-wacc')?.value);
                const g = parseFloat(document.getElementById('val-inp-growth')?.value);
                const tg = parseFloat(document.getElementById('val-inp-termg')?.value);
                openValuationModal(ticker, valModelSelect ? valModelSelect.value : data.model, {
                    wacc: w,
                    growth: g,
                    terminal_g: tg,
                });
            });
        }
    } catch (err) {
        valModalSubtitle.textContent = 'Valuation unavailable for current model';
        valModalBody.innerHTML = `<div class="bad-metric" style="padding:1.25rem;">${escapeHTML(err.message)}</div>`;
    }
}
