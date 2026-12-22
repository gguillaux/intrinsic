/**
 * Embedded Right-Side AI Analyst Chat Drawer.
 * Supports popup-first native OAuth login (OpenRouter PKCE, GitHub/Copilot, Google/Gemini,
 * Claude via OpenRouter) plus manual API keys & local Ollama via the SSRF-safe SSE proxy.
 */
import { API_BASE, TAB_CONFIG, callbacks, dom, state } from './state.js';
import { escapeHTML } from './utils.js';

const STORAGE_KEYS_KEY = 'intrinsic_llm_keys';
const STORAGE_CONFIG_KEY = 'intrinsic_llm_config';
const SESSION_HISTORY_KEY = 'intrinsic_chat_history';
const PKCE_VERIFIER_SESSION_KEY = 'openrouter_pkce_verifier';
const PKCE_TARGET_MODEL_KEY = 'openrouter_target_model';
const MAX_PINNED = 5;
const MAX_VISIBLE_ROWS = 25;
const MAX_HISTORY_MESSAGES = 20;

const FALLBACK_PROVIDERS = [
    {
        id: 'gemini',
        label: 'Gemini',
        auth_type: 'api_key',
        key_url: 'https://aistudio.google.com/apikey',
        default_model: 'gemini-2.5-flash',
        models: ['gemini-2.5-flash', 'gemini-3.5-flash', 'gemini-4-hydrogen', 'gemini-2.0-flash'],
        env_configured: false,
        oauth_mode: 'google_oauth',
        oauth_configured: false,
    },
    {
        id: 'claude',
        label: 'Claude',
        auth_type: 'api_key',
        key_url: 'https://console.anthropic.com/settings/keys',
        default_model: 'claude-sonnet-4-20250514',
        models: ['claude-sonnet-4-20250514', 'claude-3-7-sonnet-latest', 'claude-3-5-haiku-latest'],
        env_configured: false,
        oauth_mode: 'openrouter_claude',
        oauth_configured: true,
    },
    {
        id: 'grok',
        label: 'Grok (xAI)',
        auth_type: 'api_key',
        key_url: 'https://console.x.ai/',
        default_model: 'grok-3',
        models: ['grok-3', 'grok-3-mini', 'grok-4'],
        env_configured: false,
        oauth_mode: null,
        oauth_configured: false,
    },
    {
        id: 'copilot',
        label: 'Copilot (GitHub Models)',
        auth_type: 'api_key',
        key_url: 'https://github.com/settings/tokens',
        default_model: 'gpt-4o',
        models: ['gpt-4o', 'gpt-4o-mini', 'o3-mini'],
        env_configured: false,
        oauth_mode: 'github_oauth',
        oauth_configured: false,
    },
    {
        id: 'openrouter',
        label: 'OpenRouter (All LLMs)',
        auth_type: 'oauth_or_key',
        key_url: 'https://openrouter.ai/keys',
        default_model: 'google/gemini-2.5-flash',
        models: ['google/gemini-2.5-flash', 'anthropic/claude-sonnet-4', 'x-ai/grok-3', 'openai/gpt-4o'],
        env_configured: false,
        oauth_mode: 'openrouter_pkce',
        oauth_configured: true,
    },
    {
        id: 'openai',
        label: 'OpenAI',
        auth_type: 'api_key',
        key_url: 'https://platform.openai.com/api-keys',
        default_model: 'gpt-4o-mini',
        models: ['gpt-4o-mini', 'gpt-4o', 'o3-mini'],
        env_configured: false,
        oauth_mode: null,
        oauth_configured: false,
    },
    {
        id: 'ollama',
        label: 'Ollama (Local)',
        auth_type: 'none',
        key_url: 'https://ollama.com/',
        default_model: 'llama3.1',
        models: ['llama3.1', 'qwen2.5', 'mistral'],
        env_configured: false,
        oauth_mode: null,
        oauth_configured: false,
    },
];

const TAB_ROW_KEYS = {
    'br-stocks': ['final_rank', 'ticker', 'name', 'sector', 'price', 'peg', 'p_fcf', 'pe', 'p_a', 'eps', 'earnings_yield', 'debt_ebit', 'roic', 'roe', 'net_margin', 'dividend_yield', 'magic_rank'],
    'us-stocks': ['final_rank', 'ticker', 'name', 'sector', 'price', 'peg', 'p_fcf', 'pe', 'p_a', 'eps', 'earnings_yield', 'debt_ebit', 'roic', 'roe', 'net_margin', 'dividend_yield', 'magic_rank'],
    'br-fiis': ['final_rank', 'ticker', 'name', 'segmento', 'price', 'ceiling_price', 'dividend_yield', 'ffo_yield', 'p_vpa', 'dy_cagr', 'val_12m', 'liquidez', 'vacancia', 'sharpe_ratio'],
    'us-reits': ['final_rank', 'ticker', 'name', 'segmento', 'price', 'dividend_yield', 'p_ffo', 'ffo_yield', 'ffo_payout', 'p_fcf', 'p_vpa', 'p_a', 'dy_cagr', 'debt_ebit', 'roe', 'val_12m'],
    'market-news': ['parsedDate', 'parsedTime', 'parsedAsset', 'category', 'parsedType', 'reactionPct', 'parsedHeadline'],
};

