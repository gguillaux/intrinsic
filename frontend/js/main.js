/**
 * Application entry point (ES module).
 * Wires shared callbacks, theme/sidebar boot, endpoint routing, and tab loading.
 */
import { loadAboutPage } from './about.js';
import { initAuditModal, initCompareModal } from './audit.js';
import { exportDataToCSV } from './csv.js';
import { applyViewMode } from './grid.js';
import { initIndicesExplorer } from './indices.js';
import { initJournalModal, initScannerModal } from './journal.js';
import { initNewsControls, parseNewsItems } from './news.js';
import { initPortfolioModal } from './portfolio.js';
import { initSettingsModal } from './settings.js';
import { API_BASE, TAB_CONFIG, callbacks, dom, initDom, state } from './state.js';
import { getFilteredData, initTableEvents, renderTableBody, renderTableHeaders, sortData } from './tables.js';
import { debounce, escapeHTML, getAdminHeaders, showToast } from './utils.js';
import { initValuationModal } from './valuation.js';

function getEndpoint(tabId) {
    let manualTickers = '';
    if ((tabId === 'br-stocks' || tabId === 'us-stocks') && dom.manualAssetsCheckbox && dom.manualAssetsCheckbox.checked) {
        manualTickers = dom.manualAssetsTextarea.value.trim().split(/[\s,]+/).filter(Boolean).join(',');
    }

    if (tabId === 'br-stocks') {
        const strat = (state.stockStrategy === 'acquirer' || state.stockStrategy === 'quality_value') ? state.stockStrategy : 'deep_value';
        if (manualTickers) return `/stocks/br?tickers=${encodeURIComponent(manualTickers)}&strategy=${strat}`;
        if (state.tempIndexOverride['br-stocks']) {
            return `/stocks/br?index=${encodeURIComponent(state.tempIndexOverride['br-stocks'])}&strategy=${strat}`;
        }
        const devConf = localStorage.getItem('cfg_br');
        return devConf ? `/stocks/br?tickers=${encodeURIComponent(devConf)}&strategy=${strat}` : `/stocks/br?index=${encodeURIComponent(dom.indexSelect.value)}&strategy=${strat}`;
    }
    if (tabId === 'us-stocks') {
        const strat = (state.stockStrategy === 'acquirer' || state.stockStrategy === 'quality_value') ? state.stockStrategy : 'deep_value';
        if (manualTickers) return `/stocks/us?tickers=${encodeURIComponent(manualTickers)}&strategy=${strat}`;
        if (state.tempIndexOverride['us-stocks']) {
            return `/stocks/us?index=${encodeURIComponent(state.tempIndexOverride['us-stocks'])}&top=100&strategy=${strat}`;
        }
        const devConf = localStorage.getItem('cfg_us');
        return devConf ? `/stocks/us?tickers=${encodeURIComponent(devConf)}&strategy=${strat}` : `/stocks/us?strategy=${strat}`;
    }
    if (tabId === 'br-fiis') {
        const ntnb = parseFloat(localStorage.getItem('cfg_ntnb')) || 6.00;
        const spread = parseFloat(localStorage.getItem('cfg_spread')) || 4.00;
        const rawSelic = localStorage.getItem('cfg_selic');
        const selicOverride = rawSelic ? parseFloat(rawSelic) : NaN;
        let url;
        if (state.tempIndexOverride['br-fiis']) {
            url = `/fiis/br?index=${encodeURIComponent(state.tempIndexOverride['br-fiis'])}`;
        } else {
            const devConf = localStorage.getItem('cfg_fiis');
            url = devConf ? `/fiis/br?tickers=${encodeURIComponent(devConf)}` : `/fiis/br`;
        }
        url += (url.includes('?') ? '&' : '?') + `ntnb=${ntnb}&spread=${spread}`;
        if (!isNaN(selicOverride)) url += `&selic=${selicOverride}`;
        return url;
    }
    if (tabId === 'us-reits') {
        if (state.tempIndexOverride['us-reits']) {
            return `/reits/us?index=${encodeURIComponent(state.tempIndexOverride['us-reits'])}&top=100`;
        }
        const devConf = localStorage.getItem('cfg_reits');
        return devConf ? `/reits/us?tickers=${encodeURIComponent(devConf)}` : `/reits/us`;
    }
    if (tabId === 'market-news') {
        const params = new URLSearchParams();
        params.set('market', state.currentNewsMarket);
        const fromVal = dom.newsDateFrom ? dom.newsDateFrom.value.trim() : '';
        const toVal = dom.newsDateTo ? dom.newsDateTo.value.trim() : '';
        if (fromVal) params.set('from', fromVal);
        if (toVal) params.set('to', toVal);
        if (state.activeNewsCategories.size > 0 && state.activeNewsCategories.size < 5) {
            params.set('categories', Array.from(state.activeNewsCategories).join(','));
        }
        if (state.selectedNewsTypes.size > 0) {
            params.set('types', Array.from(state.selectedNewsTypes).join(','));
        }
        params.set('limit', '500');
        if (state.currentNewsMarket === 'US') {
            const usWatch = [
                localStorage.getItem('cfg_us') || '',
                localStorage.getItem('cfg_reits') || '',
            ].map(s => s.trim()).filter(Boolean);
            if (usWatch.length) params.set('watch', usWatch.join(','));
        } else {
            const watchParts = [
                localStorage.getItem('cfg_br') || '',
                localStorage.getItem('cfg_fiis') || '',
            ].map(s => s.trim()).filter(Boolean);
            if (watchParts.length) params.set('watch', watchParts.join(','));
            if (dom.indexSelect && dom.indexSelect.value) params.set('index', dom.indexSelect.value);
        }
        return `/news?${params.toString()}`;
    }
    return '';
}

