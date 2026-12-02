# SupplyChainKG

**Supply Chain Traceability & Knowledge Graph Platform** — an interactive, data-driven application for mapping, tracing, and auditing end-to-end physical product lifecycles from upstream component sourcing to final customer delivery.

Built with **React + TypeScript**, **Cytoscape.js**, **MapLibre GL JS (OpenFreeMap)**, **FastAPI**, **Pandas + Pydantic**, and **Neo4j**.

---

## Key Capabilities

- **Product-Agnostic Hybrid Knowledge Graph:** Models organizations (`Organization`), location hubs (`Facility`), components/raw materials (`Material`), finished goods (`Product`), consignments (`Shipment`), and explicit supply-chain actions (`ActivityEvent`: `Sourcing`, `Manufacturing`, `Warehousing`, `Transportation`, `Distribution`, `Delivery`) in Neo4j.
- **Location as Entity Metadata:** Stores geographic coordinates (`latitude`, `longitude`, `city`, `country`, `location_name`) directly on supply-chain entities by default, creating separate `Facility` nodes only when the location participates in shipment routes, multi-actor hubs, or standalone site links.
- **GS1 Master + Event Separation:** Supports linked **Master Data** (stable reference entities) and **Event Data** (`What`, `Where`, `When`, `Why`, `Who`) uploads as well as single denormalized files, with `is_stub` linking so Event uploads never overwrite Master metadata.
- **Resilient to Incomplete Data & Gap Detection:** Ingests partial or imperfect datasets without fabricating missing facts, and surfaces `missing_coordinates`, `unknown_actor`, `missing_timestamp`, `missing_facility`, `missing_what`, and `unverified_provenance` diagnostics alongside a completeness score.
- **Multi-Format Generic Ingestion:** Accepts **CSV**, **Excel (`.xlsx` / `.xls`)**, **JSON** (flat/nested arrays, wrapped objects, multi-section `master`+`events`, or direct `nodes`+`edges` graph JSON), and **JSONL**, plus auto-detection for multi-table relational datasets (`supplier_master`, `product_master`, `customer_master`, `procurement_orders`, `sales_orders`).
- **Interactive Graph & Map Overlay UI:**
  - **Cytoscape.js Canvas:** Spacious `dagre` (`Flow L → R`, `Flow Top ↓`), `CoSE`, and `Concentric` layouts, SVG category/activity icons, type-highlight chips, edge-label reveal on hover/selection, and **Upstream / Downstream / Full Chain** traceability.
  - **Floating MapLibre GL JS Panel:** OpenFreeMap (`dark` & `positron`) overlay plotting geolocated `Facility` hubs and `Organization` locations, derived shipment/supply routes, and clickable unmapped-location chips.
  - **Audit & Inspector Drawers:** Left-side Traceability & Data Gaps Audit panel (`Missing Gaps`, `GS1 Events`, `Master Registry`) and right-side slide-over Entity Inspector with provenance badges and clickable graph navigation.
  - **Dual Theme:** Excalidraw-inspired borderless Dark Mode (`#121212`) and Light Mode (`#ffffff` / `#ececf4` / `#6965db`).

---

## Architecture & Project Structure

```text
SupplyChainKG/
├── backend/
│   ├── app/
│   │   ├── api/routes.py                  # REST endpoints (upload, graph, trace, datasets, templates)
│   │   ├── db/
│   │   │   ├── neo4j_client.py            # Neo4j driver manager, certifi TLS, pool liveness & retry
│   │   │   └── graph_repository.py        # Canonical MERGE upserts, graph queries, trace & gap analyzer
│   │   ├── domain/models.py               # Pydantic domain schema, provenance & gap DTOs
│   │   ├── ingestion/
│   │   │   ├── parser.py                  # Single-file CSV/Excel/JSON parser & DataFrame loader
│   │   │   ├── gs1_parser.py              # Linked Master + Event parser & bundle merger
│   │   │   ├── generic_mapper.py          # Schema-flexible semantic field mapper & JSON/JSONL engine
│   │   │   ├── relational_adapter.py      # Multi-table supplier/product/customer/order adapter
│   │   │   └── location_compactor.py      # Folds single-owner locations onto entity metadata
│   │   ├── config.py                      # Settings loaded from root .env
│   │   └── main.py                        # FastAPI app, CORS, lifespan schema init, /api/health, /api/schema
│   ├── samples/                           # Sample CSV fixtures (laptop, GS1 linked, EV battery, supplychain_mini)
│   ├── tests/                             # Pytest unit & live Neo4j integration suites
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── components/                    # TopBar, InspectorDrawer, AuditPanel, UploadModal, LegendBar
│   │   ├── domain/                        # TypeScript DTOs & fetch API client
│   │   ├── graph/                         # Cytoscape GraphCanvas & category SVG icons
│   │   ├── map/                           # MapOverlayPanel (MapLibre + OpenFreeMap) & geo projection
│   │   ├── styles/                        # Dual-theme design tokens & borderless layout CSS
│   │   └── App.tsx
│   ├── package.json
│   └── vite.config.ts
└── context/                               # Project specifications, architecture & progress tracker
```