const QUICK_PROMPTS = {
    'br-stocks': [
        'Why is #1 ranked above #2 in this list?',
        'Spot leverage or accounting risks in the top 10',
        'Compare the best Magic Formula vs. main rank picks',
    ],
    'us-stocks': [
        'Why is #1 ranked above #2 in this list?',
        'Which top stocks combine low PEG and high ROIC?',
        'Highlight potential value traps in the visible rows',
    ],
    'br-fiis': [
        'Audit dividend sustainability (DY vs. FFO Yield) in top 10',
        'Which FIIs trade below ceiling price with low vacancy?',
        'Compare the top 5 FIIs by risk-adjusted return (Sharpe)',
    ],
    'us-reits': [
        'Flag yield traps (DY > 14% or payout > 100%) in this view',
        'Compare FFO payout & leverage of the top 5 REITs',
        'Separate quality Equity REITs from mREITs in top 10',
    ],
    'market-news': [
        'Summarize the most material filings visible right now',
        'Which headlines show notable price reactions or insider activity?',
        'Group today’s key proventos and corporate events by ticker',
    ],
    'b3-indices': [
        'Analyze concentration risk in the top 10 constituents',
        'Summarize the weight distribution of this index',
        'Which constituents dominate this benchmark?',
    ],
};

let providers = [...FALLBACK_PROVIDERS];
let savedKeys = {};
let llmConfig = {
    provider: 'gemini',
    model: 'gemini-2.5-flash',
    modelsByProvider: {},
    verifiedProviders: {},
};
let messages = [];
let streamAbortController = null;
let connectPanelOpen = false;

// DOM refs inside drawer
let els = {};

function loadStorage() {
    try {
        savedKeys = JSON.parse(localStorage.getItem(STORAGE_KEYS_KEY) || '{}') || {};
    } catch {
        savedKeys = {};
    }
    try {
        const cfg = JSON.parse(localStorage.getItem(STORAGE_CONFIG_KEY) || '{}') || {};
        llmConfig = {
            provider: cfg.provider || 'gemini',
            model: cfg.model || '',
            modelsByProvider: (cfg.modelsByProvider && typeof cfg.modelsByProvider === 'object') ? cfg.modelsByProvider : {},
            verifiedProviders: cfg.verifiedProviders || {},
        };
    } catch {
        llmConfig = { provider: 'gemini', model: 'gemini-2.5-flash', modelsByProvider: {}, verifiedProviders: {} };
    }
    try {
        const hist = JSON.parse(sessionStorage.getItem(SESSION_HISTORY_KEY) || '[]');
        messages = Array.isArray(hist) ? hist.slice(-MAX_HISTORY_MESSAGES) : [];
    } catch {
        messages = [];
    }
}

function saveStorage() {
    localStorage.setItem(STORAGE_KEYS_KEY, JSON.stringify(savedKeys));
    localStorage.setItem(STORAGE_CONFIG_KEY, JSON.stringify(llmConfig));
}

function saveSessionHistory() {
    try {
        sessionStorage.setItem(SESSION_HISTORY_KEY, JSON.stringify(messages.slice(-MAX_HISTORY_MESSAGES)));
    } catch { /* ignore storage quota errors */ }
}

function getProviderMeta(id) {
    return providers.find(p => p.id === id) || providers[0];
}

function getModelForProvider(id) {
    const p = getProviderMeta(id);
    const saved = llmConfig.modelsByProvider && llmConfig.modelsByProvider[id];
    return (saved && saved.trim()) || (p ? p.default_model : '');
}

function isProviderConnected(id) {
    const p = getProviderMeta(id);
    if (!p) return false;
    if (p.auth_type === 'none') return true;
    return Boolean((savedKeys[id] || '').trim() || p.env_configured);
}

function updateStatusBadge() {
    if (!els.status) return;
    const p = getProviderMeta(llmConfig.provider);
    if (!p) return;
    if (isProviderConnected(p.id)) {
        const modeLabel = p.auth_type === 'none' ? 'Local' : (savedKeys[p.id] ? 'Connected' : 'Env Key');
        els.status.textContent = `${p.label.split(' ')[0]} · ${modeLabel}`;
        els.status.className = 'ai-chat-status connected';
    } else {
        els.status.textContent = 'Disconnected';
        els.status.className = 'ai-chat-status disconnected';
    }
}

function setConnectFeedback(text, kind = '') {
    if (!els.connectFeedback) return;
    els.connectFeedback.textContent = text;
    els.connectFeedback.className = `ai-chat-connect-feedback ${kind}`.trim();
}

function renderProviderTabs() {
    if (!els.providerTabs) return;
    els.providerTabs.innerHTML = providers.map(p => {
        const active = p.id === llmConfig.provider ? ' active' : '';
        const dot = isProviderConnected(p.id) ? '● ' : '';
        return `<button type="button" class="ai-chat-provider-pill${active}" data-provider="${escapeHTML(p.id)}">${dot}${escapeHTML(p.label.split(' (')[0])}</button>`;
    }).join('');
    els.providerTabs.querySelectorAll('.ai-chat-provider-pill').forEach(btn => {
        btn.addEventListener('click', () => {
            llmConfig.provider = btn.dataset.provider;
            llmConfig.model = getModelForProvider(llmConfig.provider);
            saveStorage();
            setConnectFeedback('');
            syncConnectPanelFields();
            renderProviderTabs();
            updateStatusBadge();
        });
    });
}

