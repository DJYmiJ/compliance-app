"""Seed the standards knowledge base into the database.

Run after setting up the DB:

    python3 -m app.seeds          # Linux/macOS
    py -m app.seeds                # Windows

This is IDEMPOTENT: running it again upserts (updates existing rows, adds new).
It does two things:

  1. Loads the curated CORE standards + tests from ``app/data/standards.json``
     (the human-maintained set: LVD/EMC/RED product and generic standards).
  2. Loads a broad set of ``curated_part2`` family standards (EN 60335-2-xx,
     EN 60598-2-xx, EN 62841-2-xx, EN 301 489-xx parts, ...). Each Part 2
     standard ``inherits_from`` its Part 1, so the engine reuses Part 1's test
     list and notes the product-specific scope.

Accuracy note: Part 2 standard numbers and scopes below are curated from
general knowledge for guidance. They MUST be confirmed against the current
Official Journal / GOV.UK designated-standards lists before reliance -- which
is exactly what ``importer.py`` does for the authoritative list.
"""

import json
from pathlib import Path

from .database import SessionLocal, init_db
from . import dbmodels

DATA_DIR = Path(__file__).resolve().parent / "data"


# --------------------------------------------------------------------------- #
# Part 2 families.  Each entry: {id, directive, title, scope, inherits_from}
# --------------------------------------------------------------------------- #
PART2_FAMILIES = [
    # ---- EN 60335-2-xx : Household appliances (inherit EN IEC 60335-1) ----
    {"id": "EN_60335_2_2", "directive": "LVD", "title": "EN 60335-2-2", "inherits_from": "EN_IEC_60335_1",
     "scope": "Vacuum cleaners and water-suction cleaning appliances."},
    {"id": "EN_60335_2_3", "directive": "LVD", "title": "EN 60335-2-3", "inherits_from": "EN_IEC_60335_1",
     "scope": "Electric irons (flat irons)."},
    {"id": "EN_60335_2_7", "directive": "LVD", "title": "EN 60335-2-7", "inherits_from": "EN_IEC_60335_1",
     "scope": "Washing machines and spin extractors."},
    {"id": "EN_60335_2_9", "directive": "LVD", "title": "EN 60335-2-9", "inherits_from": "EN_IEC_60335_1",
     "scope": "Grills, toasters and similar portable cooking appliances (temperature limits, heating elements)."},
    {"id": "EN_60335_2_11", "directive": "LVD", "title": "EN 60335-2-11", "inherits_from": "EN_IEC_60335_1",
     "scope": "Tumble dryers."},
    {"id": "EN_60335_2_13", "directive": "LVD", "title": "EN 60335-2-13", "inherits_from": "EN_IEC_60335_1",
     "scope": "Deep fat fryers, frying pans and similar appliances."},
    {"id": "EN_60335_2_14", "directive": "LVD", "title": "EN 60335-2-14", "inherits_from": "EN_IEC_60335_1",
     "scope": "Kitchen machines (blenders, mixers, food processors)."},
    {"id": "EN_60335_2_15", "directive": "LVD", "title": "EN 60335-2-15", "inherits_from": "EN_IEC_60335_1",
     "scope": "Heating liquids (kettles, coffee makers, egg boilers)."},
    {"id": "EN_60335_2_23", "directive": "LVD", "title": "EN 60335-2-23", "inherits_from": "EN_IEC_60335_1",
     "scope": "Skin or hair care appliances (hair dryers, straighteners)."},
    {"id": "EN_60335_2_24", "directive": "LVD", "title": "EN 60335-2-24", "inherits_from": "EN_IEC_60335_1",
     "scope": "Refrigerating appliances, ice-cream appliances and ice-makers."},
    {"id": "EN_60335_2_25", "directive": "LVD", "title": "EN 60335-2-25", "inherits_from": "EN_IEC_60335_1",
     "scope": "Microwave ovens (including 50 Hz microwave leakage testing)."},
    {"id": "EN_60335_2_29", "directive": "LVD", "title": "EN 60335-2-29", "inherits_from": "EN_IEC_60335_1",
     "scope": "Battery chargers."},
    {"id": "EN_60335_2_30", "directive": "LVD", "title": "EN 60335-2-30", "inherits_from": "EN_IEC_60335_1",
     "scope": "Room heaters."},
    {"id": "EN_60335_2_32", "directive": "LVD", "title": "EN 60335-2-32", "inherits_from": "EN_IEC_60335_1",
     "scope": "Massage appliances."},
    {"id": "EN_60335_2_34", "directive": "LVD", "title": "EN 60335-2-34", "inherits_from": "EN_IEC_60335_1",
     "scope": "Motor-compressors."},
    {"id": "EN_60335_2_35", "directive": "LVD", "title": "EN 60335-2-35", "inherits_from": "EN_IEC_60335_1",
     "scope": "Instantaneous water heaters."},
    {"id": "EN_60335_2_40", "directive": "LVD", "title": "EN 60335-2-40", "inherits_from": "EN_IEC_60335_1",
     "scope": "Electrical heat pumps, air-conditioners and dehumidifiers (includes A2L flammable refrigerant considerations)."},
    {"id": "EN_60335_2_43", "directive": "LVD", "title": "EN 60335-2-43", "inherits_from": "EN_IEC_60335_1",
     "scope": "Clothes dryers and towel rails for household and commercial use."},
    {"id": "EN_60335_2_52", "directive": "LVD", "title": "EN 60335-2-52", "inherits_from": "EN_IEC_60335_1",
     "scope": "Oral hygiene appliances."},
    {"id": "EN_60335_2_65", "directive": "LVD", "title": "EN 60335-2-65", "inherits_from": "EN_IEC_60335_1",
     "scope": "Air-cleaning appliances."},
    {"id": "EN_60335_2_80", "directive": "LVD", "title": "EN 60335-2-80", "inherits_from": "EN_IEC_60335_1",
     "scope": "Fans."},
    {"id": "EN_60335_2_89", "directive": "LVD", "title": "EN 60335-2-89", "inherits_from": "EN_IEC_60335_1",
     "scope": "Hand-held tools for gardening (hedge trimmers, grass trimmers)."},
    {"id": "EN_60335_2_98", "directive": "LVD", "title": "EN 60335-2-98", "inherits_from": "EN_IEC_60335_1",
     "scope": "Humidifiers."},

    # ---- EN 60598-2-xx : Luminaires (inherit EN IEC 60598-1) ----
    {"id": "EN_60598_2_1", "directive": "LVD", "title": "EN 60598-2-1", "inherits_from": "EN_60598_1",
     "scope": "Fixed general purpose luminaires."},
    {"id": "EN_60598_2_2", "directive": "LVD", "title": "EN 60598-2-2", "inherits_from": "EN_60598_1",
     "scope": "Recessed luminaires (thermal interface with mounting surface)."},
    {"id": "EN_60598_2_3", "directive": "LVD", "title": "EN 60598-2-3", "inherits_from": "EN_60598_1",
     "scope": "Luminaires for road and street lighting."},
    {"id": "EN_60598_2_4", "directive": "LVD", "title": "EN 60598-2-4", "inherits_from": "EN_60598_1",
     "scope": "Portable general purpose luminaires."},
    {"id": "EN_60598_2_5", "directive": "LVD", "title": "EN 60598-2-5", "inherits_from": "EN_60598_1",
     "scope": "Floodlights."},
    {"id": "EN_60598_2_7", "directive": "LVD", "title": "EN 60598-2-7", "inherits_from": "EN_60598_1",
     "scope": "Portable luminaires for garden use."},
    {"id": "EN_60598_2_8", "directive": "LVD", "title": "EN 60598-2-8", "inherits_from": "EN_60598_1",
     "scope": "Handlamps."},
    {"id": "EN_60598_2_10", "directive": "LVD", "title": "EN 60598-2-10", "inherits_from": "EN_60598_1",
     "scope": "Portable child-appealing luminaires."},
    {"id": "EN_60598_2_17", "directive": "LVD", "title": "EN 60598-2-17", "inherits_from": "EN_60598_1",
     "scope": "Luminaires for stage lighting, television and film studios (indoor/outdoor)."},
    {"id": "EN_60598_2_20", "directive": "LVD", "title": "EN 60598-2-20", "inherits_from": "EN_60598_1",
     "scope": "Lighting chains."},
    {"id": "EN_60598_2_22", "directive": "LVD", "title": "EN 60598-2-22", "inherits_from": "EN_60598_1",
     "scope": "Emergency luminaires."},
    {"id": "EN_60598_2_24", "directive": "LVD", "title": "EN 60598-2-24", "inherits_from": "EN_60598_1",
     "scope": "Luminaires with limited surface temperatures."},

    # ---- EN 62841-2-xx : Hand-held / portable power tools (inherit EN IEC 62841-1) ----
    {"id": "EN_62841_2_1", "directive": "LVD", "title": "EN IEC 62841-2-1", "inherits_from": "EN_62841_1",
     "scope": "Hand-held tools (drills, impact drills, rotary hammers)."},
    {"id": "EN_62841_2_2", "directive": "LVD", "title": "EN IEC 62841-2-2", "inherits_from": "EN_62841_1",
     "scope": "Hand-held screwdrivers and impact wrenches."},
    {"id": "EN_62841_2_3", "directive": "LVD", "title": "EN IEC 62841-2-3", "inherits_from": "EN_62841_1",
     "scope": "Hand-held grinders, disc-type sanders and polishers."},
    {"id": "EN_62841_2_4", "directive": "LVD", "title": "EN IEC 62841-2-4", "inherits_from": "EN_62841_1",
     "scope": "Hand-held sanders (other than disc type) and polishers."},
    {"id": "EN_62841_2_5", "directive": "LVD", "title": "EN IEC 62841-2-5", "inherits_from": "EN_62841_1",
     "scope": "Hand-held circular saws."},
    {"id": "EN_62841_2_8", "directive": "LVD", "title": "EN IEC 62841-2-8", "inherits_from": "EN_62841_1",
     "scope": "Hand-held shears and nibblers."},
    {"id": "EN_62841_2_11", "directive": "LVD", "title": "EN IEC 62841-2-11", "inherits_from": "EN_62841_1",
     "scope": "Hand-held mixers."},
    {"id": "EN_62841_2_13", "directive": "LVD", "title": "EN IEC 62841-2-13", "inherits_from": "EN_62841_1",
     "scope": "Transportable chain saws."},
    {"id": "EN_62841_2_15", "directive": "LVD", "title": "EN IEC 62841-2-15", "inherits_from": "EN_62841_1",
     "scope": "Hand-held hedge trimmers."},
    {"id": "EN_62841_2_21", "directive": "LVD", "title": "EN IEC 62841-2-21", "inherits_from": "EN_62841_1",
     "scope": "Hand-held and transportable planers."},
    {"id": "EN_62841_2_23", "directive": "LVD", "title": "EN IEC 62841-2-23", "inherits_from": "EN_62841_1",
     "scope": "Hand-held and transportable grinders (small grinding machines)."},

    # ---- EN 301 489-xx : RED EMC parts (inherit EN 301 489-1) ----
    {"id": "EN_301_489_3", "directive": "RED", "title": "EN 301 489-3", "inherits_from": "EN_301_489_1",
     "scope": "SRD operating in 9 kHz - 246 MHz (Part 1 + specific conditions)."},
    {"id": "EN_301_489_17", "directive": "RED", "title": "EN 301 489-17", "inherits_from": "EN_301_489_1",
     "scope": "Broadband data transmission equipment (2.4 GHz & 5 GHz Wi-Fi, Bluetooth) - pairs with EN 300 328 / EN 301 893."},
    {"id": "EN_301_489_19", "directive": "RED", "title": "EN 301 489-19", "inherits_from": "EN_301_489_1",
     "scope": "Receive-only radio equipment (e.g. satellite TV/sound)."},
    {"id": "EN_301_489_33", "directive": "RED", "title": "EN 301 489-33", "inherits_from": "EN_301_489_1",
     "scope": "Short Range Devices operating in UWB."},
    {"id": "EN_301_489_52", "directive": "RED", "title": "EN 301 489-52", "inherits_from": "EN_301_489_1",
     "scope": "Cellular IMT equipment (3G/4G LTE) - pairs with EN 301 908 series."},

    # ---- Additional RED spectrum standards (placeholder, loaded with own minimal tests later) ----
    {"id": "EN_302_567", "directive": "RED", "title": "EN 302 567", "inherits_from": None,
     "scope": "6 GHz wideband transmission systems (Wi-Fi 6E, 5945-6425 MHz) - spectrum Art. 3.1c."},
    {"id": "EN_303_413", "directive": "RED", "title": "EN 303 413", "inherits_from": None,
     "scope": "Satellite Earth Stations and Systems - GNSS (GPS/Galileo/GLONASS) receive equipment."},
    {"id": "EN_300_330", "directive": "RED", "title": "EN 300 330", "inherits_from": None,
     "scope": "SRD operating in 9 kHz - 25 MHz (inductive loop, 13.56 MHz NFC, RFID)."},
]