export async function loadTabData(tabId) {
    if (state.currentController) state.currentController.abort();
    state.currentController = new AbortController();

    const config = TAB_CONFIG[tabId];
    dom.pageTitle.textContent = config.title;
    if (tabId === 'br-stocks' || tabId === 'us-stocks') {
        if (state.stockStrategy === 'quality_value') {
            dom.pageSubtitle.textContent = '👑 Quality Barata — Composto Q×V (ROIC vs WACC, Gross Profitability, Margem 4a estável, FCF normalizado & Rev. DCF)';
        } else if (state.stockStrategy === 'deep_value') {
            dom.pageSubtitle.textContent = '💎 Deep Value Seguro — FCF/EV, Owner Earnings, consistência 4a, solvência & piso sobre Rf';
        } else if (state.stockStrategy === 'acquirer') {
            dom.pageSubtitle.textContent = '🛡️ Acquirer + Net Cash — EBIT/EV, caixa líquido % MCap & P/TBV';
        } else {
            dom.pageSubtitle.textContent = config.subtitle;
        }
    } else {
        dom.pageSubtitle.textContent = config.subtitle;
    }

    if (config.type === 'config') {
        if (dom.configSection) dom.configSection.style.display = 'block';
        dom.dataSection.style.display = 'none';
        if (dom.tableStatusBar) dom.tableStatusBar.style.display = 'none';
        if (dom.aboutSection) dom.aboutSection.style.display = 'none';
        dom.filtersContainer.style.display = 'none';
        if (dom.manualAssetsSection) dom.manualAssetsSection.style.display = 'none';
        callbacks.loadIndexExplorer(dom.indexSelect ? dom.indexSelect.value : 'IBOV', false);
        return;
    }
    if (config.type === 'about') {
        dom.configSection.style.display = 'none';
        dom.dataSection.style.display = 'none';
        if (dom.tableStatusBar) dom.tableStatusBar.style.display = 'none';
        if (dom.aboutSection) dom.aboutSection.style.display = 'block';
        dom.filtersContainer.style.display = 'none';
        if (dom.manualAssetsSection) dom.manualAssetsSection.style.display = 'none';
        loadAboutPage();
        return;
    }

    dom.configSection.style.display = 'none';
    dom.dataSection.style.display = 'block';
    if (dom.aboutSection) dom.aboutSection.style.display = 'none';
    dom.filtersContainer.style.display = 'flex';

    if (tabId === 'market-news') {
        state.newsShowAll = false;
        dom.pageSubtitle.textContent = state.currentNewsMarket === 'US'
            ? 'Latest US corporate filings (SEC EDGAR — 8-K, 10-Q, 10-K, Form 4, 13D)'
            : 'Latest corporate and economic announcements (B3)';
        if (dom.newsMarketToggle) dom.newsMarketToggle.style.display = 'flex';
        if (dom.newsRangeBar) dom.newsRangeBar.style.display = 'flex';
        if (dom.newsTypesDropdown) dom.newsTypesDropdown.style.display = 'inline-block';
        if (dom.newsControlsBar) dom.newsControlsBar.style.display = 'flex';
        if (dom.newsProventosBtn) dom.newsProventosBtn.style.display = 'inline-block';
        if (dom.manualAssetsSection) dom.manualAssetsSection.style.display = 'none';
        if (dom.exportBtn) dom.exportBtn.style.display = 'none';
    } else {
        if (dom.newsMarketToggle) dom.newsMarketToggle.style.display = 'none';
        if (dom.newsRangeBar) dom.newsRangeBar.style.display = 'none';
        if (dom.newsTypesDropdown) dom.newsTypesDropdown.style.display = 'none';
        if (dom.newsControlsBar) dom.newsControlsBar.style.display = 'none';
        if (dom.exportBtn) dom.exportBtn.style.display = 'block';
    }

    if (tabId === 'br-stocks' || tabId === 'us-stocks') {
        if (dom.manualAssetsSection) dom.manualAssetsSection.style.display = 'block';
        if (dom.viewToggleBtn) dom.viewToggleBtn.style.display = 'inline-block';
        if (dom.hideMreitsToggle) dom.hideMreitsToggle.style.display = 'none';
        if (dom.strategySelect) {
            dom.strategySelect.style.display = 'inline-block';
            dom.strategySelect.value = state.stockStrategy || 'default';
        }
        if (dom.dvSafeOnlyToggle) {
            dom.dvSafeOnlyToggle.style.display = 'inline-block';
            dom.dvSafeOnlyToggle.classList.toggle('active', state.dvSafeOnly);
        }
        if (dom.scannerOpenBtn) dom.scannerOpenBtn.style.display = 'inline-block';
        if (dom.sectorRankToggle) {
            dom.sectorRankToggle.style.display = 'inline-block';
            dom.sectorRankToggle.classList.toggle('active', state.sectorRankMode);
        }
        if (dom.fiiTypeBar) dom.fiiTypeBar.style.display = 'none';
    } else {
        if (dom.manualAssetsSection) dom.manualAssetsSection.style.display = 'none';
        if (dom.strategySelect) dom.strategySelect.style.display = 'none';
        if (dom.dvSafeOnlyToggle) dom.dvSafeOnlyToggle.style.display = 'none';
        if (dom.scannerOpenBtn) dom.scannerOpenBtn.style.display = 'none';
        if (dom.sectorRankToggle) dom.sectorRankToggle.style.display = 'none';
        if (dom.fiiTypeBar) dom.fiiTypeBar.style.display = tabId === 'br-fiis' ? 'flex' : 'none';
        if (dom.hideMreitsToggle) {
            dom.hideMreitsToggle.style.display = tabId === 'us-reits' ? 'inline-block' : 'none';
            if (tabId === 'us-reits') {
                dom.hideMreitsToggle.classList.toggle('active', state.hideMreits);
                dom.hideMreitsToggle.textContent = state.hideMreits ? '🏠 mREITs HIDDEN' : '🏠 HIDE mREITs';
            }
        }
        if (dom.viewToggleBtn) {
            dom.viewToggleBtn.style.display = (tabId === 'us-reits' || tabId === 'br-fiis') ? 'inline-block' : 'none';
        }
        if (tabId !== 'us-reits' && tabId !== 'br-fiis') state.currentViewMode = 'table';
    }

    if (dom.indexOverrideBanner) {
        const activeIdx = state.tempIndexOverride[tabId];
        if (activeIdx) {
            dom.indexOverrideText.textContent = `📊 Viewing index: ${activeIdx} (temporary — your Settings list is unchanged)`;
            dom.indexOverrideBanner.style.display = 'flex';
        } else {
            dom.indexOverrideBanner.style.display = 'none';
        }
    }

    dom.tableContainer.style.display = 'none';
    if (dom.valuationGrid) dom.valuationGrid.style.display = 'none';
    dom.loader.style.display = 'flex';
    dom.tableBody.innerHTML = '';
    dom.searchInput.value = '';
    state.activeFilters = {};
    state.currentSort = { column: null, asc: true };

    try {
        renderTableHeaders(config.type);
        const endpoint = getEndpoint(tabId);
        const response = await fetch(`${API_BASE}${endpoint}`, { signal: state.currentController.signal });
        if (!response.ok) throw new Error('Network response was not ok');
        const data = await response.json();

        if (tabId === 'market-news') {
            parseNewsItems(data);
            data.sort((a, b) => {
                const wa = a.in_watchlist ? 1 : 0;
                const wb = b.in_watchlist ? 1 : 0;
                if (wa !== wb) return wb - wa;
                return String(b.published_at || '').localeCompare(String(a.published_at || ''));
            });
        }

        state.currentData = data;
        if (config.type === 'stock') {
            if (!state.currentSort.column) {
                state.currentSort = {
                    column: (state.stockStrategy && state.stockStrategy !== 'default') ? 'dv_rank' : 'final_rank',
                    asc: true,
                };
            }
        } else if ((config.type === 'reit' && state.currentTab === 'br-fiis') || state.currentTab === 'us-reits') {
            if (!state.currentSort.column) state.currentSort = { column: 'final_rank', asc: true };
        }
        if (state.currentSort.column) sortData();
        renderTableBody(getFilteredData(), config.type);
        applyViewMode();
    } catch (error) {
        if (error.name === 'AbortError') return;
        let colspan = 16;
        if (config.type === 'reit' && tabId !== 'br-fiis') colspan = 15;
        else if (config.type === 'news') colspan = 7;
        dom.tableBody.innerHTML = `<tr><td colspan="${colspan}" class="bad-metric" style="text-align: center;">Error fetching data: ${escapeHTML(error.message)}</td></tr>`;
    } finally {
        dom.loader.style.display = 'none';
        if (state.currentViewMode !== 'grid' || (tabId !== 'br-stocks' && tabId !== 'us-stocks' && tabId !== 'us-reits' && tabId !== 'br-fiis')) {
            dom.tableContainer.style.display = 'block';
        }
    }
}

