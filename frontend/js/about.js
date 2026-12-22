/**
 * About App tab: loads README.md via /api/readme and renders Markdown + Mermaid diagrams.
 */
import { API_BASE, dom } from './state.js';
import { escapeHTML } from './utils.js';

let aboutLoaded = false;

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
                return `<div class="mermaid">${text}</div>`;
            }
            return origCode(codeObj);
        };

        marked.setOptions({ renderer, gfm: true, breaks: false });
        dom.aboutContent.innerHTML = marked.parse(fixedMarkdown);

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