def _upsert_standard(db, *, sid, directive, title, full_title="", scope="", applies_under=None,
                     inherits_from=None, source="curated", notes="", red_article=None):
    s = db.get(dbmodels.Standard, sid)
    if s is None:
        s = dbmodels.Standard(id=sid)
        db.add(s)
    s.directive = directive
    s.title = title
    s.full_title = full_title
    s.scope = scope
    s.applies_under = json.dumps(applies_under) if applies_under is not None else ""
    s.inherits_from = inherits_from
    s.source = source
    s.notes = notes
    s.red_article = red_article


def _upsert_test(db, *, standard_id, test_id, name, description="", procedure="",
                 equipment=None, pass_criteria="", applies_under=None, notes=""):
    existing = db.query(dbmodels.StandardTest).filter_by(standard_id=standard_id, test_id=test_id).first()
    if existing is None:
        existing = dbmodels.StandardTest(standard_id=standard_id, test_id=test_id)
        db.add(existing)
    existing.name = name
    existing.description = description
    existing.procedure = procedure
    existing.equipment = json.dumps(equipment) if equipment else ""
    existing.pass_criteria = pass_criteria
    existing.applies_under = json.dumps(applies_under) if applies_under is not None else ""
    existing.notes = notes


def _load_enrichment() -> dict:
    """Load test enrichment data (procedure, equipment, pass_criteria) keyed by test_id."""
    path = DATA_DIR / "test_details.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def seed_core(db):
    """Load the curated core standards + tests from standards.json.

    Test procedure, equipment and pass criteria are merged from
    ``test_details.json`` (keyed by test_id) so the same enrichment applies to
    Part 1 and any inheriting Part 2 standards.
    """
    core = json.loads((DATA_DIR / "standards.json").read_text(encoding="utf-8"))
    enrichment = _load_enrichment()

    for s in core["standards"]:
        applies = s.get("applies_under")
        _upsert_standard(
            db,
            sid=s["id"],
            directive=s["primary_directive"],
            title=s["title"],
            full_title=s.get("full_title", ""),
            scope=s.get("scope", ""),
            applies_under=applies,
            inherits_from=s.get("ref_tests"),
            source="curated",
            notes="",
        )
        for t in s.get("tests", []):
            tid = t["id"]
            enrich = enrichment.get(tid, {})
            _upsert_test(
                db,
                standard_id=s["id"],
                test_id=tid,
                name=t.get("name", ""),
                description=t.get("description", ""),
                procedure=enrich.get("procedure", ""),
                equipment=enrich.get("equipment", []),
                pass_criteria=enrich.get("pass_criteria", ""),
                applies_under=t.get("applies_under"),
                notes=t.get("notes", ""),
            )


