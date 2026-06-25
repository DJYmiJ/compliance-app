# Official Standards Lists — How to load the authoritative source

The EU and UK governments publish the authoritative lists of harmonised (EU) /
designated (UKCA) standards that give a **presumption of conformity**. These
lists change frequently (several times per year). This document explains where
to get them and how to import them.

> ⚠️ **Why this matters**: The exact edition number of a standard on your
> Declaration of Conformity must match a standard that currently gives
> presumption of conformity in the Official Journal. A withdrawn standard can
> invalidate your DoC. Always verify against the live source.

---

## EU Harmonised Standards (CE marking)

### LVD (Directive 2014/35/EU)

**Base decision**: Commission Implementing Decision (EU) 2023/2723 of 6 Dec 2023
**Amendments**: 2024/1198, 2024/2764, 2025/1457, 2025/1488 (latest: 22 Jul 2025)

**Source**: https://single-market-economy.ec.europa.eu/single-market/goods/european-standards/harmonised-standards/low-voltage-lvd_en

**To get the full list**:
1. Download the consolidated HTML text from EUR-Lex:
   https://eur-lex.europa.eu/eli/dec_impl/2023/2723/oj
   (Click "HTML English" under the Languages section)
2. Save the page as `imports/lvd_oj.html`
3. Parse and import:
   ```bash
   python3 -m app.parse_oj imports/lvd_oj.html --source OJ_EU --name "LVD OJ 2025-07"
   # Windows: py -m app.parse_oj imports/lvd_oj.html --source OJ_EU --name "LVD OJ 2025-07"
   ```

### EMC, RED, RoHS, Machinery, etc.

**Source** (choose the directive): https://single-market-economy.ec.europa.eu/single-market/goods/european-standards/harmonised-standards_en

Same process: download the implementing decision HTML and parse it.

---

## UK Designated Standards (UKCA marking)

**Source**: https://www.gov.uk/government/publications/designated-standards

GOV.UK publishes designated standards as **Excel (.xlsx) files** per regulation.
These are the UKCA equivalents of the EU harmonised lists.

**To import**:
1. Download the relevant Excel file (e.g. "Electrical Equipment (Safety) Regulations 2016")
2. Save it to `imports/`
3. Convert to CSV (Excel → Save As CSV), ensuring columns: `standard_id`, `directive`, `title`, `scope`
4. Import:
   ```bash
   python3 -m app.importer imports/ukca_electrical.csv --source UKCA --name "UKCA LVD 2025"
   ```

---

## Import formats

### CSV (for UKCA / manual lists)
```
standard_id,directive,title,full_title,scope,inherits_from
EN 60335-2-9,LVD,EN 60335-2-9,Grills and toasters,Portable cooking appliances,EN_60335_1
```

### HTML (for EUR-Lex EU lists)
Use `app.parse_oj.py` — it extracts standards from the EUR-Lex annex format
and detects Part 1/Part 2 relationships automatically.

### JSON
```json
{"standards": [
  {"standard_id": "EN 60335-2-9", "directive": "LVD", "title": "EN 60335-2-9",
   "inherits_from": "EN_60335_1"}
]}
```

---

## After importing

1. The imported standards appear tagged with their source (`OJ_EU`, `UKCA`, etc.)
2. Re-seed to refresh curated test enrichment:
   ```bash
   python3 -m app.seeds
   ```
3. Imported Part 2 standards inherit tests from their Part 1 parent (if it
   exists in the database).

---

## What's already curated vs. what needs importing

The tool ships with **~250 curated standards** covering the major families:
- LVD: EN 62368-1, 60335-1, 60598-1, 62841-1, 61010-1, 61558-1, 60947-1, 61439-1, 61347-1 + their Part 2s
- EMC: EN 55032, 55035, 55014-1/-2, 61000-3-2/-3, 61000-6-1/-6-3
- RED: EN 301 489-1, 300 328, 301 893, 300 220, 62479 + parts
- Machinery: EN ISO 12100, EN 60204-1 + Type B/C families
- RoHS, WEEE, GPSR

The full OJ lists contain **600-700+ standards** with many niche Part 2s.
The import pipeline lets you load those on demand for comprehensive coverage.
