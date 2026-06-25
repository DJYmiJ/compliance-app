# CE / UKCA Compliance Assessor

A data-driven **multi-page web app** that takes a product's characteristics, determines
which CE/UKCA directives apply, which harmonised/designated standards fall under each,
and lists every test to perform — with per-test status tracking, lab details, results
notes, and file uploads.

Built to evolve into a SaaS product: SQLite persistence now (swappable to MySQL/Postgres),
user ownership + paywall architecture in place (gated by env vars, off by default).

---

## What's new in v0.2

| Feature | Description |
|---------|-------------|
| **Multi-page flow** | Product details are now a separate page from the requirements/results page |
| **Persistent projects** | Save, edit, re-assess and delete projects (SQLite via SQLAlchemy) |
| **Per-test tracking** | Mark each test passed/in-progress/failed/N/A; add lab name, test date, results summary, notes |
| **File uploads** | Attach test reports / evidence (PDF, images, etc.) to any test record; download or delete |
| **Progress dashboard** | See all projects with directive/standard/test counts and passed-tracking badges |
| **Standards DB** | 72+ curated standards (including Part 2 families) + import pipeline for official OJ/UKCA lists |
| **Auth/payment architecture** | Ownership + gated routes built in; flip `REQUIRE_AUTH` / `REQUIRE_PAYMENT` to enforce |

---

## Quick start

```bash
cd compliance-app

# 1. Install dependencies
pip install -r requirements.txt      # Windows: py -m pip install -r requirements.txt

# 2. Create database + seed standards
python3 -m app.seeds                  # Windows: py -m app.seeds

# 3. Run the server
python3 -m uvicorn app.main:app --reload --port 8000
```

Open <http://localhost:8000>.

> **VSCode:** press `F5` and pick **"Run server"** or **"Seed standards DB"**.
> **Windows:** use `python` or `py` instead of `python3`.

---

## Page flow

```
/                           Dashboard — list of saved projects (create/delete)
/projects/new               Enter product details (type, power, voltage, radio, etc.)
POST /projects              Save project → redirect to requirements page
/projects/{id}              Requirements: applicable directives, standards & tests
                              ✓ Check off tests as passed
                              → Click a test name to open its detail page
/projects/{id}/edit         Edit product details → re-assess
/projects/{id}/tests/{std}/{test}   Single test: status, lab, date, results, notes,
                                     file uploads (attach test reports / evidence)
```

---

## Standards knowledge base

### What's included

| Source | Count | Description |
|--------|-------|-------------|
| Curated core | 18 | LVD/EMC/RED standards with full test lists (EN IEC 62368-1, 60335-1, 60598-1, 62841-1, 55032, 55035, 55014-1/-2, 61000-3-2/-3, 61000-6-1/-6-3, EN 301 489-1, 300 328, 301 893, 300 220, 62479, etc.) |
| Curated Part 2 | 54 | EN 60335-2-xx, EN 60598-2-xx, EN 62841-2-xx, EN 301 489-xx — inherit Part 1 test lists |
| Imported (sample) | 30 | Loaded via the importer from `imports/sample_standards.csv` |

Part 2 standards use **inheritance**: EN 60335-2-9 (toasters) automatically reuses all 15
tests from EN IEC 60335-1. Selecting a "specific product" (e.g. toaster, kettle, drill) in
the form activates exactly the right Part 2 standard.

### Importing the official harmonised/designated standards list

```bash
# Import from a CSV (sample format: imports/sample_standards.csv)
python3 -m app.importer imports/sample_standards.csv --source sample_OJ --name "Sample Part 2s"

# Import from JSON
python3 -m app.importer my_standards.json --source OJ_EU --name "LVD OJ 2026-06"
```

**CSV columns** (case-insensitive, order-independent):
```
standard_id, directive, title, full_title, scope, inherits_from
```

**JSON format:**
```json
{"standards": [
  {"standard_id": "EN 60335-2-6", "directive": "LVD", "title": "EN 60335-2-6",
   "full_title": "Cooking ranges", "scope": "Household electric cooking ranges",
   "inherits_from": "EN_IEC_60335_1"}
]}
```

Each import is **idempotent** (re-running updates existing rows) and tagged with its
source for traceability. A revision log entry records every import.

> **Where to get the official lists:** the EU Official Journal publishes harmonised
> standards under each directive, and GOV.UK publishes UKCA designated standards.
> Download as CSV/Excel, format to the columns above, and import.

---

## Database schema

```
users                id, email, password_hash, plan (free|paid), is_admin
projects             id, owner_id→users, name, product_json, created_at, updated_at
test_records         id, project_id→projects, directive_id, standard_id, test_id,
                      status, lab, test_date, results_summary, notes
test_attachments     id, test_record_id→test_records, filename, stored_path,
                      content_type, size_bytes
standards            id, directive, title, full_title, scope, applies_under (JSON),
                      inherits_from, source, notes
standard_tests       id, standard_id→standards, test_id, name, description,
                      applies_under (JSON), notes
standard_revisions   id, name, source, imported_at, count, notes
```

SQLite by default (`compliance.db`). To switch to MySQL or Postgres, change one line
in `app/database.py`:
```python
SQLALCHEMY_URL = "mysql+pymysql://user:pass@localhost/compliance"
SQLALCHEMY_URL = "postgresql+psycopg://user:pass@localhost/compliance"
```

---

## Auth & payments (architected, off by default)

Two environment variables control entitlement gating — no code changes needed:

```bash
REQUIRE_AUTH=1     # Every page requires a logged-in user (login UI TBD)
REQUIRE_PAYMENT=1  # The requirements page requires a paid plan
```

When off (default), all projects belong to a sentinel "guest" user and everything is open.
When `REQUIRE_AUTH=1`, `get_current_user()` in `app/main.py` is where a real session check
goes. The `require_paid` dependency already guards the results page with a 402 response.

To wire real auth later: add a `/login` route + session middleware (itsdangerous is in
requirements), store a password hash in `users.password_hash`, and set the user in
`get_current_user`. The rest of the app already uses `Depends(get_current_user)`.

---

## REST API

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/health` | Status + standards/tests counts |
| `POST` | `/api/assess` | Assess a product (JSON body) → full report |

---

## Architecture

```
compliance-app/
├── app/
│   ├── main.py          FastAPI app: pages + API routes
│   ├── engine.py        Rules engine (pure logic: evaluate conditions → report)
│   ├── models.py        Pydantic models (ProductInput, report)
│   ├── dbmodels.py      SQLAlchemy ORM (users, projects, test_records, standards)
│   ├── database.py      DB engine + session (SQLite → MySQL/Postgres switch)
│   ├── config.py        Settings (auth/payment toggles, paths)
│   ├── loaders.py       Load directives/schema from JSON, standards from DB
│   ├── seeds.py         Seed curated core + Part 2 families into the DB
│   ├── importer.py      Import official standards lists (CSV/JSON)
│   ├── data/            Curated JSON (directives, standards, product schema)
│   ├── templates/       Jinja2 templates (base, dashboard, form, detail, test_detail)
│   └── static/          CSS
├── imports/             Sample CSV for the importer
├── uploads/             Uploaded test report files (gitignored)
├── e2e_test.py          End-to-end HTTP test script
├── requirements.txt
└── README.md
```

---

## Disclaimer

Indicative tool only — not a substitute for professional conformity assessment. Always
verify standard numbers and limits against the current Official Journal / GOV.UK
designated-standards lists. Standards change between editions.
