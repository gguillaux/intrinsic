/**
 * Market News Feed: headline parsing, range/type/watchlist controls,
 * 90-day Ticker History Drawer, Proventos Calendar, and Browser Alerts polling.
 */
import { API_BASE, TAB_CONFIG, callbacks, dom, state } from './state.js';
import { buildWatchQuery, escapeHTML, formatIsoDate, getAdminHeaders, safeUrl, showToast } from './utils.js';

function setNewsPresetDays(days) {
    const end = new Date();
    const start = new Date();
    start.setDate(end.getDate() - (days - 1));
    if (dom.newsDateFrom) dom.newsDateFrom.value = formatIsoDate(start);
    if (dom.newsDateTo) dom.newsDateTo.value = formatIsoDate(end);
    if (dom.newsRangeBar) {
        dom.newsRangeBar.querySelectorAll('[data-news-preset]').forEach(btn => {
            btn.classList.toggle('active', Number(btn.dataset.newsPreset) === days);
        });
    }
}

export function parseNewsItems(data) {
    const KNOWN_NEWS_TYPES = [
        'SUMARIO DE DECISOES', 'SUMARIO AGE', 'SUMARIO AGOE', 'SUMARIO AGO',
        'PROPOSTA DA ADMINISTRACAO', 'PROPOSTA AGE', 'PROPOSTA AGOE', 'PROPOSTA AGO',
        'EDITAL DE CONVOCACAO', 'EDITAL AGE', 'EDITAL AGOE', 'EDITAL AGO',
        'ATA DE REUNIAO', 'ATA AGE', 'ATA AGOE', 'ATA AGO', 'ATA RCA', 'ATA',
        'DEMONSTRACOES FINANCEIRAS', 'DEMONST. FINANC.', 'DEMONSTRACAO FINANCEIRA',
        'AVISO AOS ACIONISTAS', 'AVISO AOS DEBENTURISTAS', 'AVISO AOS COTISTAS',
        'FATO RELEVANTE', 'COMUNICADO AO MERCADO',
        'INFORME MENSAL', 'INFORME TRIMESTRAL', 'RELATORIO GERENCIAL',
        'PROVENTOS'
    ];

    data.forEach(item => {
        let datePart = '', timePart = '';
        const pub = item.published_at || '';
        if (pub.includes('T')) {
            datePart = pub.split('T')[0];
            timePart = pub.split('T')[1].split('.')[0];
        } else if (pub.includes(' ')) {
            datePart = pub.split(' ')[0];
            timePart = pub.split(' ')[1].split('.')[0];
        }

        let formattedDate = datePart;
        if (datePart) {
            const parts = datePart.split('-');
            if (parts.length === 3) formattedDate = `${parts[2]}/${parts[1]}/${parts[0]}`;
        }

        let asset = '-';
        let companyName = '';
        let actualNewsType = '-';

        if (item.asset && item.company && item.news_type) {
            // Skip client-side regex parsing when backend already provided parsed fields
            asset = item.asset;
            companyName = item.company;
            actualNewsType = item.news_type;
        } else {
            let headlineStr = item.title || "";

            const tickerMatch = headlineStr.match(/\(([A-Z0-9]+)\)/);
            if (tickerMatch) {
                asset = tickerMatch[1];
                headlineStr = headlineStr.replace(tickerMatch[0], '').replace(/\s+/g, ' ').trim();
            }

            const dashParts = headlineStr.split(' - ');
            companyName = dashParts[0].trim();

            if (dashParts.length > 1 && dashParts[1].trim() !== '') {
                actualNewsType = dashParts[1].trim();
            }

            if (actualNewsType === '-') {
                const upperHeadline = companyName.toUpperCase();
                for (const kt of KNOWN_NEWS_TYPES) {
                    if (upperHeadline.includes(kt)) {
                        actualNewsType = kt;
                        const regexStr = kt.split(' ').join('\\s+');
                        companyName = companyName.replace(new RegExp(regexStr, 'ig'), '').trim();
                        companyName = companyName.replace(/^[-:\s]+|[-:\s]+$/g, '').trim();
                        if (!companyName) companyName = actualNewsType;
                        break;
                    }
                }
            }

            actualNewsType = actualNewsType.replace(/\s*-?\s*\d{2}\/\d{2}\/\d{4}(\s+\d{2}:\d{2})?\s*$/, '').trim();
            actualNewsType = actualNewsType.replace(/\s*-?\s*\d{2}\/\d{4}\s*$/, '').trim();
        }

        item.parsedDate = formattedDate;
        item.parsedTime = timePart;
        // Prefer backend parser (handles -NM/-N1/-N2 suffixes + learned name aliases)
        item.parsedAsset = item.asset || asset;
        item.parsedHeadline = item.company || companyName;
        item.parsedType = item.news_type || actualNewsType;

        // Metrics context summary + full tooltip
        const m = item.metrics;
        if (m && typeof m === 'object') {
            const parts = [];
            if (item.instrument === 'fii' || (m.ticker && m.ticker.includes('11'))) {
                if (m.p_vpa != null) parts.push(`P/VP ${Number(m.p_vpa).toFixed(2)}`);
            } else if (m.pe != null) {
                parts.push(`P/E ${Number(m.pe).toFixed(1)}`);
            } else if (m.p_vpa != null) {
                parts.push(`P/VP ${Number(m.p_vpa).toFixed(2)}`);
            }
            if (m.dividend_yield != null) parts.push(`DY ${Number(m.dividend_yield).toFixed(1)}%`);
            if (m.final_rank != null) parts.push(`#${m.final_rank}`);
            item.parsedContext = parts.length ? parts.join(' · ') : (m.price != null ? `R$ ${Number(m.price).toFixed(2)}` : '-');

            const tip = [m.ticker || item.parsedAsset];
            if (m.price != null) tip.push(`Price: R$ ${Number(m.price).toFixed(2)}`);
            if (m.pe != null) tip.push(`P/E: ${Number(m.pe).toFixed(2)}`);
            if (m.p_vpa != null) tip.push(`P/VP: ${Number(m.p_vpa).toFixed(2)}`);
            if (m.dividend_yield != null) tip.push(`DY: ${Number(m.dividend_yield).toFixed(2)}%`);
            if (m.roic != null) tip.push(`ROIC: ${Number(m.roic).toFixed(1)}%`);
            if (m.final_rank != null) tip.push(`Rank: #${m.final_rank}`);
            if (m.magic_rank != null) tip.push(`Magic: #${m.magic_rank}`);
            item.contextTooltip = tip.join(' | ');
        } else {
            item.parsedContext = '-';
            item.contextTooltip = '';
        }

        item.reactionPct = (item.reaction && item.reaction.pct != null) ? Number(item.reaction.pct) : null;
    });
}


