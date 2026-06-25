"""The compliance rules engine.

This is the single source of truth for matching a product's characteristics to
CE/UKCA directives, harmonised standards and their test lists.

The engine is intentionally *data-driven*: all of the domain knowledge (which
directives exist, when they apply, which standards belong to them and the tests
each standard requires) lives in JSON files under ``app/data``.  The only logic
in this file is:

  1. ``derive``      - turn a ProductInput into a flat context of facts.
  2. ``evaluate``    - evaluate the simple JSON condition language used in the data.
  3. ``assess``      - walk directives -> standards -> tests and produce a report.

That separation is what lets the standards knowledge base be updated weekly by
editing JSON (and, later, enriched by an AI that can generate/extend the data).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import (
    DirectiveResult,
    ProductInput,
    ProductReport,
    ReportSummary,
    StandardResult,
    TestResult,
)

DATA_DIR = Path(__file__).resolve().parent / "data"

# Power sources that mean the *device itself* sits directly on the mains.
MAINS_SOURCES = {"ac_mains", "dc_mains"}
# Power sources that mean the device is SELV/low-voltage (its PSU is tested separately).
SELV_SOURCES = {"ac_adapter", "usb_powered", "poe"}

# Radio technologies that commonly *can* exceed the 20 mW low-power exemption threshold.
HIGH_POWER_RADIO = {"wifi_2_4", "wifi_5", "wifi_6e", "cellular_4g", "cellular_5g"}


# --------------------------------------------------------------------------- #
# Canonical test deduplication
# --------------------------------------------------------------------------- #
import re as _re


def _dedup_key(name: str, test_id: str = "") -> str:
    """Return a canonical key identifying the *same fundamental test*.

    Tests that assess the same physical phenomenon (e.g. ESD immunity per
    EN 61000-4-2, or dielectric strength) appear under multiple standards.
    This function collapses them to one key so the view shows each test once.

    Priority of matching:
      1. EN 61000-4-X basic-standard reference extracted from the name.
      2. Emission / harmonics / flicker keywords.
      3. Safety-test keywords (marking, dielectric, creepage, etc.).
      4. Fall back to test_id (stable within a standard family).
    """
    n = (name or "").lower()

    # --- 0. Directive-specific checklist tests stay unique to their directive ---
    # Tests like the TOYS flammability (EN 71-2) or ATEX ignition assessment belong
    # to a single directive's checklist. They must NOT be collapsed into a generic
    # safety/EMC dedup key (e.g. "safety_fire") and thereby pulled out of their own
    # directive. We recognise them by their stable test_id prefix.
    tid = (test_id or "").lower()
    DIRECTIVE_CHECKLIST_PREFIXES = (
        "toys_", "atex_", "ppe_", "eco_", "gpsr_",
        "bat_", "pk_", "rohs_", "weee_", "cyber_", "ai_",
    )
    if tid and tid.startswith(DIRECTIVE_CHECKLIST_PREFIXES):
        return tid

    # --- 1. EN 61000-4-X basic EMC standards (most reliable) ---
    m = _re.search(r"61000[-\s_]*4[-\s_]*(\d+)", n)
    if m:
        return f"61000_4_{m.group(1)}"

    # --- 2. Emission tests ---
    if "conducted emission" in n or "conducted disturbance" in n:
        if "mains" in n or "ac main" in n:
            return "conducted_emission_mains"
        return "conducted_emission_other"
    if "radiated emission" in n or "radiated disturbance" in n or "disturbance power" in n:
        if "1 ghz to" in n or "above 1" in n:
            return "radiated_emission_high"
        return "radiated_emission_low"
    if "harmonic" in n:
        return "harmonics"
    if "flicker" in n or "voltage fluctuation" in n or "voltage change" in n:
        return "flicker"
    if "click" in n or "discontinuous" in n:
        return "clicks"

    # --- 3. Safety tests ---
    if "marking" in n:
        return "safety_marking"
    if "live part" in n or "access to live" in n or ("electric shock" in n and "protection" in n):
        return "safety_live_parts"
    if "dielectric" in n or "electric strength" in n or "hi-pot" in n or "hipot" in n or "insulation resistance" in n:
        return "safety_dielectric"
    if "touch current" in n or "leakage current" in n or "protective conductor" in n:
        return "safety_leakage"
    if "creepage" in n or "clearance" in n:
        return "safety_creepage"
    if "moisture" in n or "ingress" in n or "spillage" in n:
        return "safety_moisture"
    if "stability" in n or "tip" in n:
        return "safety_stability"
    if "impact" in n or "drop" in n or "mechanical strength" in n or "steady force" in n:
        return "safety_mech_strength"
    if any(w in n for w in ("fire", "flammab", "needle-flame", "glow-wire", "glow wire",
                             "ball-pressure", "ball pressure", "heat & fire", "heat and fire",
                             "resistance to heat", "ignitab")):
        return "safety_fire"
    if "earth" in n or "grounding" in n or "earthing" in n or "provision for earth" in n:
        return "safety_earth"
    if "wiring" in n or "cord" in n or "supply connection" in n:
        return "safety_wiring"
    if "structure" in n:
        return "safety_structure"
    if "power input" in n or "rated voltage" in n or "rated power" in n or "starting" in n:
        return "safety_power_input"
    if "battery" in n:
        return "safety_battery"
    if "accessibility" in n or "hazardous energy" in n or "energy source" in n:
        return "safety_accessibility"
    if "radiation" in n and "rf" not in n:
        return "safety_radiation"
    if "connector" in n or "interconnect" in n:
        return "safety_connectors"
    if "transient" in n and "overvolt" in n:
        return "safety_transient"
    # Temperature checks LAST (after dielectric/leakage which may contain "temperature")
    # IMPORTANT: check fault/abnormal BEFORE normal, because "abnormal" contains "normal"
    if "fault" in n or "abnormal" in n:
        return "safety_temp_fault"
    if ("temperature" in n or "heating test" in n) and ("normal" in n or "heating" in n):
        return "safety_temp_normal"
    if "power input" in n or "power_input" in test_id:
        return "safety_power_input"

    # --- RF exposure ---
    if "rf exposure" in n or "specific absorption" in n:
        if "sar" in n or "body-worn" in n or "body worn" in n:
            return "rf_sar"
        return "rf_exposure_low_power"
    if "sar" in n:
        return "rf_sar"

    # --- 4. Fall back ---
    return test_id or n[:50]


# --------------------------------------------------------------------------- #
# Data loading
# --------------------------------------------------------------------------- #
def load_data():
    """Load directives + schema from JSON and standards from the database.

    Standards live in the DB (populated by ``seeds.py`` / ``importer.py``) so the
    knowledge base can be updated without touching code.
    """
    from .database import SessionLocal
    from .loaders import load_directives, load_schema, load_standards

    db = SessionLocal()
    try:
        return load_directives(), load_standards(db), load_schema()
    finally:
        db.close()


# --------------------------------------------------------------------------- #
# Condition language
# --------------------------------------------------------------------------- #
def evaluate(cond: Any, ctx: dict) -> bool:
    """Evaluate a condition node (compound or leaf) against the context.

    Supported shapes:
      {"all": [ ... ]}              logical AND
      {"any": [ ... ]}              logical OR
      {"not": <cond>}               logical NOT
      {"field": f, "op": o, "value": v}   leaf comparison

    Leaf operators: eq, ne, gt, gte, lt, lte, between, in, not_in,
                    contains (membership in a list value), any (truthy),
                    none (falsy).
    """
    if cond is None:
        return True

    if isinstance(cond, dict):
        if "all" in cond:
            return all(evaluate(c, ctx) for c in cond["all"])
        if "any" in cond:
            return any(evaluate(c, ctx) for c in cond["any"])
        if "not" in cond:
            return not evaluate(cond["not"], ctx)

        field = cond.get("field")
        op = cond.get("op")
        val = ctx.get(field)
        raw = cond.get("value")

        if op == "eq":
            return val == raw
        if op == "ne":
            return val != raw
        if op in ("gt", "gte", "lt", "lte"):
            if val is None:
                return False
            if op == "gt":
                return val > raw
            if op == "gte":
                return val >= raw
            if op == "lt":
                return val < raw
            return val <= raw
        if op == "between":
            return val is not None and raw[0] <= val <= raw[1]
        if op == "in":
            return val in raw
        if op == "not_in":
            return val not in raw
        if op == "contains":
            return val is not None and raw in val
        if op == "any":
            return bool(val)
        if op == "none":
            return not val

    raise ValueError(f"Unrecognised condition: {cond!r}")


# --------------------------------------------------------------------------- #
# Derived facts
# --------------------------------------------------------------------------- #
def derive(product: ProductInput, schema: dict) -> dict:
    """Compute the flat context of facts the rules evaluate against."""
    band_map = {t["id"]: t["band"] for t in schema["wireless_technologies"]}
    techs = list(product.wireless_technologies)
    bands = sorted({band_map[t] for t in techs if t in band_map})

    has_battery = product.has_battery or product.power_source == "battery"
    high_power_present = bool(set(techs) & HIGH_POWER_RADIO)
    has_moving_parts = product.moving_parts_power not in ("none", "", None)

    # Machinery takes precedence over LVD for industrial equipment with moving
    # parts (the Machinery Directive covers electrical safety via EN 60204-1).
    # Household appliances and power tools stay under LVD (consumer products).
    machinery_takes_precedence = (
        has_moving_parts
        and product.product_type == "industrial_equipment"
    )

    # Determine if this is a consumer product (GPSD/GPSR scope)
    consumer_types = {
        "it_equipment", "av_equipment", "household_appliance", "wearable_portable",
        "toy", "lighting_equipment",
    }
    is_consumer = (
        product.intended_user == "consumer"
        or (product.intended_user != "industrial" and product.product_type in consumer_types)
    )

    return {
        "product_type": product.product_type,
        "power_source": product.power_source,
        "specific_product": product.specific_product or "",
        "voltage_type": product.voltage_type or "ac",
        "ac_voltage": product.ac_voltage,
        "dc_voltage": product.dc_voltage,
        "max_power_w": product.max_power_w,
        # booleans
        "is_electrical": True,
        "is_mains_connected": product.power_source in MAINS_SOURCES,
        "is_selv_device": product.power_source in SELV_SOURCES,
        "has_radio": len(techs) > 0,
        "has_battery": has_battery,
        "has_signal_ports": product.wired_signal_ports,
        "has_dc_port": product.power_source in SELV_SOURCES or product.power_source == "dc_mains",
        "body_worn": product.body_worn,
        "low_power_radio": (not high_power_present),
        "uses_5_dfs_band": "wifi_5" in techs,
        # new granular facts
        "has_moving_parts": has_moving_parts,
        "moving_parts_power": product.moving_parts_power,
        "has_heating_elements": product.has_heating_elements,
        "outdoor_rated": product.outdoor_rated,
        "rohs_category": product.rohs_category or "unknown",
        "rohs_exempt": product.rohs_category.startswith("exempt_") or product.rohs_category == "non_eee",
        "machinery_takes_precedence": machinery_takes_precedence,
        "is_consumer_product": is_consumer,
        "equipment_class": product.equipment_class,
        "intended_user": product.intended_user,
        "max_internal_frequency_mhz": product.max_internal_frequency_mhz,
        # new cyber & AI facts
        "has_digital_elements": product.has_digital_elements or product.has_network_connection or len(techs) > 0,
        "has_network_connection": product.has_network_connection or len(techs) > 0,
        "contains_ai_system": product.contains_ai_system,
        "ai_risk_tier": product.ai_risk_tier,
        # lists
        "wireless_technologies": techs,
        "radio_bands": bands,
        "environment": product.environment,
    }


# --------------------------------------------------------------------------- #
# Human-readable reasons (why a directive does/doesn't apply)
# --------------------------------------------------------------------------- #
def directive_reason(directive_id: str, ctx: dict, applicable: bool) -> str:
    did = directive_id
    if did == "LVD":
        if applicable:
            parts = []
            if ctx.get("ac_voltage"):
                parts.append(f"AC supply {ctx['ac_voltage']} V is inside the 50-1000 V AC range")
            if ctx.get("dc_voltage") and (ctx.get("dc_voltage") or 0) >= 75:
                parts.append(f"DC supply {ctx['dc_voltage']} V is inside the 75-1500 V DC range")
            return "LVD applies: " + "; ".join(parts) + "."
        if ctx.get("product_type") == "toy":
            return (
                "LVD does NOT apply: this is a toy product covered by the Toys Safety Directive. "
                "The Toys Safety Directive takes precedence — electrical safety is assessed under "
                "EN 71-8 / EN 62115 as part of the Toys assessment, not LVD. Do not list LVD on the "
                "Declaration of Conformity."
            )
        if not ctx.get("is_mains_connected"):
            return (
                "LVD does not apply: the device is not directly mains-connected "
                "(battery/SELV powered below the 75 V DC / 50 V AC threshold). "
                "If it contains radio, its safety is covered under RED Art. 3.1a; "
                "its external PSU is assessed separately under LVD."
            )
        if ctx.get("has_radio"):
            return (
                "LVD does NOT apply: this is radio equipment covered by the RED. "
                "Safety is assessed under RED Art. 3.1(a) using EN IEC 62368-1 "
                "(applied without LVD voltage limits, from 0V). Do NOT list LVD "
                "separately on the Declaration of Conformity."
            )
        if ctx.get("machinery_takes_precedence"):
            return (
                "LVD does NOT apply: this is industrial machinery with moving parts. "
                "The Machinery Directive takes precedence — electrical safety is "
                "assessed under EN 60204-1 as part of the Machinery assessment, "
                "not LVD. Do not list LVD on the Declaration of Conformity."
            )
        return "LVD does not apply: rated voltage is outside the 50-1000 V AC / 75-1500 V DC range."

    if did == "EMC":
        if applicable:
            return "EMC Directive applies: the device is electrical/electronic equipment with no radio."
        if ctx.get("has_radio"):
            return ("EMC Directive does NOT apply: the device is radio equipment covered by the RED. "
                    "EMC is assessed under RED Art. 3.1b (via EN 301 489) instead. "
                    "Do NOT list the EMC Directive on the Declaration of Conformity.")
        return "EMC Directive does not apply: the device is not electrical/electronic equipment."

    if did == "RED":
        if applicable:
            techs = ", ".join(ctx.get("wireless_technologies")) or "radio"
            bands = ", ".join(ctx.get("radio_bands")) or "n/a"
            return (f"RED applies: the device contains radio ({techs}); operating band(s): {bands}. "
                    f"RED covers ALL THREE: safety (Art. 3.1a), EMC (Art. 3.1b - the EMC Directive "
                    f"is NOT applied separately), and spectrum (Art. 3.1c).")
        return "RED does not apply: the device contains no intentional radio transmission/reception."

    if did == "ROHS":
        if applicable:
            if ctx.get("rohs_exempt"):
                cat = ctx.get("rohs_category", "")
                labels = {
                    "exempt_large_industrial": "large-scale fixed industrial tool (EIMT)",
                    "exempt_large_capacity_pv": "large-capacity power generation equipment",
                    "exempt_transport": "means of transport",
                    "exempt_military": "equipment specifically designed for military/aerospace use",
                    "exempt_active_implantable": "active implantable medical device",
                    "non_eee": "non-EEE product",
                }
                label = labels.get(cat, cat)
                return (f"RoHS: this product may be EXEMPT as a {label}. "
                        f"Verify the exclusion applies under Art. 2(4) / delegated acts. "
                        f"If excluded, no RoHS substance compliance is required, but document the exclusion rationale.")
            return "RoHS applies: the device is electrical/electronic equipment. Restricted substances must be below maximum concentration values."
        return "RoHS does not apply: the device is not electrical/electronic equipment."

    if did == "MACHINERY":
        if applicable:
            power = ctx.get("moving_parts_power", "power")
            if ctx.get("machinery_takes_precedence"):
                return (f"Machinery Regulation applies: the device is industrial equipment with "
                        f"moving parts ({power}). Machinery TAKES PRECEDENCE over LVD — "
                        f"electrical safety is assessed via EN 60204-1 under Machinery, not LVD. "
                        f"Risk assessment (EN ISO 12100) and conformity to the Essential Health & "
                        f"Safety Requirements are required. Do not list LVD on the DoC.")
            return (f"Machinery Regulation applies: the device has moving parts ({power}). "
                    f"A risk assessment (EN ISO 12100) and conformity to the Essential Health & "
                    f"Safety Requirements are required.")
        return "Machinery Regulation does not apply: the device has no power-driven moving parts."

    if did == "WEEE":
        if applicable:
            return "WEEE applies: the device is electrical/electronic equipment. The crossed-out wheeled bin marking and producer registration are required."
        return "WEEE does not apply: the device is not electrical/electronic equipment."

    if did == "BATTERY":
        if applicable:
            return ("Batteries Regulation applies: the product contains a battery. "
                    "New requirements include carbon footprint, recycled content, labelling, "
                    "and battery passport (from 2027). CE marked under this regulation.")
        return "Batteries Regulation does not apply: the product does not contain a battery."

    if did == "PACKAGING":
        if applicable:
            return ("PPWR applies: packaging for consumer products must be recyclable by 2030, "
                    "use minimum material, contain recycled content, and bear recycling labels. "
                    "Register under Extended Producer Responsibility (EPR).")
        return "PPWR does not apply: the product is not a consumer product."

    if did == "ECODESIGN":
        if applicable:
            return ("EcoDesign/ESPR applies: the device is electrical/electronic equipment. "
                    "Must meet energy efficiency and sustainability requirements (durability, "
                    "reparability, recyclability). Digital Product Passport requirements phase "
                    "in per product category. Check for applicable delegated acts.")
        return "EcoDesign/ESPR does not apply: the device is not electrical/electronic equipment."

    if did == "TOYS":
        if applicable:
            return ("Toys Safety Directive applies: this is a children's product designed for play. "
                    "Must comply with mechanical, chemical (19 heavy metals, phthalates), "
                    "flammability, and electrical safety requirements per EN 71 series.")
        return "Toys Safety Directive does not apply: the product is not a toy."

    if did == "ATEX":
        if applicable:
            return ("ATEX may apply: this is industrial equipment. Verify whether the product is "
                    "intended for use in potentially explosive atmospheres (Zone 0/1/2 gas, "
                    "Zone 20/21/22 dust). If yes, assess against EN 60079 series.")
        return "ATEX does not apply: the product is not intended for explosive atmospheres."

    if did == "PPE":
        if applicable:
            return ("PPE Regulation may apply: verify if the product's PRIMARY function is "
                    "personal protection against risks. If yes, determine Category (I/II/III) "
                    "and assess against relevant EN standards.")
        return "PPE Regulation does not apply: the product is not personal protective equipment."

    if did == "CYBER":
        if applicable:
            return ("Cyber Resilience Act (CRA - Regulation EU 2024/2847) applies: the product contains digital elements "
                    "(software, network connectivity, or IoT capabilities). Mandatory obligations include secure-by-default configuration, "
                    "flaw remediation/vulnerability handling for up to 5 years, and providing a Software Bill of Materials (SBOM).")
        return "Cyber Resilience Act does not apply: the product contains no digital elements or network connectivity."

    if did == "AI_ACT":
        if applicable:
            tier = ctx.get("ai_risk_tier", "none")
            desc = {
                "prohibited": "PROHIBITED AI system (e.g. manipulative subliminal techniques, social scoring, untargeted facial scraping). Cannot be placed on the EU market.",
                "high_risk": "HIGH-RISK AI system (Annex III / safety component of regulated product). Mandatory fundamental rights impact assessment, risk management system, high-quality datasets, logging, transparency, human oversight, and robustness verification.",
                "gpa": "General Purpose AI (GPAI) model / transparency tier. Mandatory technical documentation, copyright policy compliance, and clear labelling of AI-generated content (deepfakes/chatbots)."
            }.get(tier, "AI system detected. Determine classification tier (Prohibited, High-Risk, or General Purpose AI/Transparency).")
            return f"AI Act (Regulation EU 2024/1689) applies: {desc}"
        return "AI Act does not apply: the product does not incorporate an AI system."

    if did == "GPSR":
        if applicable:
            # Explain the safety coverage relationship
            if ctx.get("is_mains_connected") and (
                (ctx.get("ac_voltage") and 50 <= ctx["ac_voltage"] <= 1000)
                or (ctx.get("dc_voltage") and 75 <= ctx["dc_voltage"] <= 1500)
            ):
                return ("GPSR applies (consumer product) but safety is primarily covered under LVD. "
                        "GPSR supplements for non-electrical hazards and foreseeable misuse.")
            if ctx.get("has_radio"):
                return ("GPSR applies (consumer product) but safety is primarily covered under RED Art. 3.1a "
                        "(which applies regardless of voltage). GPSR supplements for non-electrical hazards.")
            return ("GPSR applies as the PRIMARY safety legislation: the device is a consumer product "
                    "below LVD voltage thresholds with no radio. A risk assessment (EN ISO 12100) and "
                    "general safety documentation are required.")
        return "GPSR does not apply: the device is not intended for consumer use."

    return ""


# --------------------------------------------------------------------------- #
# Core assessment
# --------------------------------------------------------------------------- #
def _resolve_tests(standard: dict, standards_data: dict, ctx: dict) -> tuple[list[TestResult], str | None]:
    """Return the applicable tests for a standard, following `ref_tests` links."""
    note = None
    if standard.get("ref_tests"):  # truthy: inherits another standard's tests
        ref = next((s for s in standards_data["standards"] if s["id"] == standard["ref_tests"]), None)
        if ref is None:
            return [], f"Could not resolve referenced test set '{standard['ref_tests']}'."
        base_tests = ref.get("tests", [])
        note = f"Reuses the test set of {ref['title']} ({ref['full_title']})."
    else:
        base_tests = standard.get("tests", [])

    out: list[TestResult] = []
    for t in base_tests:
        if evaluate(t.get("applies_under"), ctx):
            out.append(TestResult(
                id=t.get("id", ""),
                name=t.get("name", ""),
                description=t.get("description"),
                procedure=t.get("procedure"),
                equipment=t.get("equipment", []),
                pass_criteria=t.get("pass_criteria"),
                notes=t.get("notes"),
            ))
    return out, note


def _standards_for(directive_id: str, standards_data: dict, ctx: dict) -> list[StandardResult]:
    results: list[StandardResult] = []
    for s in standards_data["standards"]:
        if s.get("primary_directive") != directive_id:
            continue
        # A standard with NO applicability rule does not auto-apply.
        # This prevents Part 2 standards (which inherit tests from Part 1)
        # from appearing for every product — they must be explicitly selected
        # via the `specific_product` field matching their own ID.
        cond = s.get("applies_under")
        if cond is None:
            continue
        if not evaluate(cond, ctx):
            continue
        tests, note = _resolve_tests(s, standards_data, ctx)
        results.append(StandardResult(
            id=s["id"],
            title=s["title"],
            full_title=s.get("full_title"),
            scope=s.get("scope"),
            note=note,
            inherits_from=s.get("ref_tests"),
            red_article=s.get("red_article"),
            tests=tests,
        ))
    return results


def _warnings(ctx: dict, product: ProductInput) -> list[str]:
    w: list[str] = []
    if ctx.get("rohs_exempt") and ctx.get("rohs_category") != "non_eee":
        w.append(
            "⚠ RoHS exemption claimed: this product type may be excluded from RoHS scope "
            "(Art. 2(4)). Document the exclusion rationale in your technical file. "
            "Annex III substance exemptions (e.g. lead in high-melting-temperature solder, "
            "mercury in certain lamps) are time-limited — verify against the current "
            "Official Journal. Note that even exempt products may still fall under REACH, "
            "WEEE, and GPSR requirements."
        )
    if ctx.get("machinery_takes_precedence"):
        w.append(
            "⚠ Machinery takes precedence: LVD is NOT applied separately. Electrical safety of "
            "the machine is assessed under EN 60204-1 as part of the Machinery Directive "
            "assessment. Do NOT list LVD on the EU Declaration of Conformity — list the "
            "Machinery Directive only."
        )
    if ctx.get("has_battery") and product.battery_type:
        bt = product.battery_type
        cap = product.battery_capacity_kwh
        if bt in ("ev", "industrial", "lmt"):
            w.append(
                f"⚠ {bt.upper()} battery: Battery Passport required from Feb 2027. "
                f"Carbon footprint declaration, recycled content documentation, and "
                f"due diligence policy also required. Register in EPR scheme."
            )
        if cap and cap > 2:
            w.append(
                f"⚠ Battery capacity {cap} kWh (>2 kWh): Digital Battery Passport "
                f"mandatory. Additional carbon footprint and performance requirements apply."
            )
    if product.packaging_type:
        w.append(
            "⚠ Packaging: PPWR (EU 2025/40) applies from Aug 2026. Ensure heavy metals "
            "(Pb+Cd+Hg+Cr6+ <= 100mg/kg), recyclability grade A/B/C by 2030, recycled "
            "content targets, and packaging minimisation. Register under EPR."
        )
    if ctx.get("has_battery"):
        w.append(
            "Batteries Regulation (EU 2023/1542) applies: battery products need "
            "carbon footprint declaration, recycled content documentation, labelling "
            "(separate collection symbol, capacity, chemistry), and a battery passport "
            "from Feb 2027. Verify against the specific battery type requirements."
        )
    if ctx["is_selv_device"]:
        w.append(
            "This device is SELV/low-voltage powered (external adaptor/USB/PoE). "
            "Its external power supply is assessed separately for LVD/EMC; ensure the PSU "
            "carries its own CE/UKCA marking and Declaration of Conformity."
        )
    if ctx["has_radio"] and not ctx["low_power_radio"] and not ctx["body_worn"]:
        w.append(
            "Radio equipment that may exceed the 20 mW low-power threshold requires an RF exposure "
            "assessment (EN 62311 distance-based, or SAR if used < 20 cm from the body)."
        )
    if ctx.get("has_digital_elements"):
        w.append(
            "⚠ Cyber Resilience Act (CRA): Product contains digital elements. Ensure you compile a Software Bill of Materials (SBOM), "
            "implement secure-by-default credentials (no universal default passwords), and establish a vulnerability handling policy "
            "with security update mechanisms for at least 5 years or the expected product lifetime."
        )
    if ctx.get("contains_ai_system"):
        w.append(
            f"⚠ EU AI Act: AI system active (Tier: {ctx.get('ai_risk_tier', 'general')}). Ensure you satisfy transparency obligations "
            f"(labelling AI interactions/content), establish human oversight mechanisms, and verify data governance compliance under Regulation EU 2024/1689."
        )
    if ctx["has_radio"] and product.ac_voltage is None and product.dc_voltage is None:
        w.append("Radio detected but no supply voltage entered - voltage-dependent checks may be incomplete.")
    return w


def assess(product: ProductInput, directives_data: dict, standards_data: dict, schema: dict) -> ProductReport:
    ctx = derive(product, schema)
    applicable: list[DirectiveResult] = []
    not_applicable: list[DirectiveResult] = []

    for d in directives_data["directives"]:
        ok = evaluate(d["applies_when"], ctx)
        reason = directive_reason(d["id"], ctx, ok)
        if ok:
            applicable.append(DirectiveResult(
                id=d["id"],
                name=d["name"],
                ce_ref=d.get("ce", {}).get("ref"),
                ukca_ref=d.get("ukca", {}).get("ref"),
                summary=d.get("summary"),
                reason=reason,
                conformity=d.get("conformity", {}),
                standards=_standards_for(d["id"], standards_data, ctx),
            ))
        else:
            not_applicable.append(DirectiveResult(
                id=d["id"],
                name=d["name"],
                ce_ref=d.get("ce", {}).get("ref"),
                ukca_ref=d.get("ukca", {}).get("ref"),
                summary=d.get("summary"),
                reason=reason,
                standards=[],
            ))

    standards_total = sum(len(dr.standards) for dr in applicable)
    tests_total = sum(len(t) for dr in applicable for st in dr.standards for t in [st.tests])

    return ProductReport(
        product=product,
        derived=ctx,
        applicable_directives=applicable,
        not_applicable_directives=not_applicable,
        warnings=_warnings(ctx, product),
        summary=ReportSummary(
            directives_applicable=len(applicable),
            directives_not_applicable=len(not_applicable),
            standards_total=standards_total,
            tests_total=tests_total,
        ),
    )


# --------------------------------------------------------------------------- #
# Convenience: run from the command line for a quick demo / smoke test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run a compliance assessment from the CLI.")
    parser.add_argument("--name", default="Sample smart plug")
    parser.add_argument("--type", dest="ptype", default="it_equipment")
    parser.add_argument("--power", default="ac_mains")
    parser.add_argument("--ac", type=float, default=230.0)
    parser.add_argument("--watts", type=float, default=10.0)
    parser.add_argument("--radio", nargs="*", default=["wifi_2_4", "bluetooth_le"])
    args = parser.parse_args()

    directives_data, standards_data, schema = load_data()
    product = ProductInput(
        product_name=args.name,
        product_type=args.ptype,
        power_source=args.power,
        ac_voltage=args.ac,
        max_power_w=args.watts,
        wireless_technologies=args.radio,
    )
    report = assess(product, directives_data, standards_data, schema)

    print(f"\n=== {report.product.product_name} ===")
    print(f"Applicable directives: {report.summary.directives_applicable} | "
          f"Standards: {report.summary.standards_total} | Tests: {report.summary.tests_total}\n")
    for dr in report.applicable_directives:
        print(f"[{dr.id}] {dr.name}  ({dr.ce_ref} / {dr.ukca_ref})")
        print(f"    -> {dr.reason}")
        for st in dr.standards:
            print(f"   - {st.title}: {len(st.tests)} test(s)")
            for t in st.tests:
                print(f"       * {t.name}")
    if report.warnings:
        print("\nWarnings:")
        for w in report.warnings:
            print(f"  ! {w}")
    print("\nNot applicable:")
    for dr in report.not_applicable_directives:
        print(f"  [{dr.id}] {dr.name}: {dr.reason}")