---

## Prerequisites

- **Python** `>= 3.11` (with `uv` or `pip`)
- **Node.js** `>= 18` & `npm`
- **Neo4j** (AuraDB or local Bolt instance)

---

## Environment Configuration

Create a `.env` file in the project root (`c:\chandru\SupplyChainKG\.env`):

```env
NEO4J_URI=neo4j+s://<your-instance>.databases.neo4j.io
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=<your-password>
NEO4J_DATABASE=neo4j
```

---

## Getting Started

### 1. Backend Setup (FastAPI + Neo4j)

```powershell
cd backend
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\uvicorn.exe app.main:app --reload
```

- API runs at `http://127.0.0.1:8000`
- Interactive Swagger docs at `http://127.0.0.1:8000/docs`

### 2. Frontend Setup (React + Vite)

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

- Open `http://localhost:5173` (Vite proxies `/api/*` requests to `http://127.0.0.1:8000`).

---

## Sample Datasets & Ingestion

Sample fixtures in `backend/samples/` can be loaded directly from the **Upload** modal in the UI or via API:

| Sample | Type | Path |
|---|---|---|
| Linked GS1 Laptop Chain | Master + Event CSVs | `backend/samples/laptop_master_data.csv` + `laptop_event_data.csv` |
| Combined Laptop Chain | Single Denormalized CSV | `backend/samples/laptop_supply_chain.csv` |
| EV Battery Chain | Single Denormalized CSV | `backend/samples/ev_battery_supply_chain.csv` |
| Relational Mini Supply Chain | 5 Linked Master & Order CSVs | `backend/samples/supplychain_mini/` |

Download starter CSV templates directly from:
- `GET /api/template?kind=master`
- `GET /api/template?kind=event`
- `GET /api/template?kind=combined`

---

## API Overview

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Verifies API and Neo4j connectivity & constraints |
| `GET` | `/api/schema` | Returns canonical node, activity, edge, and provenance enums |
| `GET` | `/api/datasets` | Lists ingested datasets and entity/facility summaries |
| `GET` | `/api/graph` | Returns canonical `nodes`, `edges`, `stats`, and `gaps` |
| `GET` | `/api/trace/{node_id}` | Traces `upstream`, `downstream`, or `both` paths (`max_depth`) |
| `POST` | `/api/upload` | Ingests a single `.csv`, `.xlsx`, `.json`, or `.jsonl` dataset |
| `POST` | `/api/upload/linked` | Ingests linked `master_files` and/or `event_files` |
| `POST` | `/api/datasets/seed-sample` | Seeds a bundled sample dataset (`laptop_gs1_linked`, etc.) |
| `DELETE` | `/api/datasets/{dataset_id}` | Removes a dataset without deleting shared canonical nodes |

---

## Verification & Testing

### Backend Tests (`pytest`)
```powershell
cd backend
.venv\Scripts\python.exe -m pytest tests -v
```
Covers domain/provenance validation, live Neo4j connectivity, single-file CSV/Excel ingestion, linked GS1 Master+Event merging, gap detection, relational order ingestion, and generic JSON/JSONL parsing (`17` tests).

### Frontend Production Build
```powershell
cd frontend
npm run build
```
Runs `tsc -b && vite build` to verify TypeScript strict compilation and bundle generation (`dist/`).
