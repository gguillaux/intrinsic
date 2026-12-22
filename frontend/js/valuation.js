/**
 * Intrinsic Valuation Modal (Two-Stage FCFF DCF, Justified P/B, Gordon DDM + 2D sensitivity).
 */
import { API_BASE, callbacks, state } from './state.js';
import { escapeHTML } from './utils.js';

let valModal, valModalTitle, valModalSubtitle, valModalBody, valModelSelect, valCloseBtn;
let valCurrentTicker = null;

export function initValuationModal() {
    valModal = document.getElementById('valuation-modal');
    valModalTitle = document.getElementById('val-modal-title');
    valModalSubtitle = document.getElementById('val-modal-subtitle');
    valModalBody = document.getElementById('val-modal-body');
    valModelSelect = document.getElementById('val-model-select');
    valCloseBtn = document.getElementById('val-close-btn');
    const valAskAiBtn = document.getElementById('val-ask-ai-btn');

    if (valAskAiBtn) {
        valAskAiBtn.addEventListener('click', () => {
            if (!valCurrentTicker) return;
            valModal.style.display = 'none';
            callbacks.openChatWithTicker(valCurrentTicker);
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
        if (overrides) {
            if (overrides.wacc != null && !isNaN(overrides.wacc)) params.set('wacc', overrides.wacc);
            if (overrides.growth != null && !isNaN(overrides.growth)) params.set('growth', overrides.growth);
            if (overrides.terminal_g != null && !isNaN(overrides.terminal_g)) params.set('terminal_g', overrides.terminal_g);
        }
        const resp = await fetch(`${API_BASE}/valuation/${encodeURIComponent(ticker)}?${params.toString()}`);
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);

        // Cache latest valuation (cap at 10 entries) for AI Analyst context
        if (data && data.ticker) {
            state.lastValuations[data.ticker] = data;
            const valKeys = Object.keys(state.lastValuations);
            if (valKeys.length > 10) {
                delete state.lastValuations[valKeys[0]];
            }
            callbacks.notifyChatContextChanged();
        }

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
                ${a.justified_pb != null ? `<span>Justified P/B: <strong>${a.justified_pb}x</strong></span>` : ''}
            </div>
            <div class="val-assumptions-bar">
                <label>${discLabel}<input type="number" step="0.1" id="val-inp-wacc" value="${a.wacc_pct ?? ''}"></label>
                <label>${growLabel}<input type="number" step="0.1" id="val-inp-growth" value="${a.growth_pct ?? ''}"></label>
                ${data.model !== 'ddm' ? `<label>Terminal g (%)<input type="number" step="0.1" id="val-inp-termg" value="${a.terminal_g_pct ?? ''}"></label>` : ''}
                <button type="button" id="val-recalc-btn" class="btn btn-primary" style="align-self:flex-end; padding:0.4rem 0.8rem;">RECALCULATE</button>
            </div>
            ${sensHtml}
        `;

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