# Map Part 2 standard id -> a "specific_product" subtype id, so that picking
# that product in the form lights up exactly the right Part 2 standard.
# Part 2 standards NOT in this map are kept in the DB as candidates but do not
# auto-apply (their condition references a value the form never sets).
SUBTYPE_MAP = {
    # household appliances
    "EN_60335_2_2": "vacuum_cleaner",
    "EN_60335_2_7": "washing_machine",
    "EN_60335_2_9": "toaster",
    "EN_60335_2_13": "deep_fryer",
    "EN_60335_2_14": "kitchen_machine",
    "EN_60335_2_15": "kettle",
    "EN_60335_2_23": "hair_dryer",
    "EN_60335_2_24": "fridge",
    "EN_60335_2_25": "microwave",
    "EN_60335_2_30": "room_heater",
    "EN_60335_2_80": "fan",
    # luminaires
    "EN_60598_2_20": "lighting_chain",
    "EN_60598_2_22": "emergency_luminaire",
    # power tools
    "EN_62841_2_1": "drill",
    "EN_62841_2_15": "hedge_trimmer_tool",
}


def seed_part2(db):
    """Load the Part 2 family standards (inherit their Part 1 test lists).

    Each Part 2 standard only applies when the user explicitly selects it
    via the `specific_product` dropdown (whose value is the standard's own ID).
    Those without a Part 1 parent to inherit from are skipped.
    """
    for fam in PART2_FAMILIES:
        if not fam.get("inherits_from"):
            continue  # skip standalone standards that can't inherit tests
        # A Part 2 standard applies ONLY when explicitly selected by ID.
        applies = {"field": "specific_product", "op": "eq", "value": fam["id"]}
        _upsert_standard(
            db,
            sid=fam["id"],
            directive=fam["directive"],
            title=fam["title"],
            full_title=fam.get("title"),
            scope=fam.get("scope", ""),
            applies_under=applies,
            inherits_from=fam.get("inherits_from"),
            source="curated_part2",
            notes="Part 2 standard: builds on Part 1. Confirm scope and any specific clauses against the current standard text.",
        )


def seed_lvd_expansion(db):
    """Seed additional LVD Part 1 families + their Part 2 standards.

    Confirmed harmonised under Directive 2014/35/EU. Complements the existing
    EN 62368-1, EN 60335-1, EN 60598-1, EN 62841-1 families. Verify current
    edition numbers against the OJ before reliance.
    """
    data = json.loads((DATA_DIR / "lvd_standards_expansion.json").read_text(encoding="utf-8"))
    enrichment = _load_enrichment()

    for std in data.get("part1_standards", []):
        sid = std["id"]
        # Each Part 1 family only applies when its own Part 2 is selected OR
        # (for switchgear/lab) the product type matches. This prevents all 5
        # families showing for every "other" product.
        if sid == "EN_61010_1":
            applies = {"any": [
                {"field": "specific_product", "op": "in", "value": [
                    "EN_61010_2_010","EN_61010_2_011","EN_61010_2_020","EN_61010_2_032",
                    "EN_61010_2_033","EN_61010_2_034","EN_61010_2_051","EN_61010_2_061",
                    "EN_61010_2_081","EN_61010_2_101","EN_61010_2_201"]},
                {"all": [{"field": "product_type", "op": "eq", "value": "industrial_equipment"},
                         {"field": "specific_product", "op": "eq", "value": ""}]}]}
        elif sid == "EN_61558_1":
            applies = {"any": [
                {"field": "specific_product", "op": "in", "value": [
                    "EN_61558_2_1","EN_61558_2_2","EN_61558_2_3","EN_61558_2_4","EN_61558_2_5",
                    "EN_61558_2_6","EN_61558_2_7","EN_61558_2_8","EN_61558_2_9",
                    "EN_61558_2_13","EN_61558_2_16"]}]}
        elif sid == "EN_60947_1":
            applies = {"any": [
                {"field": "specific_product", "op": "in", "value": [
                    "EN_60947_2","EN_60947_3","EN_60947_4_1","EN_60947_4_2",
                    "EN_60947_5_1","EN_60947_6_1","EN_60947_6_2"]}]}
        elif sid == "EN_61439_1":
            applies = {"any": [
                {"field": "specific_product", "op": "in", "value": [
                    "EN_61439_2","EN_61439_3","EN_61439_4","EN_61439_5"]}]}
        elif sid == "EN_61347_1":
            applies = {"any": [
                {"all": [{"field": "product_type", "op": "eq", "value": "lighting_equipment"},
                         {"field": "specific_product", "op": "eq", "value": ""}]}]}
        else:
            applies = None

        _upsert_standard(db,
            sid=sid, directive="LVD",
            title=std["title"], full_title=std.get("full_title", ""),
            scope=std.get("scope", ""),
            applies_under=applies,
            inherits_from=None, source="curated_lvd_expansion",
            notes="LVD harmonised standard family. Verify current edition against OJ Implementing Decision (EU) 2023/2723 as amended.")
        db.flush()

        for tid in ["60335_marking", "60335_live_access", "60335_power_input",
                     "60335_heating", "60335_leakage", "60335_moisture",
                     "60335_abnormal", "60335_mech_strength", "60335_earth",
                     "60335_clearance", "60335_heat_fire"]:
            existing = db.query(dbmodels.StandardTest).filter_by(
                standard_id="EN_IEC_60335_1", test_id=tid).first()
            if existing:
                e = enrichment.get(tid, {})
                _upsert_test(db, standard_id=sid, test_id=tid,
                    name=existing.name, description=existing.description,
                    procedure=e.get("procedure",""), equipment=e.get("equipment",[]),
                    pass_criteria=e.get("pass_criteria",""))

    for fam in data.get("part2_families", []):
        _upsert_standard(db,
            sid=fam["id"], directive="LVD",
            title=fam["title"], full_title=fam.get("title", fam["title"]),
            scope=fam.get("scope", ""),
            applies_under={"field": "specific_product", "op": "eq", "value": fam["id"]},
            inherits_from=fam["inherits_from"],
            source="curated_lvd_expansion",
            notes="LVD Part 2 standard. Inherits the Part 1 test set. Verify scope and current edition against the OJ.")


