document.addEventListener('DOMContentLoaded', () => {
    const API_BASE = "http://localhost:8000/api";
    
    // UI Elements
    const navItems = document.querySelectorAll('.nav-item');
    const pageTitle = document.getElementById('page-title');
    const pageSubtitle = document.getElementById('page-subtitle');
    const tableHeaderRow = document.getElementById('table-header-row');
    const tableFilterRow = document.getElementById('table-filter-row');
    const tableBody = document.getElementById('table-body');
    const loader = document.getElementById('loader');
    const tableContainer = document.getElementById('table-view');
    const refreshBtn = document.getElementById('refresh-btn');
    const exportBtn = document.getElementById('export-btn');
    const searchInput = document.getElementById('search-input');
    const indexSelect = document.getElementById('index-select');
    const configSection = document.getElementById('config-section');
    const dataSection = document.getElementById('data-section');
    const aboutSection = document.getElementById('about-section');
    const aboutContent = document.getElementById('about-content');
    const filtersContainer = document.getElementById('filters-container');
    const newsMarketToggle = document.getElementById('news-market-toggle');
    let currentNewsMarket = localStorage.getItem('news_market') || 'BR';
    const newsRangeBar = document.getElementById('news-range-bar');
    const newsDateFrom = document.getElementById('news-date-from');
    const newsDateTo = document.getElementById('news-date-to');
    const newsTypesDropdown = document.getElementById('news-types-dropdown');
    const newsTypesBtn = document.getElementById('news-types-btn');
    const newsTypesMenu = document.getElementById('news-types-menu');
    const newsTypesClear = document.getElementById('news-types-clear');
    const newsControlsBar = document.getElementById('news-controls-bar');
    const newsWatchToggle = document.getElementById('news-watch-toggle');
    const newsEnrichBtn = document.getElementById('news-enrich-btn');
    const newsProventosBtn = document.getElementById('news-proventos-btn');
    const newsAlertsBtn = document.getElementById('news-alerts-btn');
    let newsWatchOnly = localStorage.getItem('news_watch_only') === 'true';
    let newsAlertsEnabled = localStorage.getItem('news_alerts_enabled') === 'true';
    let newsAlertTimer = null;
    const activeNewsCategories = new Set(['material', 'insider', 'proventos', 'routine', 'other']);
    const selectedNewsTypes = new Set();
    let newsShowAll = false;
    const NEWS_PAGE_SIZE = 200;

    function formatIsoDate(d) {
        const y = d.getFullYear();
        const m = String(d.getMonth() + 1).padStart(2, '0');
        const day = String(d.getDate()).padStart(2, '0');
        return `${y}-${m}-${day}`;
    }

    function setNewsPresetDays(days) {
        const end = new Date();
        const start = new Date();
        start.setDate(end.getDate() - (days - 1));
        if (newsDateFrom) newsDateFrom.value = formatIsoDate(start);
        if (newsDateTo) newsDateTo.value = formatIsoDate(end);
        if (newsMarketToggle) {
            newsMarketToggle.querySelectorAll('[data-news-market]').forEach(btn => {
                btn.classList.toggle('active', btn.dataset.newsMarket === currentNewsMarket);
                btn.addEventListener('click', () => {
                    const mkt = btn.dataset.newsMarket;
                    if (mkt === currentNewsMarket) return;
                    currentNewsMarket = mkt;
                    localStorage.setItem('news_market', mkt);
                    newsMarketToggle.querySelectorAll('[data-news-market]').forEach(b => {
                        b.classList.toggle('active', b.dataset.newsMarket === mkt);
                    });
                    // SEC watchlist filings are less frequent than whole-market B3, so default to 7d on US
                    setNewsPresetDays(mkt === 'US' ? 7 : 1);
                    if (currentTab === 'market-news') loadTabData('market-news');
                });
            });
        }

        if (newsRangeBar) {
            newsRangeBar.querySelectorAll('[data-news-preset]').forEach(btn => {
                btn.classList.toggle('active', Number(btn.dataset.newsPreset) === days);
            });
        }
    }
    setNewsPresetDays(1);
    const themeToggleBtn = document.getElementById('theme-toggle-btn');
    const viewToggleBtn = document.getElementById('view-toggle-btn');
    const valuationGrid = document.getElementById('valuation-grid');
    
    const manualAssetsSection = document.getElementById('manual-assets-section');
    const manualAssetsCheckbox = document.getElementById('manual-assets-checkbox');
    const manualAssetsContainer = document.getElementById('manual-assets-input-container');
    const manualAssetsTextarea = document.getElementById('manual-assets-textarea');

    let currentTab = 'br-stocks';
    let originalColKeys = [];
    // In-memory temporary index view per tab (resets on reload; never touches localStorage defaults)
    const tempIndexOverride = { 'br-stocks': null, 'br-fiis': null, 'us-stocks': null, 'us-reits': null };
    const indexOverrideBanner = document.getElementById('index-override-banner');
    const indexOverrideText = document.getElementById('index-override-text');
    const indexOverrideResetBtn = document.getElementById('index-override-reset-btn');
    let currentData = [];
    let currentSort = { column: null, asc: true };
    let currentNewsType = '';
    let activeFilters = {};
    let currentViewMode = 'table'; // 'table' or 'grid'
    let donutChartInstances = []; // Track Chart.js instances for cleanup
    let currentController = null;

    function debounce(fn, ms) {
        let timer;
        return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), ms); };
    }

    const TAB_CONFIG = {
        'br-stocks': { title: 'BR Stocks', subtitle: 'Focus on Earnings Yield, Magic Formula, Low P/FCF, P/E, and ROIC', type: 'stock' },
        'us-stocks': { title: 'US Stocks', subtitle: 'Focus on Earnings Yield, Magic Formula, Low P/FCF, P/E, and ROIC', type: 'stock' },
        'br-fiis': { title: 'BR FIIs', subtitle: 'Focus on High Dividend Yield and Price to Book (P/VPA)', type: 'reit' },
        'us-reits': { title: 'US REITs', subtitle: 'Focus on Earnings Yield, Magic Formula, Low P/FCF, P/E, and ROIC', type: 'stock' },
        'b3-indices': { title: 'B3 Indices Configuration', subtitle: 'Select active index for BR Stocks tab', type: 'config' },
        'market-news': { title: 'Market News Feed', subtitle: 'Latest corporate and economic announcements (B3)', type: 'news' },
        'about-app': { title: 'About Intrinsic', subtitle: 'Architecture, features, and documentation', type: 'about' }
    };

    function getEndpoint(tabId) {
        let manualTickers = '';
        if ((tabId === 'br-stocks' || tabId === 'us-stocks') && manualAssetsCheckbox && manualAssetsCheckbox.checked) {
            manualTickers = manualAssetsTextarea.value.trim().split(/[\\s,]+/).filter(x => x).join(',');
        }

        if (tabId === 'br-stocks') {
            if (manualTickers) return `/stocks/br?tickers=${manualTickers}`;
            if (tempIndexOverride['br-stocks']) {
                return `/stocks/br?index=${encodeURIComponent(tempIndexOverride['br-stocks'])}`;
            }
            const devConf = localStorage.getItem('cfg_br');
            return devConf ? `/stocks/br?tickers=${devConf}` : `/stocks/br?index=${indexSelect.value}`;
        }
        if (tabId === 'us-stocks') {
            if (manualTickers) return `/stocks/us?tickers=${manualTickers}`;
            if (tempIndexOverride['us-stocks']) {
                return `/stocks/us?index=${encodeURIComponent(tempIndexOverride['us-stocks'])}&top=100`;
            }
            const devConf = localStorage.getItem('cfg_us');
            return devConf ? `/stocks/us?tickers=${devConf}` : `/stocks/us`;
        }
        if (tabId === 'br-fiis') {
            const ntnb = parseFloat(localStorage.getItem('cfg_ntnb')) || 6.00;
            const spread = parseFloat(localStorage.getItem('cfg_spread')) || 4.00;
            const rawSelic = localStorage.getItem('cfg_selic');
            const selicOverride = rawSelic ? parseFloat(rawSelic) : NaN;
            let url;
            if (tempIndexOverride['br-fiis']) {
                url = `/fiis/br?index=${encodeURIComponent(tempIndexOverride['br-fiis'])}`;
            } else {
                const devConf = localStorage.getItem('cfg_fiis');
                url = devConf ? `/fiis/br?tickers=${devConf}` : `/fiis/br`;
            }
            url += (url.includes('?') ? '&' : '?') + `ntnb=${ntnb}&spread=${spread}`;
            if (!isNaN(selicOverride)) {
                url += `&selic=${selicOverride}`;
            }
            return url;
        }
        if (tabId === 'us-reits') {
            if (tempIndexOverride['us-reits']) {
                return `/reits/us?index=${encodeURIComponent(tempIndexOverride['us-reits'])}&top=100`;
            }
            const devConf = localStorage.getItem('cfg_reits');
            return devConf ? `/reits/us?tickers=${devConf}` : `/reits/us`;
        }
        if (tabId === 'market-news') {
            const params = new URLSearchParams();
            params.set('market', currentNewsMarket);
            const fromVal = newsDateFrom ? newsDateFrom.value.trim() : '';
            const toVal = newsDateTo ? newsDateTo.value.trim() : '';
            if (fromVal) params.set('from', fromVal);
            if (toVal) params.set('to', toVal);
            if (activeNewsCategories.size > 0 && activeNewsCategories.size < 5) {
                params.set('categories', Array.from(activeNewsCategories).join(','));
            }
            if (selectedNewsTypes.size > 0) {
                params.set('types', Array.from(selectedNewsTypes).join(','));
            }
            params.set('limit', '500');
            if (currentNewsMarket === 'US') {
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
                if (indexSelect && indexSelect.value) params.set('index', indexSelect.value);
            }
            return `/news?${params.toString()}`;
        }
        return null;
    }

    // Initialize
    const savedTheme = localStorage.getItem('theme') || 'dark';
    document.body.classList.add(`theme-${savedTheme}`);

    // Sidebar collapse toggle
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
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ hours: parseInt(initCacheHours, 10) || 24 })
        }).catch(err => console.error("Failed to sync cache config on boot", err));
    }

    bindEvents();
    loadTabData(currentTab);

    function bindEvents() {
        navItems.forEach(item => {
            item.addEventListener('click', (e) => {
                navItems.forEach(nav => nav.classList.remove('active'));
                e.currentTarget.classList.add('active');
                currentTab = e.currentTarget.dataset.tab;
                loadTabData(currentTab);
            });
        });

        indexSelect.addEventListener('change', () => {
            loadIndexExplorer(indexSelect.value, false);
        });

        if (indexOverrideResetBtn) {
            indexOverrideResetBtn.addEventListener('click', () => {
                if (tempIndexOverride[currentTab]) {
                    tempIndexOverride[currentTab] = null;
                    loadTabData(currentTab);
                }
            });
        }

        refreshBtn.addEventListener('click', () => {
            loadTabData(currentTab);
        });

        if (newsMarketToggle) {
            newsMarketToggle.querySelectorAll('[data-news-market]').forEach(btn => {
                btn.classList.toggle('active', btn.dataset.newsMarket === currentNewsMarket);
                btn.addEventListener('click', () => {
                    const mkt = btn.dataset.newsMarket;
                    if (mkt === currentNewsMarket) return;
                    currentNewsMarket = mkt;
                    localStorage.setItem('news_market', mkt);
                    newsMarketToggle.querySelectorAll('[data-news-market]').forEach(b => {
                        b.classList.toggle('active', b.dataset.newsMarket === mkt);
                    });
                    // SEC watchlist filings are less frequent than whole-market B3, so default to 7d on US
                    setNewsPresetDays(mkt === 'US' ? 7 : 1);
                    if (currentTab === 'market-news') loadTabData('market-news');
                });
            });
        }

        if (newsRangeBar) {
            newsRangeBar.querySelectorAll('[data-news-preset]').forEach(btn => {
                btn.addEventListener('click', () => {
                    setNewsPresetDays(Number(btn.dataset.newsPreset));
                    if (currentTab === 'market-news') loadTabData('market-news');
                });
            });
        }
        [newsDateFrom, newsDateTo].forEach(inp => {
            if (!inp) return;
            inp.addEventListener('change', () => {
                if (newsMarketToggle) {
            newsMarketToggle.querySelectorAll('[data-news-market]').forEach(btn => {
                btn.classList.toggle('active', btn.dataset.newsMarket === currentNewsMarket);
                btn.addEventListener('click', () => {
                    const mkt = btn.dataset.newsMarket;
                    if (mkt === currentNewsMarket) return;
                    currentNewsMarket = mkt;
                    localStorage.setItem('news_market', mkt);
                    newsMarketToggle.querySelectorAll('[data-news-market]').forEach(b => {
                        b.classList.toggle('active', b.dataset.newsMarket === mkt);
                    });
                    // SEC watchlist filings are less frequent than whole-market B3, so default to 7d on US
                    setNewsPresetDays(mkt === 'US' ? 7 : 1);
                    if (currentTab === 'market-news') loadTabData('market-news');
                });
            });
        }

        if (newsRangeBar) {
                    newsRangeBar.querySelectorAll('[data-news-preset]').forEach(b => b.classList.remove('active'));
                }
                if (currentTab === 'market-news') loadTabData('market-news');
            });
        });

        function updateNewsTypesBtnLabel() {
            if (!newsTypesBtn) return;
            newsTypesBtn.textContent = selectedNewsTypes.size > 0
                ? `Types (${selectedNewsTypes.size}) ▾`
                : 'All Types ▾';
        }
        if (newsTypesBtn && newsTypesMenu) {
            newsTypesBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                newsTypesMenu.style.display = newsTypesMenu.style.display === 'none' ? 'flex' : 'none';
            });
            document.addEventListener('click', (e) => {
                if (newsTypesDropdown && !newsTypesDropdown.contains(e.target)) {
                    newsTypesMenu.style.display = 'none';
                }
            });
            newsTypesMenu.querySelectorAll('input[type="checkbox"]').forEach(cb => {
                cb.addEventListener('change', () => {
                    if (cb.checked) selectedNewsTypes.add(cb.value);
                    else selectedNewsTypes.delete(cb.value);
                    updateNewsTypesBtnLabel();
                    renderTableBody(getFilteredData(), TAB_CONFIG[currentTab].type);
                });
            });
            if (newsTypesClear) {
                newsTypesClear.addEventListener('click', () => {
                    selectedNewsTypes.clear();
                    newsTypesMenu.querySelectorAll('input[type="checkbox"]').forEach(cb => { cb.checked = false; });
                    updateNewsTypesBtnLabel();
                    renderTableBody(getFilteredData(), TAB_CONFIG[currentTab].type);
                });
            }
        }

        if (newsWatchToggle) {
            newsWatchToggle.classList.toggle('active', newsWatchOnly);
            newsWatchToggle.addEventListener('click', () => {
                newsWatchOnly = !newsWatchOnly;
                localStorage.setItem('news_watch_only', String(newsWatchOnly));
                newsWatchToggle.classList.toggle('active', newsWatchOnly);
                renderTableBody(getFilteredData(), TAB_CONFIG[currentTab].type);
            });
        }

        if (newsEnrichBtn) {
            newsEnrichBtn.addEventListener('click', async () => {
                if (currentTab !== 'market-news') return;
                const visible = getFilteredData();
                const tickers = [];
                const seen = new Set();
                for (const item of visible) {
                    if (item.metrics) continue;
                    if (item.instrument && !['stock', 'fii'].includes(item.instrument)) continue;
                    let t = item.reaction && item.reaction.ticker ? item.reaction.ticker : null;
                    if (!t && item.parsedAsset && item.parsedAsset !== '-') {
                        if (currentNewsMarket === 'US') {
                            t = item.parsedAsset;
                        } else {
                            t = item.instrument === 'fii' ? `${item.parsedAsset}11.SA` : `${item.parsedAsset}3.SA`;
                        }
                    }
                    if (t && !seen.has(t)) {
                        seen.add(t);
                        tickers.push(t);
                    }
                }
                if (tickers.length === 0) return;
                const origLabel = newsEnrichBtn.textContent;
                newsEnrichBtn.disabled = true;
                newsEnrichBtn.textContent = `⏳ Fetching (${Math.min(tickers.length, 25)})...`;
                try {
                    await fetch(`${API_BASE}/news/enrich`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ tickers: tickers.slice(0, 25), market: currentNewsMarket }),
                    });
                    await loadTabData('market-news');
                } catch (e) {
                    console.error('News context enrich failed:', e);
                } finally {
                    newsEnrichBtn.disabled = false;
                    newsEnrichBtn.textContent = origLabel;
                }
            });
        }

        if (newsControlsBar) {
            newsControlsBar.querySelectorAll('[data-news-cat]').forEach(btn => {
                btn.addEventListener('click', () => {
                    const cat = btn.dataset.newsCat;
                    if (activeNewsCategories.has(cat)) {
                        activeNewsCategories.delete(cat);
                        btn.classList.remove('active');
                    } else {
                        activeNewsCategories.add(cat);
                        btn.classList.add('active');
                    }
                    renderTableBody(getFilteredData(), TAB_CONFIG[currentTab].type);
                });
            });
        }

        searchInput.addEventListener('input', debounce((e) => {
            renderTableBody(getFilteredData(), TAB_CONFIG[currentTab].type);
        }, 300));

        if (themeToggleBtn) {
            // Settings Modal UI bindings
            const settingsBtn = document.getElementById('settings-btn');
            const settingsModal = document.getElementById('settings-modal');
            const settingsSave = document.getElementById('settings-save');
            const settingsCancel = document.getElementById('settings-cancel');
            const clearCacheBtn = document.getElementById('clear-cache-btn');
            const cCache = document.getElementById('config-cache-hours');
            const cNtnb = document.getElementById('config-ntnb');
            const cSpread = document.getElementById('config-spread');
            const cIpca = document.getElementById('config-ipca');
            const cSelic = document.getElementById('config-selic');

            // --- Excel-like 4-column Ticker Sheet ---
            const SHEET_COLS = ['cfg_br', 'cfg_us', 'cfg_fiis', 'cfg_reits'];
            const SHEET_PLACEHOLDERS = {
                cfg_br: 'PETR4',
                cfg_us: 'AAPL',
                cfg_fiis: 'HGLG11',
                cfg_reits: 'O',
            };
            const sheetData = { cfg_br: [], cfg_us: [], cfg_fiis: [], cfg_reits: [] };
            const sheetSortDir = { cfg_br: null, cfg_us: null, cfg_fiis: null, cfg_reits: null }; // 'asc' | 'desc' | null

            function parseCsvTickers(raw) {
                if (!raw) return [];
                const seen = new Set();
                const out = [];
                raw.split(/[\r\n,;\t]+/).forEach(tok => {
                    const clean = tok.trim().toUpperCase();
                    if (clean && !seen.has(clean)) {
                        seen.add(clean);
                        out.push(clean);
                    }
                });
                return out;
            }

            function renderSheetColumn(cfgKey, focusIdx = null) {
                const container = document.querySelector(`[data-cells-for="${cfgKey}"]`);
                const countEl = document.querySelector(`[data-count-for="${cfgKey}"]`);
                if (!container) return;

                const vals = sheetData[cfgKey];
                const nonEmpty = vals.filter(v => v.trim() !== '');
                if (countEl) countEl.textContent = String(nonEmpty.length);

                // Always keep one trailing blank row for quick typing/pasting
                if (vals.length === 0 || vals[vals.length - 1].trim() !== '') {
                    vals.push('');
                }

                container.innerHTML = '';
                const colIdx = SHEET_COLS.indexOf(cfgKey);

                vals.forEach((val, rowIdx) => {
                    const row = document.createElement('div');
                    row.className = 'ticker-cell-row';

                    const num = document.createElement('span');
                    num.className = 'ticker-row-num';
                    num.textContent = String(rowIdx + 1);

                    const inp = document.createElement('input');
                    inp.type = 'text';
                    inp.className = 'ticker-cell-input';
                    inp.value = val;
                    inp.placeholder = rowIdx === vals.length - 1 ? SHEET_PLACEHOLDERS[cfgKey] : '';
                    inp.dataset.cfgKey = cfgKey;
                    inp.dataset.rowIdx = String(rowIdx);

                    inp.addEventListener('input', () => {
                        const upper = inp.value.toUpperCase();
                        if (inp.value !== upper) {
                            const pos = inp.selectionStart;
                            inp.value = upper;
                            inp.setSelectionRange(pos, pos);
                        }
                        sheetData[cfgKey][rowIdx] = upper.trim();
                        if (countEl) {
                            countEl.textContent = String(sheetData[cfgKey].filter(v => v.trim() !== '').length);
                        }
                        // Auto-append a fresh blank row as soon as the user types in the last row
                        if (rowIdx === sheetData[cfgKey].length - 1 && upper.trim() !== '') {
                            sheetData[cfgKey].push('');
                            renderSheetColumn(cfgKey, rowIdx);
                            const nextInp = container.querySelector(`input[data-row-idx="${rowIdx}"]`);
                            if (nextInp) {
                                nextInp.focus();
                                nextInp.setSelectionRange(nextInp.value.length, nextInp.value.length);
                            }
                        }
                    });

                    inp.addEventListener('keydown', (e) => {
                        if (e.key === 'Enter' || e.key === 'ArrowDown') {
                            e.preventDefault();
                            if (rowIdx === sheetData[cfgKey].length - 1 && sheetData[cfgKey][rowIdx].trim() !== '') {
                                sheetData[cfgKey].push('');
                                renderSheetColumn(cfgKey, rowIdx + 1);
                            } else {
                                const target = container.querySelector(`input[data-row-idx="${rowIdx + 1}"]`);
                                if (target) target.focus();
                            }
                        } else if (e.key === 'ArrowUp') {
                            e.preventDefault();
                            const target = container.querySelector(`input[data-row-idx="${rowIdx - 1}"]`);
                            if (target) target.focus();
                        } else if (e.key === 'Backspace' && inp.value === '' && sheetData[cfgKey].length > 1) {
                            e.preventDefault();
                            sheetData[cfgKey].splice(rowIdx, 1);
                            renderSheetColumn(cfgKey, Math.max(0, rowIdx - 1));
                        }
                    });

                    // Excel / Google Sheets multi-row (and multi-column!) paste handler
                    inp.addEventListener('paste', (e) => {
                        const clip = (e.clipboardData || window.clipboardData).getData('text');
                        if (!clip) return;
                        const hasMulti = /[\r\n\t,;]/.test(clip);
                        if (!hasMulti) return;
                        e.preventDefault();

                        const lines = clip.split(/\r?\n/).filter(l => l.trim() !== '');
                        // Detect multi-column tab-separated Excel block
                        const isMultiCol = lines.some(l => l.includes('\t'));
                        if (isMultiCol) {
                            lines.forEach((line, offset) => {
                                const cells = line.split('\t');
                                cells.forEach((cellVal, cOff) => {
                                    const targetCol = SHEET_COLS[colIdx + cOff];
                                    const clean = cellVal.trim().toUpperCase();
                                    if (!targetCol || !clean) return;
                                    const arr = sheetData[targetCol];
                                    const idx = rowIdx + offset;
                                    while (arr.length <= idx) arr.push('');
                                    arr[idx] = clean;
                                });
                            });
                            SHEET_COLS.forEach(k => {
                                sheetData[k] = parseCsvTickers(sheetData[k].join(','));
                                renderSheetColumn(k);
                            });
                            return;
                        }

                        // Single column paste (newlines, commas, or semicolons)
                        const tokens = clip.split(/[\r\n,;]+/).map(t => t.trim().toUpperCase()).filter(Boolean);
                        if (!tokens.length) return;
                        const existingBefore = sheetData[cfgKey].slice(0, rowIdx).filter(Boolean);
                        const existingAfter = sheetData[cfgKey].slice(rowIdx + 1).filter(Boolean);
                        sheetData[cfgKey] = parseCsvTickers([...existingBefore, ...tokens, ...existingAfter].join(','));
                        renderSheetColumn(cfgKey, Math.min(rowIdx + tokens.length, sheetData[cfgKey].length - 1));
                    });

                    const del = document.createElement('button');
                    del.type = 'button';
                    del.className = 'ticker-row-del';
                    del.textContent = '×';
                    del.title = 'Remove row';
                    del.tabIndex = -1;
                    del.addEventListener('click', () => {
                        sheetData[cfgKey].splice(rowIdx, 1);
                        renderSheetColumn(cfgKey);
                    });

                    row.appendChild(num);
                    row.appendChild(inp);
                    if (val.trim() !== '') row.appendChild(del);
                    container.appendChild(row);
                });

                if (focusIdx != null) {
                    const target = container.querySelector(`input[data-row-idx="${focusIdx}"]`);
                    if (target) target.focus();
                }
            }

            function toggleSheetSort(cfgKey) {
                const nextDir = sheetSortDir[cfgKey] === 'asc' ? 'desc' : 'asc';
                sheetSortDir[cfgKey] = nextDir;
                const sorted = parseCsvTickers(sheetData[cfgKey].join(',')).sort((a, b) =>
                    nextDir === 'asc' ? a.localeCompare(b) : b.localeCompare(a)
                );
                sheetData[cfgKey] = sorted;
                const colEl = document.querySelector(`.ticker-col[data-cfg-key="${cfgKey}"]`);
                if (colEl) {
                    const ind = colEl.querySelector('.ticker-sort-ind');
                    if (ind) ind.textContent = nextDir === 'asc' ? ' ▲' : ' ▼';
                }
                renderSheetColumn(cfgKey);
            }

            // Column header click (category name) + action buttons: Sort A-Z/Z-A, Copy, Clear
            document.querySelectorAll('.ticker-col').forEach(colEl => {
                const cfgKey = colEl.dataset.cfgKey;
                const titleEl = colEl.querySelector('.ticker-col-title');
                if (titleEl) {
                    titleEl.title = 'Click to sort A–Z / Z–A';
                    const ind = document.createElement('span');
                    ind.className = 'ticker-sort-ind';
                    titleEl.appendChild(ind);
                    titleEl.addEventListener('click', () => toggleSheetSort(cfgKey));
                }
                colEl.querySelectorAll('.ticker-col-btn').forEach(btn => {
                    btn.addEventListener('click', () => {
                        const action = btn.dataset.action;
                        if (action === 'sort') {
                            toggleSheetSort(cfgKey);
                        } else if (action === 'copy') {
                            const text = parseCsvTickers(sheetData[cfgKey].join(',')).join('\n');
                            if (navigator.clipboard && text) {
                                navigator.clipboard.writeText(text).then(() => {
                                    const orig = btn.textContent;
                                    btn.textContent = '✓';
                                    setTimeout(() => { btn.textContent = orig; }, 900);
                                }).catch(() => {});
                            }
                        } else if (action === 'clear') {
                            sheetData[cfgKey] = [];
                            sheetSortDir[cfgKey] = null;
                            const ind = colEl.querySelector('.ticker-sort-ind');
                            if (ind) ind.textContent = '';
                            renderSheetColumn(cfgKey, 0);
                        }
                    });
                });
            });

            settingsBtn.addEventListener('click', () => {
                SHEET_COLS.forEach(k => {
                    sheetData[k] = parseCsvTickers(localStorage.getItem(k) || '');
                    renderSheetColumn(k);
                });
                cCache.value = localStorage.getItem('cfg_cache_hours') || '24';
                cNtnb.value = localStorage.getItem('cfg_ntnb') || '';
                cSpread.value = localStorage.getItem('cfg_spread') || '';
                cIpca.value = localStorage.getItem('cfg_ipca') || '';
                cSelic.value = localStorage.getItem('cfg_selic') || '';
                fetch(`${API_BASE}/macro`)
                    .then(r => r.ok ? r.json() : null)
                    .then(macro => {
                        if (!macro) return;
                        if (macro.selic != null) {
                            const tag = macro.is_fallback ? 'default' : 'BCB live';
                            cSelic.placeholder = `${macro.selic}% (${tag})`;
                        }
                        if (macro.ipca_12m != null) {
                            cIpca.placeholder = `${macro.ipca_12m}% (BCB live)`;
                        }
                    })
                    .catch(() => {});
                settingsModal.style.display = 'flex';
            });

            settingsCancel.addEventListener('click', () => settingsModal.style.display = 'none');
            
            settingsSave.addEventListener('click', () => {
                SHEET_COLS.forEach(k => {
                    const cleaned = parseCsvTickers(sheetData[k].join(','));
                    localStorage.setItem(k, cleaned.join(', '));
                });
                localStorage.setItem('cfg_ntnb', cNtnb.value.trim());
                localStorage.setItem('cfg_spread', cSpread.value.trim());
                localStorage.setItem('cfg_ipca', cIpca.value.trim());
                localStorage.setItem('cfg_selic', cSelic.value.trim());
                
                const cacheHours = parseInt(cCache.value.trim(), 10) || 24;
                localStorage.setItem('cfg_cache_hours', cacheHours);
                
                fetch(`${API_BASE}/cache/config`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ hours: cacheHours })
                }).catch(err => console.error("Failed to update cache config", err));

                settingsModal.style.display = 'none';
                loadTabData(currentTab);
            });

            clearCacheBtn.addEventListener('click', async () => {
                clearCacheBtn.textContent = 'PURGING...';
                try {
                    await fetch(`${API_BASE}/cache/clear`, { method: 'POST' });
                    clearCacheBtn.textContent = 'CLEARED!';
                    setTimeout(() => { clearCacheBtn.textContent = '[ PURGE CACHE ]'; }, 2000);
                } catch (err) {
                    clearCacheBtn.textContent = 'ERROR';
                }
            });

            themeToggleBtn.addEventListener('click', () => {
                if (document.body.classList.contains('theme-dark')) {
                    document.body.classList.remove('theme-dark');
                    document.body.classList.add('theme-light');
                    localStorage.setItem('theme', 'light');
                } else {
                    document.body.classList.remove('theme-light');
                    document.body.classList.add('theme-dark');
                    localStorage.setItem('theme', 'dark');
                }
            });
        }

        if (manualAssetsCheckbox) {
            manualAssetsCheckbox.addEventListener('change', (e) => {
                if (manualAssetsContainer) {
                    manualAssetsContainer.style.display = e.target.checked ? 'block' : 'none';
                }
            });
        }

        if (exportBtn) {
            exportBtn.addEventListener('click', () => {
                if (!currentData || currentData.length === 0) {
                    alert('No data to export.');
                    return;
                }
                exportDataToCSV(currentData, TAB_CONFIG[currentTab].type);
            });
        }

        if (viewToggleBtn) {
            viewToggleBtn.addEventListener('click', () => {
                currentViewMode = currentViewMode === 'table' ? 'grid' : 'table';
                applyViewMode();
            });
        }
    }

    function exportDataToCSV(data, type) {
        if (!data || data.length === 0) return;

        let csvContent = "";
        let headers = [];

        if (type === 'stock') {
            headers = ["Rank", "Ticker", "Name", "Price", "PEG", "PEG Source", "EPS CAGR (%)", "P/FCF", "P/E", "P/A", "EPS", "E/P (%)", "Net Debt/EBITDA", "ROIC (%)", "ROE (%)", "Net Margin (%)", "Dividend Yield (%)", "Magic Rank", "Magic Variant"];
        } else if (type === 'reit') {
            if (currentTab === 'br-fiis') {
                headers = ["Rank", "Ticker", "Name", "Segmento", "Price", "Ceiling Price", "Dividend Yield (%)", "FFO Yield (%)", "P/VP", "Div. CAGR (3y) (%)", "Min 52W", "Max 52W", "Val. (12M) (%)", "VP/Cota", "Liquidez (R$)", "Vacância (%)", "Sharpe Ratio"];
            } else {
                headers = ["Rank", "Ticker", "Name", "Price", "Dividend Yield (%)", "P/VPA", "P/A"];
            }
        } else {
            return;
        }

        csvContent += headers.join(";") + "\n";

        const escapeCSV = (val) => {
            if (val === null || val === undefined) return '';
            let str = String(val);
            if (str.includes(';') || str.includes('"') || str.includes('\n')) {
                str = '"' + str.replace(/"/g, '""') + '"';
            }
            return str;
        };

        data.forEach(item => {
            let row = [];
            let nameSub = item.name ? item.name : 'Unknown';

            if (type === 'stock') {
                row.push(escapeCSV(item.final_rank));
                row.push(escapeCSV(item.ticker));
                row.push(escapeCSV(nameSub));
                row.push(escapeCSV(item.price));
                row.push(escapeCSV(item.peg));
                row.push(escapeCSV(item.peg_source));
                row.push(escapeCSV(item.eps_cagr));
                row.push(escapeCSV(item.p_fcf));
                row.push(escapeCSV(item.pe));
                row.push(escapeCSV(item.p_a));
                row.push(escapeCSV(item.eps));
                row.push(escapeCSV(item.earnings_yield));
                row.push(escapeCSV(item.debt_ebit));
                row.push(escapeCSV(item.roic));
                row.push(escapeCSV(item.roe));
                row.push(escapeCSV(item.net_margin));
                row.push(escapeCSV(item.dividend_yield));
                row.push(escapeCSV(item.magic_rank));
                row.push(escapeCSV(item.magic_variant));
            } else if (type === 'reit') {
                row.push(escapeCSV(item.final_rank));
                row.push(escapeCSV(item.ticker));
                row.push(escapeCSV(nameSub));
                if (currentTab === 'br-fiis') {
                    row.push(escapeCSV(item.segmento));
                    row.push(escapeCSV(item.price));
                    row.push(escapeCSV(item.ceiling_price));
                    row.push(escapeCSV(item.dividend_yield));
                    row.push(escapeCSV(item.ffo_yield));
                    row.push(escapeCSV(item.p_vpa));
                    row.push(escapeCSV(item.dy_cagr));
                    row.push(escapeCSV(item.min_52w));
                    row.push(escapeCSV(item.max_52w));
                    row.push(escapeCSV(item.val_12m));
                    row.push(escapeCSV(item.vp_cota));
                    row.push(escapeCSV(item.liquidez));
                    row.push(escapeCSV(item.vacancia));
                    row.push(escapeCSV(item.sharpe_ratio));
                } else {
                    row.push(escapeCSV(item.price));
                    row.push(escapeCSV(item.dividend_yield));
                    row.push(escapeCSV(item.p_vpa));
                    row.push(escapeCSV(item.p_a));
                }
            }
            csvContent += row.join(";") + "\n";
        });

        const blob = new Blob(["\uFEFF" + csvContent], { type: 'text/csv;charset=utf-8;' });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.setAttribute("href", url);
        const filename = `${currentTab}_export_${new Date().toISOString().split('T')[0]}.csv`;
        link.setAttribute("download", filename);
        link.style.display = 'none';
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        URL.revokeObjectURL(url);
    }



    function parseNewsItems(data) {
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
            let headlineStr = item.title || "";

            const tickerMatch = headlineStr.match(/\(([A-Z0-9]+)\)/);
            if (tickerMatch) {
                asset = tickerMatch[1];
                headlineStr = headlineStr.replace(tickerMatch[0], '').replace(/\s+/g, ' ').trim();
            }

            const dashParts = headlineStr.split(' - ');
            let companyName = dashParts[0].trim();
            let actualNewsType = '-';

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

    async function loadTabData(tabId) {
        if (currentController) currentController.abort();
        currentController = new AbortController();

        const config = TAB_CONFIG[tabId];
        
        pageTitle.textContent = config.title;
        pageSubtitle.textContent = config.subtitle;
        
        // Handle section visibility
        if (config.type === 'config') {
            configSection.style.display = 'block';
            dataSection.style.display = 'none';
            if (aboutSection) aboutSection.style.display = 'none';
            filtersContainer.style.display = 'none';
            if (manualAssetsSection) manualAssetsSection.style.display = 'none';
            loadIndexExplorer(indexSelect ? indexSelect.value : 'IBOV', false);
            return;
        } else if (config.type === 'about') {
            configSection.style.display = 'none';
            dataSection.style.display = 'none';
            if (aboutSection) aboutSection.style.display = 'block';
            filtersContainer.style.display = 'none';
            if (manualAssetsSection) manualAssetsSection.style.display = 'none';
            loadAboutPage();
            return;
        } else {
            configSection.style.display = 'none';
            dataSection.style.display = 'block';
            if (aboutSection) aboutSection.style.display = 'none';
            filtersContainer.style.display = 'flex';
        }

        if (tabId === 'market-news') {
            newsShowAll = false;
            pageSubtitle.textContent = currentNewsMarket === 'US'
                ? 'Latest US corporate filings (SEC EDGAR — 8-K, 10-Q, 10-K, Form 4, 13D)'
                : 'Latest corporate and economic announcements (B3)';
            if (newsMarketToggle) newsMarketToggle.style.display = 'flex';
            if (newsRangeBar) newsRangeBar.style.display = 'flex';
            if (newsTypesDropdown) newsTypesDropdown.style.display = 'inline-block';
            if (newsControlsBar) newsControlsBar.style.display = 'flex';
            if (newsProventosBtn) newsProventosBtn.style.display = 'inline-block';
            if (manualAssetsSection) manualAssetsSection.style.display = 'none';
            if (exportBtn) exportBtn.style.display = 'none';
        } else {
            if (newsMarketToggle) newsMarketToggle.style.display = 'none';
            if (newsRangeBar) newsRangeBar.style.display = 'none';
            if (newsTypesDropdown) newsTypesDropdown.style.display = 'none';
            if (newsControlsBar) newsControlsBar.style.display = 'none';
            if (exportBtn) {
                if (config.type === 'config') {
                    exportBtn.style.display = 'none';
                } else {
                    exportBtn.style.display = 'block';
                }
            }
        }

        if (tabId === 'br-stocks' || tabId === 'us-stocks') {
            if (manualAssetsSection) manualAssetsSection.style.display = 'block';
            if (viewToggleBtn) viewToggleBtn.style.display = 'inline-block';
        } else {
            if (manualAssetsSection) manualAssetsSection.style.display = 'none';
            if (viewToggleBtn) {
                if (tabId === 'us-reits' || tabId === 'br-fiis') {
                    viewToggleBtn.style.display = 'inline-block';
                } else {
                    viewToggleBtn.style.display = 'none';
                }
            }
            if (tabId !== 'us-reits' && tabId !== 'br-fiis') {
                currentViewMode = 'table'; // Reset to table for non-grid tabs
            }
        }

        // Show temporary index override banner when viewing an index without altering Settings
        if (indexOverrideBanner) {
            const activeIdx = tempIndexOverride[tabId];
            if (activeIdx) {
                indexOverrideText.textContent = `📊 Viewing index: ${activeIdx} (temporary — your Settings list is unchanged)`;
                indexOverrideBanner.style.display = 'flex';
            } else {
                indexOverrideBanner.style.display = 'none';
            }
        }

        tableContainer.style.display = 'none';
        if (valuationGrid) valuationGrid.style.display = 'none';
        loader.style.display = 'flex';
        tableBody.innerHTML = '';
        searchInput.value = '';
        activeFilters = {};
        currentSort = { column: null, asc: true };

        try {
            renderTableHeaders(config.type);
            
            const endpoint = getEndpoint(tabId);
            const response = await fetch(`${API_BASE}${endpoint}`, { signal: currentController.signal });
            if (!response.ok) throw new Error("Network response was not ok");
            
            const data = await response.json();

            if (tabId === 'market-news') {
                parseNewsItems(data);
                // Default sort: watchlist items first, then most recent first
                data.sort((a, b) => {
                    const wa = a.in_watchlist ? 1 : 0;
                    const wb = b.in_watchlist ? 1 : 0;
                    if (wa !== wb) return wb - wa;
                    return String(b.published_at || '').localeCompare(String(a.published_at || ''));
                });
            }
            
            currentData = data;
            
            if (config.type === 'stock' || (config.type === 'reit' && currentTab === 'br-fiis') || currentTab === 'us-reits') {
                if (!currentSort.column) {
                    currentSort = { column: 'final_rank', asc: true };
                }
            }
            
            if (currentSort.column) sortData();
            renderTableBody(getFilteredData(), config.type);
            applyViewMode();
        } catch (error) {
            if (error.name === 'AbortError') return;
            let colspan = 17;
            if (config.type === 'stock') colspan = 17;
            else if (config.type === 'reit' && currentTab === 'br-fiis') colspan = 17;
            else if (config.type === 'reit') colspan = 6;
            else if (config.type === 'news') colspan = 7;
            tableBody.innerHTML = `<tr><td colspan="${colspan}" class="bad-metric" style="text-align: center;">Error fetching data: ${escapeHTML(error.message)}</td></tr>`;
            tableContainer.style.display = 'block';
        } finally {
            loader.style.display = 'none';
        }
    }

    function applyViewMode() {
        const supportsGrid = TAB_CONFIG[currentTab]?.type === 'stock' || currentTab === 'us-reits' || currentTab === 'br-fiis';
        if (!supportsGrid || currentViewMode === 'table') {
            tableContainer.style.display = 'block';
            if (valuationGrid) valuationGrid.style.display = 'none';
            if (viewToggleBtn) {
                viewToggleBtn.textContent = '\uD83C\uDF69 GRID';
                viewToggleBtn.classList.remove('active');
            }
        } else {
            tableContainer.style.display = 'none';
            if (valuationGrid) {
                valuationGrid.style.display = 'grid';
                renderValuationGrid(getFilteredData());
            }
            if (viewToggleBtn) {
                viewToggleBtn.textContent = '\uD83D\uDCCA TABLE';
                viewToggleBtn.classList.add('active');
            }
        }
    }

    // ---- FII Valuation Grid (P/VP, DY, DY CAGR, Sharpe) ----
    function renderFiiValuationGrid(data) {
        if (!valuationGrid) return;

        // Destroy previous Chart.js instances
        donutChartInstances.forEach(c => c.destroy());
        donutChartInstances = [];

        // Sort by P/VP ascending (lowest = best relative value)
        const sorted = [...data].sort((a, b) => {
            const pvpA = (a.p_vpa != null && a.p_vpa > 0) ? a.p_vpa : Infinity;
            const pvpB = (b.p_vpa != null && b.p_vpa > 0) ? b.p_vpa : Infinity;
            if (pvpA !== pvpB) return pvpA - pvpB;
            const dyA = (a.dividend_yield != null) ? a.dividend_yield : -Infinity;
            const dyB = (b.dividend_yield != null) ? b.dividend_yield : -Infinity;
            return dyB - dyA; // higher DY as tiebreaker
        });

        valuationGrid.innerHTML = sorted.map((item, idx) => {
            const hasData = (item.p_vpa != null) || (item.dividend_yield != null && item.dividend_yield > 0);
            const isDeepValue = item.p_vpa != null && item.p_vpa > 0 && item.p_vpa < 1.0;
            const deepClass = isDeepValue ? 'deep-value-card' : '';

            const pvpValClass = item.p_vpa != null ? (item.p_vpa > 0 && item.p_vpa < 1.0 ? 'deep-value' : (item.p_vpa > 1.2 ? 'overvalued' : '')) : '';
            const dyValClass = item.dividend_yield != null ? (item.dividend_yield > 6 ? 'deep-value' : '') : '';
            const ffoValClass = item.ffo_yield != null ? (item.ffo_yield > 6 ? 'deep-value' : (item.ffo_yield < 0 ? 'overvalued' : '')) : '';
            const dyCagrClass = item.dy_cagr != null ? (item.dy_cagr > 0 ? 'deep-value' : (item.dy_cagr < 0 ? 'overvalued' : '')) : '';
            const sharpeClass = item.sharpe_ratio != null ? (item.sharpe_ratio > 0 ? 'deep-value' : 'overvalued') : '';

            const pvpDisplay = item.p_vpa != null ? `${item.p_vpa.toFixed(2)}x` : '-';
            const dyDisplay = item.dividend_yield != null ? `${item.dividend_yield.toFixed(2)}%` : '-';
            const ffoDisplay = item.ffo_yield != null ? `${item.ffo_yield.toFixed(2)}%` : '-';
            const dyCagrDisplay = item.dy_cagr != null ? `${item.dy_cagr.toFixed(2)}%` : '-';
            const sharpeDisplay = item.sharpe_ratio != null ? `${item.sharpe_ratio.toFixed(2)}` : '-';
            const ceilingDisplay = item.ceiling_price != null ? `R$ ${item.ceiling_price.toFixed(2)}` : '-';
            let name = item.name ? escapeHTML(item.name) : 'Unknown';
            if (item.segmento) {
                name += ` • ${escapeHTML(item.segmento)}`;
            }

            let rankBadge = '';
            if (item.final_rank) {
                let icon = '';
                if (item.final_rank === 1) icon = '\uD83C\uDFC6';
                else if (item.final_rank === 2) icon = '\uD83C\uDFC5';
                else if (item.final_rank === 3) icon = '\uD83E\uDD49';
                rankBadge = `<span class="valuation-card-rank">#${item.final_rank} ${icon}</span>`;
            }

            return `
                <div class="valuation-card ${deepClass}" data-idx="${idx}" data-ticker="${item.ticker}">
                    <div class="valuation-card-header">
                        <div>
                            <div class="valuation-card-ticker">${item.ticker}</div>
                            <div class="valuation-card-name">${name}</div>
                        </div>
                        <div class="valuation-card-actions">
                            ${rankBadge}
                            <button class="valuation-card-dismiss" data-ticker="${item.ticker}" title="Remove ${escapeHTML(item.ticker)}">✕</button>
                        </div>
                    </div>
                    <div class="valuation-card-body">
                        ${hasData ? `
                            <div class="valuation-donut-container">
                                <canvas id="donut-${idx}" width="130" height="130"></canvas>
                                <div class="valuation-donut-center">${item.price != null ? 'R$' + item.price.toFixed(2) : '-'}</div>
                            </div>
                        ` : `
                            <div class="valuation-no-data">No valuation data</div>
                        `}
                        <div class="valuation-metrics">
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">P/VP</span>
                                <span class="valuation-metric-value ${pvpValClass}">${pvpDisplay}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">Div Yield</span>
                                <span class="valuation-metric-value ${dyValClass}">${dyDisplay}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">FFO Yield</span>
                                <span class="valuation-metric-value ${ffoValClass}">${ffoDisplay}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">Div CAGR 3Y</span>
                                <span class="valuation-metric-value ${dyCagrClass}">${dyCagrDisplay}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">Sharpe</span>
                                <span class="valuation-metric-value ${sharpeClass}">${sharpeDisplay}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">Ceiling</span>
                                <span class="valuation-metric-value">${ceilingDisplay}</span>
                            </div>
                        </div>
                    </div>
                    <div class="valuation-card-legend">
                        <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#22c55e"></span> Div CAGR</span>
                        <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#f59e0b"></span> Div Yield</span>
                        <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#3b82f6"></span> Sharpe</span>
                        <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#c084fc"></span> P/VP</span>
                    </div>
                </div>
            `;
        }).join('');

        // Create Chart.js donut charts — four concentric rings for FII metrics
        // Outer: DY CAGR (growth), 2nd: Div Yield (income), 3rd: Sharpe (risk-adjusted), Inner: P/VP (valuation)
        sorted.forEach((item, idx) => {
            const canvas = document.getElementById(`donut-${idx}`);
            if (!canvas) return;

            // DY CAGR: higher is better, benchmark at 15%
            const dyCagrRatio = (item.dy_cagr != null && item.dy_cagr > 0)
                ? Math.min(item.dy_cagr / 15, 1) : 0;

            // Dividend Yield: higher is better, benchmark at 10%
            const dyRatio = (item.dividend_yield != null && item.dividend_yield > 0)
                ? Math.min(item.dividend_yield / 10, 1) : 0;

            // Sharpe Ratio: higher is better, clamped to [0, 2]
            const sharpeRatio = (item.sharpe_ratio != null && item.sharpe_ratio > 0)
                ? Math.min(item.sharpe_ratio / 2, 1) : 0;

            // P/VP: lower is better, inverted (1/p_vpa), capped at 1
            const pvpRatio = (item.p_vpa != null && item.p_vpa > 0)
                ? Math.min(1 / item.p_vpa, 1) : 0;

            const chart = new Chart(canvas.getContext('2d'), {
                type: 'doughnut',
                data: {
                    labels: ['Value', 'Remaining'],
                    datasets: [
                        {
                            // Outer ring — DY CAGR
                            label: 'DY CAGR',
                            data: [dyCagrRatio, 1 - dyCagrRatio],
                            backgroundColor: ['#22c55e', '#3a3a3a'],
                            borderColor: ['#16a34a', '#2a2a2a'],
                            borderWidth: 1,
                            hoverBorderWidth: 2,
                            hoverBorderColor: ['#4ade80', '#555'],
                            weight: 1,
                        },
                        {
                            // 2nd ring — Dividend Yield
                            label: 'Div Yield',
                            data: [dyRatio, 1 - dyRatio],
                            backgroundColor: ['#f59e0b', '#3a3a3a'],
                            borderColor: ['#d97706', '#2a2a2a'],
                            borderWidth: 1,
                            hoverBorderWidth: 2,
                            hoverBorderColor: ['#fbbf24', '#555'],
                            weight: 1,
                        },
                        {
                            // 3rd ring — Sharpe Ratio
                            label: 'Sharpe',
                            data: [sharpeRatio, 1 - sharpeRatio],
                            backgroundColor: ['#3b82f6', '#3a3a3a'],
                            borderColor: ['#2563eb', '#2a2a2a'],
                            borderWidth: 1,
                            hoverBorderWidth: 2,
                            hoverBorderColor: ['#60a5fa', '#555'],
                            weight: 1,
                        },
                        {
                            // Inner ring — P/VP (inverted, lower is better)
                            label: 'P/VP',
                            data: [pvpRatio, 1 - pvpRatio],
                            backgroundColor: ['#c084fc', '#3a3a3a'],
                            borderColor: ['#a855f7', '#2a2a2a'],
                            borderWidth: 1,
                            hoverBorderWidth: 2,
                            hoverBorderColor: ['#d8b4fe', '#555'],
                            weight: 1,
                        }
                    ]
                },
                options: {
                    responsive: false,
                    cutout: '30%',
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            backgroundColor: '#1a1a1a',
                            titleFont: { family: 'Fira Code', size: 11 },
                            bodyFont: { family: 'Fira Code', size: 11 },
                            borderColor: '#333',
                            borderWidth: 1,
                            callbacks: {
                                title: function(tooltipItems) {
                                    const dsIdx = tooltipItems[0].datasetIndex;
                                    const titles = ['DY CAGR 3Y', 'Dividend Yield', 'Sharpe Ratio', 'P/VP (inverted)'];
                                    return titles[dsIdx] || '';
                                },
                                label: function(ctx) {
                                    if (ctx.dataIndex === 1) return ' Remaining';
                                    const pct = (ctx.raw * 100).toFixed(1);
                                    const labels = ['DY CAGR', 'Div Yield', 'Sharpe', 'P/VP'];
                                    return ` ${labels[ctx.datasetIndex]}: ${pct}% fill`;
                                }
                            }
                        }
                    },
                    animation: {
                        animateRotate: true,
                        duration: 800
                    }
                }
            });
            donutChartInstances.push(chart);
        });

        // Attach dismiss handlers
        valuationGrid.querySelectorAll('.valuation-card-dismiss').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                const ticker = btn.dataset.ticker;
                const card = btn.closest('.valuation-card');
                if (card) {
                    card.classList.add('removing');
                    setTimeout(() => excludeFromGrid(ticker), 350);
                }
            });
        });
    }

    function renderValuationGrid(data) {
        if (!valuationGrid) return;

        // Dispatch to FII-specific renderer
        if (currentTab === 'br-fiis') {
            renderFiiValuationGrid(data);
            return;
        }

        // Destroy previous Chart.js instances
        donutChartInstances.forEach(c => c.destroy());
        donutChartInstances = [];

        // Sort by deep value: lowest positive P/E first (more earnings per market cap)
        const sorted = [...data].sort((a, b) => {
            const peA = (a.pe != null && a.pe > 0) ? a.pe : Infinity;
            const peB = (b.pe != null && b.pe > 0) ? b.pe : Infinity;
            if (peA !== peB) return peA - peB;
            const psA = (a.p_s != null && a.p_s > 0) ? a.p_s : Infinity;
            const psB = (b.p_s != null && b.p_s > 0) ? b.p_s : Infinity;
            return psA - psB;
        });

        const formatMktCap = (val) => {
            if (val == null) return '-';
            if (val >= 1e12) return `${(val / 1e12).toFixed(2)} T`;
            if (val >= 1e9) return `${(val / 1e9).toFixed(2)} B`;
            if (val >= 1e6) return `${(val / 1e6).toFixed(0)} M`;
            return val.toLocaleString();
        };

        valuationGrid.innerHTML = sorted.map((item, idx) => {
            const hasData = item.market_cap && ((item.pe && item.pe > 0) || (item.p_s && item.p_s > 0));
            const isDeepValue = item.pe != null && item.pe > 0 && item.pe <= 10;
            const deepClass = isDeepValue ? 'deep-value-card' : '';
            const peValClass = item.pe != null ? (item.pe > 0 && item.pe <= 10 ? 'deep-value' : (item.pe > 25 || item.pe < 0 ? 'overvalued' : '')) : '';
            const psValClass = item.p_s != null ? (item.p_s > 0 && item.p_s <= 1 ? 'deep-value' : (item.p_s > 5 ? 'overvalued' : '')) : '';

            const peDisplay = item.pe != null ? `${item.pe.toFixed(2)}x` : '-';
            const psDisplay = item.p_s != null ? `${item.p_s.toFixed(2)}x` : '-';
            const name = item.name ? escapeHTML(item.name) : 'Unknown';

            let rankBadge = '';
            if (item.final_rank) {
                let icon = '';
                if (item.final_rank === 1) icon = '\uD83C\uDFC6';
                else if (item.final_rank === 2) icon = '\uD83C\uDFC5';
                else if (item.final_rank === 3) icon = '\uD83E\uDD49';
                rankBadge = `<span class="valuation-card-rank">#${item.final_rank} ${icon}</span>`;
            }

            return `
                <div class="valuation-card ${deepClass}" data-idx="${idx}" data-ticker="${item.ticker}">
                    <div class="valuation-card-header">
                        <div>
                            <div class="valuation-card-ticker">${item.ticker}</div>
                            <div class="valuation-card-name">${name}</div>
                        </div>
                        <div class="valuation-card-actions">
                            ${rankBadge}
                            <button class="valuation-card-dismiss" data-ticker="${item.ticker}" title="Remove ${escapeHTML(item.ticker)}">✕</button>
                        </div>
                    </div>
                    <div class="valuation-card-body">
                        ${hasData ? `
                            <div class="valuation-donut-container">
                                <canvas id="donut-${idx}" width="130" height="130"></canvas>
                                <div class="valuation-donut-center">${formatMktCap(item.market_cap)}</div>
                            </div>
                        ` : `
                            <div class="valuation-no-data">No valuation data</div>
                        `}
                        <div class="valuation-metrics">
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">P/E ratio</span>
                                <span class="valuation-metric-value ${peValClass}">${peDisplay}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">P/S ratio</span>
                                <span class="valuation-metric-value ${psValClass}">${psDisplay}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">P/FCF${item.fx_pair ? ` <span style="color:var(--accent); font-size:0.75rem;" title="Convertido via câmbio: ${escapeHTML(item.fx_pair)} (taxa: ${item.fx_rate})">($)</span>` : ''}</span>
                                <span class="valuation-metric-value ${item.p_fcf != null ? (item.p_fcf > 0 && item.p_fcf <= 15 ? 'deep-value' : (item.p_fcf > 30 || item.p_fcf < 0 ? 'overvalued' : '')) : ''}">${item.p_fcf != null ? item.p_fcf.toFixed(2) + 'x' : '-'}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">P/NWC</span>
                                <span class="valuation-metric-value ${item.p_nwc != null ? (item.p_nwc > 0 && item.p_nwc <= 1.5 ? 'deep-value' : (item.p_nwc > 10 || item.p_nwc < 0 ? 'overvalued' : '')) : ''}">${item.p_nwc != null ? item.p_nwc.toFixed(2) + 'x' : '-'}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">E/P (EY)</span>
                                <span class="valuation-metric-value ${item.earnings_yield != null ? (item.earnings_yield >= 8 ? 'deep-value' : (item.earnings_yield < 0 ? 'overvalued' : '')) : ''}">${item.earnings_yield != null ? item.earnings_yield.toFixed(2) + '%' : '-'}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">Magic Rank${item.magic_variant === 'financial' ? ' <span style="color:var(--accent); font-size:0.75rem;" title="Variante financeira: E/P + ROE">(Fin)</span>' : ''}</span>
                                <span class="valuation-metric-value ${item.magic_variant === 'financial' ? 'magic-financial' : ''}">${item.magic_rank != null ? '#' + item.magic_rank : '-'}</span>
                            </div>
                            <div class="valuation-metric-row">
                                <span class="valuation-metric-label">Price</span>
                                <span class="valuation-metric-value">${item.price != null ? (currentTab === 'br-stocks' ? 'R$ ' : '$') + item.price.toFixed(2) : '-'}</span>
                            </div>
                        </div>
                    </div>
                    <div class="valuation-card-legend">
                        <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#3a3a3a"></span> Market Cap</span>
                        <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#2ec4b6"></span> Net Income</span>
                        <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#5b8bf5"></span> Revenue</span>
                        <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#c084fc"></span> FCF</span>
                        <span class="valuation-legend-item"><span class="valuation-legend-dot" style="background:#f59e0b"></span> NWC</span>
                    </div>
                </div>
            `;
        }).join('');

        // Create Chart.js donut charts — four concentric rings
        // Outer ring: Revenue vs Market Cap (P/S ratio)
        // 2nd ring: Net Income vs Market Cap (P/E ratio)
        // 3rd ring: Free Cash Flow vs Market Cap (P/FCF ratio)
        // Inner ring: Net Working Capital vs Market Cap (P/NWC ratio)
        sorted.forEach((item, idx) => {
            const canvas = document.getElementById(`donut-${idx}`);
            if (!canvas) return;

            const marketCap = item.market_cap;
            if (!marketCap) return;

            const netIncome = (item.pe && item.pe > 0) ? marketCap / item.pe : 0;
            const revenue = (item.p_s && item.p_s > 0) ? marketCap / item.p_s : 0;
            const fcf = (item.p_fcf && item.p_fcf > 0) ? marketCap / item.p_fcf : 0;
            const nwc = (item.p_nwc && item.p_nwc > 0) ? marketCap / item.p_nwc : 0;

            // Each ring shows its value as a proportion of market cap
            const netIncomeRatio = netIncome > 0 ? Math.min(netIncome / marketCap, 1) : 0;
            const revenueRatio = revenue > 0 ? Math.min(revenue / marketCap, 1) : 0;
            const fcfRatio = fcf > 0 ? Math.min(fcf / marketCap, 1) : 0;
            const nwcRatio = nwc > 0 ? Math.min(nwc / marketCap, 1) : 0;

            const chart = new Chart(canvas.getContext('2d'), {
                type: 'doughnut',
                data: {
                    labels: ['Value', 'Market Cap'],
                    datasets: [
                        {
                            // Outer ring — Revenue (P/S)
                            label: 'Revenue',
                            data: [revenueRatio, 1 - revenueRatio],
                            backgroundColor: ['#5b8bf5', '#3a3a3a'],
                            borderColor: ['#4a7ae0', '#2a2a2a'],
                            borderWidth: 1,
                            hoverBorderWidth: 2,
                            hoverBorderColor: ['#6fa0ff', '#555'],
                            weight: 1,
                        },
                        {
                            // 2nd ring — Net Income (P/E)
                            label: 'Net Income',
                            data: [netIncomeRatio, 1 - netIncomeRatio],
                            backgroundColor: ['#2ec4b6', '#3a3a3a'],
                            borderColor: ['#24a89a', '#2a2a2a'],
                            borderWidth: 1,
                            hoverBorderWidth: 2,
                            hoverBorderColor: ['#3ed8c8', '#555'],
                            weight: 1,
                        },
                        {
                            // 3rd ring — Free Cash Flow (P/FCF)
                            label: 'FCF',
                            data: [fcfRatio, 1 - fcfRatio],
                            backgroundColor: ['#c084fc', '#3a3a3a'],
                            borderColor: ['#a855f7', '#2a2a2a'],
                            borderWidth: 1,
                            hoverBorderWidth: 2,
                            hoverBorderColor: ['#d8b4fe', '#555'],
                            weight: 1,
                        },
                        {
                            // Inner ring — Net Working Capital (P/NWC)
                            label: 'NWC',
                            data: [nwcRatio, 1 - nwcRatio],
                            backgroundColor: ['#f59e0b', '#3a3a3a'],
                            borderColor: ['#d97706', '#2a2a2a'],
                            borderWidth: 1,
                            hoverBorderWidth: 2,
                            hoverBorderColor: ['#fbbf24', '#555'],
                            weight: 1,
                        }
                    ]
                },
                options: {
                    responsive: false,
                    cutout: '30%',
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            backgroundColor: '#1a1a1a',
                            titleFont: { family: 'Fira Code', size: 11 },
                            bodyFont: { family: 'Fira Code', size: 11 },
                            borderColor: '#333',
                            borderWidth: 1,
                            callbacks: {
                                title: function(tooltipItems) {
                                    const dsIdx = tooltipItems[0].datasetIndex;
                                    const titles = ['P/S (Revenue)', 'P/E (Net Income)', 'P/FCF (Free Cash Flow)', 'P/NWC (Net Working Capital)'];
                                    return titles[dsIdx] || '';
                                },
                                label: function(ctx) {
                                    if (ctx.dataIndex === 1) return ' Market Cap (remaining)';
                                    const pct = (ctx.raw * 100).toFixed(1);
                                    const labels = ['Revenue', 'Net Income', 'FCF', 'NWC'];
                                    return ` ${labels[ctx.datasetIndex]}: ${pct}% of Mkt Cap`;
                                }
                            }
                        }
                    },
                    animation: {
                        animateRotate: true,
                        duration: 800
                    }
                }
            });
            donutChartInstances.push(chart);
        });

        // Attach dismiss handlers
        valuationGrid.querySelectorAll('.valuation-card-dismiss').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                const ticker = btn.dataset.ticker;
                const card = btn.closest('.valuation-card');
                if (card) {
                    card.classList.add('removing');
                    setTimeout(() => excludeFromGrid(ticker), 350);
                }
            });
        });
    }

    function getConfigKeyForTab(tabId) {
        if (tabId === 'br-stocks') return 'cfg_br';
        if (tabId === 'us-stocks') return 'cfg_us';
        if (tabId === 'us-reits') return 'cfg_reits';
        if (tabId === 'br-fiis') return 'cfg_fiis';
        return null;
    }

    function excludeFromGrid(ticker) {
        // Remove from currentData
        currentData = currentData.filter(item => item.ticker !== ticker);

        // Persist to localStorage config
        const configKey = getConfigKeyForTab(currentTab);
        if (configKey) {
            const hasExisting = localStorage.getItem(configKey);
            if (hasExisting) {
                const remaining = currentData.map(item => {
                    // BR assets store tickers without .SA suffix
                    if (currentTab === 'br-stocks' || currentTab === 'br-fiis') return item.ticker.replace('.SA', '');
                    return item.ticker;
                });
                localStorage.setItem(configKey, remaining.join(','));
            }
        }

        // Re-render grid
        renderValuationGrid(getFilteredData());
    }

    function getExternalLinksHTML(ticker) {
        const cleanTicker = ticker.replace('.SA', '');
        const isBR = currentTab === 'br-stocks' || currentTab === 'br-fiis';
        const isUSReit = currentTab === 'us-reits';
        const isUSStock = currentTab === 'us-stocks';

        // Resolve asset type paths per tab
        let assetTypeSI, assetTypeI10;
        if (currentTab === 'br-fiis') { assetTypeSI = 'fundos-imobiliarios'; assetTypeI10 = 'fiis'; }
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
        return `<td class="links-cell">${links}</td>`;
    }

    function escapeHTML(str) {
        if (str == null) return '';
        return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function safeUrl(raw) {
        if (!raw) return '#';
        try {
            const parsed = new URL(String(raw), window.location.origin);
            if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
                return escapeHTML(parsed.href);
            }
        } catch { /* fall through */ }
        return '#';
    }

    function getFilteredData() {
        const globalTerm = searchInput.value.trim().toLowerCase();
        
        return currentData.filter(item => {
            // 0. News Type, Watchlist & Materiality Filters
            if (TAB_CONFIG[currentTab].type === 'news') {
                if (newsWatchOnly && !item.in_watchlist) return false;
                const cat = item.category || 'other';
                if (!activeNewsCategories.has(cat)) return false;
                if (selectedNewsTypes.size > 0) {
                    const itemType = (item.parsedType || '').toLowerCase();
                    const matched = Array.from(selectedNewsTypes).some(t => itemType.includes(t.toLowerCase()));
                    if (!matched) return false;
                }
            }

            // 1. Global Search Filter
            if (globalTerm) {
                let searchStr = '';
                if (TAB_CONFIG[currentTab].type === 'news') {
                    searchStr = `${item.parsedDate} ${item.parsedTime} ${item.parsedAsset} ${item.parsedHeadline} ${item.parsedType}`.toLowerCase();
                } else {
                    searchStr = Object.values(item).join(' ').toLowerCase();
                }
                if (!searchStr.includes(globalTerm)) {
                    return false;
                }
            }

            // 2. Column-specific Header Filters
            for (const [col, filterVal] of Object.entries(activeFilters)) {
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
                activeFilters[col] = input.value;
                renderTableBody(getFilteredData(), TAB_CONFIG[currentTab].type);
            }, 300));
            input.addEventListener('click', (e) => e.stopPropagation());
            input.addEventListener('mousedown', (e) => e.stopPropagation());
        });
    }

    function renderTableHeaders(type) {
        const getIcon = (col) => {
            if (currentSort.column !== col) return '';
            return currentSort.asc ? ' <span class="sort-icon">▲</span>' : ' <span class="sort-icon">▼</span>';
        };

        const getFilterInput = (col) => {
            const val = activeFilters[col] || '';
            return `<input type="text" class="header-filter-input" data-col="${col}" value="${escapeHTML(val)}" placeholder="Filter..">`;
        };

        if (type === 'stock') {
            tableHeaderRow.innerHTML = `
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

            tableFilterRow.innerHTML = `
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
            if (currentTab === 'br-fiis') {
                tableHeaderRow.innerHTML = `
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

                tableFilterRow.innerHTML = `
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
                tableHeaderRow.innerHTML = `
                    <th data-sort="final_rank">Rank${getIcon('final_rank')}</th>
                    <th data-sort="ticker">Ticker / Name${getIcon('ticker')}</th>
                    <th data-sort="price">Price${getIcon('price')}</th>
                    <th data-sort="dividend_yield">Div. Yield${getIcon('dividend_yield')}</th>
                    <th data-sort="p_vpa">P/VPA${getIcon('p_vpa')}</th>
                    <th data-sort="p_a">P/A${getIcon('p_a')}</th>
                    <th>Links</th>
                `;

                tableFilterRow.innerHTML = `
                    <th>${getFilterInput('final_rank')}</th>
                    <th>${getFilterInput('ticker')}</th>
                    <th>${getFilterInput('price')}</th>
                    <th>${getFilterInput('dividend_yield')}</th>
                    <th>${getFilterInput('p_vpa')}</th>
                    <th>${getFilterInput('p_a')}</th>
                    <th></th>
                `;
            }
        } else if (type === 'news') {
            tableHeaderRow.innerHTML = `
                <th data-sort="parsedDate">Date${getIcon('parsedDate')}</th>
                <th data-sort="parsedTime">Time${getIcon('parsedTime')}</th>
                <th data-sort="parsedAsset">Asset${getIcon('parsedAsset')}</th>
                <th data-sort="parsedContext">Context${getIcon('parsedContext')}</th>
                <th data-sort="reactionPct">Reaction${getIcon('reactionPct')}</th>
                <th data-sort="parsedHeadline">Headline${getIcon('parsedHeadline')}</th>
                <th data-sort="parsedType">Type${getIcon('parsedType')}</th>
            `;

            tableFilterRow.innerHTML = `
                <th>${getFilterInput('parsedDate')}</th>
                <th>${getFilterInput('parsedTime')}</th>
                <th>${getFilterInput('parsedAsset')}</th>
                <th>${getFilterInput('parsedContext')}</th>
                <th>${getFilterInput('reactionPct')}</th>
                <th>${getFilterInput('parsedHeadline')}</th>
                <th>${getFilterInput('parsedType')}</th>
            `;
        } else {
            tableHeaderRow.innerHTML = '';
            tableFilterRow.innerHTML = '';
        }
        applyColumnOrder();
        attachSortListeners();
        attachFilterListeners();
        attachColumnDragListeners();
    }

    // --- Column drag & reorder (persisted per tab in localStorage) ---

    const colOrderStorageKey = () => `col_order_${currentTab}`;

    function getSavedColOrder() {
        try { return JSON.parse(localStorage.getItem(colOrderStorageKey())) || null; }
        catch { return null; }
    }

    function getColumnPermutation() {
        const saved = getSavedColOrder();
        if (!saved || originalColKeys.length === 0) return null;
        const ordered = saved.filter(k => originalColKeys.includes(k));
        originalColKeys.forEach(k => { if (!ordered.includes(k)) ordered.push(k); });
        return ordered.map(k => originalColKeys.indexOf(k));
    }

    function permuteRow(row, perm) {
        const cells = Array.from(row.children);
        // Skip colspan rows (loading / no data / error messages)
        if (cells.length !== perm.length) return;
        row.append(...perm.map(i => cells[i]));
    }

    // Called right after headers are rebuilt in their original (hard-coded) order.
    function applyColumnOrder() {
        const ths = Array.from(tableHeaderRow.children);
        originalColKeys = ths.map((th, i) => th.dataset.sort || th.textContent.trim() || `col_${i}`);
        ths.forEach((th, i) => { th.dataset.colKey = originalColKeys[i]; });
        const perm = getColumnPermutation();
        if (!perm) return;
        permuteRow(tableHeaderRow, perm);
        permuteRow(tableFilterRow, perm);
    }

    // Called right after body rows are rebuilt in their original order.
    function applyColumnOrderToBody() {
        const perm = getColumnPermutation();
        if (!perm) return;
        tableBody.querySelectorAll('tr').forEach(tr => permuteRow(tr, perm));
    }

    function attachColumnDragListeners() {
        let draggedKey = null;
        const ths = Array.from(tableHeaderRow.children);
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
                const order = Array.from(tableHeaderRow.children).map(h => h.dataset.colKey).filter(k => k !== draggedKey);
                order.splice(order.indexOf(targetKey) + (after ? 1 : 0), 0, draggedKey);
                localStorage.setItem(colOrderStorageKey(), JSON.stringify(order));
                draggedKey = null;
                const type = TAB_CONFIG[currentTab].type;
                renderTableHeaders(type);
                renderTableBody(getFilteredData(), type);
            });
            // Double-click a header to restore the default column order for this tab
            th.addEventListener('dblclick', () => {
                localStorage.removeItem(colOrderStorageKey());
                const type = TAB_CONFIG[currentTab].type;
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
                    if (currentSort.column === column) {
                        currentSort.asc = !currentSort.asc;
                    } else {
                        currentSort.column = column;
                        currentSort.asc = true;
                    }
                    sortData();
                    renderTableHeaders(TAB_CONFIG[currentTab].type);
                    renderTableBody(getFilteredData(), TAB_CONFIG[currentTab].type);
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

    function sortData() {
        if (!currentSort.column) return;
        currentData.sort((a, b) => {
            let valA = a[currentSort.column];
            let valB = b[currentSort.column];
            
            if (valA === null || valA === undefined) return currentSort.asc ? 1 : -1;
            if (valB === null || valB === undefined) return currentSort.asc ? -1 : 1;
            
            if (typeof valA === 'string') valA = valA.toLowerCase();
            if (typeof valB === 'string') valB = valB.toLowerCase();
            
            if (valA < valB) return currentSort.asc ? -1 : 1;
            if (valA > valB) return currentSort.asc ? 1 : -1;
            return 0;
        });
    }

    function renderTableBody(data, type) {
        if (!data || data.length === 0) {
            let cols = 17;
            if (type === 'reit' && currentTab !== 'br-fiis') cols = 6;
            else if (type === 'news') cols = 7;
            tableBody.innerHTML = `<tr><td colspan="${cols}" style="text-align:center; color: var(--text-secondary)">NO DATA FOUND_</td></tr>`;
            return;
        }

        const formatCurrency = (val) => {
            if (val == null) return '-';
            const isBr = currentTab === 'br-stocks' || currentTab === 'br-fiis';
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
            const isBr = currentTab === 'br-stocks' || currentTab === 'br-fiis';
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

        const renderSlice = (type === 'news' && !newsShowAll && data.length > NEWS_PAGE_SIZE)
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
                const targetTab = (item.market === 'US' || currentNewsMarket === 'US')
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
            if (currentTab === 'br-fiis' && item.segmento) {
                nameSub += ` • ${escapeHTML(item.segmento)}`;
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
                if (currentTab === 'br-fiis' && item.ceiling_price && item.price < item.ceiling_price) {
                    priceStyle = 'color: #00FF9F;';
                }

                rowHTML += `
                <td class="ticker-cell">
                    ${item.ticker}
                    <span class="name-sub">${nameSub}</span>
                </td>
                <td style="${priceStyle}">${formatCurrency(item.price)}</td>
                `;
                if (currentTab === 'br-fiis') {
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
                    const dyClass = (item.dividend_yield > 6) ? 'good-metric' : '';
                    const pVpaClass = (item.p_vpa < 1 && item.p_vpa > 0) ? 'good-metric' : (item.p_vpa > 1.2 ? 'bad-metric' : '');

                    const paClass = (item.p_a != null && item.p_a < 1) ? 'good-metric' : (item.p_a != null && item.p_a > 3 ? 'bad-metric' : '');

                    rowHTML += `
                        <td class="${dyClass}">${formatPercent(item.dividend_yield)}</td>
                        <td class="${pVpaClass}">${formatNumber(item.p_vpa)}</td>
                        <td class="${paClass}">${formatNumber(item.p_a)}</td>
                        ${getExternalLinksHTML(item.ticker)}
                    `;
                }
            }
            return rowHTML + `</tr>`;
        }).join('');

        let html = rows;
        if (type === 'news' && !newsShowAll && data.length > NEWS_PAGE_SIZE) {
            html += `<tr class="news-pagination-row"><td colspan="7" style="text-align:center; padding: 0.75rem;"><button type="button" id="news-show-all-btn" class="news-filter-pill active">Showing ${NEWS_PAGE_SIZE} of ${data.length} filings — Show all</button></td></tr>`;
        }
        tableBody.innerHTML = html;
        applyColumnOrderToBody();
        tableBody.querySelectorAll('.ext-link-val').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                openValuationModal(btn.dataset.valTicker, 'auto');
            });
        });
        if (type === 'news') {
            const showAllBtn = document.getElementById('news-show-all-btn');
            if (showAllBtn) {
                showAllBtn.addEventListener('click', () => {
                    newsShowAll = true;
                    renderTableBody(data, type);
                });
            }
            tableBody.querySelectorAll('.news-asset-link').forEach(link => {
                link.addEventListener('click', (e) => {
                    e.preventDefault();
                    const asset = link.dataset.asset;
                    const targetTab = link.dataset.targetTab || 'br-stocks';
                    openTickerDrawer(asset, targetTab);
                });
            });
        }
    }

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
            navItems.forEach(n => n.classList.toggle('active', n.dataset.tab === targetTab));
            currentTab = targetTab;
            loadTabData(targetTab).then(() => {
                searchInput.value = asset;
                renderTableBody(getFilteredData(), TAB_CONFIG[currentTab].type);
            });
        });
    }

    async function openTickerDrawer(assetRoot, targetTab, marketOverride = null) {
        if (!drawerBackdrop || !assetRoot) return;
        const mkt = marketOverride || currentNewsMarket;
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

    function buildWatchQuery() {
        const params = new URLSearchParams();
        params.set('market', currentNewsMarket);
        if (currentNewsMarket === 'US') {
            const usParts = [
                localStorage.getItem('cfg_us') || '',
                localStorage.getItem('cfg_reits') || '',
            ].map(s => s.trim()).filter(Boolean);
            if (usParts.length) params.set('watch', usParts.join(','));
        } else {
            const watchParts = [
                localStorage.getItem('cfg_br') || '',
                localStorage.getItem('cfg_fiis') || '',
            ].map(s => s.trim()).filter(Boolean);
            if (watchParts.length) params.set('watch', watchParts.join(','));
            if (indexSelect && indexSelect.value) params.set('index', indexSelect.value);
        }
        return params;
    }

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
            const resp = await fetch(`${API_BASE}/news/proventos?${params.toString()}`);
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
            proventosCache = await resp.json();
            renderProventosTable();
        } catch (err) {
            proventosBody.innerHTML = `<div class="bad-metric" style="padding:1rem;">${escapeHTML(err.message)}</div>`;
        }
    }

    if (newsProventosBtn) newsProventosBtn.addEventListener('click', () => loadProventosCalendar(false));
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
        if (!newsAlertsEnabled || typeof Notification === 'undefined' || Notification.permission !== 'granted') return;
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
        if (newsAlertsBtn) {
            newsAlertsBtn.classList.toggle('active', newsAlertsEnabled);
            newsAlertsBtn.textContent = newsAlertsEnabled ? '🔔 Alerts ON' : '🔔 Alerts';
        }
        if (newsAlertTimer) {
            clearInterval(newsAlertTimer);
            newsAlertTimer = null;
        }
        if (newsAlertsEnabled) {
            pollNewsAlerts();
            newsAlertTimer = setInterval(pollNewsAlerts, 120000); // every 2 min
        }
    }

    if (newsAlertsBtn) {
        newsAlertsBtn.addEventListener('click', async () => {
            if (!newsAlertsEnabled) {
                if (typeof Notification === 'undefined') {
                    alert('Browser notifications are not supported in this browser.');
                    return;
                }
                const perm = Notification.permission === 'granted'
                    ? 'granted'
                    : await Notification.requestPermission();
                if (perm !== 'granted') return;
                newsAlertsEnabled = true;
            } else {
                newsAlertsEnabled = false;
            }
            localStorage.setItem('news_alerts_enabled', String(newsAlertsEnabled));
            syncNewsAlertsState();

    // --- Intrinsic Valuation Modal (Track B) ---
    const valModal = document.getElementById('valuation-modal');
    const valModalTitle = document.getElementById('val-modal-title');
    const valModalSubtitle = document.getElementById('val-modal-subtitle');
    const valModalBody = document.getElementById('val-modal-body');
    const valModelSelect = document.getElementById('val-model-select');
    const valCloseBtn = document.getElementById('val-close-btn');
    let valCurrentTicker = null;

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

    async function openValuationModal(ticker, model = 'auto', overrides = null) {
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
            if (!resp.ok) {
                throw new Error(data.detail || `HTTP ${resp.status}`);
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

    // --- Market Indices Explorer (BR & US: Non-Destructive Tab Loader + Opt-In Add) ---
    const idxMarketToggle = document.getElementById('index-market-toggle');
    const idxMetaPill = document.getElementById('index-meta-pill');
    const idxRefreshBtn = document.getElementById('index-refresh-btn');
    const idxLoadTabBtn = document.getElementById('index-load-tab-btn');
    const idxSearchInput = document.getElementById('index-search-input');
    const idxAddSelectedBtn = document.getElementById('index-add-selected-btn');
    const idxAddAllBtn = document.getElementById('index-add-all-btn');
    const idxFeedback = document.getElementById('index-action-feedback');
    const idxSelectAll = document.getElementById('index-select-all');
    const idxTableBody = document.getElementById('indices-table-body');
    const idxChartCard = document.getElementById('indices-chart-card');
    const idxChartTitle = document.getElementById('indices-chart-title');
    const idxChartStats = document.getElementById('indices-chart-stats');
    const idxChartLegend = document.getElementById('indices-chart-legend');
    const idxDoughnutCenter = document.getElementById('indices-doughnut-center');
    let idxDoughnutChart = null;

    const BR_INDEX_OPTIONS = [
        ['IBOV', 'IBOV (Ibovespa)'], ['IFIX', 'IFIX (FIIs)'], ['IDIV', 'IDIV (Dividendos)'],
        ['SMLL', 'SMLL (Small Cap)'], ['IBRA', 'IBRA (Brasil Amplo)'], ['IBRX', 'IBRX (Brasil 100)'],
        ['IBXL', 'IBXL (Brasil 50)'], ['ICO2', 'ICO2 (Carbono Eficiente)'], ['ICON', 'ICON (Consumo)'],
        ['IEEX', 'IEEX (Energia Elétrica)'], ['IFNC', 'IFNC (Financeiro)'], ['IGC', 'IGC (Governança Corp.)'],
        ['IGCT', 'IGCT (Governança Trade)'], ['IGCX', 'IGCX (Governança Diff.)'], ['IGNM', 'IGNM (Novo Mercado)'],
        ['IMAT', 'IMAT (Materiais Básicos)'], ['IMOB', 'IMOB (Imobiliário)'], ['INDX', 'INDX (Setor Industrial)'],
        ['ISEE', 'ISEE (Sustentabilidade)'], ['ITAG', 'ITAG (Tag Along Diff.)'], ['IVBX', 'IVBX (Índice Valor)'],
        ['MLCX', 'MLCX (MidLarge Cap)'], ['UTIL', 'UTIL (Utilidade Pública)'],
    ];
    const US_INDEX_OPTIONS = [
        ['DJI', 'DJI (Dow Jones 30)'], ['NDX', 'NDX (Nasdaq-100)'], ['SP500', 'SP500 (S&P 500)'],
        ['SPYV', 'SPYV (S&P 500 Value)'], ['SPYG', 'SPYG (S&P 500 Growth)'], ['MDY', 'MDY (S&P 400 MidCap)'],
        ['SPSM', 'SPSM (S&P 600 SmallCap)'], ['SLYV', 'SLYV (S&P 600 SmallCap Value)'],
        ['SDY', 'SDY (Dividend Aristocrats)'], ['SPYD', 'SPYD (S&P 500 High Dividend)'],
        ['RWR', 'RWR (Dow Jones US REITs)'], ['XLRE', 'XLRE (S&P Real Estate)'],
        ['XLF', 'XLF (US Financials)'], ['XLK', 'XLK (US Technology)'], ['XLE', 'XLE (US Energy)'],
        ['XLU', 'XLU (US Utilities)'], ['XLV', 'XLV (US Healthcare)'],
        ['XLP', 'XLP (US Consumer Staples)'], ['XLI', 'XLI (US Industrials)'],
    ];

    let idxState = {
        market: 'BR',
        index: 'IBOV',
        targetTab: 'br-stocks',
        constituents: [],
        selected: new Set(),
        sortCol: 'weight',
        sortAsc: false,
        chartTopN: 15,
    };

    function _cfgKeyForTargetTab(targetTab) {
        if (targetTab === 'br-fiis') return 'cfg_fiis';
        if (targetTab === 'us-stocks') return 'cfg_us';
        if (targetTab === 'us-reits') return 'cfg_reits';
        return 'cfg_br';
    }

    function _labelForTargetTab(targetTab) {
        if (targetTab === 'br-fiis') return 'BR FIIs';
        if (targetTab === 'us-stocks') return 'US Stocks';
        if (targetTab === 'us-reits') return 'US REITs';
        return 'BR Stocks';
    }

    if (idxMarketToggle) {
        idxMarketToggle.querySelectorAll('[data-idx-market]').forEach(btn => {
            btn.addEventListener('click', () => {
                const mkt = btn.dataset.idxMarket;
                if (mkt === idxState.market) return;
                idxState.market = mkt;
                idxMarketToggle.querySelectorAll('[data-idx-market]').forEach(b => {
                    b.classList.toggle('active', b.dataset.idxMarket === mkt);
                });
                const opts = mkt === 'US' ? US_INDEX_OPTIONS : BR_INDEX_OPTIONS;
                if (indexSelect) {
                    indexSelect.innerHTML = opts.map(([val, lbl]) => `<option value="${val}">${lbl}</option>`).join('');
                }
                loadIndexExplorer(opts[0][0], false);
            });
        });
    }

    function _getSavedTickerSet(cfgKey) {
        const raw = localStorage.getItem(cfgKey) || '';
        const set = new Set();
        raw.split(/[\r\n,;\t]+/).forEach(t => {
            const clean = t.trim().toUpperCase().replace(/\.SA$/, '');
            if (clean) set.add(clean);
        });
        return set;
    }

    function _appendToSettingsList(cfgKey, rawTickers) {
        const existingRaw = localStorage.getItem(cfgKey) || '';
        const list = [];
        const seen = new Set();
        existingRaw.split(/[\r\n,;\t]+/).forEach(t => {
            const c = t.trim().toUpperCase();
            if (c && !seen.has(c.replace(/\.SA$/, ''))) {
                seen.add(c.replace(/\.SA$/, ''));
                list.push(c);
            }
        });
        let added = 0;
        rawTickers.forEach(t => {
            const cleanNoSa = t.trim().toUpperCase().replace(/\.SA$/, '');
            if (cleanNoSa && !seen.has(cleanNoSa)) {
                seen.add(cleanNoSa);
                list.push(cleanNoSa);
                added++;
            }
        });
        localStorage.setItem(cfgKey, list.join(', '));
        return added;
    }

    function updateIdxActionButtons() {
        if (idxAddSelectedBtn) {
            const n = idxState.selected.size;
            idxAddSelectedBtn.textContent = `＋ Add selected (${n})`;
            idxAddSelectedBtn.disabled = n === 0;
            idxAddSelectedBtn.classList.toggle('active', n > 0);
        }
    }

    function renderIndexConstituents() {
        if (!idxTableBody) return;
        const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
        const savedSet = _getSavedTickerSet(cfgKey);
        const term = (idxSearchInput ? idxSearchInput.value : '').trim().toUpperCase();

        let rows = idxState.constituents.filter(c => !term || c.ticker.toUpperCase().includes(term));
        rows.sort((a, b) => {
            if (idxState.sortCol === 'ticker') {
                return idxState.sortAsc ? a.ticker.localeCompare(b.ticker) : b.ticker.localeCompare(a.ticker);
            }
            return idxState.sortAsc ? (a.weight - b.weight) : (b.weight - a.weight);
        });

        if (!rows.length) {
            idxTableBody.innerHTML = '<tr><td colspan="5" style="text-align:center; color:var(--text-secondary);">No constituents match filter.</td></tr>';
            updateIdxActionButtons();
            return;
        }

        idxTableBody.innerHTML = rows.map((c, i) => {
            const display = c.ticker.replace(/\.SA$/, '');
            const inList = savedSet.has(display);
            const checked = idxState.selected.has(display) ? 'checked' : '';
            return `<tr>
                <td><input type="checkbox" class="idx-row-cb" data-ticker="${escapeHTML(display)}" ${checked}></td>
                <td style="color:var(--text-secondary);">${i + 1}</td>
                <td style="font-weight:600;">${escapeHTML(display)}</td>
                <td>${Number(c.weight || 0).toFixed(3)}%</td>
                <td>${inList ? '<span class="news-watch-star">★ In my list</span>' : '<span style="color:var(--text-secondary);">—</span>'}</td>
            </tr>`;
        }).join('');

        idxTableBody.querySelectorAll('.idx-row-cb').forEach(cb => {
            cb.addEventListener('change', () => {
                const tk = cb.dataset.ticker;
                if (cb.checked) idxState.selected.add(tk);
                else idxState.selected.delete(tk);
                updateIdxActionButtons();
            });
        });
        updateIdxActionButtons();
        renderIndexDoughnut();
    }

    const IDX_PALETTE = [
        '#00ff9f', '#ff9900', '#38bdf8', '#f472b6', '#a78bfa',
        '#facc15', '#fb7185', '#2dd4bf', '#60a5fa', '#fb923c',
        '#4ade80', '#c084fc', '#22d3ee', '#f87171', '#a3e635',
        '#e879f9', '#34d399', '#fbbf24', '#818cf8', '#f43f5e',
    ];

    function renderIndexDoughnut() {
        if (!idxChartCard || typeof Chart === 'undefined') return;
        const all = [...idxState.constituents].sort((a, b) => (b.weight || 0) - (a.weight || 0));
        if (!all.length) {
            idxChartCard.style.display = 'none';
            return;
        }
        idxChartCard.style.display = 'block';

        const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
        const savedSet = _getSavedTickerSet(cfgKey);
        const totalWeight = all.reduce((s, c) => s + Number(c.weight || 0), 0);
        const top10Weight = all.slice(0, 10).reduce((s, c) => s + Number(c.weight || 0), 0);
        const myCoverage = all.reduce((s, c) => {
            const sym = c.ticker.replace(/\.SA$/, '');
            return s + (savedSet.has(sym) ? Number(c.weight || 0) : 0);
        }, 0);

        if (idxChartTitle) idxChartTitle.textContent = `${idxState.index} WEIGHT DISTRIBUTION`;
        if (idxChartStats) {
            idxChartStats.textContent = `Top 10: ${top10Weight.toFixed(1)}% · ★ My list covers ${myCoverage.toFixed(1)}% of index`;
        }

        const topN = idxState.chartTopN;
        const slices = [];
        if (topN > 0 && all.length > topN) {
            all.slice(0, topN).forEach(c => {
                slices.push({ label: c.ticker.replace(/\.SA$/, ''), weight: Number(c.weight || 0), isOther: false });
            });
            const rest = all.slice(topN).reduce((s, c) => s + Number(c.weight || 0), 0);
            if (rest > 0) {
                slices.push({ label: `Others (${all.length - topN})`, weight: Number(rest.toFixed(3)), isOther: true });
            }
        } else {
            all.forEach(c => {
                slices.push({ label: c.ticker.replace(/\.SA$/, ''), weight: Number(c.weight || 0), isOther: false });
            });
        }

        const colors = slices.map((s, i) => s.isOther ? '#334155' : IDX_PALETTE[i % IDX_PALETTE.length]);
        const defaultCenterHtml = `<div class="idx-center-sym">${escapeHTML(idxState.index)}</div><div class="idx-center-val">${all.length} assets</div><div class="idx-center-sub">Top 10: ${top10Weight.toFixed(1)}%</div>`;
        if (idxDoughnutCenter) idxDoughnutCenter.innerHTML = defaultCenterHtml;

        if (idxDoughnutChart) {
            idxDoughnutChart.destroy();
            idxDoughnutChart = null;
        }
        const canvas = document.getElementById('indices-weight-doughnut');
        if (!canvas) return;
        idxDoughnutChart = new Chart(canvas.getContext('2d'), {
            type: 'doughnut',
            data: {
                labels: slices.map(s => s.label),
                datasets: [{
                    data: slices.map(s => s.weight),
                    backgroundColor: colors,
                    borderColor: '#0a0e14',
                    borderWidth: 1.5,
                    hoverOffset: 8,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '62%',
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const sl = slices[ctx.dataIndex];
                                const pct = totalWeight > 0 ? ((sl.weight / totalWeight) * 100).toFixed(2) : sl.weight.toFixed(2);
                                const star = (!sl.isOther && savedSet.has(sl.label)) ? ' ★' : '';
                                return ` ${sl.label}${star}: ${sl.weight.toFixed(3)}% (${pct}% share)`;
                            },
                        },
                    },
                },
                onHover: (_evt, elements) => {
                    canvas.style.cursor = elements.length ? 'pointer' : 'default';
                    if (!idxDoughnutCenter) return;
                    if (elements.length) {
                        const sl = slices[elements[0].index];
                        const star = (!sl.isOther && savedSet.has(sl.label)) ? ' ★' : '';
                        idxDoughnutCenter.innerHTML = `<div class="idx-center-sym">${escapeHTML(sl.label)}${star}</div><div class="idx-center-val">${sl.weight.toFixed(3)}%</div><div class="idx-center-sub">${sl.isOther ? 'Click to reset filter' : 'Click to filter table'}</div>`;
                    } else {
                        idxDoughnutCenter.innerHTML = defaultCenterHtml;
                    }
                },
                onClick: (_evt, elements) => {
                    if (!elements.length || !idxSearchInput) return;
                    const sl = slices[elements[0].index];
                    if (sl.isOther || idxSearchInput.value.trim().toUpperCase() === sl.label) {
                        idxSearchInput.value = '';
                    } else {
                        idxSearchInput.value = sl.label;
                    }
                    renderIndexConstituents();
                },
            },
        });

        if (idxChartLegend) {
            idxChartLegend.innerHTML = slices.map((sl, i) => {
                const star = (!sl.isOther && savedSet.has(sl.label)) ? '<span class="news-watch-star">★</span>' : '';
                return `<button type="button" class="idx-legend-item" data-legend-sym="${escapeHTML(sl.isOther ? '' : sl.label)}" title="Click to filter table">
                    <span class="idx-legend-dot" style="background:${colors[i]};"></span>
                    <span class="idx-legend-label">${escapeHTML(sl.label)} ${star}</span>
                    <span class="idx-legend-val">${sl.weight.toFixed(2)}%</span>
                </button>`;
            }).join('');
            idxChartLegend.querySelectorAll('.idx-legend-item').forEach(btn => {
                btn.addEventListener('click', () => {
                    if (!idxSearchInput) return;
                    const sym = btn.dataset.legendSym;
                    idxSearchInput.value = (!sym || idxSearchInput.value.trim().toUpperCase() === sym) ? '' : sym;
                    renderIndexConstituents();
                });
            });
        }
    }

    document.querySelectorAll('[data-idx-top]').forEach(btn => {
        btn.addEventListener('click', () => {
            idxState.chartTopN = Number(btn.dataset.idxTop);
            document.querySelectorAll('[data-idx-top]').forEach(b => b.classList.toggle('active', b === btn));
            renderIndexDoughnut();
        });
    });

    async function loadIndexExplorer(indexName, forceRefresh = false) {
        if (!idxTableBody) return;
        const idx = (indexName || 'IBOV').toUpperCase();
        idxState.index = idx;
        idxState.selected.clear();
        if (idxSelectAll) idxSelectAll.checked = false;
        if (idxFeedback) idxFeedback.textContent = '';
        if (idxMetaPill) idxMetaPill.textContent = `Loading ${idx}...`;
        idxTableBody.innerHTML = `<tr><td colspan="5" style="text-align:center; color:var(--text-secondary);">Fetching ${escapeHTML(idx)} composition...</td></tr>`;

        try {
            const url = `${API_BASE}/indices/${encodeURIComponent(idx)}${forceRefresh ? '?refresh=true' : ''}`;
            const resp = await fetch(url);
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
            const data = await resp.json();

            idxState.targetTab = data.target_tab || (idx === 'IFIX' ? 'br-fiis' : 'br-stocks');
            idxState.constituents = data.constituents || [];

            const tabLabel = _labelForTargetTab(idxState.targetTab);
            const capNote = (data.market === 'US' && data.count > 100) ? `Top 100 of ${idx}` : idx;
            if (idxLoadTabBtn) idxLoadTabBtn.textContent = `▶ Load ${capNote} in ${tabLabel}`;
            if (idxAddAllBtn) idxAddAllBtn.textContent = `＋ Add all to my ${tabLabel} list`;
            const dtStr = data.last_updated ? String(data.last_updated).replace('T', ' ').slice(0, 16) : '';
            if (idxMetaPill) idxMetaPill.textContent = `${data.count} constituents${dtStr ? ` · updated ${dtStr}` : ''}`;

            renderIndexConstituents();
        } catch (err) {
            if (idxMetaPill) idxMetaPill.textContent = 'Error';
            idxTableBody.innerHTML = `<tr><td colspan="5" class="bad-metric" style="text-align:center;">${escapeHTML(err.message)}</td></tr>`;
        }
    }

    if (idxRefreshBtn) {
        idxRefreshBtn.addEventListener('click', () => loadIndexExplorer(indexSelect ? indexSelect.value : idxState.index, true));
    }
    if (idxSearchInput) {
        idxSearchInput.addEventListener('input', () => renderIndexConstituents());
    }
    if (idxSelectAll) {
        idxSelectAll.addEventListener('change', () => {
            idxTableBody.querySelectorAll('.idx-row-cb').forEach(cb => {
                cb.checked = idxSelectAll.checked;
                if (cb.checked) idxState.selected.add(cb.dataset.ticker);
                else idxState.selected.delete(cb.dataset.ticker);
            });
            updateIdxActionButtons();
        });
    }
    document.querySelectorAll('[data-idx-sort]').forEach(th => {
        th.addEventListener('click', () => {
            const col = th.dataset.idxSort;
            if (idxState.sortCol === col) idxState.sortAsc = !idxState.sortAsc;
            else { idxState.sortCol = col; idxState.sortAsc = col === 'ticker'; }
            document.querySelectorAll('[data-idx-sort] .idx-sort-ind').forEach(s => { s.textContent = ''; });
            const ind = th.querySelector('.idx-sort-ind');
            if (ind) ind.textContent = idxState.sortAsc ? '▲' : '▼';
            renderIndexConstituents();
        });
    });
    if (idxLoadTabBtn) {
        idxLoadTabBtn.addEventListener('click', () => {
            const target = idxState.targetTab || 'br-stocks';
            tempIndexOverride[target] = idxState.index;
            navItems.forEach(n => n.classList.toggle('active', n.dataset.tab === target));
            currentTab = target;
            loadTabData(target);
        });
    }
    if (idxAddSelectedBtn) {
        idxAddSelectedBtn.addEventListener('click', () => {
            if (idxState.selected.size === 0) return;
            const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
            const tabLabel = _labelForTargetTab(idxState.targetTab);
            const added = _appendToSettingsList(cfgKey, Array.from(idxState.selected));
            if (idxFeedback) idxFeedback.textContent = added > 0 ? `Added ${added} new ticker(s) to ${tabLabel}` : `All selected tickers are already in ${tabLabel}`;
            idxState.selected.clear();
            if (idxSelectAll) idxSelectAll.checked = false;
            renderIndexConstituents();
        });
    }
    if (idxAddAllBtn) {
        idxAddAllBtn.addEventListener('click', () => {
            if (!idxState.constituents.length) return;
            const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
            const tabLabel = _labelForTargetTab(idxState.targetTab);
            const added = _appendToSettingsList(cfgKey, idxState.constituents.map(c => c.ticker));
            if (idxFeedback) idxFeedback.textContent = added > 0 ? `Added ${added} new ticker(s) to ${tabLabel}` : `All ${idxState.index} tickers are already in ${tabLabel}`;
            renderIndexConstituents();
        });
    }
        });
    }
    syncNewsAlertsState();

    // --- Intrinsic Valuation Modal (Track B) ---
    const valModal = document.getElementById('valuation-modal');
    const valModalTitle = document.getElementById('val-modal-title');
    const valModalSubtitle = document.getElementById('val-modal-subtitle');
    const valModalBody = document.getElementById('val-modal-body');
    const valModelSelect = document.getElementById('val-model-select');
    const valCloseBtn = document.getElementById('val-close-btn');
    let valCurrentTicker = null;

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

    async function openValuationModal(ticker, model = 'auto', overrides = null) {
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
            if (!resp.ok) {
                throw new Error(data.detail || `HTTP ${resp.status}`);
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

    // --- Market Indices Explorer (BR & US: Non-Destructive Tab Loader + Opt-In Add) ---
    const idxMarketToggle = document.getElementById('index-market-toggle');
    const idxMetaPill = document.getElementById('index-meta-pill');
    const idxRefreshBtn = document.getElementById('index-refresh-btn');
    const idxLoadTabBtn = document.getElementById('index-load-tab-btn');
    const idxSearchInput = document.getElementById('index-search-input');
    const idxAddSelectedBtn = document.getElementById('index-add-selected-btn');
    const idxAddAllBtn = document.getElementById('index-add-all-btn');
    const idxFeedback = document.getElementById('index-action-feedback');
    const idxSelectAll = document.getElementById('index-select-all');
    const idxTableBody = document.getElementById('indices-table-body');
    const idxChartCard = document.getElementById('indices-chart-card');
    const idxChartTitle = document.getElementById('indices-chart-title');
    const idxChartStats = document.getElementById('indices-chart-stats');
    const idxChartLegend = document.getElementById('indices-chart-legend');
    const idxDoughnutCenter = document.getElementById('indices-doughnut-center');
    let idxDoughnutChart = null;

    const BR_INDEX_OPTIONS = [
        ['IBOV', 'IBOV (Ibovespa)'], ['IFIX', 'IFIX (FIIs)'], ['IDIV', 'IDIV (Dividendos)'],
        ['SMLL', 'SMLL (Small Cap)'], ['IBRA', 'IBRA (Brasil Amplo)'], ['IBRX', 'IBRX (Brasil 100)'],
        ['IBXL', 'IBXL (Brasil 50)'], ['ICO2', 'ICO2 (Carbono Eficiente)'], ['ICON', 'ICON (Consumo)'],
        ['IEEX', 'IEEX (Energia Elétrica)'], ['IFNC', 'IFNC (Financeiro)'], ['IGC', 'IGC (Governança Corp.)'],
        ['IGCT', 'IGCT (Governança Trade)'], ['IGCX', 'IGCX (Governança Diff.)'], ['IGNM', 'IGNM (Novo Mercado)'],
        ['IMAT', 'IMAT (Materiais Básicos)'], ['IMOB', 'IMOB (Imobiliário)'], ['INDX', 'INDX (Setor Industrial)'],
        ['ISEE', 'ISEE (Sustentabilidade)'], ['ITAG', 'ITAG (Tag Along Diff.)'], ['IVBX', 'IVBX (Índice Valor)'],
        ['MLCX', 'MLCX (MidLarge Cap)'], ['UTIL', 'UTIL (Utilidade Pública)'],
    ];
    const US_INDEX_OPTIONS = [
        ['DJI', 'DJI (Dow Jones 30)'], ['NDX', 'NDX (Nasdaq-100)'], ['SP500', 'SP500 (S&P 500)'],
        ['SPYV', 'SPYV (S&P 500 Value)'], ['SPYG', 'SPYG (S&P 500 Growth)'], ['MDY', 'MDY (S&P 400 MidCap)'],
        ['SPSM', 'SPSM (S&P 600 SmallCap)'], ['SLYV', 'SLYV (S&P 600 SmallCap Value)'],
        ['SDY', 'SDY (Dividend Aristocrats)'], ['SPYD', 'SPYD (S&P 500 High Dividend)'],
        ['RWR', 'RWR (Dow Jones US REITs)'], ['XLRE', 'XLRE (S&P Real Estate)'],
        ['XLF', 'XLF (US Financials)'], ['XLK', 'XLK (US Technology)'], ['XLE', 'XLE (US Energy)'],
        ['XLU', 'XLU (US Utilities)'], ['XLV', 'XLV (US Healthcare)'],
        ['XLP', 'XLP (US Consumer Staples)'], ['XLI', 'XLI (US Industrials)'],
    ];

    let idxState = {
        market: 'BR',
        index: 'IBOV',
        targetTab: 'br-stocks',
        constituents: [],
        selected: new Set(),
        sortCol: 'weight',
        sortAsc: false,
        chartTopN: 15,
    };

    function _cfgKeyForTargetTab(targetTab) {
        if (targetTab === 'br-fiis') return 'cfg_fiis';
        if (targetTab === 'us-stocks') return 'cfg_us';
        if (targetTab === 'us-reits') return 'cfg_reits';
        return 'cfg_br';
    }

    function _labelForTargetTab(targetTab) {
        if (targetTab === 'br-fiis') return 'BR FIIs';
        if (targetTab === 'us-stocks') return 'US Stocks';
        if (targetTab === 'us-reits') return 'US REITs';
        return 'BR Stocks';
    }

    if (idxMarketToggle) {
        idxMarketToggle.querySelectorAll('[data-idx-market]').forEach(btn => {
            btn.addEventListener('click', () => {
                const mkt = btn.dataset.idxMarket;
                if (mkt === idxState.market) return;
                idxState.market = mkt;
                idxMarketToggle.querySelectorAll('[data-idx-market]').forEach(b => {
                    b.classList.toggle('active', b.dataset.idxMarket === mkt);
                });
                const opts = mkt === 'US' ? US_INDEX_OPTIONS : BR_INDEX_OPTIONS;
                if (indexSelect) {
                    indexSelect.innerHTML = opts.map(([val, lbl]) => `<option value="${val}">${lbl}</option>`).join('');
                }
                loadIndexExplorer(opts[0][0], false);
            });
        });
    }

    function _getSavedTickerSet(cfgKey) {
        const raw = localStorage.getItem(cfgKey) || '';
        const set = new Set();
        raw.split(/[\r\n,;\t]+/).forEach(t => {
            const clean = t.trim().toUpperCase().replace(/\.SA$/, '');
            if (clean) set.add(clean);
        });
        return set;
    }

    function _appendToSettingsList(cfgKey, rawTickers) {
        const existingRaw = localStorage.getItem(cfgKey) || '';
        const list = [];
        const seen = new Set();
        existingRaw.split(/[\r\n,;\t]+/).forEach(t => {
            const c = t.trim().toUpperCase();
            if (c && !seen.has(c.replace(/\.SA$/, ''))) {
                seen.add(c.replace(/\.SA$/, ''));
                list.push(c);
            }
        });
        let added = 0;
        rawTickers.forEach(t => {
            const cleanNoSa = t.trim().toUpperCase().replace(/\.SA$/, '');
            if (cleanNoSa && !seen.has(cleanNoSa)) {
                seen.add(cleanNoSa);
                list.push(cleanNoSa);
                added++;
            }
        });
        localStorage.setItem(cfgKey, list.join(', '));
        return added;
    }

    function updateIdxActionButtons() {
        if (idxAddSelectedBtn) {
            const n = idxState.selected.size;
            idxAddSelectedBtn.textContent = `＋ Add selected (${n})`;
            idxAddSelectedBtn.disabled = n === 0;
            idxAddSelectedBtn.classList.toggle('active', n > 0);
        }
    }

    function renderIndexConstituents() {
        if (!idxTableBody) return;
        const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
        const savedSet = _getSavedTickerSet(cfgKey);
        const term = (idxSearchInput ? idxSearchInput.value : '').trim().toUpperCase();

        let rows = idxState.constituents.filter(c => !term || c.ticker.toUpperCase().includes(term));
        rows.sort((a, b) => {
            if (idxState.sortCol === 'ticker') {
                return idxState.sortAsc ? a.ticker.localeCompare(b.ticker) : b.ticker.localeCompare(a.ticker);
            }
            return idxState.sortAsc ? (a.weight - b.weight) : (b.weight - a.weight);
        });

        if (!rows.length) {
            idxTableBody.innerHTML = '<tr><td colspan="5" style="text-align:center; color:var(--text-secondary);">No constituents match filter.</td></tr>';
            updateIdxActionButtons();
            return;
        }

        idxTableBody.innerHTML = rows.map((c, i) => {
            const display = c.ticker.replace(/\.SA$/, '');
            const inList = savedSet.has(display);
            const checked = idxState.selected.has(display) ? 'checked' : '';
            return `<tr>
                <td><input type="checkbox" class="idx-row-cb" data-ticker="${escapeHTML(display)}" ${checked}></td>
                <td style="color:var(--text-secondary);">${i + 1}</td>
                <td style="font-weight:600;">${escapeHTML(display)}</td>
                <td>${Number(c.weight || 0).toFixed(3)}%</td>
                <td>${inList ? '<span class="news-watch-star">★ In my list</span>' : '<span style="color:var(--text-secondary);">—</span>'}</td>
            </tr>`;
        }).join('');

        idxTableBody.querySelectorAll('.idx-row-cb').forEach(cb => {
            cb.addEventListener('change', () => {
                const tk = cb.dataset.ticker;
                if (cb.checked) idxState.selected.add(tk);
                else idxState.selected.delete(tk);
                updateIdxActionButtons();
            });
        });
        updateIdxActionButtons();
        renderIndexDoughnut();
    }

    const IDX_PALETTE = [
        '#00ff9f', '#ff9900', '#38bdf8', '#f472b6', '#a78bfa',
        '#facc15', '#fb7185', '#2dd4bf', '#60a5fa', '#fb923c',
        '#4ade80', '#c084fc', '#22d3ee', '#f87171', '#a3e635',
        '#e879f9', '#34d399', '#fbbf24', '#818cf8', '#f43f5e',
    ];

    function renderIndexDoughnut() {
        if (!idxChartCard || typeof Chart === 'undefined') return;
        const all = [...idxState.constituents].sort((a, b) => (b.weight || 0) - (a.weight || 0));
        if (!all.length) {
            idxChartCard.style.display = 'none';
            return;
        }
        idxChartCard.style.display = 'block';

        const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
        const savedSet = _getSavedTickerSet(cfgKey);
        const totalWeight = all.reduce((s, c) => s + Number(c.weight || 0), 0);
        const top10Weight = all.slice(0, 10).reduce((s, c) => s + Number(c.weight || 0), 0);
        const myCoverage = all.reduce((s, c) => {
            const sym = c.ticker.replace(/\.SA$/, '');
            return s + (savedSet.has(sym) ? Number(c.weight || 0) : 0);
        }, 0);

        if (idxChartTitle) idxChartTitle.textContent = `${idxState.index} WEIGHT DISTRIBUTION`;
        if (idxChartStats) {
            idxChartStats.textContent = `Top 10: ${top10Weight.toFixed(1)}% · ★ My list covers ${myCoverage.toFixed(1)}% of index`;
        }

        const topN = idxState.chartTopN;
        const slices = [];
        if (topN > 0 && all.length > topN) {
            all.slice(0, topN).forEach(c => {
                slices.push({ label: c.ticker.replace(/\.SA$/, ''), weight: Number(c.weight || 0), isOther: false });
            });
            const rest = all.slice(topN).reduce((s, c) => s + Number(c.weight || 0), 0);
            if (rest > 0) {
                slices.push({ label: `Others (${all.length - topN})`, weight: Number(rest.toFixed(3)), isOther: true });
            }
        } else {
            all.forEach(c => {
                slices.push({ label: c.ticker.replace(/\.SA$/, ''), weight: Number(c.weight || 0), isOther: false });
            });
        }

        const colors = slices.map((s, i) => s.isOther ? '#334155' : IDX_PALETTE[i % IDX_PALETTE.length]);
        const defaultCenterHtml = `<div class="idx-center-sym">${escapeHTML(idxState.index)}</div><div class="idx-center-val">${all.length} assets</div><div class="idx-center-sub">Top 10: ${top10Weight.toFixed(1)}%</div>`;
        if (idxDoughnutCenter) idxDoughnutCenter.innerHTML = defaultCenterHtml;

        if (idxDoughnutChart) {
            idxDoughnutChart.destroy();
            idxDoughnutChart = null;
        }
        const canvas = document.getElementById('indices-weight-doughnut');
        if (!canvas) return;
        idxDoughnutChart = new Chart(canvas.getContext('2d'), {
            type: 'doughnut',
            data: {
                labels: slices.map(s => s.label),
                datasets: [{
                    data: slices.map(s => s.weight),
                    backgroundColor: colors,
                    borderColor: '#0a0e14',
                    borderWidth: 1.5,
                    hoverOffset: 8,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '62%',
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const sl = slices[ctx.dataIndex];
                                const pct = totalWeight > 0 ? ((sl.weight / totalWeight) * 100).toFixed(2) : sl.weight.toFixed(2);
                                const star = (!sl.isOther && savedSet.has(sl.label)) ? ' ★' : '';
                                return ` ${sl.label}${star}: ${sl.weight.toFixed(3)}% (${pct}% share)`;
                            },
                        },
                    },
                },
                onHover: (_evt, elements) => {
                    canvas.style.cursor = elements.length ? 'pointer' : 'default';
                    if (!idxDoughnutCenter) return;
                    if (elements.length) {
                        const sl = slices[elements[0].index];
                        const star = (!sl.isOther && savedSet.has(sl.label)) ? ' ★' : '';
                        idxDoughnutCenter.innerHTML = `<div class="idx-center-sym">${escapeHTML(sl.label)}${star}</div><div class="idx-center-val">${sl.weight.toFixed(3)}%</div><div class="idx-center-sub">${sl.isOther ? 'Click to reset filter' : 'Click to filter table'}</div>`;
                    } else {
                        idxDoughnutCenter.innerHTML = defaultCenterHtml;
                    }
                },
                onClick: (_evt, elements) => {
                    if (!elements.length || !idxSearchInput) return;
                    const sl = slices[elements[0].index];
                    if (sl.isOther || idxSearchInput.value.trim().toUpperCase() === sl.label) {
                        idxSearchInput.value = '';
                    } else {
                        idxSearchInput.value = sl.label;
                    }
                    renderIndexConstituents();
                },
            },
        });

        if (idxChartLegend) {
            idxChartLegend.innerHTML = slices.map((sl, i) => {
                const star = (!sl.isOther && savedSet.has(sl.label)) ? '<span class="news-watch-star">★</span>' : '';
                return `<button type="button" class="idx-legend-item" data-legend-sym="${escapeHTML(sl.isOther ? '' : sl.label)}" title="Click to filter table">
                    <span class="idx-legend-dot" style="background:${colors[i]};"></span>
                    <span class="idx-legend-label">${escapeHTML(sl.label)} ${star}</span>
                    <span class="idx-legend-val">${sl.weight.toFixed(2)}%</span>
                </button>`;
            }).join('');
            idxChartLegend.querySelectorAll('.idx-legend-item').forEach(btn => {
                btn.addEventListener('click', () => {
                    if (!idxSearchInput) return;
                    const sym = btn.dataset.legendSym;
                    idxSearchInput.value = (!sym || idxSearchInput.value.trim().toUpperCase() === sym) ? '' : sym;
                    renderIndexConstituents();
                });
            });
        }
    }

    document.querySelectorAll('[data-idx-top]').forEach(btn => {
        btn.addEventListener('click', () => {
            idxState.chartTopN = Number(btn.dataset.idxTop);
            document.querySelectorAll('[data-idx-top]').forEach(b => b.classList.toggle('active', b === btn));
            renderIndexDoughnut();
        });
    });

    async function loadIndexExplorer(indexName, forceRefresh = false) {
        if (!idxTableBody) return;
        const idx = (indexName || 'IBOV').toUpperCase();
        idxState.index = idx;
        idxState.selected.clear();
        if (idxSelectAll) idxSelectAll.checked = false;
        if (idxFeedback) idxFeedback.textContent = '';
        if (idxMetaPill) idxMetaPill.textContent = `Loading ${idx}...`;
        idxTableBody.innerHTML = `<tr><td colspan="5" style="text-align:center; color:var(--text-secondary);">Fetching ${escapeHTML(idx)} composition...</td></tr>`;

        try {
            const url = `${API_BASE}/indices/${encodeURIComponent(idx)}${forceRefresh ? '?refresh=true' : ''}`;
            const resp = await fetch(url);
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
            const data = await resp.json();

            idxState.targetTab = data.target_tab || (idx === 'IFIX' ? 'br-fiis' : 'br-stocks');
            idxState.constituents = data.constituents || [];

            const tabLabel = _labelForTargetTab(idxState.targetTab);
            const capNote = (data.market === 'US' && data.count > 100) ? `Top 100 of ${idx}` : idx;
            if (idxLoadTabBtn) idxLoadTabBtn.textContent = `▶ Load ${capNote} in ${tabLabel}`;
            if (idxAddAllBtn) idxAddAllBtn.textContent = `＋ Add all to my ${tabLabel} list`;
            const dtStr = data.last_updated ? String(data.last_updated).replace('T', ' ').slice(0, 16) : '';
            if (idxMetaPill) idxMetaPill.textContent = `${data.count} constituents${dtStr ? ` · updated ${dtStr}` : ''}`;

            renderIndexConstituents();
        } catch (err) {
            if (idxMetaPill) idxMetaPill.textContent = 'Error';
            idxTableBody.innerHTML = `<tr><td colspan="5" class="bad-metric" style="text-align:center;">${escapeHTML(err.message)}</td></tr>`;
        }
    }

    if (idxRefreshBtn) {
        idxRefreshBtn.addEventListener('click', () => loadIndexExplorer(indexSelect ? indexSelect.value : idxState.index, true));
    }
    if (idxSearchInput) {
        idxSearchInput.addEventListener('input', () => renderIndexConstituents());
    }
    if (idxSelectAll) {
        idxSelectAll.addEventListener('change', () => {
            idxTableBody.querySelectorAll('.idx-row-cb').forEach(cb => {
                cb.checked = idxSelectAll.checked;
                if (cb.checked) idxState.selected.add(cb.dataset.ticker);
                else idxState.selected.delete(cb.dataset.ticker);
            });
            updateIdxActionButtons();
        });
    }
    document.querySelectorAll('[data-idx-sort]').forEach(th => {
        th.addEventListener('click', () => {
            const col = th.dataset.idxSort;
            if (idxState.sortCol === col) idxState.sortAsc = !idxState.sortAsc;
            else { idxState.sortCol = col; idxState.sortAsc = col === 'ticker'; }
            document.querySelectorAll('[data-idx-sort] .idx-sort-ind').forEach(s => { s.textContent = ''; });
            const ind = th.querySelector('.idx-sort-ind');
            if (ind) ind.textContent = idxState.sortAsc ? '▲' : '▼';
            renderIndexConstituents();
        });
    });
    if (idxLoadTabBtn) {
        idxLoadTabBtn.addEventListener('click', () => {
            const target = idxState.targetTab || 'br-stocks';
            tempIndexOverride[target] = idxState.index;
            navItems.forEach(n => n.classList.toggle('active', n.dataset.tab === target));
            currentTab = target;
            loadTabData(target);
        });
    }
    if (idxAddSelectedBtn) {
        idxAddSelectedBtn.addEventListener('click', () => {
            if (idxState.selected.size === 0) return;
            const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
            const tabLabel = _labelForTargetTab(idxState.targetTab);
            const added = _appendToSettingsList(cfgKey, Array.from(idxState.selected));
            if (idxFeedback) idxFeedback.textContent = added > 0 ? `Added ${added} new ticker(s) to ${tabLabel}` : `All selected tickers are already in ${tabLabel}`;
            idxState.selected.clear();
            if (idxSelectAll) idxSelectAll.checked = false;
            renderIndexConstituents();
        });
    }
    if (idxAddAllBtn) {
        idxAddAllBtn.addEventListener('click', () => {
            if (!idxState.constituents.length) return;
            const cfgKey = _cfgKeyForTargetTab(idxState.targetTab);
            const tabLabel = _labelForTargetTab(idxState.targetTab);
            const added = _appendToSettingsList(cfgKey, idxState.constituents.map(c => c.ticker));
            if (idxFeedback) idxFeedback.textContent = added > 0 ? `Added ${added} new ticker(s) to ${tabLabel}` : `All ${idxState.index} tickers are already in ${tabLabel}`;
            renderIndexConstituents();
        });
    }

    // --- About App Page ---
    let aboutLoaded = false;

    async function loadAboutPage() {
        if (aboutLoaded) return; // Only fetch once

        aboutContent.innerHTML = '<div style="text-align: center; padding: 3rem; color: var(--text-secondary);">Loading documentation...</div>';

        try {
            const response = await fetch(`${API_BASE}/readme`);
            if (!response.ok) throw new Error('Failed to fetch README');
            const markdown = await response.text();

            // Configure marked with custom renderer for mermaid blocks
            const renderer = new marked.Renderer();
            const originalCodeRenderer = renderer.code;

            renderer.code = function({ text, lang }) {
                if (lang === 'mermaid') {
                    return `<div class="mermaid">${text}</div>`;
                }
                // Default code block rendering
                const escaped = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
                return `<pre><code class="language-${lang || ''}">${escaped}</code></pre>`;
            };

            // Fix image paths: point directly to the backend assets static server
            const backendOrigin = API_BASE.replace(/\/api\/?$/, '');
            const fixedMarkdown = markdown.replace(/!\[([^\]]*)\]\(assets\//g, `![$1](${backendOrigin}/assets/`);

            marked.setOptions({
                renderer: renderer,
                breaks: true,
                gfm: true,
            });

            aboutContent.innerHTML = marked.parse(fixedMarkdown);

            // Initialize mermaid diagrams
            if (typeof mermaid !== 'undefined') {
                const isDark = document.body.classList.contains('theme-dark');
                mermaid.initialize({
                    startOnLoad: false,
                    theme: isDark ? 'dark' : 'default',
                    securityLevel: 'loose',
                    fontFamily: 'Fira Code, monospace',
                });
                const mermaidElements = aboutContent.querySelectorAll('.mermaid');
                if (mermaidElements.length > 0) {
                    await mermaid.run({ nodes: mermaidElements });
                }
            }

            aboutLoaded = true;
        } catch (error) {
            aboutContent.innerHTML = `<div style="text-align: center; padding: 3rem; color: var(--danger);">Error loading documentation: ${escapeHTML(error.message)}</div>`;
        }
    }
});
