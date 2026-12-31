/**
 * Pure frontend utility helpers: escaping, URL validation, date & ticker parsing.
 */
import { dom, state } from './state.js';

export function debounce(func, wait) {
    let timeout;
    return function (...args) {
        clearTimeout(timeout);
        timeout = setTimeout(() => func.apply(this, args), wait);
    };
}

export function escapeHTML(str) {
    if (str == null) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

export function safeUrl(raw) {
    if (!raw) return '#';
    try {
        const parsed = new URL(String(raw), window.location.origin);
        if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
            return escapeHTML(parsed.href);
        }
    } catch { /* fall through */ }
    return '#';
}

export function formatIsoDate(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
}

export function parseCsvTickers(raw) {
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

export function getConfigKeyForTab(tabId) {
    if (tabId === 'br-stocks') return 'cfg_br';
    if (tabId === 'us-stocks') return 'cfg_us';
    if (tabId === 'us-reits') return 'cfg_reits';
    if (tabId === 'br-fiis') return 'cfg_fiis';
    return null;
}

export function getAdminHeaders() {
    const key = (sessionStorage.getItem('intrinsic_admin_api_key') || '').trim();
    return key ? { 'X-API-Key': key } : {};
}

export function buildWatchQuery() {
    const params = new URLSearchParams();
    params.set('market', state.currentNewsMarket);
    if (state.currentNewsMarket === 'US') {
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
        if (dom.indexSelect && dom.indexSelect.value) params.set('index', dom.indexSelect.value);
    }
    return params;
}

export function showToast(message, type = 'info', durationMs = 3200) {
    const container = document.getElementById('toast-container');
    if (!container) return;
    const el = document.createElement('div');
    el.className = `toast-msg ${type === 'error' ? 'toast-error' : (type === 'ok' ? 'toast-ok' : '')}`;
    el.textContent = String(message || '');
    container.appendChild(el);
    setTimeout(() => {
        el.remove();
    }, durationMs);
}
