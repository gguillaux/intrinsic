/**
 * Global Configuration Modal: Excel-like 4-column Ticker Sheet, live BCB macro
 * placeholders, theme toggle, and cache purge.
 */
import { API_BASE, callbacks, dom, state } from './state.js';
import { parseCsvTickers } from './utils.js';

const SHEET_COLS = ['cfg_br', 'cfg_us', 'cfg_fiis', 'cfg_reits'];
const SHEET_PLACEHOLDERS = { cfg_br: 'PETR4', cfg_us: 'AAPL', cfg_fiis: 'HGLG11', cfg_reits: 'O' };

export function initSettingsModal() {
    if (!dom.themeToggleBtn) return;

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

    const sheetData = { cfg_br: [], cfg_us: [], cfg_fiis: [], cfg_reits: [] };
    const sheetSortDir = { cfg_br: null, cfg_us: null, cfg_fiis: null, cfg_reits: null };

    function renderSheetColumn(cfgKey, focusIdx = null) {
        const container = document.querySelector(`[data-cells-for="${cfgKey}"]`);
        const countEl = document.querySelector(`[data-count-for="${cfgKey}"]`);
        if (!container) return;

        const vals = sheetData[cfgKey];
        if (countEl) countEl.textContent = String(vals.filter(v => v.trim() !== '').length);

        if (vals.length === 0 || vals[vals.length - 1].trim() !== '') vals.push('');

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
                if (countEl) countEl.textContent = String(sheetData[cfgKey].filter(v => v.trim() !== '').length);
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

            inp.addEventListener('paste', (e) => {
                const clip = (e.clipboardData || window.clipboardData).getData('text');
                if (!clip || !/[\r\n\t,;]/.test(clip)) return;
                e.preventDefault();

                const lines = clip.split(/\r?\n/).filter(l => l.trim() !== '');
                if (lines.some(l => l.includes('\t'))) {
                    lines.forEach((line, offset) => {
                        line.split('\t').forEach((cellVal, cOff) => {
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

                const tokens = clip.split(/[\r\n,;]+/).map(t => t.trim().toUpperCase()).filter(Boolean);
                if (!tokens.length) return;
                const before = sheetData[cfgKey].slice(0, rowIdx).filter(Boolean);
                const after = sheetData[cfgKey].slice(rowIdx + 1).filter(Boolean);
                sheetData[cfgKey] = parseCsvTickers([...before, ...tokens, ...after].join(','));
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
        sheetData[cfgKey] = parseCsvTickers(sheetData[cfgKey].join(',')).sort((a, b) =>
            nextDir === 'asc' ? a.localeCompare(b) : b.localeCompare(a)
        );
        const colEl = document.querySelector(`.ticker-col[data-cfg-key="${cfgKey}"]`);
        if (colEl) {
            const ind = colEl.querySelector('.ticker-sort-ind');
            if (ind) ind.textContent = nextDir === 'asc' ? ' ▲' : ' ▼';
        }
        renderSheetColumn(cfgKey);
    }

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
            .then(r => (r.ok ? r.json() : null))
            .then(macro => {
                if (!macro) return;
                if (macro.selic != null) {
                    const tag = macro.is_fallback ? 'default' : 'BCB live';
                    cSelic.placeholder = `${macro.selic}% (${tag})`;
                }
                if (macro.ipca_12m != null) cIpca.placeholder = `${macro.ipca_12m}% (BCB live)`;
            })
            .catch(() => {});
        settingsModal.style.display = 'flex';
    });

    settingsCancel.addEventListener('click', () => { settingsModal.style.display = 'none'; });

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
            body: JSON.stringify({ hours: cacheHours }),
        }).catch(err => console.error('Failed to update cache config', err));

        settingsModal.style.display = 'none';
        callbacks.loadTabData(state.currentTab);
    });

    clearCacheBtn.addEventListener('click', async () => {
        clearCacheBtn.textContent = 'PURGING...';
        try {
            await fetch(`${API_BASE}/cache/clear`, { method: 'POST' });
            clearCacheBtn.textContent = 'CLEARED!';
            setTimeout(() => { clearCacheBtn.textContent = '[ PURGE CACHE ]'; }, 1500);
        } catch (err) {
            console.error('Failed to clear cache', err);
            clearCacheBtn.textContent = 'ERROR';
        }
    });

    dom.themeToggleBtn.addEventListener('click', () => {
        const isDark = document.body.classList.contains('theme-dark');
        document.body.classList.toggle('theme-dark', !isDark);
        document.body.classList.toggle('theme-light', isDark);
        localStorage.setItem('theme', isDark ? 'light' : 'dark');
    });
}
