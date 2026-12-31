# Intrinsic Valuation Dashboard — V3.5

**Intrinsic** is a high-density, retro-Bloomberg inspired financial research and valuation dashboard for **B3 (Brazil)** and **US Markets** — combining fundamental screening, Deep Value cash/risk auditing, intrinsic valuation, corporate filings (B3 & SEC EDGAR), dividend calendars, thesis journaling, and portfolio tracking.

---

## Key Capabilities

| Area | Features |
|------|----------|
| **BR & US Stocks** | FX-normalized fundamentals (`P/A`, `P/NWC`, `P/FCF`, `EBIT/EV`), market-cap-based `P/FCF` (avoids B3 ON/PN distortions), in-house 3Y/2Y EPS-CAGR PEG, Greenblatt Magic Formula (classic + financial variants), **Peer Sector Ranking**, and **Anti-Value-Trap** signals (Piotroski F-Score, Altman Z-Score, FCF/NI Cash Conversion) |
| **BR FIIs** | Fundamentus + yfinance data (`FFO Yield`, `P/VP`, `VP/Cota`, `Cap Rate`, `Vacância`, `Liquidez`, `DY CAGR 3Y`, daily total-return `Sharpe Ratio`), Ceiling Price (`NTN-B + Spread`), **Tijolo / Papel / FoF / Híbrido** classification & filter, and concentric 4-ring Valuation Grid |
| **US REITs** | FFO approximation (`Net Income + D&A`), `P/FFO`, `FFO Yield`, `FFO Payout`, yield-trap flags (`DY > 14%` or `Payout > 100%`), `Hide mREITs` toggle, and dedicated **US REIT Valuation Grid** |
| **Intrinsic Valuation** | Auto-selected **Two-Stage FCFF DCF** (with `Interest × (1 - t)` add-back, `minority_interest` deduction, Monte Carlo P20/P80, 2D sensitivity, and **Reverse DCF Implied 5Y Growth**), **Justified P/B** (Banks/Insurers), and **Gordon DDM** (FIIs/REITs). Live **BCB SGS** (Selic/CDI/IPCA) and **US 10Y Treasury (`^TNX`)** rates plus Settings overrides and daily **historical P/E & P/VP sparklines** |
| **Market Indices Explorer** | Live constituents & weights for **23 B3 indices** and **19 US indices** (SPDR XLSX + Nasdaq-100 JSON) with interactive doughnut chart, non-destructive tab preview, and opt-in Settings append |
| **Market News & SEC EDGAR** | **B3 Plantão de Notícias** (compressed `b3:<id>` links, 90-day retention for `routine`/`other`, 60s today cooldown) + **SEC EDGAR** (`8-K`, `10-Q`, `10-K`, `Form 4` XML insider buys & large sells, cluster detection, ADR cross-links), raw % price reactions, Proventos calendar (BR & US), 90-day Ticker History Drawer, and browser notifications |
| **Portfolio Mode** | Optional local SQLite positions (`quantity`, `avg_price`) with consolidated BRL/USD value, unrealized P&L, **Yield on Cost (YoC)**, projected annual dividend income, **Risk Monitor** (`low`/`moderate`/`high` badges & `high_risk_count`), allocation doughnut, and **JSON Backup/Restore** |
| **Deep Value Suite** | Strategy selector (`Default` / `👑 Quality Barata (Q×V)` / `Deep Value Seguro` / `Acquirer + Net Cash`), **Novy-Marx Gross Profitability (`GP/A`)**, 4Y operating margin durability, cycle-aware normalized `FCF/EV`, geometric **`Q×V` score**, `SAFE ONLY` gate, **4-Year Audit Modal** (`FCF/EV`, `Owner Earnings/EV`, `SBC % FCF`, `Shareholder Yield`, dilution, solvency, `P/TBV`, catalysts/insiders), **Side-by-Side Comparison** (up to 4 stocks), **Wide-Universe Background Scanner**, and **Conviction Thesis Journal** with automatic alerts (`target_hit`, `risk_deteriorated`, `entry_reached`) |

---

## Architecture

```mermaid
graph TD
    classDef frontend fill:#1e1e1e,stroke:#00ff9f,stroke-width:2px,color:#fff
    classDef backend fill:#1e1e1e,stroke:#ffb86c,stroke-width:2px,color:#fff
    classDef db fill:#1e1e1e,stroke:#bd93f9,stroke-width:2px,color:#fff
    classDef api fill:#1e1e1e,stroke:#ff79c6,stroke-width:2px,color:#fff

    subgraph Frontend [UI Layer - Vanilla ES Modules]
        UI[Tables & Donut Grids]:::frontend
        Val[Intrinsic Valuation Modal]:::frontend
        Pf[Portfolio Mode Modal]:::frontend
        DV[Audit, Scanner & Journal Modals]:::frontend
    end

    subgraph Backend [FastAPI Server]
        API[REST Routes]:::backend
        DS[Data & Snapshot Service]:::backend
        VS[Valuation Engine & Service]:::backend
        NS[News & SEC Services]:::backend
        PS[Portfolio Service]:::backend
        SS[Scanner & Journal Services]:::backend
    end

    subgraph Storage [SQLite WAL + Peewee ORM]
        DB[(data.db)]:::db
    end

    subgraph Providers [External Sources]
        YF(Yahoo Finance / ^TNX / FX):::api
        FU(Fundamentus - FIIs & Proventos):::api
        BCB(BCB SGS - Selic / CDI / IPCA):::api
        B3(B3 Indices & Plantão):::api
        SEC(SEC EDGAR + Form 4 XML):::api
        SSGA(SSGA SPDR & Nasdaq-100):::api
    end

    UI --> API
    Val --> API
    Pf --> API
    DV --> API
    API --> DS & VS & NS & PS & SS
    DS & NS & PS & SS --> DB
    DS --> YF & FU
    VS --> YF & BCB
    NS --> B3 & SEC & FU
    API --> B3 & SSGA
```

---

## Quick Start

```bash
# Optional: copy .env.example to .env if you want to set ADMIN_API_KEY or CORS_ORIGINS
cp .env.example .env

# Start FastAPI backend (:8000) and static frontend (:3000)
bash start.sh
```

### Database Maintenance (SQLite)

`data.db` runs in **WAL mode** with `PRAGMA auto_vacuum = INCREMENTAL`, compact `b3:<idNoticia>` links, implicit `tz`, partial indexes for sparse SEC columns, and automatic 90-day retention pruning for `routine`/`other` filings (100% of `material`, `proventos`, and `insider` filings are preserved).

To manually prune, compact, and `VACUUM` anytime:

```bash
venv/bin/python -m app.database
```

### Testing & Checks

```bash
venv/bin/pytest -q
```

---

## Disclaimer

This software is for informational and educational research purposes only. It does not constitute financial, investment, tax, or legal advice.