def seed_machinery_standards(db):
    """Seed Machinery Type B and Type C standards from machinery_standards.json.

    Type B (safety aspects): kept in the DB for reference but NOT auto-applied —
    they are design/reference standards, not standards you typically run discrete
    tests to. ``applies_under=None`` means the engine never includes them in an
    assessment (but they remain browsable via the API / Part 2 logic).

    Type C (machine-specific): inherit the EN ISO 12100 risk assessment test set,
    selected via specific_product dropdown.
    """
    data = json.loads((DATA_DIR / "machinery_standards.json").read_text(encoding="utf-8"))
    enrichment = _load_enrichment()
    type_b_tests = data.get("type_b_tests", {})
    type_b_map = data.get("type_b_test_map", {})

    # ---- Type B standards (reference only — not auto-applied) ----
    for std in data.get("type_b", []):
        _upsert_standard(db,
            sid=std["id"], directive="MACHINERY",
            title=std["title"], full_title=std["title"],
            scope=std.get("scope", ""),
            applies_under=None,  # reference only — does not appear in assessments
            inherits_from=None,
            source="curated_machinery_b",
            notes="Type B machinery standard (reference / design guidance). Not auto-applied — assess against Type A (EN ISO 12100) and the relevant Type C standard.")

        for test_key in type_b_map.get(std["id"], []):
            tdef = type_b_tests.get(test_key)
            if not tdef:
                continue
            e = enrichment.get(test_key, {})
            _upsert_test(db,
                standard_id=std["id"], test_id=test_key,
                name=tdef["name"], description=tdef.get("description", ""),
                procedure=e.get("procedure", ""), equipment=e.get("equipment", []),
                pass_criteria=e.get("pass_criteria", ""))

    # ---- Type C standards (machine-specific, inherit EN ISO 12100) ----
    for std in data.get("type_c", []):
        _upsert_standard(db,
            sid=std["id"], directive="MACHINERY",
            title=std["title"], full_title=std["title"],
            scope=std.get("scope", ""),
            applies_under={"field": "specific_product", "op": "eq", "value": std["id"]},
            inherits_from="EN_ISO_12100",
            source="curated_machinery_c",
            notes="Type C machinery standard (machine-specific). Reuses the EN ISO 12100 risk assessment test set. Verify current edition against the OJ Machinery list.")