function syncConnectPanelFields() {
    const p = getProviderMeta(llmConfig.provider);
    if (!p) return;

    // Native popup login button per provider
    if (els.nativeOauthWrap && els.nativeOauthBtn && els.oauthNote) {
        if (p.oauth_mode === 'openrouter_pkce') {
            els.nativeOauthWrap.style.display = 'block';
            els.nativeOauthBtn.textContent = '🔐 Sign in with OpenRouter (Popup)';
            els.oauthNote.textContent = 'Zero setup — unlocks Gemini, Claude, Grok & GPT in one sign-in.';
        } else if (p.oauth_mode === 'openrouter_claude') {
            els.nativeOauthWrap.style.display = 'block';
            els.nativeOauthBtn.textContent = '🔐 Sign in to Claude via OpenRouter';
            els.oauthNote.textContent = 'Anthropic has no direct 3rd-party OAuth; this opens a native popup for Claude Sonnet via OpenRouter.';
        } else if (p.oauth_mode === 'github_oauth') {
            els.nativeOauthWrap.style.display = 'block';
            els.nativeOauthBtn.textContent = '🐙 Sign in with GitHub (Copilot)';
            els.oauthNote.textContent = p.oauth_configured
                ? 'Opens GitHub OAuth popup for GitHub Models.'
                : 'Add GITHUB_OAUTH_CLIENT_ID & SECRET in .env to enable popup login, or paste a GitHub PAT below.';
        } else if (p.oauth_mode === 'google_oauth') {
            els.nativeOauthWrap.style.display = 'block';
            els.nativeOauthBtn.textContent = '🔵 Sign in with Google (Gemini)';
            els.oauthNote.textContent = p.oauth_configured
                ? 'Opens Google OAuth popup for Gemini API.'
                : 'Add GOOGLE_OAUTH_CLIENT_ID & SECRET in .env to enable popup login, or paste an AI Studio key below.';
        } else {
            els.nativeOauthWrap.style.display = 'none';
            els.oauthNote.textContent = '';
        }
    }

    // Manual API key accordion
    if (els.manualDetails) {
        if (p.auth_type === 'none') {
            els.manualDetails.style.display = 'none';
        } else {
            els.manualDetails.style.display = 'block';
            // Open automatically for key-only providers or unconfigured OAuth providers
            els.manualDetails.open = !p.oauth_mode || (!p.oauth_configured && !savedKeys[p.id]);
        }
    }

    if (els.keyInput) {
        els.keyInput.value = savedKeys[p.id] || '';
        els.keyInput.placeholder = p.id === 'copilot'
            ? 'Paste GitHub PAT (Models access)...'
            : `Paste ${p.label} API key...`;
    }
    if (els.keyLink) {
        els.keyLink.href = p.key_url || '#';
        els.keyLink.textContent = p.id === 'copilot' ? 'Create PAT ↗' : 'Get key ↗';
    }
    if (els.envHint) {
        els.envHint.style.display = p.env_configured ? 'block' : 'none';
    }
    if (els.modelList) {
        els.modelList.innerHTML = (p.models || [])
            .map(m => `<option value="${escapeHTML(m)}"></option>`)
            .join('');
    }
    if (els.modelInput) {
        els.modelInput.value = getModelForProvider(p.id);
    }
}

function setConnectPanelVisible(visible) {
    connectPanelOpen = visible;
    if (els.connectPanel) {
        els.connectPanel.style.display = visible ? 'block' : 'none';
    }
    if (visible) {
        renderProviderTabs();
        syncConnectPanelFields();
    }
}

function setDrawerOpen(open) {
    state.chatOpen = Boolean(open);
    localStorage.setItem('ai_chat_open', String(state.chatOpen));
    if (dom.aiChatDrawer) dom.aiChatDrawer.classList.toggle('open', state.chatOpen);
    if (dom.aiChatToggleBtn) dom.aiChatToggleBtn.classList.toggle('active', state.chatOpen);
    if (state.chatOpen) {
        if (!isProviderConnected(llmConfig.provider)) setConnectPanelVisible(true);
        updateContextBar();
        if (els.input) els.input.focus();
    }
}

// --- Native Popup OAuth Flows ---

function openCenteredPopup(url, name) {
    const w = 540;
    const h = 680;
    const left = Math.max(0, Math.round(window.screenX + (window.outerWidth - w) / 2));
    const top = Math.max(0, Math.round(window.screenY + (window.outerHeight - h) / 2));
    return window.open(url, name, `width=${w},height=${h},left=${left},top=${top},resizable=yes,scrollbars=yes`);
}

