"""Data loaders.

Directives and the product schema are stable config -> read from JSON.
Standards are the frequently-updated knowledge base -> read from the database
(populated by ``seeds.py`` from the curated core, and by ``importer.py`` from
official lists).

The standards loaded here are returned in the SAME nested structure the rules
engine expects (mirroring the old standards.json shape), so the engine logic
does not need to change.
"""

import json
from pathlib import Path

from sqlalchemy.orm import Session

from . import dbmodels

DATA_DIR = Path(__file__).resolve().parent / "data"


def _loads_or_none(raw: str):
    """Parse a JSON condition string; return None when empty/unset."""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


def load_directives() -> dict:
    return json.loads((DATA_DIR / "directives.json").read_text(encoding="utf-8"))


def load_schema() -> dict:
    return json.loads((DATA_DIR / "product_schema.json").read_text(encoding="utf-8"))


def get_part2_options(db: Session) -> list[dict]:
    """Return Part 2 standards grouped by their parent (Part 1) standard.

    Each group is tagged with ``product_types`` (which product-type selections
    make it relevant) and ``is_radio`` (shown only when wireless is selected).
    This lets the form's JavaScript show only the relevant Part 2 options for
    the chosen product type.
    """
    # Map each Part 1 parent standard to the product types it covers.
    PARENT_PRODUCT_TYPES = {
        "EN_IEC_60335_1": ["household_appliance"],
        "EN_60598_1": ["lighting_equipment"],
        "EN_62841_1": ["power_tool"],
        "EN_IEC_62368_1": ["it_equipment", "av_equipment", "communication_equipment", "wearable_portable"],
        "EN_61010_1": ["industrial_equipment", "other"],
        "EN_61558_1": ["other"],
        "EN_60947_1": ["industrial_equipment", "other"],
        "EN_61439_1": ["industrial_equipment"],
        "EN_61347_1": ["lighting_equipment"],
        "EN_ISO_12100": ["industrial_equipment"],
        "EN_301_489_1": [],
    }
    # Radio parents (Part 2 shown only when a wireless tech is checked).
    RADIO_PARENTS = {"EN_301_489_1"}

    part2 = (
        db.query(dbmodels.Standard)
        .filter(dbmodels.Standard.inherits_from.isnot(None))
        .order_by(dbmodels.Standard.inherits_from, dbmodels.Standard.title)
        .all()
    )
    parent_ids = sorted({s.inherits_from for s in part2})
    parents = {p.id: p for p in db.query(dbmodels.Standard).filter(dbmodels.Standard.id.in_(parent_ids)).all()}

    groups: dict[str, dict] = {}
    for s in part2:
        key = s.inherits_from
        if key not in groups:
            parent = parents.get(key)
            groups[key] = {
                "parent_id": key,
                "parent_title": parent.title if parent else key,
                "directive": parent.directive if parent else s.directive,
                "product_types": PARENT_PRODUCT_TYPES.get(key, []),
                "is_radio": key in RADIO_PARENTS,
                "options": [],
            }
        groups[key]["options"].append({
            "id": s.id,
            "title": s.title,
            "scope": s.scope or "",
            "source": s.source,
        })
    return list(groups.values())


def load_standards(db: Session) -> dict:
    """Load all standards (with their tests) from the DB into engine-ready form."""
    standards = db.query(dbmodels.Standard).order_by(dbmodels.Standard.directive, dbmodels.Standard.title).all()
    out = []
    for s in standards:
        tests = (
            db.query(dbmodels.StandardTest)
            .filter_by(standard_id=s.id)
            .order_by(dbmodels.StandardTest.id)
            .all()
        )
        out.append({
            "id": s.id,
            "primary_directive": s.directive,
            "title": s.title,
            "full_title": s.full_title,
            "scope": s.scope,
            "applies_under": _loads_or_none(s.applies_under),
            "ref_tests": s.inherits_from,
            "red_article": s.red_article,
            "source": s.source,
            "tests": [
                {
                    "id": t.test_id,
                    "name": t.name,
                    "description": t.description,
                    "procedure": t.procedure or "",
                    "equipment": _loads_or_none(t.equipment) or [],
                    "pass_criteria": t.pass_criteria or "",
                    "applies_under": _loads_or_none(t.applies_under),
                    "notes": t.notes,
                }
                for t in tests
            ],
        })
    return {"version": "db", "standards": out}