def seed_new_directives(db):
    """Seed standards for RoHS, Machinery, WEEE, GPSR."""
    enrichment = _load_enrichment()

    # ---- RoHS: EN IEC 63000 ----
    _upsert_standard(db,
        sid="EN_IEC_63000", directive="ROHS", title="EN IEC 63000",
        full_title="Technical documentation for the assessment of EEE with respect to the restriction of hazardous substances",
        scope="Specifies the technical documentation that demonstrates compliance with RoHS substance restrictions. The principal harmonised standard for RoHS.",
        applies_under={"field": "is_electrical", "op": "eq", "value": True}, source="curated")
    for tid, name, desc, applies in [
        ("rohs_bom", "Bill of Materials (BOM) & supplier declarations",
         "Compile and review the full BOM with material declarations from all component suppliers (IPC-1752A or equivalent).", None),
        ("rohs_xrf", "XRF screening of homogeneous materials",
         "Non-destructive X-ray fluorescence screening of accessible components and materials for restricted substances.", None),
        ("rohs_chemical", "Chemical analysis (digestion + ICP-OES/MS)",
         "Destructive chemical analysis for lead, cadmium, mercury, hexavalent chromium, PBB, PBDE and the four phthalates.", None),
        ("rohs_doc", "Technical documentation & Declaration of Conformity",
         "Compile RoHS technical documentation and EU/UK DoC, including any exemption claims (Annex III/IV).", None),
    ]:
        e = enrichment.get(tid, {})
        _upsert_test(db, standard_id="EN_IEC_63000", test_id=tid, name=name, description=desc,
            procedure=e.get("procedure",""), equipment=e.get("equipment",[]),
            pass_criteria=e.get("pass_criteria",""), applies_under=applies)

    # ---- Machinery: EN ISO 12100 + EN 60204-1 ----
    _upsert_standard(db,
        sid="EN_ISO_12100", directive="MACHINERY", title="EN ISO 12100",
        full_title="Safety of machinery - General principles for design - Risk assessment and risk reduction",
        scope="The foundational machinery safety standard. Risk assessment and risk reduction methodology. Mandatory under the Machinery Regulation/Directive.",
        applies_under={"field": "has_moving_parts", "op": "eq", "value": True}, source="curated")
    for tid, name, desc in [
        ("mach_risk", "Risk assessment - hazard identification, estimation & evaluation",
         "Identify all hazards (mechanical, electrical, thermal, noise, vibration, radiation, ergonomic). Estimate/evaluate risk for each. Document risk reduction (3-step method: inherent design, safeguarding, information for use)."),
        ("mach_safeguarding", "Guards & protective devices assessment",
         "Verify guards, interlocks, light curtains and two-hand controls are correctly selected, positioned and effective."),
        ("mach_estop", "Emergency stop function test",
         "Verify emergency stop Category 0/1/2 operates correctly and brings the machine to a safe condition."),
        ("mach_control", "Safety-related control system assessment (SRP/SC)",
         "Assess the safety-related parts of the control system per EN ISO 13849-1. Verify required Performance Level (PLr) is achieved."),
        ("mach_noise", "Noise emission measurement",
         "Measure A-weighted sound pressure at the operator position and sound power level. Declare on the machine and in instructions."),
        ("mach_instructions", "Instructions for use & marking review",
         "Review instructions contain all safety information required by Annex I. Verify CE/UKCA marking, type/serial number, year of construction."),
    ]:
        e = enrichment.get(tid, {})
        _upsert_test(db, standard_id="EN_ISO_12100", test_id=tid, name=name, description=desc,
            procedure=e.get("procedure",""), equipment=e.get("equipment",[]),
            pass_criteria=e.get("pass_criteria",""))

    _upsert_standard(db,
        sid="EN_60204_1", directive="MACHINERY", title="EN 60204-1",
        full_title="Safety of machinery - Electrical equipment of machines - Part 1: General requirements",
        scope="Electrical/electronic equipment of machinery safety requirements. Harmonised under both Machinery and LVD.",
        applies_under={"field": "has_moving_parts", "op": "eq", "value": True}, source="curated")
    for tid, name, desc in [
        ("60204_supply", "Supply circuit & overcurrent protection",
         "Verify incoming supply circuit, disconnect device, overcurrent and short-circuit protection."),
        ("60204_earth", "Protective bonding circuit (earthing)",
         "Verify protective bonding circuit provides effective earthing of all exposed conductive parts. Measure continuity."),
        ("60204_emergency", "Emergency switching & supply disconnect",
         "Verify emergency switching functions and the supply disconnecting device (lockable, clearly identified)."),
        ("60204_enclosure", "Enclosure IP & mechanical protection",
         "Verify enclosure IP rating, protection against direct/indirect contact, and mechanical integrity."),
        ("60204_temp", "Temperature & insulation verification",
         "Verify insulation resistance and dielectric withstand of the electrical equipment."),
        ("60204_marking", "Marking, warning labels & documentation",
         "Verify markings, warning labels, and completeness of technical documentation per EN 60204-1."),
    ]:
        e = enrichment.get(tid, {})
        _upsert_test(db, standard_id="EN_60204_1", test_id=tid, name=name, description=desc,
            procedure=e.get("procedure",""), equipment=e.get("equipment",[]),
            pass_criteria=e.get("pass_criteria",""))

    # ---- WEEE: EN 50574 ----
    _upsert_standard(db,
        sid="EN_50574", directive="WEEE", title="EN 50574",
        full_title="Collection, logistics & treatment requirements for WEEE",
        scope="Requirements for collection, logistics and treatment of WEEE. Includes crossed-out wheeled bin marking.",
        applies_under={"field": "is_electrical", "op": "eq", "value": True}, source="curated")
    for tid, name, desc in [
        ("weee_marking", "WEEE marking verification (crossed-out wheeled bin)",
         "Verify the product bears the crossed-out wheeled bin symbol (EN 50419), correctly sized and permanently affixed."),
        ("weee_dismantling", "Design for dismantling & recyclability review",
         "Review product design for ease of dismantling, material separation, and removal of hazardous components per Annex VII."),
        ("weee_docs", "Producer registration & compliance documentation",
         "Verify producer registration with a WEEE compliance scheme, annual reporting, and consumer information provisions."),
    ]:
        e = enrichment.get(tid, {})
        _upsert_test(db, standard_id="EN_50574", test_id=tid, name=name, description=desc,
            procedure=e.get("procedure",""), equipment=e.get("equipment",[]),
            pass_criteria=e.get("pass_criteria",""))

    # ---- GPSR: General safety / risk assessment ----
    _upsert_standard(db,
        sid="GPSR_SAFETY", directive="GPSR", title="General product safety risk assessment (EN ISO 12100)",
        full_title="General product safety assessment under GPSR - risk assessment methodology",
        scope="Risk assessment for consumer products under GPSR. Primary safety mechanism when product is below LVD voltage and has no radio.",
        applies_under={"field": "is_consumer_product", "op": "eq", "value": True}, source="curated")
    for tid, name, desc, applies in [
        ("gpsr_risk", "General risk assessment - all foreseeable hazards",
         "Identify and assess all hazards under normal and reasonably foreseeable use: mechanical, thermal, chemical, electrical, fire, ergonomic. Document risk reduction.", None),
        ("gpsr_materials", "Chemical safety of materials & substances",
         "Verify materials and substances do not present a chemical hazard (REACH SVHC, phthalates, heavy metals in accessible parts).", None),
        ("gpsr_labelling", "Traceability, warnings & instructions review",
         "Verify traceability marking (batch/serial, manufacturer details), warnings and safe-use instructions in the market language.", None),
        ("gpsr_age", "Age/competency suitability assessment",
         "Where the product may be used by children, assess suitability and apply age grading / vulnerability warnings.",
         {"field": "intended_user", "op": "eq", "value": "consumer"}),
    ]:
        e = enrichment.get(tid, {})
        _upsert_test(db, standard_id="GPSR_SAFETY", test_id=tid, name=name, description=desc,
            procedure=e.get("procedure",""), equipment=e.get("equipment",[]),
            pass_criteria=e.get("pass_criteria",""), applies_under=applies)


def tag_red_articles(db):
    """Tag each RED standard with the RED essential requirement article it satisfies.

    RED Art. 3.1(a): Health & safety — electrical safety (EN 62368-1 applied
    without LVD voltage limits) + RF exposure (EN 62479/EN 50663/SAR).
    RED Art. 3.1(b): EMC — emissions + immunity (EN 301 489 series).
    RED Art. 3.1(c): Effective use of radio spectrum (EN 300 328, EN 301 893,
    EN 300 220, EN 300 330, etc.).
    """
    ARTICLE_MAP = {
        # Art 3.1(a) — safety + RF exposure
        "RED_SAFETY": "3.1(a)",
        "EN_62479": "3.1(a)",
        # Art 3.1(b) — EMC
        "EN_301_489_1": "3.1(b)",
        "EN_301_489_3": "3.1(b)",
        "EN_301_489_6": "3.1(b)",
        "EN_301_489_7": "3.1(b)",
        "EN_301_489_17": "3.1(b)",
        "EN_301_489_19": "3.1(b)",
        "EN_301_489_21": "3.1(b)",
        "EN_301_489_24": "3.1(b)",
        "EN_301_489_33": "3.1(b)",
        "EN_301_489_34": "3.1(b)",
        "EN_301_489_52": "3.1(b)",
        # Art 3.1(c) — spectrum
        "EN_300_328": "3.1(c)",
        "EN_301_893": "3.1(c)",
        "EN_300_220": "3.1(c)",
        "EN_300_330": "3.1(c)",
        "EN_302_567": "3.1(c)",
        "EN_303_413": "3.1(c)",
    }
    for sid, article in ARTICLE_MAP.items():
        s = db.get(dbmodels.Standard, sid)
        if s:
            s.red_article = article


