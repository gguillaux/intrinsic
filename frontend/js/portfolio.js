/**
 * Portfolio Mode Modal: manage local SQLite positions, view consolidated BRL/USD
 * value, unrealized P&L, Yield on Cost (YoC), projected annual income, and
 * sector/class allocation chart.
 */
import { API_BASE, callbacks } from './state.js';
import { escapeHTML, getAdminHeaders } from './utils.js';

let modalEl, bodyEl, closeBtn, formEl, feedbackEl, allocChart = null;

function fmtBRL(v) {
    return Number(v || 0).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

function fmtUSD(v) {
    return Number(v || 0).toLocaleString('en-US', { style: 'currency', currency: 'USD' });
}

function renderPortfolio(summary) {
    if (!bodyEl) return;
    const positions = summary.positions || [];
    const pnlCls = summary.total_pnl_brl >= 0 ? 'good-metric' : 'bad-metric';
    const pnlSign = summary.total_pnl_brl > 0 ? '+' : '';

    const kpisHtml = `
        <div class="val-kpi-grid" style="margin-bottom: 0.9rem;">
            <div class="val-kpi-card"><div class="val-kpi-label">Consolidated (BRL)</div><div class="val-kpi-val">${fmtBRL(summary.consolidated_brl)}</div></div>
            <div class="val-kpi-card"><div class="val-kpi-label">US Exposure (USD)</div><div class="val-kpi-val">${fmtUSD(summary.total_usd)}</div></div>
            <div class="val-kpi-card"><div class="val-kpi-label">Unrealized P&amp;L</div><div class="val-kpi-val ${pnlCls}">${pnlSign}${fmtBRL(summary.total_pnl_brl)} (${pnlSign}${Number(summary.total_pnl_pct || 0).toFixed(1)}%)</div></div>
            <div class="val-kpi-card"><div class="val-kpi-label">Weighted YoC</div><div class="val-kpi-val good-metric">${Number(summary.weighted_yoc_pct || 0).toFixed(2)}%</div></div>
            <div class="val-kpi-card val-kpi-base"><div class="val-kpi-label">Proj. Annual Income</div><div class="val-kpi-val good-metric">${fmtBRL(summary.projected_annual_income_brl)}</div></div>
        </div>
    `;

    if (!positions.length) {
        bodyEl.innerHTML = `${kpisHtml}<div style="padding: 1rem; color: var(--text-secondary); text-align: center;">No positions yet. Add a ticker above to track P&amp;L, YoC, and projected income.</div>`;
        if (allocChart) { allocChart.destroy(); allocChart = null; }
        return;
    }

    const highRiskBanner = (summary.high_risk_count || 0) > 0
        ? `<div class="scanner-stale-banner" style="border-color:rgba(217,75,43,0.65);color:var(--c-orange);background:rgba(217,75,43,0.1);">⚠️ ${summary.high_risk_count} posição(ões) em <strong>Risco Alto</strong> — revise os fundamentos e kill switches.</div>`
        : '';

    const rowsHtml = positions.map(p => {
        const fmtP = p.currency === 'USD' ? fmtUSD : fmtBRL;
        const rowPnlCls = p.pnl >= 0 ? 'good-metric' : 'bad-metric';
        const sign = p.pnl > 0 ? '+' : '';
        const flagsTip = Array.isArray(p.risk_flags) && p.risk_flags.length ? p.risk_flags.join(', ') : '';
        let riskHtml = '-';
        if (p.risk_tier === 'low') riskHtml = `<span class="dv-risk-pill dv-risk-low" title="${escapeHTML(flagsTip || 'Low risk')}">🟢</span>`;
        else if (p.risk_tier === 'moderate') riskHtml = `<span class="dv-risk-pill dv-risk-moderate" title="${escapeHTML(flagsTip || 'Moderate risk')}">🟡</span>`;
        else if (p.risk_tier === 'high') riskHtml = `<span class="dv-risk-pill dv-risk-high" title="${escapeHTML(flagsTip || 'High risk')}">🔴</span>`;
        return `<tr>
            <td style="font-weight: 600;">${escapeHTML(p.ticker)}<div style="font-size:0.65rem;color:var(--text-secondary);">${escapeHTML(p.sector || '')}</div></td>
            <td>${escapeHTML(p.asset_class)}</td>
            <td style="text-align:center;">${riskHtml}</td>
            <td>${Number(p.quantity).toLocaleString('en-US', { maximumFractionDigits: 4 })}</td>
            <td>${fmtP(p.avg_price)}</td>
            <td>${p.current_price != null ? fmtP(p.current_price) : '-'}</td>
            <td>${fmtP(p.market_value)}</td>
            <td class="${rowPnlCls}">${sign}${p.pnl_pct.toFixed(1)}%</td>
            <td class="good-metric">${p.yield_on_cost_pct != null ? p.yield_on_cost_pct.toFixed(2) + '%' : '-'}</td>
            <td class="good-metric">${fmtP(p.projected_annual_income)}</td>
            <td style="white-space:nowrap;">
                ${(p.asset_class === 'br-stocks' || p.asset_class === 'us-stocks') ? `<button type="button" class="news-filter-pill" data-pf-audit="${escapeHTML(p.ticker)}" title="Audit">🛡️</button>` : ''}
                <button type="button" class="news-filter-pill" data-pf-val="${escapeHTML(p.ticker)}" title="Valuation">📐</button>
                <button type="button" class="news-filter-pill" data-del-pos="${escapeHTML(p.ticker)}" title="Delete position">✕</button>
            </td>
        </tr>`;
    }).join('');

    bodyEl.innerHTML = `
        ${highRiskBanner}
        ${kpisHtml}
        <div class="portfolio-layout">
            <div class="table-container" style="flex: 1; min-width: 0; max-height: 300px; overflow-y: auto;">
                <table class="proventos-table">
                    <thead><tr><th>Ticker</th><th>Class</th><th>Risk</th><th>Qty</th><th>Avg</th><th>Price</th><th>Value</th><th>P&amp;L</th><th>YoC</th><th>Inc/yr</th><th></th></tr></thead>
                    <tbody>${rowsHtml}</tbody>
                </table>
            </div>
            <div class="portfolio-chart-wrap">
                <div style="font-size: 0.7rem; color: var(--text-secondary); margin-bottom: 0.35rem; text-align: center;">ALLOCATION BY CLASS (FX ${Number(summary.fx_usd_brl || 5.5).toFixed(2)})</div>
                <canvas id="portfolio-alloc-chart" width="180" height="180"></canvas>
            </div>
        </div>
    `;

    bodyEl.querySelectorAll('[data-pf-audit]').forEach(btn => {
        btn.addEventListener('click', () => {
            if (modalEl) modalEl.style.display = 'none';
            callbacks.openAuditModal(btn.dataset.pfAudit);
        });
    });
    bodyEl.querySelectorAll('[data-pf-val]').forEach(btn => {
        btn.addEventListener('click', () => {
            if (modalEl) modalEl.style.display = 'none';
            callbacks.openValuationModal(btn.dataset.pfVal, 'auto');
        });
    });
    bodyEl.querySelectorAll('[data-del-pos]').forEach(btn => {
        btn.addEventListener('click', async () => {
            const tk = btn.dataset.delPos;
            try {
                const resp = await fetch(`${API_BASE}/portfolio/${encodeURIComponent(tk)}`, {
                    method: 'DELETE',
                    headers: { ...getAdminHeaders() },
                });
                if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
                await loadPortfolio();
                callbacks.refreshUserBadges();
            } catch (err) {
                if (feedbackEl) feedbackEl.textContent = `Delete failed: ${err.message}`;
            }
        });
    });

    const canvas = document.getElementById('portfolio-alloc-chart');
    if (canvas && typeof Chart !== 'undefined') {
        if (allocChart) { allocChart.destroy(); allocChart = null; }
        const entries = Object.entries(summary.by_class || {}).filter(([, v]) => v > 0);
        if (entries.length) {
            allocChart = new Chart(canvas.getContext('2d'), {
                type: 'doughnut',
                data: {
                    labels: entries.map(([k]) => k),
                    datasets: [{
                        data: entries.map(([, v]) => v),
                        backgroundColor: ['#00ff9f', '#38bdf8', '#f59e0b', '#c084fc'],
                        borderColor: '#0a0e14',
                        borderWidth: 1.5,
                    }],
                },
                options: {
                    responsive: false,
                    cutout: '58%',
                    plugins: {
                        legend: {
                            position: 'bottom',
                            labels: { color: '#9ca3af', font: { size: 10 }, boxWidth: 10 },
                        },
                    },
                },
            });
        }
    }
}

async function loadPortfolio() {
    if (!bodyEl) return;
    bodyEl.innerHTML = '<div style="padding: 1rem; color: var(--text-secondary);">Loading portfolio...</div>';
    try {
        const resp = await fetch(`${API_BASE}/portfolio`);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const summary = await resp.json();
        renderPortfolio(summary);
    } catch (err) {
        bodyEl.innerHTML = `<div class="bad-metric" style="padding: 1rem;">${escapeHTML(err.message)}</div>`;
    }
}

export function initPortfolioModal() {
    modalEl = document.getElementById('portfolio-modal');
    bodyEl = document.getElementById('portfolio-body');
    closeBtn = document.getElementById('portfolio-close-btn');
    formEl = document.getElementById('portfolio-form');
    feedbackEl = document.getElementById('portfolio-feedback');
    const openBtn = document.getElementById('portfolio-btn');

    if (openBtn && modalEl) {
        openBtn.addEventListener('click', () => {
            modalEl.style.display = 'flex';
            loadPortfolio();
        });
    }
    if (closeBtn && modalEl) {
        closeBtn.addEventListener('click', () => { modalEl.style.display = 'none'; });
    }
    if (modalEl) {
        modalEl.addEventListener('click', (e) => {
            if (e.target === modalEl) modalEl.style.display = 'none';
        });
    }
    if (formEl) {
        formEl.addEventListener('submit', async (e) => {
            e.preventDefault();
            const ticker = (document.getElementById('pf-ticker')?.value || '').trim().toUpperCase();
            const quantity = parseFloat(document.getElementById('pf-qty')?.value);
            const avgPrice = parseFloat(document.getElementById('pf-avg')?.value);
            const assetClass = document.getElementById('pf-class')?.value || null;
            if (!ticker || isNaN(quantity) || quantity <= 0 || isNaN(avgPrice) || avgPrice < 0) {
                if (feedbackEl) feedbackEl.textContent = 'Enter a valid ticker, quantity > 0, and avg price >= 0.';
                return;
            }
            if (feedbackEl) feedbackEl.textContent = 'Saving...';
            try {
                const resp = await fetch(`${API_BASE}/portfolio`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', ...getAdminHeaders() },
                    body: JSON.stringify({ ticker, quantity, avg_price: avgPrice, asset_class: assetClass }),
                });
                const data = await resp.json().catch(() => ({}));
                if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
                formEl.reset();
                if (feedbackEl) feedbackEl.textContent = `Saved ${data.ticker}.`;
                await loadPortfolio();
                callbacks.refreshUserBadges();
            } catch (err) {
                if (feedbackEl) feedbackEl.textContent = `Save failed: ${err.message}`;
            }
        });
    }
}