function base64UrlEncode(bytes) {
    let str = '';
    for (let i = 0; i < bytes.length; i += 1) {
        str += String.fromCharCode(bytes[i]);
    }
    return btoa(str).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

async function startOpenRouterOAuth(targetModel = null) {
    if (!window.crypto || !window.crypto.subtle) {
        setConnectFeedback('OAuth PKCE requires HTTPS or localhost. Paste an OpenRouter API key below.', 'err');
        if (els.manualDetails) els.manualDetails.open = true;
        return;
    }
    const randomBytes = new Uint8Array(48);
    window.crypto.getRandomValues(randomBytes);
    const verifier = base64UrlEncode(randomBytes);
    sessionStorage.setItem(PKCE_VERIFIER_SESSION_KEY, verifier);
    if (targetModel) {
        sessionStorage.setItem(PKCE_TARGET_MODEL_KEY, targetModel);
    } else {
        sessionStorage.removeItem(PKCE_TARGET_MODEL_KEY);
    }

    const encoded = new TextEncoder().encode(verifier);
    const digest = await window.crypto.subtle.digest('SHA-256', encoded);
    const challenge = base64UrlEncode(new Uint8Array(digest));
    const baseCallback = `${window.location.origin}${window.location.pathname}`;
    const popupCallback = `${baseCallback}?openrouter_popup=1`;
    const authUrl = `https://openrouter.ai/auth?callback_url=${encodeURIComponent(popupCallback)}&code_challenge=${encodeURIComponent(challenge)}&code_challenge_method=S256`;

    const popup = openCenteredPopup(authUrl, 'intrinsic_openrouter_oauth');
    if (popup) {
        setConnectFeedback('Waiting for OpenRouter sign-in in popup window...', '');
    } else {
        // Popup blocked — fallback to full-page redirect
        const redirectUrl = `https://openrouter.ai/auth?callback_url=${encodeURIComponent(baseCallback)}&code_challenge=${encodeURIComponent(challenge)}&code_challenge_method=S256`;
        window.location.href = redirectUrl;
    }
}

async function finishOpenRouterCodeExchange(code) {
    const verifier = sessionStorage.getItem(PKCE_VERIFIER_SESSION_KEY);
    const targetModel = sessionStorage.getItem(PKCE_TARGET_MODEL_KEY);
    sessionStorage.removeItem(PKCE_VERIFIER_SESSION_KEY);
    sessionStorage.removeItem(PKCE_TARGET_MODEL_KEY);
    if (!code || !verifier) return;

    setDrawerOpen(true);
    setConnectPanelVisible(true);
    llmConfig.provider = 'openrouter';
    const p = getProviderMeta('openrouter');
    const chosenModel = targetModel || getModelForProvider('openrouter') || p.default_model;
    llmConfig.model = chosenModel;
    llmConfig.modelsByProvider.openrouter = chosenModel;
    setConnectFeedback('Completing OpenRouter sign-in...', '');

    try {
        const resp = await fetch(`${API_BASE}/chat/openrouter/exchange`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ code, code_verifier: verifier }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.key) {
            throw new Error(data.detail || `HTTP ${resp.status}`);
        }
        savedKeys.openrouter = data.key;
        llmConfig.verifiedProviders.openrouter = true;
        saveStorage();
        renderProviderTabs();
        syncConnectPanelFields();
        updateStatusBadge();
        setConnectFeedback(`Connected via OpenRouter (${chosenModel}) ✓`, 'ok');
    } catch (err) {
        setConnectFeedback(`OAuth exchange failed: ${err.message}`, 'err');
    }
}

function handleNativeOAuthClick() {
    const p = getProviderMeta(llmConfig.provider);
    if (!p) return;

    if (p.oauth_mode === 'openrouter_pkce') {
        startOpenRouterOAuth();
        return;
    }
    if (p.oauth_mode === 'openrouter_claude') {
        startOpenRouterOAuth('anthropic/claude-sonnet-4');
        return;
    }
    if (p.oauth_mode === 'github_oauth' || p.oauth_mode === 'google_oauth') {
        if (!p.oauth_configured) {
            const envHint = p.id === 'copilot'
                ? 'GITHUB_OAUTH_CLIENT_ID & GITHUB_OAUTH_CLIENT_SECRET'
                : 'GOOGLE_OAUTH_CLIENT_ID & GOOGLE_OAUTH_CLIENT_SECRET';
            setConnectFeedback(`Set ${envHint} in .env (see .env.example) to enable popup login, or paste a key below.`, 'err');
            if (els.manualDetails) els.manualDetails.open = true;
            return;
        }
        const startUrl = `${API_BASE}/chat/oauth/${encodeURIComponent(p.id)}/start?origin=${encodeURIComponent(window.location.origin)}`;
        const popup = openCenteredPopup(startUrl, `intrinsic_${p.id}_oauth`);
        if (popup) {
            setConnectFeedback(`Waiting for ${p.label} sign-in in popup window...`, '');
        } else {
            setConnectFeedback('Popup was blocked by your browser. Please allow popups for localhost.', 'err');
        }
    }
}

function setupOAuthMessageListener() {
    const apiOrigin = new URL(API_BASE, window.location.origin).origin;
    const allowedOrigins = new Set([window.location.origin, apiOrigin]);

    window.addEventListener('message', (event) => {
        if (!allowedOrigins.has(event.origin)) return;
        const msg = event.data;
        if (!msg || typeof msg !== 'object') return;

        if (msg.type === 'intrinsic-openrouter-code' && msg.code) {
            finishOpenRouterCodeExchange(msg.code);
            return;
        }

        if (msg.type === 'intrinsic-oauth-result' && msg.provider) {
            if (msg.error) {
                setConnectFeedback(`Sign-in failed: ${msg.error}`, 'err');
                return;
            }
            if (msg.key) {
                const pid = String(msg.provider);
                savedKeys[pid] = msg.key;
                llmConfig.provider = pid;
                llmConfig.model = getModelForProvider(pid);
                llmConfig.verifiedProviders[pid] = true;
                saveStorage();
                renderProviderTabs();
                syncConnectPanelFields();
                updateStatusBadge();
                setConnectFeedback(`Connected to ${getProviderMeta(pid).label} via OAuth ✓`, 'ok');
            }
        }
    });
}

// --- Context Builder ---

function projectRow(row, keys) {
    const out = {};
    keys.forEach(k => {
        if (row[k] !== undefined && row[k] !== null) out[k] = row[k];
    });
    return out;
}

