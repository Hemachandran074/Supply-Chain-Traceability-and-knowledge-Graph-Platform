# SupplyChainKG

**Supply Chain Traceability & Knowledge Graph Platform** — an interactive, data-driven application for mapping, tracing, and auditing end-to-end physical product lifecycles from upstream component sourcing to final customer delivery.

Built with **React + TypeScript**, **Cytoscape.js**, **MapLibre GL JS (OpenFreeMap)**, **FastAPI**, **Pandas + Pydantic**, and **Neo4j**.

---

## Key Capabilities

- **Product-Agnostic Hybrid Knowledge Graph:** Models organizations (`Organization`), location hubs (`Facility`), components/raw materials (`Material`), finished goods (`Product`), consignments (`Shipment`), and explicit supply-chain actions (`ActivityEvent`: `Sourcing`, `Manufacturing`, `Warehousing`, `Transportation`, `Distribution`, `Delivery`) in Neo4j.
- **Operational Visibility First, EPCIS-Compatible Underneath:** Translates technical graph and GS1 EPCIS identifiers into clear operational labels, human-readable relationship verbs (`Executed by`, `Occurred at`, `Used in`, `Followed by`), and operational audit views on the frontend while preserving every original EPCIS 2.0 field (`epcis_event_type`, `biz_step`, `disposition`, `epc_uri`, `read_point`, `biz_location`, `biz_transactions`, `ilmd`, `sensor_readings`) intact in Neo4j and inspectable inside the collapsible **EPCIS & Technical Standards** section.
- **Official GS1 EPCIS 2.0 (`.jsonld`) & Linked Master+Event Ingestion:** Parses `EPCISDocument` / `EPCISQueryDocument` payloads, `epcisHeader.epcisMasterData` vocabularies, and all 5 EPCIS event types (`ObjectEvent`, `AggregationEvent`, `TransformationEvent`, `TransactionEvent`, `AssociationEvent`), alongside linked Master/Event uploads (`is_stub` merging) and single denormalized files.
- **Location as Entity Metadata:** Stores geographic coordinates (`latitude`, `longitude`, `city`, `country`, `location_name`) directly on supply-chain entities by default, creating separate `Facility` nodes only when the location participates in shipment routes, multi-actor hubs, or standalone site links.
- **Resilient to Incomplete Data & Gap Detection:** Ingests partial or imperfect datasets without fabricating missing facts, and surfaces `missing_coordinates`, `unknown_actor`, `missing_timestamp`, `missing_facility`, `missing_what`, and `unverified_provenance` diagnostics alongside a completeness score.
- **Multi-Format Generic Ingestion:** Accepts **CSV**, **Excel (`.xlsx` / `.xls`)**, **GS1 EPCIS 2.0 (`.jsonld`)**, **JSON** (flat/nested arrays, wrapped objects, multi-section payloads, or direct `nodes`+`edges` graph JSON), and **JSONL**, plus auto-detection for multi-table relational datasets (`supplier_master`, `product_master`, `customer_master`, `procurement_orders`, `sales_orders`).
- **Graph-Aware AI Chatbot (`Cypher 25`):** Built-in **Ask AI** assistant (above the bottom-left zoom controls) grounded directly in the live Neo4j APOC schema (`SchemaService`), enforcing read-only validation, label-anchored syntax checks, and `CYPHER 25 EXPLAIN` verification (`CypherGuard`) before answering questions with clickable entity citations and graph highlighting. Supports configurable LLM providers (`Gemini`, `Groq`, `OpenAI`, `Anthropic`, `Ollama`) plus an offline schema-grounded Cypher 25 planner fallback.
- **Interactive Graph & Map Overlay UI:**
  - **Cytoscape.js Canvas:** Spacious `dagre` (`Flow L → R`, `Flow Top ↓`), `CoSE`, and `Concentric` layouts, SVG category/activity icons, type-highlight chips, edge-label reveal on hover/selection, and **Upstream / Downstream / Full Chain** traceability.
  - **Floating MapLibre GL JS Panel:** OpenFreeMap (`dark` & `positron`) overlay plotting geolocated `Facility` hubs and `Organization` locations, derived shipment/supply routes, and clickable unmapped-location chips.
  - **Audit & Inspector Drawers:** Left-side Operational Visibility & Gap Audit panel (`Visibility Gaps`, `Operations Log`, `Network Registry`) and right-side slide-over Entity Inspector with provenance badges, clickable navigation, and expandable EPCIS standards metadata.
  - **Dual Theme:** Excalidraw-inspired borderless Dark Mode (`#121212`) and Light Mode (`#ffffff` / `#ececf4` / `#6965db`).

---

## Architecture & Project Structure

