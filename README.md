# Intrinsic Valuation Dashboard — V3

Welcome to the **Intrinsic Valuation API & Dashboard (V3)**. This application aggregates, parses, and formats critical fundamental indicators from B3 (Brazilian Stocks/FIIs/News) and US Markets into a high-density, 1980s retro-Bloomberg styled interface.

---

## ✨ What's New in V3

| Feature | Description |
|---------|-------------|
| **Earnings Yield & Magic Formula** | E/P (%) and Joel Greenblatt's Magic Formula with 0–100 percentile score badges and constituent sub-ranks (`EY #A · ROC #B`) |
| **About App Interactive Tab** | In-app rendered documentation with live Mermaid diagrams served via `/api/readme` and `/assets` static mount |
| **Valuation Grid View** | Visual donut-chart cards showing P/E, P/S, P/FCF, and P/NWC ratios as concentric rings against Market Cap — available on BR Stocks, US Stocks, and US REITs |
| **Card Dismiss / Exclude** | Remove any security from the grid with a ✕ button; exclusions persist in localStorage config |
| **US REITs Grid + Ranking** | US REITs tab now supports the full grid view and stock-type ranking algorithm with rank badges (🏆🏅🥉) |
| **Collapsible Sidebar** | Toggle the navigation rail between full-width labels and compact 60px icon-only mode |
| **Column-Level Filtering** | Real-time text search and numeric comparisons (`>10`, `<5`, `>=3`) directly in table headers |
| **Price-to-Net-Working-Capital** | P/NWC metric computed from balance sheet (Current Assets − Current Liabilities) vs Market Cap |
| **External Research Links** | Quick links to StatusInvest, Investidor10, and TradingView for every ticker |
| **CSV Export** | Export any tab's data to semicolon-delimited CSV with UTF-8 BOM |

---

## 🏗️ Architecture & Component Relationships

The application follows a decoupled architecture, separating the frontend visualization layer from the data-fetching and caching backend.

```mermaid
graph TD
    %% Styling
    classDef frontend fill:#1e1e1e,stroke:#00ff9f,stroke-width:2px,color:#fff
    classDef backend fill:#1e1e1e,stroke:#ffb86c,stroke-width:2px,color:#fff
    classDef db fill:#1e1e1e,stroke:#bd93f9,stroke-width:2px,color:#fff
    classDef api fill:#1e1e1e,stroke:#ff79c6,stroke-width:2px,color:#fff

    %% Components
    subgraph Frontend [UI Layer - Vanilla JS/CSS]
        UI[Retro Bloomberg UI]:::frontend
        Settings[Settings Modal]:::frontend
        Grid[Valuation Grid View]:::frontend
    end

    subgraph Backend [FastAPI Server]
        API[FastAPI Routes]:::backend
        DataService[Data Service Module]:::backend
        NewsService[News Service Module]:::backend
        IndexService[Index Service Module]:::backend
    end

    subgraph Data Stores [Caching & Persistence]
        DB[(SQLite: data.db)]:::db
        Peewee[Peewee ORM]:::db
        ReqCache[(requests_cache)]:::db
    end

    subgraph External APIs [Data Sources]
        SI(Fundamentus - FIIs):::api
        YF(Yahoo Finance - yfinance):::api
        B3(B3 Official News API):::api
    end

    %% Flow
    UI -->|HTTP GET /api/*| API
    Grid -->|HTTP GET /api/*| API
    Settings -->|HTTP POST /api/cache| API
    API --> DataService
    API --> NewsService
    API --> IndexService

    DataService --> Peewee
    NewsService --> Peewee
    IndexService --> Peewee
    Peewee --> DB

    DataService --> ReqCache
    ReqCache -->|If Miss| SI
    DataService --> YF

    NewsService --> B3
```

## 🔄 External API Consumption & Data Flow

To avoid rate-limiting and ensure ultra-fast load times, the system employs a two-tier caching strategy using `requests_cache` for raw HTTP payloads and a dedicated `SQLite` database for parsed metrics.