function summarizeValuation(val) {
    if (!val || typeof val !== 'object') return null;
    return {
        model_used: val.model_label || val.model,
        current_price: val.current_price,
        fair_value_bear: val.fair_value_bear,
        fair_value_base: val.fair_value_base,
        fair_value_bull: val.fair_value_bull,
        margin_of_safety_pct: val.margin_of_safety_pct,
        assumptions: val.assumptions || {},
        cross_checks: val.cross_checks || {},
    };
}

function buildChatContext() {
    const tabId = state.currentTab;
    const cfg = TAB_CONFIG[tabId] || { title: tabId };
    const includeTab = els.includeTab ? els.includeTab.checked : true;
    const ctx = {
        tab: tabId,
        tab_title: cfg.title,
    };

    if (state.tempIndexOverride && state.tempIndexOverride[tabId]) {
        ctx.active_index = state.tempIndexOverride[tabId];
    }

    const activeFilters = {};
    const searchVal = dom.searchInput ? dom.searchInput.value.trim() : '';
    if (searchVal) activeFilters.search = searchVal;
    Object.entries(state.activeFilters || {}).forEach(([k, v]) => {
        if (v && String(v).trim()) activeFilters[k] = String(v).trim();
    });
    if (tabId === 'us-reits' && state.hideMreits) {
        activeFilters.hide_mreits = true;
    }
    if (Object.keys(activeFilters).length) ctx.filters = activeFilters;

    if (includeTab) {
        if (tabId === 'b3-indices' && state.currentExplorerIndex) {
            ctx.active_index = `${state.currentExplorerIndex.index} (${state.currentExplorerIndex.market})`;
            const list = state.currentExplorerIndex.constituents || [];
            ctx.total_rows = list.length;
            ctx.visible_rows = list.slice(0, 30).map(c => ({
                ticker: c.ticker,
                weight_pct: c.weight,
            }));
        } else if (tabId !== 'about-app') {
            const filtered = callbacks.getFilteredData() || [];
            const keys = TAB_ROW_KEYS[tabId] || ['ticker', 'name', 'price'];
            ctx.total_rows = filtered.length;
            ctx.visible_rows = filtered.slice(0, MAX_VISIBLE_ROWS).map(r => projectRow(r, keys));
        }
    }

    if (state.chatPinnedTickers.length) {
        ctx.pinned_tickers = state.chatPinnedTickers.map(tk => {
            const upper = tk.toUpperCase();
            const bare = upper.replace(/\.SA$/, '');
            const row = (state.currentData || []).find(r => {
                const rt = String(r.ticker || '').toUpperCase();
                return rt === upper || rt.replace(/\.SA$/, '') === bare;
            });
            const val = state.lastValuations[upper] || state.lastValuations[bare] || state.lastValuations[`${bare}.SA`];
            const entry = { ticker: upper };
            if (row) entry.metrics = row;
            const summary = summarizeValuation(val);
            if (summary) entry.valuation = summary;
            return entry;
        });
    }

    return ctx;
}

function updateContextBar() {
    if (!els.tabBadge || !els.tokenEst || !els.pinnedList) return;
    const cfg = TAB_CONFIG[state.currentTab] || { title: state.currentTab };
    const ctx = buildChatContext();
    const rowCount = (ctx.visible_rows || []).length;
    els.tabBadge.textContent = rowCount > 0 ? `Tab: ${cfg.title} (${rowCount} rows)` : `Tab: ${cfg.title}`;

    const estTokens = (JSON.stringify(ctx).length / 4 / 1000).toFixed(1);
    els.tokenEst.textContent = `~${estTokens}k tok`;

    els.pinnedList.innerHTML = state.chatPinnedTickers.map(tk => (
        `<span class="ai-chat-pin-chip">📌 ${escapeHTML(tk)} <button type="button" class="ai-chat-pin-remove" data-unpin="${escapeHTML(tk)}" title="Unpin ${escapeHTML(tk)}">✕</button></span>`
    )).join('');
    els.pinnedList.querySelectorAll('.ai-chat-pin-remove').forEach(btn => {
        btn.addEventListener('click', () => {
            const target = btn.dataset.unpin;
            state.chatPinnedTickers = state.chatPinnedTickers.filter(t => t !== target);
            updateContextBar();
        });
    });

    if (messages.length === 0) {
        renderWelcomeMessage();
    }
}

export function openChatWithTicker(ticker) {
    const clean = String(ticker || '').trim().toUpperCase();
    if (clean) {
        if (!state.chatPinnedTickers.includes(clean)) {
            if (state.chatPinnedTickers.length >= MAX_PINNED) {
                state.chatPinnedTickers.shift();
            }
            state.chatPinnedTickers.push(clean);
        }
    }
    setDrawerOpen(true);
    updateContextBar();
    if (els.input && !els.input.value.trim() && clean) {
        els.input.placeholder = `Ask about ${clean}, its valuation, filings, or compare with this tab...`;
    }
}

// --- Safe HTML-Escaped Markdown Renderer ---

function formatInlineMarkdown(escaped) {
    return escaped
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/\*([^*\n]+)\*/g, '<em>$1</em>');
}