async function refreshUserBadges() {
    try {
        const [pfResp, jnResp] = await Promise.all([
            fetch(`${API_BASE}/portfolio`),
            fetch(`${API_BASE}/journal`),
        ]);
        const nextPf = new Set();
        const nextJn = new Set();
        if (pfResp.ok) {
            const pfData = await pfResp.json();
            (pfData.positions || []).forEach(p => {
                const tk = String(p.ticker || '').toUpperCase();
                if (!tk) return;
                nextPf.add(tk);
                nextPf.add(tk.replace('.SA', ''));
            });
        }
        if (jnResp.ok) {
            const jnData = await jnResp.json();
            (jnData.entries || []).forEach(e => {
                if (e.status !== 'active' && e.status !== 'watching') return;
                const tk = String(e.ticker || '').toUpperCase();
                if (!tk) return;
                nextJn.add(tk);
                nextJn.add(tk.replace('.SA', ''));
            });
        }
        state.portfolioTickers = nextPf;
        state.journalTickers = nextJn;
        const cfg = TAB_CONFIG[state.currentTab];
        if (cfg && (cfg.type === 'stock' || cfg.type === 'reit') && state.currentData.length) {
            renderTableBody(getFilteredData(), cfg.type);
        }
    } catch {
        // Non-fatal badge sync
    }
}

