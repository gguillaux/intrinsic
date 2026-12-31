/**
 * Shared application state, constants, DOM references, and cross-module callbacks.
 */

export const API_BASE = (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1')
    ? 'http://localhost:8000/api'
    : '/api';
export const NEWS_PAGE_SIZE = 200;

export const TAB_CONFIG = {
    'br-stocks': { title: 'BR Stocks (Ações)', subtitle: 'Focus on high FCF, EPS, low Debt, P/E, and PEG < 1', type: 'stock' },
    'us-stocks': { title: 'US Stocks', subtitle: 'Focus on high FCF, EPS, low Debt, P/E, and PEG < 1', type: 'stock' },
    'br-fiis': { title: 'BR FIIs (REITs)', subtitle: 'Focus on Dividend Yield, P/VPA, and 52W Price Range', type: 'reit' },
    'us-reits': { title: 'US REITs', subtitle: 'Focus on FFO Yield, P/FFO, Payout, Leverage, and Dividend Growth', type: 'reit' },
    'b3-indices': { title: 'Market Indices Explorer', subtitle: 'Explore B3 & US index constituents, weights, and load into any tab', type: 'config' },
    'market-news': { title: 'Market News Feed', subtitle: 'Latest corporate and economic announcements (B3)', type: 'news' },
    'about-app': { title: 'About Intrinsic', subtitle: 'Architecture, Methodology & Documentation', type: 'about' },
};

export const state = {
    currentTab: 'br-stocks',
    currentData: [],
    currentSort: { column: null, asc: true },
    activeFilters: {},
    currentController: null,
    currentViewMode: 'table',
    gridChartInstances: [],
    originalColKeys: [],
    // Temporary in-memory index view per tab (resets on reload; never touches localStorage)
    tempIndexOverride: { 'br-stocks': null, 'br-fiis': null, 'us-stocks': null, 'us-reits': null },
    hideMreits: localStorage.getItem('us_reits_hide_mreits') === 'true',
    sectorRankMode: localStorage.getItem('stocks_sector_rank') === 'true',
    stockStrategy: localStorage.getItem('stocks_strategy') || 'default',
    dvSafeOnly: localStorage.getItem('stocks_dv_safe_only') === 'true',
    fiiTypeFilter: 'all',
    // Owned portfolio & active/watching journal thesis badges
    portfolioTickers: new Set(),
    journalTickers: new Set(),
    selectedCompareTickers: new Set(),
    // News state
    currentNewsMarket: localStorage.getItem('news_market') || 'BR',
    newsWatchOnly: localStorage.getItem('news_watch_only') === 'true',
    activeNewsCategories: new Set(['material', 'insider', 'proventos', 'routine', 'other']),
    selectedNewsTypes: new Set(),
    newsShowAll: false,
    newsAlertsEnabled: localStorage.getItem('news_alerts_enabled') === 'true',
};

/** Populated once inside initDom() on DOMContentLoaded. */
export const dom = {};

/** Cross-module function registry to avoid circular ES module imports. */
export const callbacks = {
    loadTabData: async () => {},
    renderTableHeaders: () => {},
    renderTableBody: () => {},
    getFilteredData: () => [],
    applyViewMode: () => {},
    openValuationModal: () => {},
    openAuditModal: () => {},
    openCompareModal: () => {},
    openJournalWithTicker: () => {},
    openTickerDrawer: () => {},
    loadIndexExplorer: () => {},
    refreshUserBadges: async () => {},
};

export function initDom() {
    Object.assign(dom, {
        navItems: document.querySelectorAll('.nav-item'),
        pageTitle: document.getElementById('page-title'),
        pageSubtitle: document.getElementById('page-subtitle'),
        tableHeaderRow: document.getElementById('table-header-row'),
        tableFilterRow: document.getElementById('table-filter-row'),
        tableBody: document.getElementById('table-body'),
        loader: document.getElementById('loader'),
        tableContainer: document.getElementById('table-view'),
        refreshBtn: document.getElementById('refresh-btn'),
        exportBtn: document.getElementById('export-btn'),
        searchInput: document.getElementById('search-input'),
        indexSelect: document.getElementById('index-select'),
        configSection: document.getElementById('config-section'),
        dataSection: document.getElementById('data-section'),
        aboutSection: document.getElementById('about-section'),
        aboutContent: document.getElementById('about-content'),
        filtersContainer: document.getElementById('filters-container'),
        newsMarketToggle: document.getElementById('news-market-toggle'),
        newsRangeBar: document.getElementById('news-range-bar'),
        newsDateFrom: document.getElementById('news-date-from'),
        newsDateTo: document.getElementById('news-date-to'),
        newsTypesDropdown: document.getElementById('news-types-dropdown'),
        newsTypesBtn: document.getElementById('news-types-btn'),
        newsTypesMenu: document.getElementById('news-types-menu'),
        newsTypesClear: document.getElementById('news-types-clear'),
        newsControlsBar: document.getElementById('news-controls-bar'),
        newsWatchToggle: document.getElementById('news-watch-toggle'),
        newsEnrichBtn: document.getElementById('news-enrich-btn'),
        newsProventosBtn: document.getElementById('news-proventos-btn'),
        newsAlertsBtn: document.getElementById('news-alerts-btn'),
        themeToggleBtn: document.getElementById('theme-toggle-btn'),
        hideMreitsToggle: document.getElementById('hide-mreits-toggle'),
        sectorRankToggle: document.getElementById('sector-rank-toggle'),
        strategySelect: document.getElementById('strategy-select'),
        dvSafeOnlyToggle: document.getElementById('dv-safe-only-toggle'),
        scannerOpenBtn: document.getElementById('scanner-open-btn'),
        fiiTypeBar: document.getElementById('fii-type-bar'),
        portfolioBtn: document.getElementById('portfolio-btn'),
        journalBtn: document.getElementById('journal-btn'),
        viewToggleBtn: document.getElementById('view-toggle-btn'),
        valuationGrid: document.getElementById('valuation-grid'),
        manualAssetsSection: document.getElementById('manual-assets-section'),
        manualAssetsCheckbox: document.getElementById('manual-assets-checkbox'),
        manualAssetsContainer: document.getElementById('manual-assets-input-container'),
        manualAssetsTextarea: document.getElementById('manual-assets-textarea'),
        indexOverrideBanner: document.getElementById('index-override-banner'),
        indexOverrideText: document.getElementById('index-override-text'),
        indexOverrideResetBtn: document.getElementById('index-override-reset-btn'),
        tableStatusBar: document.getElementById('table-status-bar'),
        tableStatusText: document.getElementById('table-status-text'),
        clearFiltersBtn: document.getElementById('clear-filters-btn'),
        compareOpenBtn: document.getElementById('compare-open-btn'),
    });
}