def seed_new_directive_standards(db):
    """Seed compliance requirement checklists for Battery, PPWR, EcoDesign, Toys, ATEX, PPE."""
    enrichment = _load_enrichment()

    # ---- BATTERY REGULATION ----
    _upsert_standard(db,
        sid="BATTERY_REQ", directive="BATTERY", title="Battery Regulation Compliance Checklist",
        full_title="EU Batteries Regulation (2023/1542) - Compliance Requirements",
        scope="Compliance checklist for the EU Batteries Regulation. Requirements vary by battery type (portable, LMT, EV, industrial).",
        applies_under={"field": "has_battery", "op": "eq", "value": True},
        inherits_from=None, source="curated",
        notes="Battery type determines which articles apply. Check specific deadlines against the regulation text.")
    
    battery_tests = [
        ("bat_ce", "CE marking + EU Declaration of Conformity",
         "Affix CE marking to battery. Prepare EU DoC demonstrating conformity with Arts. 6-14."),
        ("bat_substances", "Substance restriction compliance (Hg, Cd, Pb)",
         "Mercury banned. Cadmium >0.002% and Lead >0.04% must be labelled with chemical symbols (Cd, Pb)."),
        ("bat_label_collection", "Separate collection symbol marking",
         "Crossed-out dustbin symbol covering min 3% of largest surface (max 5x5cm)."),
        ("bat_label_general", "General labelling (capacity, chemistry, manufacturer, date)",
         "Label with: manufacturer info, battery category, chemistry, manufacture date, weight, hazardous substances, critical raw materials. Capacity in mAh/Ah for rechargeable. MAD for non-rechargeable. From Aug 2026."),
        ("bat_label_nonrechargeable", "Non-rechargeable label + duration (if applicable)",
         "Non-rechargeable batteries must display minimum average duration and 'Do Not Charge' symbol (5mm min). From Aug 2026.",
         {"field": "battery_type", "op": "eq", "value": "portable"}),
        ("bat_qr_code", "QR code on battery",
         "QR code providing access to information (capacity, chemistry, collection, DoC). From Feb 2027."),
        ("bat_passport", "Digital Battery Passport (EV, LMT, Industrial >2kWh)",
         "Battery passport with: composition, carbon footprint, recycled content, performance data, supply chain, test reports. From Feb 2027.",
         {"any": [{"field": "battery_type", "op": "eq", "value": "ev"},
          {"field": "battery_type", "op": "eq", "value": "lmt"},
          {"field": "battery_type", "op": "eq", "value": "industrial"}]}),
        ("bat_removability", "Removability & replacability assessment",
         "Batteries in consumer products must be removable and replaceable by end-users with commonly available tools. From Feb 2027."),
        ("bat_due_diligence", "Supply chain due diligence policy",
         "Due diligence on cobalt, lithium, nickel, graphite supply chain. Risk assessment per OECD guidelines. Independent third-party audit. From Aug 2025.",
         {"any": [{"field": "battery_type", "op": "eq", "value": "ev"},
          {"field": "battery_type", "op": "eq", "value": "lmt"},
          {"field": "battery_type", "op": "eq", "value": "industrial"}]}),
        ("bat_carbon_footprint", "Carbon footprint declaration",
         "Declare carbon footprint per manufacturing plant. Performance classes (A-F) phased in. EV from Feb 2025, industrial from Feb 2026, LMT from Aug 2028.",
         {"any": [{"field": "battery_type", "op": "eq", "value": "ev"},
          {"field": "battery_type", "op": "eq", "value": "lmt"},
          {"field": "battery_type", "op": "eq", "value": "industrial"}]}),
        ("bat_recycled_content", "Recycled content documentation",
         "Document recycled content of cobalt (16%), lead (85%), lithium (6%), nickel (6%) by 2031. Verify against delegated act.",
         {"any": [{"field": "battery_type", "op": "eq", "value": "ev"},
          {"field": "battery_type", "op": "eq", "value": "lmt"},
          {"field": "battery_type", "op": "eq", "value": "industrial"},
          {"field": "battery_type", "op": "eq", "value": "sli"}]}),
        ("bat_collection_target", "Collection scheme + EPR registration",
         "Register with EPR scheme. Set up free take-back system. Collection targets: 63% portable by 2027, 73% by 2030."),
        ("bat_safety_test", "Safety test (stationary battery ESS)",
         "Safety parameters per Annex V for stationary battery energy storage systems.",
         {"field": "battery_type", "op": "eq", "value": "industrial"}),
    ]
    for item in battery_tests:
        if len(item) == 3:
            tid, name, desc = item
            applies = None
        else:
            tid, name, desc, applies = item
        e = enrichment.get(tid, {})
        _upsert_test(db, standard_id="BATTERY_REQ", test_id=tid, name=name, description=desc,
            procedure=e.get("procedure",""), equipment=e.get("equipment",[]),
            pass_criteria=e.get("pass_criteria",""), applies_under=applies)

    # ---- PPWR (PACKAGING) ----
    _upsert_standard(db,
        sid="PPWR_REQ", directive="PACKAGING", title="PPWR Compliance Checklist",
        full_title="Packaging and Packaging Waste Regulation (EU 2025/40) - Compliance Requirements",
        scope="Compliance checklist for packaging requirements. Applies from Aug 2026 with phased requirements to 2040.",
        applies_under={"field": "is_consumer_product", "op": "eq", "value": True},
        inherits_from=None, source="curated",
        notes="Requirements apply to ALL packaging placed on the EU market: primary, secondary, and transport.")
    
    ppwr_tests = [
        ("pk_heavy_metals", "Heavy metals test (Pb, Cd, Hg, Cr6+ <= 100mg/kg)",
         "Test packaging materials for lead, cadmium, mercury, hexavalent chromium. Combined total must not exceed 100 mg/kg (0.01% by weight). From Aug 2026."),
        ("pk_pfas", "PFAS restriction test (food-contact packaging)",
         "Test for PFAS in food-contact packaging: each PFAS < 25ppb, sum < 250ppb, total fluorine < 50ppm. From Aug 2026.",
         {"field": "packaging_material", "op": "eq", "value": "plastic"}),
        ("pk_doc", "EU Declaration of Conformity for packaging",
         "Prepare DoC and technical documentation demonstrating packaging compliance. From Aug 2026."),
        ("pk_epr", "EPR registration in each Member State",
         "Register under Extended Producer Responsibility scheme in each EU Member State where packaging is placed on the market. From Aug 2026."),
        ("pk_epr_label", "EPR labelling on packaging",
         "Label showing proof of EPR obligation fulfilment. From Feb 2027."),
        ("pk_material_label", "Harmonised material composition label",
         "Pictogram showing packaging material composition for consumer sorting. From Aug 2028."),
        ("pk_recyclability", "Recyclability grade assessment (A/B/C by 2030)",
         "Assess recyclability: Grade A (>=95%), B (>=80%), C (>=70%). Below C banned. Design-for-recycling criteria. From Jan 2030."),
        ("pk_recycled_content", "Recycled content documentation (plastic)",
         "Minimum recycled content in plastic packaging: 35% (most), 30% (PET bottles). Measured per plant per year. From Jan 2030.",
         {"field": "packaging_material", "op": "eq", "value": "plastic"}),
        ("pk_empty_space", "Empty space ratio calculation (<=50%)",
         "Calculate empty space ratio for grouped/transport/e-commerce packaging. Maximum 50% empty space. From Jan 2030."),
        ("pk_minimisation", "Packaging minimisation review",
         "Reduce packaging weight and volume to minimum necessary. No double walls, false bottoms, or unnecessary packaging. From Jan 2030."),
        ("pk_single_use_check", "Single-use format compliance check",
         "Verify no banned single-use formats: miniature toiletries, <1.5kg fruit/veg packaging, condiment portions, multi-pack plastic rings. From Jan 2030."),
        ("pk_reuse", "Reusable packaging assessment (if applicable)",
         "If reusable packaging used: assess durability, re-use cycles, digital traceability (QR). Reuse targets for transport/beverage packaging.",
         {"field": "packaging_type", "op": "eq", "value": "transport"}),
    ]
    for item in ppwr_tests:
        if len(item) == 3:
            tid, name, desc = item
            applies = None
        else:
            tid, name, desc, applies = item
        _upsert_test(db, standard_id="PPWR_REQ", test_id=tid, name=name, description=desc,
            procedure="", equipment=[], pass_criteria="", applies_under=applies)

    # ---- ECODESIGN/ESPR ----
    _upsert_standard(db,
        sid="ECODESIGN_REQ", directive="ECODESIGN", title="EcoDesign/ESPR Compliance",
        full_title="Ecodesign for Sustainable Products Regulation (EU 2024/1781)",
        scope="Energy efficiency and sustainability requirements. Check for applicable delegated acts.",
        applies_under={"field": "is_electrical", "op": "eq", "value": True},
        inherits_from=None, source="curated",
        notes="Product-specific requirements set via delegated acts. Check lighting, power supplies, displays, motors regulations.")
    
    for tid, name, desc in [
        ("eco_energy_eff", "Energy efficiency compliance (check delegated acts)",
         "Verify compliance with applicable energy efficiency delegated acts (external power supplies, lighting, displays, motors, standby mode)."),
        ("eco_reparability", "Reparability assessment",
         "Assess product for reparability: availability of spare parts, repair information, tool requirements, disassembly depth."),
        ("eco_recyclability", "Recyclability assessment",
         "Assess product recyclability: material separation, recycled content potential, presence of hazardous substances."),
        ("eco_dpp", "Digital Product Passport (when applicable)",
         "Prepare DPP with product information, materials, supply chain data. Phased in per product category via delegated acts."),
        ("eco_substances", "Substances of concern reporting",
         "Report presence of substances of concern in the SCIP database or via DPP."),
    ]:
        _upsert_test(db, standard_id="ECODESIGN_REQ", test_id=tid, name=name, description=desc,
            procedure="", equipment=[], pass_criteria="")

    # ---- TOYS SAFETY ----
    _upsert_standard(db,
        sid="EN_71_SERIES", directive="TOYS", title="EN 71 Series - Toy Safety Standards",
        full_title="EN 71 series: Safety of toys",
        scope="Harmonised standards for toy safety. Mechanical, flammability, chemical, electrical requirements.",
        applies_under={"field": "product_type", "op": "eq", "value": "toy"},
        inherits_from=None, source="curated")
    
    for tid, name, desc in [
        ("toys_mech", "Mechanical & physical properties test (EN 71-1)",
         "Test for: sharp edges/points, small parts choking hazard, entrapment hazards, projectile safety, stability."),
        ("toys_flamm", "Flammability test (EN 71-2)",
         "Test flammability of toys and materials. Prohibited flammable materials. Rate of burning test."),
        ("toys_migration", "Chemical migration test - 19 elements (EN 71-3)",
         "Test migration of 19 heavy metals from accessible toy materials. Category I (dry), II (liquid/sticky), III (scraped-off)."),
        ("toys_chemical", "Chemical restrictions check (phthalates, BPA)",
         "Verify compliance with restricted substances: phthalates (0.1%), bisphenol A (migration limit), allergenic fragrances."),
        ("toys_electrical", "Electical safety test (EN 71-8, EN 62115)",
         "Test electrical safety of battery/electronic toys: max voltage, thermal hazards, battery accessibility."),
    ]:
        _upsert_test(db, standard_id="EN_71_SERIES", test_id=tid, name=name, description=desc,
            procedure="", equipment=[], pass_criteria="")

    # ---- ATEX ----
    _upsert_standard(db,
        sid="EN_60079_SERIES", directive="ATEX", title="EN 60079 Series - Explosive Atmospheres",
        full_title="EN IEC 60079 series: Equipment for explosive atmospheres",
        scope="Equipment for use in potentially explosive gas/dust atmospheres. Zone classification and protection methods.",
        applies_under={"field": "product_type", "op": "eq", "value": "industrial_equipment"},
        inherits_from=None, source="curated",
        notes="Only applicable if the equipment is SPECIFICALLY designed for explosive atmospheres. Most products are NOT in scope.")
    
    for tid, name, desc in [
        ("atex_ignition", "Ignition hazard assessment (EN 1127-1)",
         "Identify and assess all potential ignition sources: electrical sparks, static electricity, hot surfaces, mechanical sparks, chemical reactions."),
        ("atex_classification", "Equipment category determination",
         "Determine equipment category (I/II, M1/M2, Zones 0/1/2/20/21/22) based on intended use and hazard zone."),
        ("atex_protection", "Protection method test (flameproof, intrinsic safety, etc.)",
         "Test the applicable type of protection: 'd' flameproof, 'i' intrinsic safety, 'e' increased safety, 'n' non-sparking, 'p' pressurization."),
        ("atex_marking", "ATEX marking verification",
         "Verify ATEX marking: CE + Ex symbol + equipment group + category + protection type + temperature class."),
    ]:
        _upsert_test(db, standard_id="EN_60079_SERIES", test_id=tid, name=name, description=desc,
            procedure="", equipment=[], pass_criteria="")

    # ---- PPE ----
    _upsert_standard(db,
        sid="PPE_REQ", directive="PPE", title="PPE Compliance Assessment",
        full_title="Personal Protective Equipment Regulation (EU 2016/425) - Compliance Requirements",
        scope="Assessment for personal protective equipment. Category determines conformity route.",
        applies_under={"field": "product_type", "op": "eq", "value": "other"},
        inherits_from=None, source="curated",
        notes="Only applies if the product's PRIMARY function is personal protection. Determine category (I/II/III).")
    
    for tid, name, desc in [
        ("ppe_category", "PPE Category determination (I, II, or III)",
         "Determine category: I (minimal risks, self-certify), II (intermediate, NB type-examination), III (complex/mortal, NB + ongoing QA)."),
        ("ppe_risk", "Risk assessment against Annex II EHSRs",
         "Assess against essential requirements: protection level, ergonomics, comfort, compatibility, information for use."),
        ("ppe_test", "Performance test against relevant EN standard",
         "Test against applicable harmonised standard (EN 397 helmets, EN 166 eyewear, EN 354 lanyards, etc.)."),
        ("ppe_instructions", "Instructions & information for users",
         "Provide instructions: intended use, fitting, maintenance, cleaning, storage, obsolescence, warnings."),
        ("ppe_nb", "Notified Body involvement (Cat II/III)",
         "For Category II/III: obtain EU type-examination certificate from Notified Body. Cat III also requires ongoing QA (Module C2 or D)."),
    ]:
        _upsert_test(db, standard_id="PPE_REQ", test_id=tid, name=name, description=desc,
            procedure="", equipment=[], pass_criteria="")

    # ---- CYBER RESILIENCE ACT (CRA) ----
    _upsert_standard(db,
        sid="EN_18031_SERIES", directive="CYBER", title="EN 18031 / EN 303 645 - Cyber Resilience & IoT Security",
        full_title="EN 18031 series / EN 303 645: Cyber security for consumer Internet of Things & products with digital elements",
        scope="Baseline cybersecurity requirements for products with digital elements. Satisfies CRA essential cybersecurity requirements.",
        applies_under={"field": "has_digital_elements", "op": "eq", "value": True},
        inherits_from=None, source="curated",
        notes="Mandatory under the Cyber Resilience Act. Assesses secure default configurations, vulnerability management, and SBOM.")
    
    for tid, name, desc in [
        ("cyber_default_creds", "Secure by default passwords & authentication (No universal default credentials)",
         "Verify the product does not use universal default credentials (e.g. 'admin/admin'). Each device must have a unique password or force change on first boot."),
        ("cyber_vuln_policy", "Vulnerability handling policy & security update mechanism",
         "Establish a Coordinated Vulnerability Disclosure (CVD) policy. Verify secure over-the-air (OTA) or manual update mechanisms for at least 5 years or expected product lifetime."),
        ("cyber_sbom", "Software Bill of Materials (SBOM) compilation",
         "Compile a machine-readable Software Bill of Materials (SPDX, CycloneDX) identifying all proprietary and open-source software dependencies/libraries."),
        ("cyber_encryption", "Data protection & secure communications (Encryption)",
         "Verify sensitive personal or operational data is encrypted at rest and in transit using state-of-the-art cryptographic protocols (e.g. TLS 1.3)."),
        ("cyber_surface_min", "Attack surface minimization & port security",
         "Verify all unused physical and logical debug ports (JTAG, UART, SSH, Telnet) are disabled or securely locked in production firmware."),
    ]:
        _upsert_test(db, standard_id="EN_18031_SERIES", test_id=tid, name=name, description=desc,
            procedure="", equipment=[], pass_criteria="")

    # ---- AI ACT ----
    _upsert_standard(db,
        sid="EN_ISO_IEC_42001", directive="AI_ACT", title="EN ISO/IEC 42001 - AI Management & Trustworthiness",
        full_title="EN ISO/IEC 42001 / EN 17654: Artificial Intelligence - Management System & Trustworthiness Verification",
        scope="Establishes requirements for establishing, implementing, maintaining, and continually improving an AI management system and robustness verification.",
        applies_under={"field": "contains_ai_system", "op": "eq", "value": True},
        inherits_from=None, source="curated",
        notes="Ensures compliance with the EU Artificial Intelligence Act. Specific obligations depend on the AI risk tier.")
    
    for tid, name, desc, applies in [
        ("ai_prohibited_check", "Prohibited AI practices screening (Verification of absence)",
         "Verify the AI system does not engage in prohibited practices: manipulative subliminal techniques, exploiting vulnerabilities of specific groups, untargeted facial scraping, or social scoring.",
         None),
        ("ai_transparency_label", "Transparency disclosure & synthetic content labelling (Deepfake/Chatbot)",
         "Verify clear disclosure to end-users when interacting with an AI system, and clear watermarking/labelling of AI-generated audio, visual, or text content.",
         None),
        ("ai_risk_mgmt", "High-Risk AI: Risk management system & fundamental rights impact assessment",
         "Establish a continuous risk management system. Conduct a fundamental rights impact assessment identifying and mitigating potential risks to health, safety, and rights.",
         {"field": "ai_risk_tier", "op": "eq", "value": "high_risk"}),
        ("ai_data_quality", "High-Risk AI: High-quality training datasets & bias monitoring",
         "Examine training, validation, and testing datasets for relevance, representativeness, and mitigation of potential biases.",
         {"field": "ai_risk_tier", "op": "eq", "value": "high_risk"}),
        ("ai_human_oversight", "High-Risk AI: Human oversight mechanism & automated logging",
         "Verify the system enables effective human oversight (override capabilities, stop buttons) and maintains automated event logs for traceability.",
         {"field": "ai_risk_tier", "op": "eq", "value": "high_risk"}),
        ("ai_gpai_docs", "General Purpose AI (GPAI): Model documentation & copyright adherence",
         "Compile technical model documentation, provide summaries of training datasets, and verify compliance with EU copyright policy.",
         {"field": "ai_risk_tier", "op": "eq", "value": "gpa"}),
    ]:
        _upsert_test(db, standard_id="EN_ISO_IEC_42001", test_id=tid, name=name, description=desc,
            procedure="", equipment=[], pass_criteria="", applies_under=applies)