export function initNewsControls() {
    setNewsPresetDays(state.currentNewsMarket === 'US' ? 7 : 1);

    if (dom.newsMarketToggle) {
        dom.newsMarketToggle.querySelectorAll('[data-news-market]').forEach(btn => {
            btn.classList.toggle('active', btn.dataset.newsMarket === state.currentNewsMarket);
            btn.addEventListener('click', () => {
                const mkt = btn.dataset.newsMarket;
                if (mkt === state.currentNewsMarket) return;
                state.currentNewsMarket = mkt;
                localStorage.setItem('news_market', mkt);
                dom.newsMarketToggle.querySelectorAll('[data-news-market]').forEach(b => {
                    b.classList.toggle('active', b.dataset.newsMarket === mkt);
                });
                setNewsPresetDays(mkt === 'US' ? 7 : 1);
                if (state.currentTab === 'market-news') callbacks.loadTabData('market-news');
            });
        });
    }

    if (dom.newsRangeBar) {
        dom.newsRangeBar.querySelectorAll('[data-news-preset]').forEach(btn => {
            btn.addEventListener('click', () => {
                setNewsPresetDays(Number(btn.dataset.newsPreset));
                if (state.currentTab === 'market-news') callbacks.loadTabData('market-news');
            });
        });
    }
    [dom.newsDateFrom, dom.newsDateTo].forEach(inp => {
        if (!inp) return;
        inp.addEventListener('change', () => {
            if (dom.newsRangeBar) {
                dom.newsRangeBar.querySelectorAll('[data-news-preset]').forEach(b => b.classList.remove('active'));
            }
            if (state.currentTab === 'market-news') callbacks.loadTabData('market-news');
        });
    });

    function updateNewsTypesBtnLabel() {
        if (!dom.newsTypesBtn) return;
        dom.newsTypesBtn.textContent = state.selectedNewsTypes.size > 0
            ? `Types (${state.selectedNewsTypes.size}) ▾`
            : 'All Types ▾';
    }
    if (dom.newsTypesBtn && dom.newsTypesMenu) {
        dom.newsTypesBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            dom.newsTypesMenu.style.display = dom.newsTypesMenu.style.display === 'none' ? 'flex' : 'none';
        });
        document.addEventListener('click', (e) => {
            if (dom.newsTypesDropdown && !dom.newsTypesDropdown.contains(e.target)) {
                dom.newsTypesMenu.style.display = 'none';
            }
        });
        dom.newsTypesMenu.querySelectorAll('input[type="checkbox"]').forEach(cb => {
            cb.addEventListener('change', () => {
                if (cb.checked) state.selectedNewsTypes.add(cb.value);
                else state.selectedNewsTypes.delete(cb.value);
                updateNewsTypesBtnLabel();
                callbacks.renderTableBody(callbacks.getFilteredData(), TAB_CONFIG[state.currentTab].type);
            });
        });
        if (dom.newsTypesClear) {
            dom.newsTypesClear.addEventListener('click', () => {
                state.selectedNewsTypes.clear();
                dom.newsTypesMenu.querySelectorAll('input[type="checkbox"]').forEach(cb => { cb.checked = false; });
                updateNewsTypesBtnLabel();
                callbacks.renderTableBody(callbacks.getFilteredData(), TAB_CONFIG[state.currentTab].type);
            });
        }
    }

    if (dom.newsWatchToggle) {
        dom.newsWatchToggle.classList.toggle('active', state.newsWatchOnly);
        dom.newsWatchToggle.addEventListener('click', () => {
            state.newsWatchOnly = !state.newsWatchOnly;
            localStorage.setItem('news_watch_only', String(state.newsWatchOnly));
            dom.newsWatchToggle.classList.toggle('active', state.newsWatchOnly);
            callbacks.renderTableBody(callbacks.getFilteredData(), TAB_CONFIG[state.currentTab].type);
        });
    }

    if (dom.newsEnrichBtn) {
        dom.newsEnrichBtn.addEventListener('click', async () => {
            if (state.currentTab !== 'market-news') return;
            const visible = callbacks.getFilteredData();
            const tickers = [];
            const seen = new Set();
            for (const item of visible) {
                if (item.metrics) continue;
                if (item.instrument && !['stock', 'fii'].includes(item.instrument)) continue;
                let t = item.reaction && item.reaction.ticker ? item.reaction.ticker : null;
                if (!t && item.parsedAsset && item.parsedAsset !== '-') {
                    t = state.currentNewsMarket === 'US'
                        ? item.parsedAsset
                        : (item.instrument === 'fii' ? `${item.parsedAsset}11.SA` : `${item.parsedAsset}3.SA`);
                }
                if (t && !seen.has(t)) { seen.add(t); tickers.push(t); }
            }
            if (tickers.length === 0) return;
            const origLabel = dom.newsEnrichBtn.textContent;
            dom.newsEnrichBtn.disabled = true;
            dom.newsEnrichBtn.textContent = `⏳ Fetching (${Math.min(tickers.length, 25)})...`;
            try {
                await fetch(`${API_BASE}/news/enrich`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', ...getAdminHeaders() },
                    body: JSON.stringify({ tickers: tickers.slice(0, 25), market: state.currentNewsMarket }),
                });
                await callbacks.loadTabData('market-news');
            } catch (e) {
                console.error('News context enrich failed:', e);
            } finally {
                dom.newsEnrichBtn.disabled = false;
                dom.newsEnrichBtn.textContent = origLabel;
            }
        });
    }

    if (dom.newsControlsBar) {
        dom.newsControlsBar.querySelectorAll('[data-news-cat]').forEach(btn => {
            btn.addEventListener('click', () => {
                const cat = btn.dataset.newsCat;
                if (state.activeNewsCategories.has(cat)) {
                    state.activeNewsCategories.delete(cat);
                    btn.classList.remove('active');
                } else {
                    state.activeNewsCategories.add(cat);
                    btn.classList.add('active');
                }
                callbacks.renderTableBody(callbacks.getFilteredData(), TAB_CONFIG[state.currentTab].type);
            });
        });
    }

    let newsAlertTimer = null;