document.addEventListener('DOMContentLoaded', () => {
    initDom();

    // Register shared cross-module callbacks
    callbacks.loadTabData = loadTabData;
    callbacks.renderTableHeaders = renderTableHeaders;
    callbacks.renderTableBody = renderTableBody;
    callbacks.getFilteredData = getFilteredData;
    callbacks.applyViewMode = applyViewMode;
    callbacks.refreshUserBadges = refreshUserBadges;

    // Theme & Sidebar boot
    const savedTheme = localStorage.getItem('theme') || 'dark';
    document.body.classList.add(savedTheme === 'light' ? 'theme-light' : 'theme-dark');

    const sidebar = document.getElementById('sidebar');
    const sidebarToggle = document.getElementById('sidebar-toggle');
    if (localStorage.getItem('sidebar_collapsed') === 'true') {
        sidebar.classList.add('collapsed');
        sidebarToggle.textContent = '✕';
    }
    sidebarToggle.addEventListener('click', () => {
        sidebar.classList.toggle('collapsed');
        const isCollapsed = sidebar.classList.contains('collapsed');
        sidebarToggle.textContent = isCollapsed ? '✕' : '☰';
        localStorage.setItem('sidebar_collapsed', isCollapsed);
    });

    // Sync cache config on boot
    const initCacheHours = localStorage.getItem('cfg_cache_hours');
    if (initCacheHours) {
        fetch(`${API_BASE}/cache/config`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', ...getAdminHeaders() },
            body: JSON.stringify({ hours: parseInt(initCacheHours, 10) || 24 }),
        }).catch(err => console.error('Failed to sync cache config on boot', err));
    }

    // Top-level navigation & toolbar bindings
    dom.navItems.forEach(item => {
        item.addEventListener('click', (e) => {
            dom.navItems.forEach(nav => nav.classList.remove('active'));
            e.currentTarget.classList.add('active');
            state.currentTab = e.currentTarget.dataset.tab;
            loadTabData(state.currentTab);
        });
    });

    if (dom.indexSelect) {
        dom.indexSelect.addEventListener('change', () => {
            callbacks.loadIndexExplorer(dom.indexSelect.value, false);
        });
    }
    if (dom.indexOverrideResetBtn) {
        dom.indexOverrideResetBtn.addEventListener('click', () => {
            if (state.tempIndexOverride[state.currentTab]) {
                state.tempIndexOverride[state.currentTab] = null;
                loadTabData(state.currentTab);
            }
        });
    }
    if (dom.refreshBtn) dom.refreshBtn.addEventListener('click', () => loadTabData(state.currentTab));
    if (dom.searchInput) {
        dom.searchInput.addEventListener('input', debounce(() => {
            renderTableBody(getFilteredData(), TAB_CONFIG[state.currentTab].type);
        }, 300));
    }
    if (dom.manualAssetsCheckbox) {
        dom.manualAssetsCheckbox.addEventListener('change', (e) => {
            if (dom.manualAssetsContainer) {
                dom.manualAssetsContainer.style.display = e.target.checked ? 'block' : 'none';
            }
        });
    }
    if (dom.exportBtn) {
        dom.exportBtn.addEventListener('click', () => {
            const filtered = getFilteredData();
            if (!filtered || filtered.length === 0) {
                showToast('No data to export.', 'error');
                return;
            }
            exportDataToCSV(filtered, TAB_CONFIG[state.currentTab].type);
            showToast(`Exported ${filtered.length} rows to CSV.`, 'ok');
        });
    }
    if (dom.clearFiltersBtn) {
        dom.clearFiltersBtn.addEventListener('click', () => {
            if (dom.searchInput) dom.searchInput.value = '';
            state.activeFilters = {};
            state.dvSafeOnly = false;
            localStorage.setItem('stocks_dv_safe_only', 'false');
            if (dom.dvSafeOnlyToggle) dom.dvSafeOnlyToggle.classList.remove('active');
            document.querySelectorAll('.header-filter-input').forEach(inp => { inp.value = ''; });
            const cfg = TAB_CONFIG[state.currentTab];
            if (cfg) {
                renderTableBody(getFilteredData(), cfg.type);
                applyViewMode();
            }
        });
    }
    if (dom.compareOpenBtn) {
        dom.compareOpenBtn.addEventListener('click', () => {
            const selected = state.currentData.filter(it =>
                state.selectedCompareTickers.has(String(it.ticker || '').toUpperCase())
            );
            if (selected.length < 2) {
                showToast('Selecione pelo menos 2 ações para comparar.', 'error');
                return;
            }
            callbacks.openCompareModal(selected);
        });
    }
    // Global keyboard shortcuts: Escape closes topmost open modal; '/' focuses search
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            const modalIds = [
                'compare-modal',
                'audit-modal',
                'valuation-modal',
                'journal-modal',
                'scanner-modal',
                'portfolio-modal',
                'proventos-modal',
                'settings-modal',
            ];
            for (const id of modalIds) {
                const el = document.getElementById(id);
                if (el && el.style.display && el.style.display !== 'none') {
                    el.style.display = 'none';
                    return;
                }
            }
        } else if (e.key === '/' && dom.searchInput) {
            const tag = (document.activeElement?.tagName || '').toUpperCase();
            if (tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT') {
                e.preventDefault();
                dom.searchInput.focus();
            }
        }
    });
    if (dom.strategySelect) {
        dom.strategySelect.value = state.stockStrategy || 'default';
        dom.strategySelect.addEventListener('change', () => {
            state.stockStrategy = dom.strategySelect.value || 'default';
            localStorage.setItem('stocks_strategy', state.stockStrategy);
            if (state.currentTab === 'br-stocks' || state.currentTab === 'us-stocks') {
                loadTabData(state.currentTab);
            }
        });
    }
    if (dom.dvSafeOnlyToggle) {
        dom.dvSafeOnlyToggle.addEventListener('click', () => {
            state.dvSafeOnly = !state.dvSafeOnly;
            localStorage.setItem('stocks_dv_safe_only', String(state.dvSafeOnly));
            dom.dvSafeOnlyToggle.classList.toggle('active', state.dvSafeOnly);
            if (state.currentTab === 'br-stocks' || state.currentTab === 'us-stocks') {
                renderTableBody(getFilteredData(), TAB_CONFIG[state.currentTab].type);
                applyViewMode();
            }
        });
    }
    if (dom.sectorRankToggle) {
        dom.sectorRankToggle.addEventListener('click', () => {
            state.sectorRankMode = !state.sectorRankMode;
            localStorage.setItem('stocks_sector_rank', String(state.sectorRankMode));
            dom.sectorRankToggle.classList.toggle('active', state.sectorRankMode);
            if (state.currentTab === 'br-stocks' || state.currentTab === 'us-stocks') {
                renderTableBody(getFilteredData(), TAB_CONFIG[state.currentTab].type);
            }
        });
    }
    if (dom.fiiTypeBar) {
        dom.fiiTypeBar.querySelectorAll('[data-fii-type]').forEach(btn => {
            btn.addEventListener('click', () => {
                state.fiiTypeFilter = btn.dataset.fiiType || 'all';
                dom.fiiTypeBar.querySelectorAll('[data-fii-type]').forEach(b => {
                    b.classList.toggle('active', b === btn);
                });
                if (state.currentTab === 'br-fiis') {
                    renderTableBody(getFilteredData(), TAB_CONFIG[state.currentTab].type);
                    applyViewMode();
                }
            });
        });
    }
    if (dom.hideMreitsToggle) {
        dom.hideMreitsToggle.addEventListener('click', () => {
            state.hideMreits = !state.hideMreits;
            localStorage.setItem('us_reits_hide_mreits', String(state.hideMreits));
            dom.hideMreitsToggle.classList.toggle('active', state.hideMreits);
            dom.hideMreitsToggle.textContent = state.hideMreits ? '🏠 mREITs HIDDEN' : '🏠 HIDE mREITs';
            if (state.currentTab === 'us-reits') {
                renderTableBody(getFilteredData(), TAB_CONFIG[state.currentTab].type);
                applyViewMode();
            }
        });
    }
    if (dom.viewToggleBtn) {
        dom.viewToggleBtn.addEventListener('click', () => {
            state.currentViewMode = state.currentViewMode === 'table' ? 'grid' : 'table';
            applyViewMode();
        });
    }

    // Initialize feature modules
    initTableEvents();
    initSettingsModal();
    initPortfolioModal();
    initAuditModal();
    initCompareModal();
    initJournalModal();
    initScannerModal();
    initNewsControls();
    initValuationModal();
    initIndicesExplorer();

    // Load initial tab & owned/thesis badges
    refreshUserBadges();
    loadTabData(state.currentTab);
});