```text
SupplyChainKG/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── routes.py                  # Core REST endpoints (upload, graph, trace, datasets, templates)
│   │   │   └── chat_routes.py             # Conversational AI endpoints (/api/chat/status, /api/chat/ask)
│   │   ├── chat/
│   │   │   ├── schema_service.py          # Live Neo4j APOC schema guardrail & properties_json discovery
│   │   │   ├── cypher_guard.py            # Read-only Cypher 25 static validator & EXPLAIN pre-flight gate
│   │   │   ├── llm_client.py              # Multi-provider LLM adapter (Gemini, Groq, OpenAI, Anthropic, Ollama)
│   │   │   ├── planner_fallback.py        # Schema-grounded offline Cypher 25 query planner
│   │   │   └── service.py                 # Grounded chat orchestrator, recovery loop & entity citations
│   │   ├── db/
│   │   │   ├── neo4j_client.py            # Neo4j driver manager, certifi TLS, pool liveness & retry
│   │   │   └── graph_repository.py        # Canonical MERGE upserts, graph queries, trace & gap analyzer
│   │   ├── domain/models.py               # Pydantic domain schema, provenance & gap DTOs
│   │   ├── ingestion/
│   │   │   ├── parser.py                  # Single-file CSV/Excel/JSON/JSON-LD parser & DataFrame loader
│   │   │   ├── gs1_parser.py              # Linked Master + Event parser & bundle merger
│   │   │   ├── epcis_parser.py            # Official GS1 EPCIS 2.0 JSON-LD parser (all 5 event types)
│   │   │   ├── generic_mapper.py          # Schema-flexible semantic field mapper & JSON/JSONL engine
│   │   │   ├── relational_adapter.py      # Multi-table supplier/product/customer/order adapter
│   │   │   └── location_compactor.py      # Folds single-owner locations onto entity metadata
│   │   ├── config.py                      # Settings loaded from root .env
│   │   └── main.py                        # FastAPI app, CORS, lifespan schema init, /api/health, /api/schema
│   ├── samples/                           # CSV & EPCIS 2.0 (.jsonld) samples + epcis_official/ fixtures
│   ├── tests/                             # Pytest unit & live Neo4j integration suites
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── components/                    # TopBar, InspectorDrawer, AuditPanel, ChatPanel, UploadModal, LegendBar
│   │   ├── domain/                        # TypeScript DTOs, operational display mapper & fetch API client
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

# Optional: configure any one LLM provider for natural-language chatbot queries
# GEMINI_API_KEY=...
# GROQ_API_KEY=...
# OPENAI_API_KEY=...
# ANTHROPIC_API_KEY=...
# OLLAMA_BASE_URL=http://localhost:11434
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
| Cold-Chain Biologics EPCIS 2.0 | End-to-End `.jsonld` (5 Event Types + Master Vocab) | `backend/samples/epcis_cold_chain_traceability.jsonld` |
| Multi-Tier Laptop EPCIS 2.0 | `.jsonld` with CBV URNs & Missing-Location Gaps | `backend/samples/epcis_laptop_multi_tier_traceability.jsonld` |
| Official `gs1/EPCIS` Repository Fixtures | 5 Full-Field Reference `.jsonld` Payloads | `backend/samples/epcis_official/` |
| Near-Real-Time EV Module EPCIS Sample | Upload-Ready EPCIS 2.0 `.json` Test Scenario | `sampleJSON-LD/realtime_supply_chain_sample.json` |

### Why Live Real-Time Enterprise Data Is Not Included

This repository uses **official GS1 EPCIS 2.0 schema fixtures and synthetic/near-real-time test datasets** rather than live production supply-chain streams for three main reasons:

1. **Commercial Confidentiality & NDA Restrictions:** Live multi-tier supply-chain data reveals supplier networks, sourcing volumes, serialized lot movements (SGTIN/SSCC), transit lanes, and customer deliveries that companies keep strictly confidential.
2. **Data Privacy & Security Compliance:** Production ERP, WMS, and TMS event feeds frequently carry partner contracts, shipment tracking identifiers, and facility metadata that cannot be shared publicly in an open repository.
3. **File-Based Capture Scope (No Live Broker Attached):** This setup does not connect to a live corporate ERP, MQTT/Kafka telemetry bus, or external EPCIS capture server. Instead, SupplyChainKG validates the full ingestion and Neo4j graph pipeline using realistic file-based fixtures—and its parser (`/api/upload`, `/api/upload/linked`, `parse_epcis_json`) accepts genuine enterprise exports directly whenever real feeds are supplied.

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
| `POST` | `/api/upload` | Ingests a single `.csv`, `.xlsx`, `.json`, `.jsonld`, or `.jsonl` dataset |
| `POST` | `/api/upload/linked` | Ingests linked `master_files` and/or `event_files` |
| `POST` | `/api/datasets/seed-sample` | Seeds a bundled sample dataset (`laptop_gs1_linked`, etc.) |
| `DELETE` | `/api/datasets/{dataset_id}` | Removes a dataset without deleting shared canonical nodes |
| `GET` | `/api/chat/status` | Reports Neo4j/Cypher 25 status, cached schema, and LLM providers |
| `POST` | `/api/chat/ask` | Executes EXPLAIN-validated Cypher 25 queries and returns grounded answers & citations |

---

## Verification & Testing

### Backend Tests (`pytest`)
```powershell
cd backend
.venv\Scripts\python.exe -m pytest tests -v
```
Covers domain/provenance validation, live Neo4j connectivity, single-file CSV/Excel ingestion, linked GS1 Master+Event merging, gap detection, relational order ingestion, generic JSON/JSONL parsing, graph-aware Cypher 25 chatbot validation, and official GS1 EPCIS 2.0 `.jsonld` traceability scenarios (`24` tests).

### Frontend Production Build
```powershell
cd frontend
npm run build
```
Runs `tsc -b && vite build` to verify TypeScript strict compilation and bundle generation (`dist/`).

---

## Deployment (Render + Vercel)

### 1. Backend on Render (FastAPI)
- Uses [render.yaml](render.yaml) (`rootDir: backend`, `buildCommand: pip install -r requirements.txt`, `startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT`, `healthCheckPath: /api/health`).
- Set environment variables in Render (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`, `CORS_ORIGINS`, `CORS_ORIGIN_REGEX`, and optionally an LLM key such as `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY`).

### 2. Frontend on Vercel (React + Vite)
- Import the repository in Vercel with **Root Directory** set to `frontend` (configured by [frontend/vercel.json](frontend/vercel.json)).
- Add environment variable `VITE_API_BASE_URL` pointing to your live Render URL (e.g. `https://supplychainkg-api.onrender.com`).