// --- Per-Ticker 90-Day History Drawer ---
const drawerBackdrop = document.getElementById('ticker-drawer-backdrop');
const drawerTitle = document.getElementById('drawer-title');
const drawerSubtitle = document.getElementById('drawer-subtitle');
const drawerStatsBar = document.getElementById('drawer-stats-bar');
const drawerChartWrap = document.getElementById('drawer-chart-wrap');
const drawerTimeline = document.getElementById('drawer-timeline');
const drawerCloseBtn = document.getElementById('drawer-close-btn');
const drawerOpenTabBtn = document.getElementById('drawer-open-tab');
let drawerChartInstance = null;
let drawerCurrentAsset = null;
let drawerCurrentTab = 'br-stocks';

function closeTickerDrawer() {
    if (drawerBackdrop) drawerBackdrop.style.display = 'none';
    if (drawerChartInstance) {
        drawerChartInstance.destroy();
        drawerChartInstance = null;
    }
}

if (drawerCloseBtn) drawerCloseBtn.addEventListener('click', closeTickerDrawer);
if (drawerBackdrop) {
    drawerBackdrop.addEventListener('click', (e) => {
        if (e.target === drawerBackdrop) closeTickerDrawer();
    });
}
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && drawerBackdrop && drawerBackdrop.style.display !== 'none') {
        closeTickerDrawer();
    }
});
if (drawerOpenTabBtn) {
    drawerOpenTabBtn.addEventListener('click', () => {
        if (!drawerCurrentAsset) return;
        const asset = drawerCurrentAsset;
        const targetTab = drawerCurrentTab;
        closeTickerDrawer();
        dom.navItems.forEach(n => n.classList.toggle('active', n.dataset.tab === targetTab));
        state.currentTab = targetTab;
        callbacks.loadTabData(targetTab).then(() => {
            dom.searchInput.value = asset;
            callbacks.renderTableBody(callbacks.getFilteredData(), TAB_CONFIG[state.currentTab].type);
        });
    });
}

