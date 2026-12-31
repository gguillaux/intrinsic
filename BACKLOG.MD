# Backlog

## Next Roadmap Items

1. **Multi-Period Valuation Bands**: Extend `MetricSnapshot` visualizations to show 25th/50th/75th historical percentile bands for P/E, P/VP, and Dividend Yield inside the Ticker Drawer.
2. **FII Weight Profiles by Type**: Offer distinct ranking weight presets for **Tijolo** (cap rate, vacancy, P/VP, FFO yield) vs. **Papel/CRI** (yield spread over NTN-B/CDI, P/VP, FFO payout).
3. **Price & Valuation Alerts**: Extend the existing browser notification polling (`/api/news/new`) to trigger alerts when tracked assets cross below Ceiling Price or reach a configurable Margin of Safety threshold.
4. **Portfolio Target Rebalancing**: Add target allocation weights per asset class/sector inside Portfolio Mode and highlight overweight/underweight positions with suggested contribution amounts.
5. **Frontend Lint in CI**: Add a lightweight ESLint config (`no-undef`, `no-unused-vars`) in `.github/workflows/ci.yml` alongside the existing Node ESM syntax check and `pytest`/`ruff`.
6. **Subresource Integrity (SRI)**: Pin `integrity` hashes for CDN scripts (`marked`, `mermaid`, `chart.js`) in `frontend/index.html`.
7. **CVM / Official Filing PDF Extraction**: Parse structured dividend amounts directly from CVM IPE/FRE PDFs when Fundamentus lags newly announced proventos.
