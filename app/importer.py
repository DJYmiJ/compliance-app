"""Import official harmonised / designated standards lists into the database.

Usage:

    python3 -m app.importer path/to/standards.csv --source OJ_EU --name "LVD OJ 2026-06"
    py -m app.importer imports/ukca_designated.csv --source UKCA --name "UKCA designated 2026-06"

Accepts CSV or JSON.

CSV columns (header row expected; case-insensitive; order-independent):
    standard_id   - e.g. EN 60335-2-9   (REQUIRED)
    directive     - LVD | EMC | RED | ... (REQUIRED)
    title         - e.g. EN 60335-2-9
    full_title    - full descriptive title (optional)
    scope         - scope text (optional)
    inherits_from - standard id whose tests to reuse, e.g. EN_IEC_60335_1 (optional)

JSON: a single object {"standards":[ {same keys}, ... ]} or a bare array.

Imported standards are tagged with the given --source so they are
distinguishable from the curated core. Re-importing updates existing rows
(upsert by standard_id). A StandardRevision log entry records the import.
"""

import argparse
import csv
import datetime
import json
import sys
from pathlib import Path

from .database import SessionLocal, init_db
from . import dbmodels, seeds


def _norm(s: str) -> str:
    return (s or "").strip()


def _read_csv(path: Path) -> list[dict]:
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        header_map = {(_norm(h) or "").lower(): _norm(h) for h in (reader.fieldnames or [])}
        for row in reader:
            item = {}
            for key, raw_col in header_map.items():
                item[key] = _norm(row.get(raw_col, ""))
            rows.append(item)
    return rows


def _read_json(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "standards" in data:
        data = data["standards"]
    return data


def load_rows(path: Path) -> list[dict]:
    if path.suffix.lower() == ".json":
        rows = _read_json(path)
    else:
        rows = _read_csv(path)
    out = []
    for r in rows:
        sid = _norm(str(r.get("standard_id", "")))
        directive = _norm(str(r.get("directive", "")))
        if not sid or not directive:
            continue  # skip malformed
        out.append({
            "id": sid,
            "directive": directive.upper(),
            "title": _norm(str(r.get("title", ""))) or sid,
            "full_title": _norm(str(r.get("full_title", ""))),
            "scope": _norm(str(r.get("scope", ""))),
            "inherits_from": _norm(str(r.get("inherits_from", ""))) or None,
        })
    return out


def import_rows(rows: list[dict], source: str, name: str, db) -> int:
    count = 0
    for r in rows:
        # Imported Part 2 standards are selectable via specific_product == own ID,
        # but do NOT auto-apply (preventing every Part 2 from showing for every product).
        if r["inherits_from"]:
            applies = {"field": "specific_product", "op": "eq", "value": r["id"]}
        else:
            applies = None
        seeds._upsert_standard(
            db,
            sid=r["id"],
            directive=r["directive"],
            title=r["title"],
            full_title=r["full_title"],
            scope=r["scope"],
            applies_under=applies,
            inherits_from=r["inherits_from"],
            source=source,
            notes="Imported from official list. Verify against source.",
        )
        count += 1

    db.add(dbmodels.StandardRevision(
        name=name,
        source=source,
        count=count,
        notes=f"Imported {count} standards from file.",
    ))
    db.commit()
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description="Import a standards list into the DB.")
    parser.add_argument("file", help="Path to CSV or JSON file")
    parser.add_argument("--source", default="imported", help="Tag for source, e.g. OJ_EU or UKCA")
    parser.add_argument("--name", default=None, help="Name for this import (revision log)")
    args = parser.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        print(f"ERROR: file not found: {path}", file=sys.stderr)
        sys.exit(1)

    init_db()
    rows = load_rows(path)
    if not rows:
        print("No valid rows found (need standard_id + directive columns).")
        sys.exit(1)

    name = args.name or f"{args.source} import {datetime.date.today()}"
    db = SessionLocal()
    try:
        n = import_rows(rows, args.source, name, db)
        print(f"Imported {n} standards from {path.name} (source={args.source}).")
    finally:
        db.close()


if __name__ == "__main__":
    main()