async function openTickerDrawer(assetRoot, targetTab, marketOverride = null) {
    if (!drawerBackdrop || !assetRoot) return;
    const mkt = marketOverride || state.currentNewsMarket;
    drawerCurrentAsset = assetRoot;
    drawerCurrentTab = targetTab || (mkt === 'US' ? 'us-stocks' : 'br-stocks');
    drawerTitle.textContent = `${assetRoot} — 90d Filing History`;
    drawerSubtitle.textContent = 'Loading...';
    drawerStatsBar.innerHTML = '';
    drawerChartWrap.style.display = 'none';
    drawerTimeline.innerHTML = '<div style="padding:1rem; color:var(--text-secondary);">Fetching 90-day history...</div>';
    drawerBackdrop.style.display = 'flex';

    try {
        const resp = await fetch(`${API_BASE}/news/ticker/${encodeURIComponent(assetRoot)}?days=90&market=${encodeURIComponent(mkt)}`);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const hist = await resp.json();

        const burstHtml = hist.filing_burst
            ? ' <span class="drawer-burst-badge" title="Last 7 days have >= 3x the prior weekly filing average">🔥 FILING BURST</span>'
            : '';
        const clusterHtml = (hist.insider_summary && hist.insider_summary.insider_cluster)
            ? ' <span class="drawer-cluster-badge" title="2+ distinct insiders executed open-market buys in the last 30 days">🟢 INSIDER BUY CLUSTER</span>'
            : '';
        drawerTitle.innerHTML = `${escapeHTML(hist.ticker || hist.root)}${burstHtml}${clusterHtml}`;
        drawerSubtitle.textContent = `${hist.total} filings in ${hist.days}d · ${hist.last_7d_count} in last 7d (avg ${hist.weekly_avg}/wk)`;

        const bc = hist.by_category || {};
        const m = hist.metrics;
        const curSym = mkt === 'US' ? '$' : 'R$';
        const metricsChip = m && m.price != null
            ? `<span class="news-cat-chip">${curSym} ${Number(m.price).toFixed(2)}${m.pe != null ? ` · P/E ${Number(m.pe).toFixed(1)}` : ''}${m.dividend_yield != null ? ` · DY ${Number(m.dividend_yield).toFixed(1)}%` : ''}</span>`
            : '';
        const adrChip = hist.linked_adr
            ? `<button type="button" id="drawer-adr-link" class="news-filter-pill active" data-adr-ticker="${escapeHTML(hist.linked_adr.ticker)}" data-adr-market="${escapeHTML(hist.linked_adr.market)}">🔗 ${escapeHTML(hist.linked_adr.market)}: ${escapeHTML(hist.linked_adr.ticker)} (${hist.linked_adr.filings_count || 0})</button>`
            : '';
        const insChip = (hist.insider_summary && hist.insider_summary.buy_count > 0)
            ? `<span class="news-cat-chip cat-insider">🟢 ${hist.insider_summary.buy_count} insider buys ($${Number(hist.insider_summary.total_buy_usd || 0).toLocaleString('en-US', { maximumFractionDigits: 0 })})</span>`
            : '';
        drawerStatsBar.innerHTML = `
            <span class="news-cat-chip cat-material">🔴 ${bc.material || 0}</span>
            ${bc.insider ? `<span class="news-cat-chip cat-insider">🟢 ${bc.insider}</span>` : ''}
            <span class="news-cat-chip cat-proventos">🟡 ${bc.proventos || 0}</span>
            <span class="news-cat-chip cat-routine">⚪ ${bc.routine || 0}</span>
            <span class="news-cat-chip cat-other">• ${bc.other || 0}</span>
            ${metricsChip}${insChip}${adrChip}
        `;
        const adrBtn = document.getElementById('drawer-adr-link');
        if (adrBtn) {
            adrBtn.addEventListener('click', () => {
                const nextMkt = adrBtn.dataset.adrMarket;
                const nextSym = adrBtn.dataset.adrTicker;
                openTickerDrawer(nextSym, nextMkt === 'US' ? 'us-stocks' : 'br-stocks', nextMkt);
            });
        }

        // Render 90d sparkline with Chart.js + filing date markers
        if (drawerChartInstance) {
            drawerChartInstance.destroy();
            drawerChartInstance = null;
        }
        if (hist.prices && hist.prices.length >= 2 && typeof Chart !== 'undefined') {
            drawerChartWrap.style.display = 'block';
            const labels = hist.prices.map(p => p.date);
            const closes = hist.prices.map(p => p.close);

            const dateCats = {};
            (hist.items || []).forEach(it => {
                const d = String(it.published_at || '').slice(0, 10);
                if (!d) return;
                const rank = { material: 3, proventos: 2, routine: 1, other: 0 };
                const cur = dateCats[d];
                if (!cur || (rank[it.category] || 0) > (rank[cur] || 0)) {
                    dateCats[d] = it.category || 'other';
                }
            });
            const ptRadii = labels.map(d => (dateCats[d] === 'material' ? 5 : (dateCats[d] === 'proventos' ? 4 : 0)));
            const ptColors = labels.map(d => (dateCats[d] === 'material' ? '#ff5555' : (dateCats[d] === 'proventos' ? '#f1c40f' : 'transparent')));

            const ctx = document.getElementById('drawer-sparkline').getContext('2d');
            drawerChartInstance = new Chart(ctx, {
                type: 'line',
                data: {
                    labels,
                    datasets: [{
                        data: closes,
                        borderColor: '#00ff9f',
                        borderWidth: 1.5,
                        fill: false,
                        tension: 0.15,
                        pointRadius: ptRadii,
                        pointBackgroundColor: ptColors,
                        pointBorderColor: ptColors,
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { display: false } },
                    scales: {
                        x: { display: false },
                        y: {
                            ticks: { color: '#8b949e', font: { size: 10 } },
                            grid: { color: 'rgba(255,255,255,0.06)' },
                        }
                    }
                }
            });
        }

        // Render timeline
        const CAT_ICON = { material: '🔴', proventos: '🟡', routine: '⚪', other: '•' };
        if (!hist.items || hist.items.length === 0) {
            drawerTimeline.innerHTML = '<div style="padding:1rem; color:var(--text-secondary);">No filings found in the last 90 days.</div>';
        } else {
            drawerTimeline.innerHTML = hist.items.map(it => {
                const dt = String(it.published_at || '').replace('T', ' ').slice(0, 16);
                const cat = it.category || 'other';
                const icon = CAT_ICON[cat] || '•';
                return `<div class="drawer-timeline-item">
                    <div class="drawer-timeline-meta">
                        <span>${escapeHTML(dt)}</span>
                        <span class="news-cat-chip cat-${cat}">${icon} ${escapeHTML(cat)}</span>
                    </div>
                    <a href="${safeUrl(it.link)}" target="_blank" rel="noopener noreferrer" class="drawer-timeline-link">${escapeHTML(it.news_type || it.title || '-')}</a>
                </div>`;
            }).join('');
        }
    } catch (err) {
        drawerSubtitle.textContent = 'Error loading history';
        drawerTimeline.innerHTML = `<div class="bad-metric" style="padding:1rem;">${escapeHTML(err.message)}</div>`;
    }
}

// --- Proventos Calendar Modal (PR 5) ---
const proventosModal = document.getElementById('proventos-modal');
const proventosBody = document.getElementById('proventos-body');
const proventosCloseBtn = document.getElementById('proventos-close-btn');
const proventosRefreshBtn = document.getElementById('proventos-refresh-btn');
const proventosSortBtn = document.getElementById('proventos-sort-btn');
let proventosCache = [];
let proventosSortByYield = false;


function renderProventosTable() {
    if (!proventosBody) return;
    if (!proventosCache.length) {
        proventosBody.innerHTML = '<div style="padding:1.25rem; color:var(--text-secondary);">No recent or upcoming proventos found for your watchlist.</div>';
        return;
    }
    const sorted = [...proventosCache].sort((a, b) => {
        if (proventosSortByYield) return (b.yield_pct ?? -1) - (a.yield_pct ?? -1);
        return String(b.data_com || '').localeCompare(String(a.data_com || ''));
    });
    const fmtD = (iso) => iso ? iso.split('-').reverse().join('/') : '-';
    const rowsHtml = sorted.map(p => {
        const upTag = p.is_upcoming ? ' <span class="news-live-tag">UPCOMING</span>' : '';
        const yld = p.yield_pct != null ? `${Number(p.yield_pct).toFixed(2)}%` : '-';
        const sym = p.currency === 'USD' ? '$' : 'R$';
        return `<tr>
            <td style="font-weight:600;">${escapeHTML(p.ticker.replace('.SA', ''))}${upTag}</td>
            <td><span class="news-cat-chip cat-proventos">${escapeHTML(p.kind)}</span></td>
            <td>${sym} ${Number(p.value_gross).toFixed(4)}</td>
            <td class="good-metric">${sym} ${Number(p.value_net).toFixed(4)}</td>
            <td class="good-metric">${yld}</td>
            <td>${fmtD(p.data_com)}</td>
            <td>${fmtD(p.pay_date)}</td>
        </tr>`;
    }).join('');
    proventosBody.innerHTML = `<table class="proventos-table">
        <thead><tr><th>Ticker</th><th>Kind</th><th>Gross</th><th>Net</th><th>Yield</th><th>Data-Com</th><th>Pay Date</th></tr></thead>
        <tbody>${rowsHtml}</tbody>
    </table>`;
}

async function loadProventosCalendar(forceRefresh = false) {
    if (!proventosModal || !proventosBody) return;
    proventosModal.style.display = 'flex';
    proventosBody.innerHTML = '<div style="padding:1.25rem; color:var(--text-secondary);">Fetching watchlist proventos from Fundamentus...</div>';
    try {
        const params = buildWatchQuery();
        if (forceRefresh) params.set('refresh', 'true');
        const resp = await fetch(`${API_BASE}/news/proventos?${params.toString()}`, {
            headers: forceRefresh ? { ...getAdminHeaders() } : {},
        });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        proventosCache = await resp.json();
        renderProventosTable();
    } catch (err) {
        proventosBody.innerHTML = `<div class="bad-metric" style="padding:1rem;">${escapeHTML(err.message)}</div>`;
    }
}

if (dom.newsProventosBtn) dom.newsProventosBtn.addEventListener('click', () => loadProventosCalendar(false));
if (proventosRefreshBtn) proventosRefreshBtn.addEventListener('click', () => loadProventosCalendar(true));
if (proventosCloseBtn) proventosCloseBtn.addEventListener('click', () => { proventosModal.style.display = 'none'; });
if (proventosModal) {
    proventosModal.addEventListener('click', (e) => {
        if (e.target === proventosModal) proventosModal.style.display = 'none';
    });
}
if (proventosSortBtn) {
    proventosSortBtn.addEventListener('click', () => {
        proventosSortByYield = !proventosSortByYield;
        proventosSortBtn.textContent = proventosSortByYield ? 'Sort: Yield %' : 'Sort: Data-Com';
        renderProventosTable();
    });
}

// --- Browser Notifications Polling (PR 6) ---
async function pollNewsAlerts() {
    if (!state.newsAlertsEnabled || typeof Notification === 'undefined' || Notification.permission !== 'granted') return;
    try {
        const sinceId = parseInt(localStorage.getItem('news_alert_last_id') || '0', 10) || 0;
        const params = buildWatchQuery();
        params.set('since_id', String(sinceId));
        params.set('categories', 'material');
        const resp = await fetch(`${API_BASE}/news/new?${params.toString()}`);
        if (!resp.ok) return;
        const payload = await resp.json();
        if (payload.latest_id && payload.latest_id > sinceId) {
            localStorage.setItem('news_alert_last_id', String(payload.latest_id));
        }
        (payload.items || []).forEach(item => {
            const title = `🔴 ${item.asset || 'B3'} — ${item.news_type || 'Fato Relevante'}`;
            const body = item.company || item.title || '';
            const n = new Notification(title, { body });
            if (item.link) {
                n.onclick = () => { window.open(item.link, '_blank'); n.close(); };
            }
        });
    } catch (e) {
        console.debug('News alert poll skipped:', e);
    }
}

function syncNewsAlertsState() {
    if (dom.newsAlertsBtn) {
        dom.newsAlertsBtn.classList.toggle('active', state.newsAlertsEnabled);
        dom.newsAlertsBtn.textContent = state.newsAlertsEnabled ? '🔔 Alerts ON' : '🔔 Alerts';
    }
    if (newsAlertTimer) {
        clearInterval(newsAlertTimer);
        newsAlertTimer = null;
    }
    if (state.newsAlertsEnabled) {
        pollNewsAlerts();
        newsAlertTimer = setInterval(pollNewsAlerts, 120000); // every 2 min
    }
}

if (dom.newsAlertsBtn) {
    dom.newsAlertsBtn.addEventListener('click', async () => {
        if (!state.newsAlertsEnabled) {
            if (typeof Notification === 'undefined') {
                showToast('Browser notifications are not supported in this browser.', 'error');
                return;
            }
            const perm = Notification.permission === 'granted'
                ? 'granted'
                : await Notification.requestPermission();
            if (perm !== 'granted') return;
            state.newsAlertsEnabled = true;
        } else {
            state.newsAlertsEnabled = false;
        }
        localStorage.setItem('news_alerts_enabled', String(state.newsAlertsEnabled));
        syncNewsAlertsState();
    });
}
syncNewsAlertsState();

callbacks.openTickerDrawer = openTickerDrawer;
}