def ensure_default_user(db):
    """Create the open-mode sentinel user if it doesn't exist."""
    from .config import DEFAULT_USER_EMAIL
    u = db.query(dbmodels.User).filter_by(email=DEFAULT_USER_EMAIL).first()
    if u is None:
        u = dbmodels.User(email=DEFAULT_USER_EMAIL, plan="paid", is_admin=True)
        db.add(u)
        return u
    return u


def run():
    init_db()
    db = SessionLocal()
    try:
        seed_core(db)
        seed_part2(db)
        seed_lvd_expansion(db)
        seed_new_directives(db)
        seed_machinery_standards(db)
        seed_new_directive_standards(db)
        tag_red_articles(db)
        ensure_default_user(db)
        db.commit()

        core_count = db.query(dbmodels.Standard).filter_by(source="curated").count()
        part2_count = db.query(dbmodels.Standard).filter_by(source="curated_part2").count()
        lvd_exp_count = db.query(dbmodels.Standard).filter_by(source="curated_lvd_expansion").count()
        mach_b_count = db.query(dbmodels.Standard).filter_by(source="curated_machinery_b").count()
        mach_c_count = db.query(dbmodels.Standard).filter_by(source="curated_machinery_c").count()
        total = db.query(dbmodels.Standard).count()
        test_count = db.query(dbmodels.StandardTest).count()
        print(f"Seeded OK: {core_count} core + {part2_count} Part 2 + {lvd_exp_count} LVD expansion + "
              f"{mach_b_count} Mach Type B + {mach_c_count} Mach Type C = {total} standards, {test_count} tests.")
    finally:
        db.close()


if __name__ == "__main__":
    run()