function renderSafeMarkdown(rawText) {
    const escaped = escapeHTML(String(rawText || ''));
    const codeBlocks = [];
    const withPlaceholders = escaped.replace(/```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g, (_m, _lang, code) => {
        const idx = codeBlocks.length;
        codeBlocks.push(`<pre><code>${code.replace(/\n$/, '')}</code></pre>`);
        return `\u0000CODE${idx}\u0000`;
    });

    const lines = withPlaceholders.split('\n');
    const out = [];
    let i = 0;

    while (i < lines.length) {
        const line = lines[i];

        const cbMatch = line.match(/^\u0000CODE(\d+)\u0000$/);
        if (cbMatch) {
            out.push(codeBlocks[Number(cbMatch[1])]);
            i += 1;
            continue;
        }

        if (
            line.includes('|') &&
            i + 1 < lines.length &&
            /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])
        ) {
            const parseRow = (l) => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => formatInlineMarkdown(c.trim()));
            const headers = parseRow(line);
            i += 2;
            const rows = [];
            while (i < lines.length && lines[i].includes('|') && lines[i].trim() !== '') {
                rows.push(parseRow(lines[i]));
                i += 1;
            }
            const thead = `<thead><tr>${headers.map(h => `<th>${h}</th>`).join('')}</tr></thead>`;
            const tbody = `<tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody>`;
            out.push(`<div class="chat-md-table-wrap"><table class="chat-md-table">${thead}${tbody}</table></div>`);
            continue;
        }

        const hMatch = line.match(/^(#{1,4})\s+(.*)$/);
        if (hMatch) {
            const lvl = hMatch[1].length;
            out.push(`<h${lvl}>${formatInlineMarkdown(hMatch[2])}</h${lvl}>`);
            i += 1;
            continue;
        }

        if (/^\s*[-*•]\s+/.test(line)) {
            const items = [];
            while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
                items.push(`<li>${formatInlineMarkdown(lines[i].replace(/^\s*[-*•]\s+/, ''))}</li>`);
                i += 1;
            }
            out.push(`<ul>${items.join('')}</ul>`);
            continue;
        }

        if (/^\s*\d+\.\s+/.test(line)) {
            const items = [];
            while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
                items.push(`<li>${formatInlineMarkdown(lines[i].replace(/^\s*\d+\.\s+/, ''))}</li>`);
                i += 1;
            }
            out.push(`<ol>${items.join('')}</ol>`);
            continue;
        }

        if (line.trim() === '') {
            i += 1;
            continue;
        }

        out.push(`<p>${formatInlineMarkdown(line)}</p>`);
        i += 1;
    }

    return out.join('');
}

// --- Message Feed & Streaming ---

function isNearBottom(container) {
    if (!container) return true;
    return (container.scrollHeight - container.scrollTop - container.clientHeight) < 60;
}

function attachCopyToolbar(bubbleEl, rawMarkdown) {
    if (!bubbleEl || !rawMarkdown) return;
    const existing = bubbleEl.querySelector('.chat-msg-toolbar');
    if (existing) existing.remove();

    const bar = document.createElement('div');
    bar.className = 'chat-msg-toolbar';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'chat-copy-btn';
    btn.textContent = 'Copy';
    btn.addEventListener('click', async () => {
        try {
            await navigator.clipboard.writeText(rawMarkdown);
            btn.textContent = 'Copied ✓';
            setTimeout(() => { btn.textContent = 'Copy'; }, 1400);
        } catch {
            btn.textContent = 'Copy failed';
        }
    });
    bar.appendChild(btn);
    bubbleEl.appendChild(bar);
}

function renderWelcomeMessage() {
    if (!els.messages) return;
    const prompts = QUICK_PROMPTS[state.currentTab] || QUICK_PROMPTS['br-stocks'];
    const chipsHtml = prompts.map(p => (
        `<button type="button" class="ai-chat-prompt-chip" data-prompt="${escapeHTML(p)}">› ${escapeHTML(p)}</button>`
    )).join('');

    els.messages.innerHTML = `
        <div class="ai-chat-welcome">
            <strong>Intrinsic AI Analyst</strong> reads your active tab, filters, pinned securities (plus cached filings &amp; proventos), and computed Intrinsic Valuations.
            <div class="ai-chat-quick-prompts">${chipsHtml}</div>
        </div>
    `;
    els.messages.querySelectorAll('.ai-chat-prompt-chip').forEach(btn => {
        btn.addEventListener('click', () => {
            if (!els.input) return;
            els.input.value = btn.dataset.prompt;
            sendMessage();
        });
    });
}

function appendMessageElement(role, content = '', extraClass = '', withCopy = false) {
    if (!els.messages) return null;
    const welcome = els.messages.querySelector('.ai-chat-welcome');
    if (welcome) welcome.remove();

    const div = document.createElement('div');
    div.className = `chat-msg chat-msg-${role}${extraClass ? ` ${extraClass}` : ''}`;
    if (role === 'user') {
        div.textContent = content;
    } else {
        div.innerHTML = renderSafeMarkdown(content);
        if (withCopy && content) attachCopyToolbar(div, content);
    }
    els.messages.appendChild(div);
    els.messages.scrollTop = els.messages.scrollHeight;
    return div;
}

function restoreConversationUI() {
    if (!els.messages) return;
    if (!messages.length) {
        renderWelcomeMessage();
        return;
    }
    els.messages.innerHTML = '';
    messages.forEach(m => {
        appendMessageElement(m.role, m.content, '', m.role === 'assistant');
    });
}

function setStreamingUI(active) {
    if (els.sendBtn) els.sendBtn.disabled = active;
    if (els.stopBtn) els.stopBtn.style.display = active ? 'inline-block' : 'none';
}

async function sendMessage() {
    if (!els.input || streamAbortController) return;
    const text = els.input.value.trim();
    if (!text) return;

    if (!isProviderConnected(llmConfig.provider)) {
        setConnectPanelVisible(true);
        setConnectFeedback('Please connect an LLM provider first.', 'err');
        return;
    }

    els.input.value = '';
    messages.push({ role: 'user', content: text });
    saveSessionHistory();
    appendMessageElement('user', text);

    const assistantEl = appendMessageElement('assistant', '', 'chat-stream-cursor');
    let assistantText = '';
    let renderScheduled = false;

    const flushRender = () => {
        renderScheduled = false;
        if (!assistantEl) return;
        const stickBottom = isNearBottom(els.messages);
        assistantEl.innerHTML = renderSafeMarkdown(assistantText);
        if (stickBottom && els.messages) {
            els.messages.scrollTop = els.messages.scrollHeight;
        }
    };

    const scheduleRender = () => {
        if (renderScheduled) return;
        renderScheduled = true;
        requestAnimationFrame(flushRender);
    };

    streamAbortController = new AbortController();
    setStreamingUI(true);

    const apiKey = (savedKeys[llmConfig.provider] || '').trim();
    const headers = { 'Content-Type': 'application/json' };
    if (apiKey) headers['X-LLM-Key'] = apiKey;

    try {
        const resp = await fetch(`${API_BASE}/chat`, {
            method: 'POST',
            headers,
            body: JSON.stringify({
                provider: llmConfig.provider,
                model: getModelForProvider(llmConfig.provider),
                messages: messages.slice(-MAX_HISTORY_MESSAGES),
                context: buildChatContext(),
            }),
            signal: streamAbortController.signal,
        });

        if (!resp.ok) {
            let detail = `HTTP ${resp.status}`;
            try {
                const errJson = await resp.json();
                detail = errJson.detail || detail;
            } catch { /* ignore */ }
            throw new Error(detail);
        }

        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const frames = buffer.split('\n\n');
            buffer = frames.pop() || '';

            for (const frame of frames) {
                const lines = frame.split('\n');
                for (const line of lines) {
                    const trimmed = line.trim();
                    if (!trimmed.startsWith('data:')) continue;
                    const jsonStr = trimmed.slice(5).trim();
                    if (!jsonStr) continue;
                    let evt;
                    try {
                        evt = JSON.parse(jsonStr);
                    } catch {
                        continue;
                    }
                    if (evt.error) {
                        throw new Error(evt.error);
                    }
                    if (evt.delta) {
                        assistantText += evt.delta;
                        scheduleRender();
                    }
                }
            }
        }

        if (assistantText) {
            flushRender();
            attachCopyToolbar(assistantEl, assistantText);
            messages.push({ role: 'assistant', content: assistantText });
            saveSessionHistory();
        } else if (assistantEl) {
            assistantEl.innerHTML = '<p><em>(Empty response from provider)</em></p>';
        }
    } catch (err) {
        if (err.name === 'AbortError') {
            if (assistantText) {
                flushRender();
                attachCopyToolbar(assistantEl, assistantText);
                messages.push({ role: 'assistant', content: assistantText });
                saveSessionHistory();
            } else if (assistantEl) {
                assistantEl.innerHTML = '<p><em>Stopped.</em></p>';
            }
        } else if (assistantEl) {
            assistantEl.classList.add('chat-msg-error');
            assistantEl.textContent = `Error: ${err.message}`;
            if (!assistantText) {
                messages.pop();
                saveSessionHistory();
            }
        }
    } finally {
        if (assistantEl) assistantEl.classList.remove('chat-stream-cursor');
        streamAbortController = null;
        setStreamingUI(false);
    }
}

async function handleTestAndConnect() {
    const p = getProviderMeta(llmConfig.provider);
    if (!p) return;
    const keyVal = els.keyInput ? els.keyInput.value.trim() : '';
    const modelVal = (els.modelInput ? els.modelInput.value.trim() : '') || p.default_model;

    if (p.auth_type !== 'none' && !keyVal && !p.env_configured) {
        setConnectFeedback(`Enter an API key or use native sign-in for ${p.label} first.`, 'err');
        return;
    }

    setConnectFeedback('Testing connection...', '');
    const headers = { 'Content-Type': 'application/json' };
    if (keyVal) headers['X-LLM-Key'] = keyVal;

    try {
        const resp = await fetch(`${API_BASE}/chat/verify`, {
            method: 'POST',
            headers,
            body: JSON.stringify({ provider: p.id, model: modelVal }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);

        if (keyVal) savedKeys[p.id] = keyVal;
        const resolvedModel = data.model || modelVal;
        llmConfig.model = resolvedModel;
        llmConfig.modelsByProvider[p.id] = resolvedModel;
        llmConfig.verifiedProviders[p.id] = true;
        saveStorage();
        renderProviderTabs();
        updateStatusBadge();
        setConnectFeedback(`Connected to ${p.label} (${resolvedModel}) ✓`, 'ok');
    } catch (err) {
        setConnectFeedback(`Failed: ${err.message}`, 'err');
    }
}

function handleDisconnect() {
    const pid = llmConfig.provider;
    delete savedKeys[pid];
    delete llmConfig.verifiedProviders[pid];
    saveStorage();
    if (els.keyInput) els.keyInput.value = '';
    renderProviderTabs();
    updateStatusBadge();
    setConnectFeedback(`Disconnected ${getProviderMeta(pid).label}.`, '');
}

export async function initChatDrawer() {
    // If this window IS the OpenRouter OAuth popup callback, hand code to opener and close immediately
    const urlParams = new URLSearchParams(window.location.search);
    if (window.opener && urlParams.get('openrouter_popup') === '1' && urlParams.get('code')) {
        window.opener.postMessage(
            { type: 'intrinsic-openrouter-code', code: urlParams.get('code') },
            window.location.origin,
        );
        window.close();
        return;
    }

    els = {
        status: document.getElementById('ai-chat-status'),
        connectBtn: document.getElementById('ai-chat-connect-btn'),
        clearBtn: document.getElementById('ai-chat-clear-btn'),
        closeBtn: document.getElementById('ai-chat-close-btn'),
        connectPanel: document.getElementById('ai-chat-connect-panel'),
        providerTabs: document.getElementById('ai-chat-provider-tabs'),
        nativeOauthWrap: document.getElementById('ai-chat-native-oauth-wrap'),
        nativeOauthBtn: document.getElementById('ai-chat-native-oauth-btn'),
        oauthNote: document.getElementById('ai-chat-oauth-note'),
        manualDetails: document.getElementById('ai-chat-manual-key-details'),
        keyWrap: document.getElementById('ai-chat-key-wrap'),
        keyInput: document.getElementById('ai-chat-key-input'),
        keyLink: document.getElementById('ai-chat-key-link'),
        envHint: document.getElementById('ai-chat-env-hint'),
        modelInput: document.getElementById('ai-chat-model-input'),
        modelList: document.getElementById('ai-chat-model-list'),
        saveBtn: document.getElementById('ai-chat-save-btn'),
        disconnectBtn: document.getElementById('ai-chat-disconnect-btn'),
        connectFeedback: document.getElementById('ai-chat-connect-feedback'),
        includeTab: document.getElementById('ai-chat-include-tab'),
        tabBadge: document.getElementById('ai-chat-tab-badge'),
        tokenEst: document.getElementById('ai-chat-token-est'),
        pinnedList: document.getElementById('ai-chat-pinned-list'),
        messages: document.getElementById('ai-chat-messages'),
        input: document.getElementById('ai-chat-input'),
        sendBtn: document.getElementById('ai-chat-send-btn'),
        stopBtn: document.getElementById('ai-chat-stop-btn'),
    };

    loadStorage();
    setupOAuthMessageListener();

    callbacks.openChatWithTicker = openChatWithTicker;
    callbacks.notifyChatContextChanged = updateContextBar;

    try {
        const resp = await fetch(`${API_BASE}/chat/providers`);
        if (resp.ok) {
            const data = await resp.json();
            if (Array.isArray(data.providers) && data.providers.length) {
                providers = data.providers;
            }
        }
    } catch { /* fallback list remains active */ }

    if (!providers.some(p => p.id === llmConfig.provider)) {
        llmConfig.provider = providers[0].id;
    }
    if (!llmConfig.modelsByProvider[llmConfig.provider]) {
        llmConfig.modelsByProvider[llmConfig.provider] = llmConfig.model || getProviderMeta(llmConfig.provider).default_model;
    }
    llmConfig.model = getModelForProvider(llmConfig.provider);

    renderProviderTabs();
    syncConnectPanelFields();
    updateStatusBadge();
    restoreConversationUI();

    if (dom.aiChatToggleBtn) {
        dom.aiChatToggleBtn.addEventListener('click', () => setDrawerOpen(!state.chatOpen));
    }
    if (els.closeBtn) {
        els.closeBtn.addEventListener('click', () => setDrawerOpen(false));
    }
    if (els.connectBtn) {
        els.connectBtn.addEventListener('click', () => setConnectPanelVisible(!connectPanelOpen));
    }
    if (els.clearBtn) {
        els.clearBtn.addEventListener('click', () => {
            if (streamAbortController) streamAbortController.abort();
            messages = [];
            saveSessionHistory();
            renderWelcomeMessage();
        });
    }
    if (els.nativeOauthBtn) {
        els.nativeOauthBtn.addEventListener('click', () => handleNativeOAuthClick());
    }
    if (els.modelInput) {
        els.modelInput.addEventListener('change', () => {
            const m = els.modelInput.value.trim() || getProviderMeta(llmConfig.provider).default_model;
            llmConfig.model = m;
            llmConfig.modelsByProvider[llmConfig.provider] = m;
            saveStorage();
        });
    }
    if (els.saveBtn) {
        els.saveBtn.addEventListener('click', () => handleTestAndConnect());
    }
    if (els.disconnectBtn) {
        els.disconnectBtn.addEventListener('click', () => handleDisconnect());
    }
    if (els.includeTab) {
        els.includeTab.addEventListener('change', () => updateContextBar());
    }
    if (els.sendBtn) {
        els.sendBtn.addEventListener('click', () => sendMessage());
    }
    if (els.stopBtn) {
        els.stopBtn.addEventListener('click', () => {
            if (streamAbortController) streamAbortController.abort();
        });
    }
    if (els.input) {
        els.input.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendMessage();
            }
        });
    }

    setDrawerOpen(state.chatOpen);

    // Fallback for full-page OpenRouter redirect if popup was blocked
    if (urlParams.get('code') && sessionStorage.getItem(PKCE_VERIFIER_SESSION_KEY)) {
        const code = urlParams.get('code');
        window.history.replaceState({}, '', window.location.pathname);
        await finishOpenRouterCodeExchange(code);
    }
}