```mermaid
sequenceDiagram
    participant User as Frontend UI
    participant Backend as FastAPI Route
    participant Cache as DB (ParsedMetricsCache)
    participant ReqCache as Requests Cache
    participant API as External (Fundamentus/YFinance)

    User->>Backend: Request data for Ticker (e.g., PETR4)
    Backend->>Cache: Check if Parsed Metrics exist & valid
    alt Cache Hit (Valid Data)
        Cache-->>Backend: Return parsed metrics (JSON)
    else Cache Miss / Expired
        Backend->>ReqCache: Request HTML/JSON for Ticker
        alt HTTP Cache Hit
            ReqCache-->>Backend: Return cached HTTP response
        else HTTP Cache Miss
            ReqCache->>API: Fetch raw data over network
            API-->>ReqCache: Return Raw HTML/JSON
            ReqCache-->>Backend: Return & Cache HTTP response
        end
        Backend->>Backend: Parse metrics, compute TTM FCF
        Backend->>Cache: Save Parsed Metrics (data.db)
    end
    Backend-->>User: Return clean dataset
```

---

## 📸 Core Features & Navigation

### 1. BR Stocks (Ações Brasileiras)

The Brazilian stocks tab uses Yahoo Finance fundamentals. It calculates Free Cash Flow (FCF) dynamically from TTM financial statements and applies a strict ranking algorithm (prioritizing low PEG, low P/FCF, and high ROE).
* **In-House PEG Ratio**: Evaluates valuation relative to earnings growth (`P/E ÷ EPS CAGR`). Computed directly from 3-year (or 2-year) historical annual EPS series extracted from audited financial statements (`Diluted EPS`, `Basic EPS`, or `Net Income / Average Shares`). If in-house calculation is unavailable, falls back to Yahoo Finance's analyst consensus PEG (annotated with a `ʸ` marker). Stocks missing PEG receive a neutral pack midpoint score instead of a punitive penalty.
* **Earnings Yield (E/P)**: Evaluates earnings generation relative to market price (`EPS / Price × 100`).
* **Joel Greenblatt's Magic Formula**: Computes relative cross-sectional ranking combining `rank(EBIT / EV)` and `rank(EBIT / (NWC + Net PPE))`. Includes a normalized 0–100 percentile composite score (`(Pct_EY + Pct_ROC) / 2`) displayed with visual badges and sub-ranks (`EY #A · ROC #B`). Financial institutions and banks lacking traditional working capital are gracefully excluded (`–`).

![BR Stocks](assets/tab_br-stocks.png)

### 2. US Stocks (Ações Americanas)

A dedicated view for the US Market, utilizing the same core fundamentals, Earnings Yield, and Magic Formula rankings. It includes an **Anomaly Firewall** that intercepts hyper-inflated anomalies (e.g., foreign ADR currency mismatches or Argentine ADRs displaying >1000% ROE) and falls back to reliable bounds.

![US Stocks](assets/tab_us-stocks.png)

### 3. BR FIIs (Fundos Imobiliários)

Specialized tab for Brazilian REITs, combining **Fundamentus** (P/VP, VP/Cota, FFO Yield, FFO Payout, Liquidez, Vacância, Cap Rate, Segmento, 52W range) with **Yahoo Finance** (price history, distributions). It features:
* **Ceiling Price Calculation**: Dynamically computed based on global macroeconomic settings (NTN-B, Spread, Selic).
* **Sharpe Ratio**: Risk-adjusted 12M total return (price change + dividends) against the Selic rate.
* **Div. CAGR (3Y)**: Compound growth of trailing-12M distributions per share.
* **Payout Warning**: FFO Yield is highlighted in yellow when `DY > FFO Yield × 1.1` (distributions not covered by operating cash).
* **Ranking**: FFO Yield 25%, P/VP 20%, Sharpe 20%, Div. CAGR 20%, DY 15%; only FIIs with daily liquidity ≥ R$ 500k are ranked.
* **Smart Highlighting**: Prices below the calculated Ceiling Price are automatically highlighted in bright green (`#00FF9F`).

![BR FIIs](assets/tab_br-fiis.png)

### 4. US REITs

