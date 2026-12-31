/**
 * About App tab: loads README.md via /api/readme and renders sanitized Markdown + Mermaid diagrams.
 */
import { API_BASE, dom } from './state.js';
import { escapeHTML } from './utils.js';

let aboutLoaded = false;

function sanitizeHtml(html) {
    const template = document.createElement('template');
    template.innerHTML = html;
    const forbidden = template.content.querySelectorAll('script, iframe, object, embed, style');
    forbidden.forEach(el => el.remove());

    template.content.querySelectorAll('*').forEach(el => {
        for (const attr of Array.from(el.attributes)) {
            const name = attr.name.toLowerCase();
            const val = (attr.value || '').trim().toLowerCase();
            if (name.startsWith('on')) {
                el.removeAttribute(attr.name);
            } else if ((name === 'href' || name === 'src' || name === 'xlink:href') && val.startsWith('javascript:')) {
                el.removeAttribute(attr.name);
            }
        }
    });
    return template.innerHTML;
}

export function resetAboutTheme() {
    aboutLoaded = false;
}

export async function loadAboutPage() {
    if (!dom.aboutContent || aboutLoaded) return;
    dom.aboutContent.innerHTML = '<div style="text-align: center; padding: 3rem; color: var(--text-secondary);">Loading documentation...</div>';

    try {
        const response = await fetch(`${API_BASE}/readme`);
        if (!response.ok) throw new Error('Failed to load README.md');
        const markdown = await response.text();

        const apiOrigin = API_BASE.replace('/api', '');
        const fixedMarkdown = markdown.replace(/src="assets\//g, `src="${apiOrigin}/assets/`);

        const renderer = new marked.Renderer();
        const origCode = renderer.code.bind(renderer);
        renderer.code = function (codeObj) {
            const text = typeof codeObj === 'string' ? codeObj : codeObj.text;
            const lang = typeof codeObj === 'string' ? arguments[1] : codeObj.lang;
            if (lang === 'mermaid') {
                return `<div class="mermaid">${escapeHTML(text)}</div>`;
            }
            return origCode(codeObj);
        };

        const markedInstance = new marked.Marked({ renderer, gfm: true, breaks: false });
        dom.aboutContent.innerHTML = sanitizeHtml(markedInstance.parse(fixedMarkdown));

        if (typeof mermaid !== 'undefined') {
            mermaid.initialize({
                startOnLoad: false,
                theme: document.body.classList.contains('theme-light') ? 'default' : 'dark',
                securityLevel: 'strict',
                fontFamily: 'JetBrains Mono, monospace',
            });
            const mermaidElements = dom.aboutContent.querySelectorAll('.mermaid');
            if (mermaidElements.length > 0) {
                await mermaid.run({ nodes: mermaidElements });
            }
        }
        aboutLoaded = true;
    } catch (error) {
        dom.aboutContent.innerHTML = `<div style="text-align: center; padding: 3rem; color: var(--danger);">Error loading documentation: ${escapeHTML(error.message)}</div>`;
    }
}
