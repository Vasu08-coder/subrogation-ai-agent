# KnockCheck AI: Knock-for-Knock-Aware Motor Subrogation Agent

**Checks whether recovery is allowed, quotes verified documentary evidence, calculates the amount deterministically, and leaves final approval to a human adjuster.**

> **Submission Notice:** *Internship project submission for ValueMomentum. Not a ValueMomentum product.*

![Python](https://img.shields.io/badge/Python-3.10%2B-0F2942?style=flat-square)
![Streamlit](https://img.shields.io/badge/Streamlit-1.65-FF4B4B?style=flat-square)
![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1F2937?style=flat-square)
![Gemini](https://img.shields.io/badge/Google%20Gemini-Structured%20Output-4285F4?style=flat-square)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?style=flat-square)
![SQLite](https://img.shields.io/badge/SQLite-Audit%20Store-003B57?style=flat-square)
![ReportLab](https://img.shields.io/badge/ReportLab-PDF%20Export-047857?style=flat-square)
![pdfplumber](https://img.shields.io/badge/pdfplumber-PDF%20Parsing-334155?style=flat-square)
![openpyxl](https://img.shields.io/badge/openpyxl-Excel%20Import-217346?style=flat-square)
![gspread](https://img.shields.io/badge/gspread-Sheets%20Read--Only-0F9D58?style=flat-square)
![pytest](https://img.shields.io/badge/pytest-29%20passing-047857?style=flat-square)

---

## The Problem (With Worked Example)

Motor insurers often pay garage repair bills immediately so customers are not delayed. When another driver caused the crash, closing the file without checking third-party liability causes **claims leakage**—both the insurer and the customer lose recoverable money.

**Worked example (`CLM-DEMO-01`):**
* **Incident:** Adverse vehicle `MH14CD5678` reversed into legally parked `MH12AB1234` outside Gate 3 (`fir.pdf`, page 1).
* **Knock-for-Knock check:** Adverse insurer (`Apex Regional Mutual`) is a non-signatory, so inter-insurer recovery is not blocked.
* **Paid amounts:** Insurer paid `₹38,000` + Customer deductible `₹2,000`.
* **Deterministic Python calculation (`100%` adverse fault):**
  * **Total recoverable demand:** `(₹38,000 + ₹2,000) × 100% = ₹40,000.00`
  * **Insurer recovery share:** `₹38,000.00`
  * **Customer deductible refund share:** `₹2,000.00`
  * **Worth-pursuing advice (if adjuster enters ₹5,000 estimated pursuit cost):** `₹38,000 − ₹5,000 = ₹33,000.00` (`Worth pursuing`)

---

## What It Does

* **Masks PII locally before any LLM call** (`PIIMasker`): Replaces names, Indian registration plates, phone numbers, driving licences, emails, policy numbers, and labeled addresses with semantic tokens (`[INSURED_PERSON]`, `[INSURED_VEHICLE]`, `[THIRD_PARTY_VEHICLE]`) and restores them locally only after adjuster approval.
* **Screens India's GI Council Knock-for-Knock treaty first:** Deterministically blocks recovery (`KFK_SIGNATORY_BLOCKED`) when both insurers signed the Knock-for-Knock agreement on comprehensive cover.
* **Investigates supporting PDFs in a bounded loop (max 3 rounds):** Searches secondary PDFs page-by-page (`pdfplumber`) or pauses via `LangGraph.interrupt` to ask the adjuster for missing details.
* **Verifies every quote verbatim in Python:** Every cited sentence is checked word-for-word against the parsed masked source pages (`verify_verbatim_quote`). Unverified quotes downgrade the finding to `UNCLEAR` and clear any demand letter.
* **Runs an adverse-party Opponent check (toggleable):** When preliminary liability is `YES`, a dedicated Opponent step argues the other party's side, verifies objection quotes, validates missing-document claims against uploaded files, and downgrades `YES` → `UNCLEAR` (preserving initial fault %) on serious verified objections or check failures.
* **Zero LLM math, advisory pursuit net & HITL approval:** Pure Python computes recoverable totals and optional insurer net pursuit advice (`insurer_recovery − estimated_pursuit_cost`). An adjuster reviews, edits, and approves, sends locally, or rejects.
* **Bulk Excel/CSV & Read-Only Google Sheets Import:** Includes a downloadable `.xlsx` template, strict row/document validation, restart-safe SHA-256 fingerprint skip/change detection, quota-stop protection, and batch size caps.

---

## Architecture Diagram (Single-Agent Workflow With Tools)

This system uses **one LangGraph workflow (`build_subrogation_graph`)** orchestrated by `SubrogationController` with deterministic Python tools—not multiple independent agents.

> **Color Legend:** **Blue** = uses Gemini structured output · **Amber** = requires human input/review · **White** = fixed deterministic Python code.  
> *The Opponent check can be switched off (`enable_opponent_check=False`); a verified `YES` then goes straight to calculation.*

```mermaid
flowchart TD
    A(["New claim"]) --> B["Intake: form or Excel/Sheet row + PDF/TXT files"]
    B --> C["Mask personal data (Python)"]
    C --> D{"Knock-for-Knock blocks recovery?"}
    D -- "yes" --> E["No recovery, with reason"]
    D -- "no" --> F(["Extract facts (Gemini)"])
    F --> G{"Agent planner max 3 rounds"}
    G -- "missing info" --> H["Pause: ask the adjuster"]
    H --> G
    G -- "search" --> I["Search claim documents"]
    I --> G
    G -- "ready or limit reached" --> J["Assess liability (Gemini + rules)"]
    J --> K["Verify quotes (Python)"]
    K -- "no" --> R(["Result"])
    K -- "unverified yes or unclear" --> U["Unclear: needs review"]
    K -- "verified yes" --> O["Opponent check (Gemini) argues the other side"]
    O -- "serious objection or check failed" --> U
    O -- "passes" --> M["Calculate amount (Python) and draft demand letter"]
    E --> R
    U --> R
    M --> R
    R --> P["Adjuster approves or rejects"]
    P --> Z(["Closed, with audit log (SQLite)"])

    classDef gemini fill:#DBEAFE,stroke:#1D4ED8,color:#0F172A;
    classDef human fill:#FEF3C7,stroke:#B45309,color:#0F172A;
    classDef fixed fill:#FFFFFF,stroke:#334155,color:#0F172A;

    class F,G,J,O gemini;
    class H,U,P human;
    class A,B,C,D,E,I,K,M,R,Z fixed;
```

---

## Agent Workflow

1. **Ingest & Mask (`SubrogationController.start_claim`):** Parses uploaded PDFs/TXT with `pdfplumber` (preserving page numbers), masks PII via `PIIMasker`, and stores masked pages in SQLite.
2. **Knock-for-Knock Pre-Check (`kfk_check`):** Checks `rules/liability_rules.yaml` in Python. If both insurers are GI Council signatories on comprehensive cover, stops immediately with `NO` (`KFK_SIGNATORY_BLOCKED`).
3. **Structured Fact Extraction (`extract_facts`):** Extracts parties, vehicle roles, missing fields, and conflicts into Pydantic `ExtractedFacts` (treating document text strictly as untrusted data).
4. **Bounded Investigation (`investigate_decide`, max 3 rounds):** Chooses between `search_documents` (keyword search across uninspected PDFs), `ask_human` (pauses via `LangGraph.interrupt`), or `proceed_to_assessment`.
5. **Liability & Verbatim Verification (`assess_liability`):** Maps facts to `rules/liability_rules.yaml` and verifies every cited quote word-for-word against the masked pages.
6. **Opponent Check (`opponent_check`, optional toggle):** Runs only when preliminary decision is `yes`. Verifies objection quotes in Python, confirms missing-document claims against uploaded files (a missing FIR is serious only when no independent verified evidence establishes fault), and flips `yes` → `unclear` (keeping `initial_decision` and `initial_fault_percent` and removing the demand letter) on serious verified objections or check failure.
7. **Deterministic Math, Worth-Pursuing Advice & Review (`finalize`):** Computes `(insurer_paid + deductible) × fault%` in Python. On eligible claims, adjusters can optionally enter an estimated pursuit cost to view advisory net recovery (`insurer_recovery − estimated_pursuit_cost`, or `Not calculated` when blank).

---

## Test Cases & Verification Coverage (29 Passing Tests)

All **29 unit and integration tests** pass offline (`python -m pytest -v` → **29 passed**):

| Test File | Tests | What Is Verified |
| :--- | :---: | :--- |
| [`tests/test_week1_foundation.py`](tests/test_week1_foundation.py) | 5 | Reversible local PII masking/restoration (names, plates, phones, emails, DLs, addresses), deterministic recovery & deductible split math, GI Council Knock-for-Knock short-circuit, verbatim quote verification & page search, SQLite audit log round-trip |
| [`tests/test_phase2_workflow.py`](tests/test_phase2_workflow.py) | 5 | Knock-for-Knock skipping LLM (`0` calls), bounded PDF search with zero PII leaks, LangGraph HITL `interrupt` & `resume`, fabricated quote forcing `unclear` & `₹0` payout, max-3-round loop cap |
| [`tests/test_phase3_pdf_and_demo.py`](tests/test_phase3_pdf_and_demo.py) | 1 | All 5 1-click demo cases (`CLM-DEMO-01..05`) end-to-end plus ReportLab PDF export & `pdfplumber` read-back of restored PII and amounts |
| [`tests/test_phase4_benchmark.py`](tests/test_phase4_benchmark.py) | 1 | 30-case synthetic dataset generator (`20` Dev + `10` Held-Out across all 4 categories) and offline pipeline verification |
| [`tests/test_db_queries.py`](tests/test_db_queries.py) | 3 | Latest-run-only Dashboard & Queue aggregations, empty DB summary, SQLite user registration, PBKDF2-HMAC login & role updates |
| [`tests/test_bulk_import.py`](tests/test_bulk_import.py) | 6 | Excel `.xlsx` template & header mapping, 10-row valid/invalid validation (dates, money, `Yes/No/Unknown`, missing PDFs), 5-case simulator exact-match & tamper rejection, restart-persistent fingerprint skip/change checks, separate confirmation for changed completed claims (preserving audit history), quota-stop (`429`) & failed-row retry, mocked read-only Google Sheets sync |
| [`tests/test_opponent_and_worth.py`](tests/test_opponent_and_worth.py) | 8 | Serious objection (`yes` → `unclear`, initial fault % preserved, demand letter removed), minor objection (keeps `yes` & letter), fake quote (`not_supported`), missing-FIR Python checks (uploaded vs. witness-supported vs. notes-only), failed Opponent call (`Check failed`, no fake objection), Knock-for-Knock & toggle-off skip, worth-pursuing math (`insurer_recovery − cost`, blank → `Not calculated`, negative rejected), legacy JSON compatibility |

### Offline Workflow Checks (`evaluate.py` & `compare_opponent.py`)

> **Important Scope Note:** Both scripts below use deterministic offline simulators (`OfflineAgentSimulatorLLM` / `OfflineOpponentComparisonLLM`) to verify **workflow routing, Knock-for-Knock gating, verbatim quote checks, math execution, and Opponent letter removal only**. **Live Gemini AI accuracy has not yet been measured.**

* **`python tests/evaluate.py --mode offline`** (30 synthetic cases: `20` Dev, `10` Held-Out):
  * Exercises the end-to-end LangGraph state machine (vs. an FNOL-only baseline path) deterministically offline to confirm every branch completes without schema errors, unverified quotes are rejected, and Python payout calculations execute cleanly. Live Gemini accuracy is **not** measured by this offline run.
* **`python tests/compare_opponent.py`** (30 synthetic cases, `enable_opponent_check` OFF vs. ON):
  * Verifies workflow behavior when toggling the Opponent step: turning it ON executes the adverse review on eligible cases, checks objection quotes/missing-document claims, flips serious verified objections from `yes` to `unclear`, and removes the demand letter before human review (`1` simulated flip out of `10` eligible paths). Like `evaluate.py --mode offline`, this checks workflow mechanics only—not live Gemini accuracy.

---

## Sample Cases & Bulk Import Packs

### 1-Click UI Demo Cases (`data/demo_loader.py`)

| Claim ID | Scenario | Expected Outcome | Fault % | Expected Recoverable | Matched Rule |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `CLM-DEMO-01` | Adverse car reversed into parked insured vehicle (`fir.pdf`, `repair_invoice.pdf`) | `YES` *(1 minor Opponent note)* | `100%` | `₹40,000.00` (`₹38,000` + `₹2,000`) | `PARKED_VEHICLE_HIT` |
| `CLM-DEMO-02` | Rear-end crash where both insurers signed Knock-for-Knock | `NO` *(Opponent skipped)* | `0%` | `₹0.00` | `KFK_SIGNATORY_BLOCKED` |
| `CLM-DEMO-03` | Simultaneous highway lane change (`fir.pdf`) | `UNCLEAR` | `50%` | `₹0.00` (escalated) | `SIMULTANEOUS_LANE_CHANGE` |
| `CLM-DEMO-04` | Missing third-party insurer and FIR cause | `PAUSED` → `YES` (on reply) | `100%` | `₹55,000.00` (if rear-end/parked reply) | `LangGraph.interrupt` → `REAR_END_COLLISION` |
| `CLM-DEMO-05` | FIR vs. witness statement contradict on red signal | `UNCLEAR` | `0%` | `₹0.00` | `CONFLICTING_OR_INSUFFICIENT_EVIDENCE` |

### Bulk Import Sample Packs (`data/import_samples/`)
* **Offline Demo Simulator Pack (5 exact built-in cases):** `data/import_samples/offline_demo_5_samples.xlsx` (`.csv`) + `data/import_samples/offline_demo_docs/`
* **Live Gemini Synthetic Batch (10 rows: 7 valid + 3 deliberately invalid rows):** `data/import_samples/live_10_claims_sample.xlsx` (`.csv`) + `data/import_samples/live_10_docs/`

---

## Demo Screenshots (`assets/`)

All screenshots below were captured from the running Streamlit workbench using **synthetic sample data only** (`CLM-DEMO-01..05` and the 10-row synthetic import pack):

### 1. Home Landing & Account Sign-In / Registration
| Home Landing Page | Sign-In / Create Account |
| :---: | :---: |
| ![Home landing page](assets/01_landing_home.png) | ![Sign-in and registration page](assets/02_signin_register.png) |

### 2. Recovery Dashboard & Claims Queue
| Recovery Dashboard | Claims Queue (`Requires action`) |
| :---: | :---: |
| ![Recovery Dashboard](assets/03_dashboard.png) | ![Claims Queue](assets/04_claims_queue.png) |

### 3. Bulk Excel/CSV Import & Claim Workbench
| Bulk Import Validation Preview | Claim Workbench (`CLM-DEMO-01`) |
| :---: | :---: |
| ![Bulk Import Preview](assets/05_import_claims.png) | ![Claim Workbench](assets/06_claim_workbench.png) |

---

## Module Table

| Layer | File | Responsibility |
| :--- | :--- | :--- |
| **UI** | `welcome.py` | Home landing page, dedicated Sign-in / Register page, and How-it-works guide |
| **UI** | `app.py` | 6-page Streamlit workbench (`Dashboard`, `Claims queue`, `New claim`, `Import claims`, `Claim workbench`, `How it works`) |
| **UI** | `ui_theme.py` | Escaped HTML/CSS cards, headers, status badges, KPI grids, and sidebar profile card |
| **Controller** | `agent/controller.py` | Orchestrates PII masking, PDF loading, LangGraph workflow, Guidewire-style JSON, and SQLite audit logging |
| **Workflow** | `agent/graph.py` | Single LangGraph state machine (`kfk_check`, bounded search, HITL interrupt, verbatim check, `opponent_check`, `finalize`) |
| **LLM** | `agent/llm_client.py` | `google-genai` structured output client with schema validation and `429` retry backoff |
| **Schemas** | `agent/schemas.py` | Pydantic v2 models (`ClaimRecord`, `ExtractedFacts`, `LiabilityAssessment`, `OpponentObjection`, `OpponentReview`, `ClaimResult`) |
| **Prompts & Letter** | `agent/prompts.py`, `agent/letter.py` | Prompt-injection-hardened prompts (including `OPPONENT_SYSTEM_PROMPT`) and masked demand letter template |
| **Tools** | `tools/masking.py` | Local reversible PII masker and restorer |
| **Tools** | `tools/pdf_reader.py` | `pdfplumber` page extraction, keyword search, and verbatim substring verification |
| **Tools** | `tools/calculator.py` | Deterministic recovery math, deductible split, and advisory `calculate_worth_pursuing` |
| **Tools** | `tools/rules_loader.py` | YAML rules loader and GI Council Knock-for-Knock evaluator |
| **Tools** | `tools/letter_writer.py` | ReportLab PDF demand letter exporter and synthetic PDF generator |
| **Integrations** | `integrations/importer.py` | Excel/CSV template, header mapping, strict validation, SHA-256 fingerprint skip/change checks, batch execution |
| **Integrations** | `integrations/sheets_client.py` | Read-only Google Sheets sync via Service Account JSON (`spreadsheets.readonly`) |
| **Rules** | `rules/liability_rules.yaml` | Knock-for-Knock and MV Act 1988 / Driving Regulations 2017 simplified rule book |
| **Persistence** | `db/database.py` | SQLite storage (`claims`, `documents`, `decisions`, `audit_log`, `users`, `import_fingerprints`) |
| **Sample Data** | `data/demo_loader.py`, `data/generate_cases.py`, `data/generate_import_samples.py` | 5 UI demo cases, 30-case synthetic dataset, and bulk import sample packs |

---

## Setup

### Windows PowerShell
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Optional: edit .env to add GEMINI_API_KEY and/or Google Sheets settings
streamlit run app.py
```

### macOS & Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Optional: edit .env to add GEMINI_API_KEY and/or Google Sheets settings
streamlit run app.py
```

---

## Configuration (`.env.example`)

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | `your_google_ai_studio_api_key_here` | Google AI Studio key required only for live Gemini extraction/assessment/opponent calls |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model ID used by `GeminiStructuredClient` |
| `DATABASE_PATH` | `data/subrogation.db` | Local SQLite database path |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | *(blank)* | Path to local Google Service Account JSON key (kept outside repo; never committed) |
| `GOOGLE_SHEET_ID` | *(blank)* | Google Spreadsheet ID for read-only bulk import |
| `GOOGLE_SHEET_WORKSHEET` | `Sheet1` | Worksheet tab name in the Google Spreadsheet |

---

## How to Run Tests & Scripts

```powershell
# Run all 29 unit and integration tests (offline, 0 Gemini API calls)
python -m pytest -v

# Generate the 30 synthetic benchmark cases (20 Dev + 10 Held-Out)
python data/generate_cases.py

# Run offline workflow comparison with Opponent Check ON vs. OFF (0 API calls)
python tests/compare_opponent.py

# Run offline workflow benchmark (0 API calls)
python tests/evaluate.py --mode offline

# Optional: run live Gemini benchmark on the 10 Held-Out cases with 4s RPM pacing
python tests/evaluate.py --mode live --split held_out --delay 4
```

---

## Repository Structure

```text
├── .streamlit/config.toml
├── app.py
├── welcome.py
├── ui_theme.py
├── agent/
│   ├── controller.py
│   ├── graph.py
│   ├── letter.py
│   ├── llm_client.py
│   ├── prompts.py
│   └── schemas.py
├── assets/
├── data/
│   ├── demo_loader.py
│   ├── generate_cases.py
│   ├── generate_import_samples.py
│   ├── cases/                # 30 generated synthetic cases (20 Dev, 10 Held-Out)
│   ├── demo_cases/           # 5 UI sample cases
│   └── import_samples/       # 5-case offline demo pack & 10-row live Gemini batch
├── db/
│   └── database.py
├── integrations/
│   ├── importer.py
│   └── sheets_client.py
├── rules/
│   └── liability_rules.yaml
├── tools/
│   ├── calculator.py
│   ├── letter_writer.py
│   ├── masking.py
│   ├── pdf_reader.py
│   └── rules_loader.py
├── tests/
│   ├── compare_opponent.py
│   ├── evaluate.py
│   ├── test_bulk_import.py
│   ├── test_db_queries.py
│   ├── test_opponent_and_worth.py
│   ├── test_phase2_workflow.py
│   ├── test_phase3_pdf_and_demo.py
│   ├── test_phase4_benchmark.py
│   └── test_week1_foundation.py
├── .env.example
├── .gitignore
└── requirements.txt
```

---

## Limitations

* **Internship project disclaimer:** Internship project submission for ValueMomentum. Not a ValueMomentum product.
* **Synthetic data only:** All claims, policies, FIRs, invoices, and witness statements are synthetic; real insurer claim files have not been tested.
* **Simplified rule book (not legal advice):** Rules in `rules/liability_rules.yaml` are simplified demonstration rules inspired by the Motor Vehicles Act, 1988, Driving Regulations, 2017, and GI Council Knock-for-Knock principles.
* **Local prototype sign-in:** Adjuster accounts (`users` table in SQLite with PBKDF2-HMAC password hashing; no pre-seeded default credentials — adjusters register an account on first launch) are for local workbench identification and are not enterprise SSO.
* **No external email or Guidewire integration:** `Send letter` / `Send masked draft` prepares a local PDF and notice download and logs the dispatch in SQLite; Guidewire JSON payloads are local previews only.
* **App-restart recovery behavior:** Claims reopened from SQLite after an app restart are re-hydrated in the UI so you can inspect evidence, approve, send, or reject them. For paused (`awaiting_human_info`) claims reopened after a restart, submitting missing details starts a fresh workflow run with your follow-up note appended (and prompts to re-upload any non-sample PDFs if temp files are no longer on disk).
* **Live external services & AI accuracy not yet measured:** Offline tests and evaluation scripts verify workflow mechanics only—live Gemini AI accuracy on the 30-case dataset, Opponent prompt, and 10-row live import batch has not yet been measured. Google Sheets read-only sync (`integrations/sheets_client.py`) has only been tested with mocked `gspread` / `Credentials` objects (not a live Google Cloud Service Account/Spreadsheet).