US Real Estate Investment Trusts now feature the full stock-type ranking algorithm and support both table and grid views. Track Dividend Yields, P/E, P/FCF, ROIC, and more alongside rank badges (🏆🏅🥉).

![US REITs](assets/tab_us-reits.png)

### 5. B3 Indices Configuration

Allows users to dynamically set the default composition array for the BR Stocks tab. Selecting `IBOV`, `IFIX`, or `SMLL` triggers backend logic to immediately resolve and inject the precise index ticker makeup.

![B3 Indices](assets/tab_b3-indices.png)

### 6. Market News Feed

Features an advanced regex parsing engine that filters unstructured text directly from the B3 string pipeline. It dynamically extracts over 20+ hidden event classifications (e.g., `DEMONSTRAÇÕES FINANCEIRAS`, `AVISO AOS ACIONISTAS`) and plots them alongside the ticker.

![Market News](assets/tab_market-news.png)

### 7. Global Configuration

A quick-access settings modal allows the user to manually configure the default tickers for each tab, set the Cache Expiration window, and configure macroeconomic variables (NTN-B, Spread, IPCA, Selic) for advanced Intrinsic Valuation formulas.

![Settings Modal](assets/settings_modal.png)

---

## 🍩 Valuation Grid View

Toggle between the traditional data table and a visual **Valuation Grid** using the `🍩 GRID / 📊 TABLE` button. Available on **BR Stocks**, **US Stocks**, and **US REITs**.

Each card features:
* **Four concentric donut rings** powered by Chart.js, visualizing how Revenue, Net Income, Free Cash Flow, and Net Working Capital compare to Market Cap
* **Color-coded metrics** — green for deep value (e.g., P/E ≤ 10), red for overvalued (e.g., P/E > 25)
* **Rank badges** (🏆🏅🥉) from the composite scoring algorithm
* **Deep value highlight** — cards with P/E ≤ 10 get a green left-border accent
* **Dismiss button (✕)** — hover over any card to reveal a remove button; clicking it excludes the security from the view and persists the change to your global config

### US Stocks — Grid View

![US Stocks Grid](assets/grid_us-stocks.png)

### BR Stocks — Grid View

![BR Stocks Grid](assets/grid_br-stocks.png)

### US REITs — Grid View

![US REITs Grid](assets/grid_us-reits.png)

---

## 🔍 Column-Level Filtering

Every table column has an inline filter input supporting:
* **Text search** — type any substring to filter by ticker or name
* **Numeric comparisons** — use operators like `>10`, `<5`, `>=3`, `<=1`, `=0.5`
* **Real-time updates** — filters apply instantly as you type, persisting across sort operations

---

## ⚡ How to Run Locally

We consolidated execution. You no longer need to run multiple terminals.

**Start the Entire Engine (Backend + Frontend):**
```bash
bash start.sh
```
> The API will bind to `localhost:8000` and the web interface will stream on `localhost:3000`. To stop safely, type `CTRL+C`.

## 🧪 Running Automated Tests

To verify the integrity of the data services without making external web calls:
```bash
source venv/bin/activate
pytest -v tests/
```

---

## 📁 Project Structure

```
intrinsic/
├── app/
│   ├── api/routes.py          # FastAPI endpoints
│   ├── config.py              # Constants, defaults, mappings
│   ├── domain/calculations.py # Ranking & enrichment logic
│   ├── models.py              # Peewee ORM models
│   ├── providers/
│   │   ├── yfinance_provider.py    # Prices, fundamentals, dividend CAGR
│   │   └── fundamentus_provider.py # FII metrics (P/VP, FFO, vacância...)
│   ├── services/
│   │   ├── data_service.py    # Provider orchestration + caching
│   │   ├── news_service.py    # B3 news parser
│   │   └── index_service.py   # B3 index composition resolver
│   └── main.py                # FastAPI app factory
├── frontend/
│   ├── index.html             # Single-page dashboard
│   ├── index.css              # Retro Bloomberg theme
│   └── app.js                 # Client-side logic & Chart.js
├── assets/                    # README screenshots
├── tests/                     # Pytest test suite
├── start.sh                   # Unified launcher script
└── requirements.txt           # Python dependencies
```
