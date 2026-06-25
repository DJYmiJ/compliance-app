"""FastAPI application: multi-page CE/UKCA compliance assessor.

Page flow (product details are now SEPARATE from the requirements page,
which is where a login/paywall can later sit):

    /                         dashboard: list of saved projects
    /projects/new             enter product details
    POST /projects            create project + run assessment
    /projects/{id}            requirements page (directives/standards/tests)
    /projects/{id}/edit       edit product details -> re-assess
    /projects/{id}/tests/...  a single test: status, notes, results, uploads

Auth & payments are ARCHITECTURED but OFF by default (see config.py).
`get_current_user` returns the open-mode sentinel user; flip REQUIRE_AUTH to
wire real sessions later. `require_paid` gates the results page.
"""

import json
import shutil
from pathlib import Path
from typing import Optional

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session

from . import dbmodels
from .config import APP_NAME, DEFAULT_USER_EMAIL, REQUIRE_AUTH, REQUIRE_PAYMENT, UPLOAD_DIR
from .database import SessionLocal, get_db, init_db
from .engine import assess, derive, _dedup_key
from .loaders import load_directives, load_schema, load_standards, get_part2_options
from .models import ProductInput

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(title=APP_NAME, version="0.2.0")
app.add_middleware(SessionMiddleware, secret_key="supersecretcompliancekey12345")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


# --------------------------------------------------------------------------- #
# Auth / entitlement architecture
# --------------------------------------------------------------------------- #
class RequiresLoginException(Exception):
    pass


class RequiresPaidException(Exception):
    pass


@app.exception_handler(RequiresLoginException)
async def requires_login_handler(request: Request, exc: RequiresLoginException):
    return RedirectResponse(url="/login", status_code=303)


@app.exception_handler(RequiresPaidException)
async def requires_paid_handler(request: Request, exc: RequiresPaidException):
    return TEMPLATES.TemplateResponse(request, "paywall.html", {
        "request": request, "app_name": APP_NAME,
    }, status_code=402)


def get_current_user(request: Request, db: Session = Depends(get_db)) -> dbmodels.User:
    """Return the acting user with real session checking.

    Open mode (REQUIRE_AUTH=0): falls back to the sentinel guest user so e2e tests pass perfectly.
    Auth mode (REQUIRE_AUTH=1): checks request.session['user_id'].
    """
    user_id = request.session.get("user_id")
    if user_id:
        user = db.get(dbmodels.User, user_id)
        if user:
            return user

    if REQUIRE_AUTH:
        raise RequiresLoginException()

    user = db.query(dbmodels.User).filter_by(email=DEFAULT_USER_EMAIL).first()
    if user is None:  # DB not seeded yet
        user = dbmodels.User(email=DEFAULT_USER_EMAIL, plan="paid", is_admin=True)
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def require_paid(user: dbmodels.User = Depends(get_current_user)):
    """Gate for the requirements (results) page. Off unless REQUIRE_PAYMENT=1."""
    if REQUIRE_PAYMENT and user.plan != "paid":
        raise RequiresPaidException()
    return user


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
STATUS_CHOICES = [
    ("pending", "Pending"),
    ("in_progress", "In progress"),
    ("passed", "Passed"),
    ("failed", "Failed"),
    ("not_applicable", "N/A"),
]


def _product_from_form(form: dict) -> ProductInput:
    vtype = form.get("voltage_type", "ac")
    return ProductInput(
        product_name=form.get("product_name") or "Untitled product",
        product_type=form.get("product_type", "other"),
        power_source=form.get("power_source", "ac_mains"),
        specific_product=form.get("specific_product", ""),
        voltage_type=vtype,
        ac_voltage=_fnum(form.get("ac_voltage")) if vtype == "ac" else None,
        dc_voltage=_fnum(form.get("dc_voltage")) if vtype == "dc" else None,
        max_power_w=_fnum(form.get("max_power_w")),
        frequency_hz=form.get("frequency_hz") or None,
        equipment_class=form.get("equipment_class", "unknown"),
        intended_user=form.get("intended_user", "consumer"),
        moving_parts_power=form.get("moving_parts_power", "none"),
        has_heating_elements=form.get("has_heating_elements") == "on",
        outdoor_rated=form.get("outdoor_rated") == "on",
        rohs_category=form.get("rohs_category", "unknown"),
        max_internal_frequency_mhz=_fnum(form.get("max_internal_frequency_mhz")),
        environment=form.get("environment", "residential"),
        wireless_technologies=form.get("wireless_technologies") or [],
        wired_signal_ports=form.get("wired_signal_ports") == "on",
        body_worn=form.get("body_worn") == "on",
        has_battery=form.get("has_battery") == "on",
        battery_type=form.get("battery_type", ""),
        battery_capacity_kwh=_fnum(form.get("battery_capacity_kwh")),
        packaging_type=form.get("packaging_type", ""),
        packaging_material=form.get("packaging_material", ""),
        has_digital_elements=form.get("has_digital_elements") == "on",
        has_network_connection=form.get("has_network_connection") == "on",
        contains_ai_system=form.get("contains_ai_system") == "on",
        ai_risk_tier=form.get("ai_risk_tier", "none"),
    )


def _fnum(v) -> Optional[float]:
    if v in (None, "", "None"):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _assessment(db: Session, product: ProductInput):
    """Run the engine using DB-sourced standards."""
    return assess(product, load_directives(), load_standards(db), load_schema())


def _records_map(db: Session, project_id: int) -> dict:
    """Map 'standard_id::test_id' -> TestRecord for a project."""
    rows = db.query(dbmodels.TestRecord).filter_by(project_id=project_id).all()
    return {f"{r.standard_id}::{r.test_id}": r for r in rows}


def _test_entry(test, standard_id: str, find_fn):
    """Create a view-level test dict with dedup key and record lookup."""
    key = _dedup_key(test.name, test.id)
    rec = find_fn(key)
    status = rec.status if rec else "pending"
    return {
        "id": test.id,
        "name": test.name,
        "description": test.description,
        "procedure": getattr(test, "procedure", None) or "",
        "equipment": getattr(test, "equipment", None) or [],
        "pass_criteria": getattr(test, "pass_criteria", None) or "",
        "notes": test.notes,
        "dedup_key": key,
        "standard_id": standard_id,
        "status": status,
        "status_label": dict(STATUS_CHOICES).get(status, status.replace("_", " ")),
        "record_id": rec.id if rec else None,
        "attachment_count": len(rec.attachments) if rec else 0,
        "also_satisfies": [],
    }


def build_view(report, records_map: dict) -> dict:
    """Build the template view with Part 1/Part 2 merging and cross-standard dedup.

    Three transformations:
      1. ORDER   — Part 1 (parent) standards come before Part 2 (inheriting).
      2. MERGE   — when a Part 2 and its Part 1 parent are both applicable they
                   are combined into ONE accordion.  Part 2 tests override
                   Part 1 tests that have the same dedup_key (product-specific
                   version wins).  New Part 2 tests are appended.
      3. DEDUP   — tests are deduplicated GLOBALLY across all directives so the
                   same physical test (e.g. ESD per EN 61000-4-2) appears once.
                   The first occurrence (LVD → EMC → RED) wins; later duplicates
                   are noted as "also satisfies" on the original.
    """
    # --- Build source map: dedup_key -> [(standard_id, test_id), ...] ---
    # This lets us find a saved record regardless of which standard the test
    # was originally stored under.
    source_map: dict[str, list] = {}
    for d in report.applicable_directives:
        for st in d.standards:
            for t in st.tests:
                key = _dedup_key(t.name, t.id)
                pair = (st.id, t.id)
                lst = source_map.setdefault(key, [])
                if pair not in lst:
                    lst.append(pair)

    def find_record(dedup_key: str):
        for sid, tid in source_map.get(dedup_key, []):
            rec = records_map.get(f"{sid}::{tid}")
            if rec:
                return rec
        return None

    # --- Process directives ---
    directives: list[dict] = []
    global_seen: dict[str, tuple] = {}  # dedup_key -> (dir_i, grp_i, test_i)

    for di, d in enumerate(report.applicable_directives):
        part1 = [st for st in d.standards if not getattr(st, "inherits_from", None)]
        part2 = [st for st in d.standards if getattr(st, "inherits_from", None)]

        # --- Build merged groups (Part 1 first, then standalone Part 2) ---
        groups: list[dict] = []
        consumed_parents: set[str] = set()
        orphan_part2: list = []  # Part 2 without parent in this directive

        # Merge Part 2 standards with their Part 1 parents
        for p2 in part2:
            parent = next((p for p in part1 if p.id == p2.inherits_from), None)

            if parent:
                consumed_parents.add(parent.id)
                merged_tests: list[dict] = []
                seen_local: dict[str, int] = {}

                # Part 1 tests as the base
                for t in parent.tests:
                    entry = _test_entry(t, parent.id, find_record)
                    seen_local[entry["dedup_key"]] = len(merged_tests)
                    merged_tests.append(entry)

                # Part 2 overrides / additions
                for t in p2.tests:
                    entry = _test_entry(t, p2.id, find_record)
                    key = entry["dedup_key"]
                    if key in seen_local:
                        idx = seen_local[key]
                        entry["modified_by_part2"] = True
                        merged_tests[idx] = entry
                    else:
                        seen_local[key] = len(merged_tests)
                        merged_tests.append(entry)

                groups.append({
                    "id": parent.id,
                    "title": f"{parent.title} + {p2.title}",
                    "scope": parent.scope,
                    "note": (f"Combined: {parent.title} (base) + {p2.title} "
                             f"(product-specific). Part 2 requirements override "
                             f"Part 1 where they differ."),
                    "merged": True,
                    "red_article": getattr(parent, "red_article", None) or getattr(p2, "red_article", None),
                    "tests": merged_tests,
                })
            else:
                orphan_part2.append(p2)

        # Add standalone Part 1 standards (not consumed by any Part 2)
        for p1 in part1:
            if p1.id not in consumed_parents:
                groups.append({
                    "id": p1.id,
                    "title": p1.title,
                    "scope": p1.scope,
                    "note": p1.note,
                    "merged": False,
                    "red_article": getattr(p1, "red_article", None),
                    "tests": [_test_entry(t, p1.id, find_record) for t in p1.tests],
                })

        for p2 in orphan_part2:
            groups.append({
                "id": p2.id,
                "title": p2.title,
                "scope": p2.scope,
                "note": p2.note,
                "merged": False,
                "red_article": getattr(p2, "red_article", None),
                "inherits_from": p2.inherits_from,
                "tests": [_test_entry(t, p2.id, find_record) for t in p2.tests],
            })

        # Append directive entry FIRST so directives[di] exists during dedup
        # Get directive details from directives.json for the modal
        dir_defs = load_directives()["directives"]
        dir_def = next((dd for dd in dir_defs if dd["id"] == d.id), {})
        
        directive_entry = {
            "id": d.id, "name": d.name, "reason": d.reason,
            "ce_ref": d.ce_ref, "ukca_ref": d.ukca_ref,
            "conformity": getattr(d, "conformity", {}),
            "rohs_exempt": d.id == "ROHS" and report.derived.get("rohs_exempt", False),
            "standards": groups,
            "scope": dir_def.get("summary", ""),
            "essential_reqs": dir_def.get("essential_requirements", []),
            "exclusions": dir_def.get("exclusions_note", ""),
            "ce_full": dir_def.get("ce", {}).get("ref", ""),
            "ukca_full": dir_def.get("ukca", {}).get("ref", ""),
        }
        directives.append(directive_entry)

        # --- Global dedup across ALL directives ---
        for gi, group in enumerate(groups):
            deduped: list[dict] = []
            for t in group["tests"]:
                key = t["dedup_key"]
                if key in global_seen:
                    # Already shown in an earlier directive/standard — annotate
                    pdi, pgi, pti = global_seen[key]
                    directives[pdi]["standards"][pgi]["tests"][pti].setdefault(
                        "also_satisfies", []).append(f"{d.name} · {group['title']}")
                else:
                    global_seen[key] = (di, gi, len(deduped))
                    deduped.append(t)
            group["tests"] = deduped

    # --- Summary ---
    total_unique = sum(len(g["tests"]) for d in directives for g in d["standards"])
    total_original = report.summary.tests_total
    passed = sum(1 for d in directives for g in d["standards"]
                 for t in g["tests"] if t["status"] == "passed")
    na_count = sum(1 for d in directives for g in d["standards"]
                   for t in g["tests"] if t["status"] == "not_applicable")
    # Tests that genuinely need doing = unique tests minus those marked N/A.
    total_applied = total_unique - na_count

    # Build DoC listing guidance
    doc_directives = []
    for d in directives:
        if d["id"] == "WEEE":
            doc_directives.append({"id": d["id"], "name": d["name"], "on_doc": False,
                "note": "Not listed on EU DoC - register with WEEE compliance scheme + bin marking"})
        elif d["id"] == "GPSR" and len(directives) > 2:
            doc_directives.append({"id": d["id"], "name": d["name"], "on_doc": False,
                "note": "Not listed on EU DoC when other CE directives apply - supplements only"})
        else:
            doc_directives.append({"id": d["id"], "name": d["name"], "on_doc": True,
                "note": "List on the EU Declaration of Conformity"})

    return {
        "summary": {
            "directives_applicable": report.summary.directives_applicable,
            "standards_total": report.summary.standards_total,
            "tests_total": total_unique,
            "passed": passed,
            "na_count": na_count,
            "total_applied": total_applied,
            "original_tests": total_original,
            "duplicates_removed": total_original - total_unique,
        },
        "doc_guidance": doc_directives,
        "product": report.product.model_dump(),
        "derived": report.derived,
        "warnings": report.warnings,
        "directives": directives,
        "not_applicable": [
            {"id": d.id, "name": d.name, "reason": d.reason,
             "ce_ref": d.ce_ref, "ukca_ref": d.ukca_ref}
            for d in report.not_applicable_directives
        ],
    }


def _fmt_filter(value):
    import datetime
    if isinstance(value, datetime.datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return value


TEMPLATES.env.filters["fmt"] = _fmt_filter


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
@app.on_event("startup")
def _startup():
    init_db()


# --------------------------------------------------------------------------- #
# Auth, Registration & Pricing Routes
# --------------------------------------------------------------------------- #
@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return TEMPLATES.TemplateResponse(request, "login.html", {
        "request": request, "app_name": APP_NAME, "error": None,
    })


@app.post("/login")
async def login_post(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    email = form.get("email", "").strip()
    password = form.get("password", "").strip()
    user = db.query(dbmodels.User).filter_by(email=email).first()
    # Simple verification for demo/SaaS architecture
    if not user or user.password_hash != password:
        return TEMPLATES.TemplateResponse(request, "login.html", {
            "request": request, "app_name": APP_NAME, "error": "Invalid email or password.",
        }, status_code=400)
    request.session["user_id"] = user.id
    return RedirectResponse(url="/", status_code=303)


@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    return TEMPLATES.TemplateResponse(request, "register.html", {
        "request": request, "app_name": APP_NAME, "error": None,
    })


@app.post("/register")
async def register_post(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    email = form.get("email", "").strip()
    password = form.get("password", "").strip()
    if not email or not password:
        return TEMPLATES.TemplateResponse(request, "register.html", {
            "request": request, "app_name": APP_NAME, "error": "Email and password are required.",
        }, status_code=400)
    if db.query(dbmodels.User).filter_by(email=email).first():
        return TEMPLATES.TemplateResponse(request, "register.html", {
            "request": request, "app_name": APP_NAME, "error": "Email is already registered.",
        }, status_code=400)
    user = dbmodels.User(email=email, password_hash=password, plan="free", is_admin=False)
    db.add(user)
    db.commit()
    db.refresh(user)
    request.session["user_id"] = user.id
    return RedirectResponse(url="/", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=303)


@app.get("/pricing", response_class=HTMLResponse)
def pricing_page(request: Request, user=Depends(get_current_user)):
    return TEMPLATES.TemplateResponse(request, "pricing.html", {
        "request": request, "app_name": APP_NAME, "user": user,
    })


@app.get("/mock-checkout")
def mock_checkout(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Simulate successful payment checkout."""
    user.plan = "paid"
    db.commit()
    return RedirectResponse(url="/?upgraded=1", status_code=303)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    projects = (
        db.query(dbmodels.Project)
        .filter_by(owner_id=user.id)
        .order_by(dbmodels.Project.updated_at.desc())
        .all()
    )
    rows = []
    for p in projects:
        product = ProductInput(**json.loads(p.product_json))
        report = _assessment(db, product)
        records = _records_map(db, p.id)
        passed = sum(1 for r in records.values() if r.status == "passed")
        rows.append({
            "project": p,
            "product": product,
            "summary": report.summary,
            "passed": passed,
            "total": sum(1 for r in records.values()),
        })
    return TEMPLATES.TemplateResponse(request, "dashboard.html", {
        "request": request, "app_name": APP_NAME, "projects": rows,
        "require_auth": REQUIRE_AUTH, "require_payment": REQUIRE_PAYMENT,
        "user": user,
    })


@app.get("/projects/new", response_class=HTMLResponse)
def new_project(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    schema = load_schema()
    part2_groups = get_part2_options(db)
    return TEMPLATES.TemplateResponse(request, "project_form.html", {
        "request": request, "app_name": APP_NAME, "schema": schema,
        "help": schema.get("field_help", {}),
        "part2_groups": part2_groups,
        "product": None, "action": "/projects", "title": "New product assessment",
        "user": user,
    })


@app.post("/projects")
async def create_project(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    form = dict(await request.form())
    form["wireless_technologies"] = (await request.form()).getlist("wireless_technologies")
    product = _product_from_form(form)
    project = dbmodels.Project(
        owner_id=user.id,
        name=product.product_name,
        product_json=product.model_dump_json(),
    )
    db.add(project)
    db.commit()
    return RedirectResponse(url=f"/projects/{project.id}", status_code=303)


@app.get("/projects/{project_id}/edit", response_class=HTMLResponse)
def edit_project(project_id: int, request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    product = ProductInput(**json.loads(project.product_json))
    schema = load_schema()
    part2_groups = get_part2_options(db)
    return TEMPLATES.TemplateResponse(request, "project_form.html", {
        "request": request, "app_name": APP_NAME, "schema": schema,
        "help": schema.get("field_help", {}),
        "part2_groups": part2_groups,
        "product": product, "action": f"/projects/{project_id}", "title": "Edit product details",
        "user": user,
    })


@app.post("/projects/{project_id}")
async def update_project(project_id: int, request: Request, db: Session = Depends(get_db)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    form = dict(await request.form())
    form["wireless_technologies"] = (await request.form()).getlist("wireless_technologies")
    product = _product_from_form(form)
    project.name = product.product_name
    project.product_json = product.model_dump_json()
    db.commit()
    return RedirectResponse(url=f"/projects/{project_id}", status_code=303)


@app.post("/projects/{project_id}/delete")
def delete_project(project_id: int, db: Session = Depends(get_db)):
    project = db.get(dbmodels.Project, project_id)
    if project:
        db.delete(project)
        db.commit()
    return RedirectResponse(url="/", status_code=303)


@app.get("/projects/{project_id}", response_class=HTMLResponse)
def project_detail(project_id: int, request: Request, db: Session = Depends(get_db), user=Depends(require_paid)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    product = ProductInput(**json.loads(project.product_json))
    report = _assessment(db, product)
    view = build_view(report, _records_map(db, project.id))
    return TEMPLATES.TemplateResponse(request, "project_detail.html", {
        "request": request, "app_name": APP_NAME, "project": project,
        "view": view, "status_choices": STATUS_CHOICES, "user": user,
    })


@app.get("/projects/{project_id}/export/json")
def export_json(project_id: int, db: Session = Depends(get_db), user=Depends(require_paid)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    product = ProductInput(**json.loads(project.product_json))
    report = _assessment(db, product)
    view = build_view(report, _records_map(db, project.id))
    return JSONResponse(content={
        "project_id": project.id,
        "project_name": project.name,
        "product": view["product"],
        "summary": view["summary"],
        "directives": view["directives"],
        "warnings": view["warnings"],
    })


@app.get("/projects/{project_id}/export/csv")
def export_csv(project_id: int, db: Session = Depends(get_db), user=Depends(require_paid)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    product = ProductInput(**json.loads(project.product_json))
    report = _assessment(db, product)
    records_map = _records_map(db, project.id)
    view = build_view(report, records_map)

    import io, csv
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Directive", "Standard", "Test ID", "Test Name", "Status", "Test Date", "Lab", "Results Summary", "Notes"])
    for d in view["directives"]:
        for st in d["standards"]:
            for t in st["tests"]:
                rec = records_map.get(f"{st['id']}::{t['id']}")
                test_date = rec.test_date if rec else ""
                lab = rec.lab if rec else ""
                results_summary = rec.results_summary if rec else ""
                notes = rec.notes if rec else ""
                writer.writerow([d["name"], st["title"], t["id"], t["name"], t["status_label"], test_date, lab, results_summary, notes])

    headers = {"Content-Disposition": f'attachment; filename="project_{project_id}_compliance_report.csv"'}
    return PlainTextResponse(output.getvalue(), media_type="text/csv", headers=headers)


@app.get("/projects/{project_id}/print-report", response_class=HTMLResponse)
def print_report(project_id: int, request: Request, db: Session = Depends(get_db), user=Depends(require_paid)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    product = ProductInput(**json.loads(project.product_json))
    report = _assessment(db, product)
    view = build_view(report, _records_map(db, project.id))
    meta = json.loads(project.meta_json or "{}")
    return TEMPLATES.TemplateResponse(request, "print_report.html", {
        "request": request, "app_name": APP_NAME, "project": project,
        "view": view, "product": product, "meta": meta, "user": user,
    })


@app.post("/projects/{project_id}/tests/{standard_id}/{test_id}/status")
async def set_test_status(project_id: int, standard_id: str, test_id: str,
                    request: Request, db: Session = Depends(get_db)):
    """Quick status set from the project page.

    Accepts an explicit ``status`` field (passed / not_applicable / pending /
    failed / in_progress) so the inline N/A and pass buttons can each set a
    precise state.  For backward-compatibility a bare ``passed=on`` checkbox
    toggle still maps to passed<->pending - BUT a pass toggle is REFUSED when
    the test is currently ``not_applicable``, so a deliberately-set N/A can
    never be silently overwritten by a stray click (the user must reset to
    pending first).
    """
    form = await request.form()
    rec = db.query(dbmodels.TestRecord).filter_by(
        project_id=project_id, standard_id=standard_id, test_id=test_id).first()

    new_status = (form.get("status") or "").strip()
    if not new_status:
        # Legacy checkbox: passed=on -> passed, else pending.
        new_status = "passed" if form.get("passed") == "on" else "pending"

    current = rec.status if rec else "pending"

    # Protect a deliberate N/A from being flipped to "passed" by the old
    # checkbox semantics. An explicit status= field (from the buttons) is
    # always honoured.
    if new_status == "passed" and current == "not_applicable" and not form.get("status"):
        new_status = "not_applicable"

    if rec is None:
        rec = dbmodels.TestRecord(project_id=project_id, directive_id="",
                                  standard_id=standard_id, test_id=test_id)
        db.add(rec)
    rec.status = new_status
    db.commit()
    return RedirectResponse(url=f"/projects/{project_id}#t-{standard_id}-{test_id}", status_code=303)


@app.post("/projects/{project_id}/bulk-status")
async def bulk_set_status(project_id: int, request: Request, db: Session = Depends(get_db)):
    """Set the same status on many tests at once from the project page.

    Form fields:
      status   target status (e.g. not_applicable / passed / pending)
      tests    repeated values "standard_id::test_id"
      anchor   optional fragment to return to
    """
    form = await request.form()
    target = (form.get("status") or "").strip()
    if target not in dict(STATUS_CHOICES):
        raise HTTPException(400, f"Invalid status: {target}")
    pairs = form.getlist("tests")
    count = 0
    for pair in pairs:
        if "::" not in pair:
            continue
        sid, tid = pair.split("::", 1)
        rec = db.query(dbmodels.TestRecord).filter_by(
            project_id=project_id, standard_id=sid, test_id=tid).first()
        if rec is None:
            rec = dbmodels.TestRecord(project_id=project_id, directive_id="",
                                      standard_id=sid, test_id=tid)
            db.add(rec)
        rec.status = target
        count += 1
    db.commit()
    anchor = (form.get("anchor") or "").strip()
    frag = f"#{anchor}" if anchor else ""
    return RedirectResponse(url=f"/projects/{project_id}{frag}", status_code=303)


@app.get("/projects/{project_id}/tests/{standard_id}/{test_id}", response_class=HTMLResponse)
def test_detail(project_id: int, standard_id: str, test_id: str,
                request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    product = ProductInput(**json.loads(project.product_json))
    report = _assessment(db, product)

    # Locate this test within the report to show its name/description.
    directive_of, test_obj, std_obj = None, None, None
    for d in report.applicable_directives:
        for st in d.standards:
            if st.id == standard_id:
                for t in st.tests:
                    if t.id == test_id:
                        directive_of, std_obj, test_obj = d, st, t
                        break
    if test_obj is None:
        raise HTTPException(404, "Test not applicable to this product.")

    rec = db.query(dbmodels.TestRecord).filter_by(
        project_id=project_id, standard_id=standard_id, test_id=test_id).first()
    if rec is None:
        rec = dbmodels.TestRecord(project_id=project_id, directive_id=directive_of.id,
                                  standard_id=standard_id, test_id=test_id)

    return TEMPLATES.TemplateResponse(request, "test_detail.html", {
        "request": request, "app_name": APP_NAME, "project": project,
        "directive": directive_of, "standard": std_obj, "test": test_obj,
        "record": rec, "status_choices": STATUS_CHOICES, "user": user,
    })


@app.post("/projects/{project_id}/tests/{standard_id}/{test_id}")
async def update_test(project_id: int, standard_id: str, test_id: str, request: Request,
                db: Session = Depends(get_db)):
    form = await request.form()
    rec = db.query(dbmodels.TestRecord).filter_by(
        project_id=project_id, standard_id=standard_id, test_id=test_id).first()
    if rec is None:
        rec = dbmodels.TestRecord(project_id=project_id, directive_id="", standard_id=standard_id, test_id=test_id)
        db.add(rec)
    rec.status = form.get("status", "pending")
    rec.lab = form.get("lab", "")
    rec.test_date = form.get("test_date", "")
    rec.results_summary = form.get("results_summary", "")
    rec.notes = form.get("notes", "")
    db.commit()
    return RedirectResponse(url=f"/projects/{project_id}/tests/{standard_id}/{test_id}", status_code=303)


@app.post("/projects/{project_id}/tests/{standard_id}/{test_id}/upload")
async def upload_attachment(project_id: int, standard_id: str, test_id: str,
                            db: Session = Depends(get_db), file: UploadFile = File(...)):
    rec = db.query(dbmodels.TestRecord).filter_by(
        project_id=project_id, standard_id=standard_id, test_id=test_id).first()
    if rec is None:
        rec = dbmodels.TestRecord(project_id=project_id, directive_id="", standard_id=standard_id, test_id=test_id)
        db.add(rec)
        db.commit()
        db.refresh(rec)

    dest_dir = UPLOAD_DIR / f"project_{project_id}" / f"test_{rec.id}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "upload").name
    dest = dest_dir / safe_name
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    att = dbmodels.TestAttachment(
        test_record_id=rec.id, filename=safe_name,
        stored_path=str(dest.relative_to(UPLOAD_DIR)),
        content_type=file.content_type or "", size_bytes=dest.stat().st_size,
    )
    db.add(att)
    db.commit()
    return RedirectResponse(url=f"/projects/{project_id}/tests/{standard_id}/{test_id}", status_code=303)


@app.get("/projects/{project_id}/tests/{standard_id}/{test_id}/attachment/{aid}")
def download_attachment(project_id: int, standard_id: str, test_id: str, aid: int,
                        db: Session = Depends(get_db)):
    att = db.get(dbmodels.TestAttachment, aid)
    if not att or not att.test_record_id:
        raise HTTPException(404)
    from fastapi.responses import FileResponse
    path = UPLOAD_DIR / att.stored_path
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, filename=att.filename)


@app.get("/projects/{project_id}/tests/{standard_id}/{test_id}/view/{aid}")
def view_attachment(project_id: int, standard_id: str, test_id: str, aid: int,
                    db: Session = Depends(get_db)):
    """Serve a file for inline viewing (images, PDFs display in browser)."""
    att = db.get(dbmodels.TestAttachment, aid)
    if not att or not att.test_record_id:
        raise HTTPException(404)
    from fastapi.responses import FileResponse
    path = UPLOAD_DIR / att.stored_path
    if not path.exists():
        raise HTTPException(404)
    # Determine media type from filename
    ext = path.suffix.lower()
    media_types = {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
        ".svg": "image/svg+xml",
        ".pdf": "application/pdf",
        ".csv": "text/csv", ".txt": "text/plain",
    }
    media_type = media_types.get(ext, "application/octet-stream")
    # Do NOT pass filename — that forces Content-Disposition: attachment
    # which makes the browser download instead of displaying inline.
    return FileResponse(str(path), media_type=media_type)


@app.get("/projects/{project_id}/techfile/{item_id}/view/{aid}")
def view_tech_attachment(project_id: int, item_id: int, aid: int,
                         db: Session = Depends(get_db)):
    """Serve a tech file attachment for inline viewing."""
    att = db.get(dbmodels.TechFileAttachment, aid)
    if not att:
        raise HTTPException(404)
    path = UPLOAD_DIR / att.stored_path
    if not path.exists():
        raise HTTPException(404)
    ext = path.suffix.lower()
    media_types = {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
        ".svg": "image/svg+xml",
        ".pdf": "application/pdf",
        ".csv": "text/csv", ".txt": "text/plain",
    }
    media_type = media_types.get(ext, "application/octet-stream")
    # Do NOT pass filename — inline display, not download
    return FileResponse(str(path), media_type=media_type)


@app.post("/projects/{project_id}/tests/{standard_id}/{test_id}/attachment/{aid}/delete")
def delete_attachment(project_id: int, standard_id: str, test_id: str, aid: int,
                      db: Session = Depends(get_db)):
    att = db.get(dbmodels.TestAttachment, aid)
    if att:
        path = UPLOAD_DIR / att.stored_path
        if path.exists():
            path.unlink()
        db.delete(att)
        db.commit()
    return RedirectResponse(url=f"/projects/{project_id}/tests/{standard_id}/{test_id}", status_code=303)


# --------------------------------------------------------------------------- #
# Project status & metadata (for DoC generation)
# --------------------------------------------------------------------------- #
@app.post("/projects/{project_id}/status")
def set_project_status(project_id: int, request: Request, db: Session = Depends(get_db)):
    form = request.form()
    project = db.get(dbmodels.Project, project_id)
    if project:
        project.status = form.get("status", "draft")
        db.commit()
    return RedirectResponse(url=f"/projects/{project_id}", status_code=303)


@app.get("/projects/{project_id}/meta", response_class=HTMLResponse)
def project_meta(project_id: int, request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    meta = json.loads(project.meta_json or "{}")
    return TEMPLATES.TemplateResponse(request, "project_meta.html", {
        "request": request, "app_name": APP_NAME, "project": project, "meta": meta, "user": user,
    })


@app.post("/projects/{project_id}/meta")
async def save_project_meta(project_id: int, request: Request, db: Session = Depends(get_db)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    form = await request.form()
    meta = {
        "manufacturer_name": form.get("manufacturer_name", ""),
        "manufacturer_address": form.get("manufacturer_address", ""),
        "manufacturer_country": form.get("manufacturer_country", ""),
        "product_model": form.get("product_model", ""),
        "product_type_desc": form.get("product_type_desc", ""),
        "serial_or_batch": form.get("serial_or_batch", ""),
        "brand_name": form.get("brand_name", ""),
        "tech_file_location": form.get("tech_file_location", ""),
        "doc_number": form.get("doc_number", ""),
        "signatory_name": form.get("signatory_name", ""),
        "signatory_role": form.get("signatory_role", ""),
        "signatory_place": form.get("signatory_place", ""),
        "signatory_date": form.get("signatory_date", ""),
        "notified_body_name": form.get("notified_body_name", ""),
        "notified_body_number": form.get("notified_body_number", ""),
        "nb_certificate_ref": form.get("nb_certificate_ref", ""),
    }
    project.meta_json = json.dumps(meta)
    db.commit()
    return RedirectResponse(url=f"/projects/{project_id}/doc", status_code=303)


# --------------------------------------------------------------------------- #
# Declaration of Conformity
# --------------------------------------------------------------------------- #
def _doc_data(db: Session, project: dbmodels.Project):
    """Build the data needed for the Declaration of Conformity."""
    product = ProductInput(**json.loads(project.product_json))
    report = _assessment(db, product)
    view = build_view(report, _records_map(db, project.id))
    meta = json.loads(project.meta_json or "{}")
    total = view["summary"]["total_applied"]
    passed = view["summary"]["passed"]

    # Collect applied standards, deduplicating across directives.
    # A standard appearing under multiple directives (e.g. EN 62368-1 under
    # both LVD and RED_SAFETY) is merged into ONE entry listing all references.
    # RoHS/WEEE/GPSR are kept separate from technical testing standards.
    seen_base = {}
    testing_standards = []
    other_standards = []

    for d in view["directives"]:
        if d.get("rohs_exempt"):
            continue
        for st in d["standards"]:
            base_id = st["id"]
            base_title = st["title"]
            raw_inh = st.get("inherits_from")
            if raw_inh:
                base_id = raw_inh

            red_art = st.get("red_article", "")
            ref = d["name"]
            if red_art:
                ref = f"{d['name']} Art. {red_art}"
            elif d["id"] in ("LVD", "EMC"):
                ref = d["name"]

            if base_id in seen_base:
                entry = seen_base[base_id]
                entry["references"].append(ref)
                if red_art:
                    entry["red_articles"] = sorted(set(entry.get("red_articles", []) + [red_art]))
            else:
                clean_title = base_title.split(" (RED")[0] if "RED" in base_title else base_title
                entry = {
                    "title": clean_title,
                    "base_id": base_id,
                    "references": [ref],
                    "red_articles": [red_art] if red_art else [],
                }
                seen_base[base_id] = entry
                if d["id"] in ("ROHS", "WEEE", "GPSR"):
                    other_standards.append(entry)
                else:
                    testing_standards.append(entry)

    # Sort testing standards: RED Art 3.1(a) first, then 3.1(b), then 3.1(c),
    # then non-RED standards (LVD, EMC).
    def _sort_key(entry):
        arts = entry.get("red_articles", [])
        if "3.1(a)" in arts: return (0, entry["title"])
        if "3.1(b)" in arts: return (1, entry["title"])
        if "3.1(c)" in arts: return (2, entry["title"])
        return (3, entry["title"])
    testing_standards.sort(key=_sort_key)

    # Build RED article breakdown
    red_articles = []
    red_dir = next((d for d in view["directives"] if d["id"] == "RED"), None)
    if red_dir:
        article_defs = {
            "3.1(a)": "Protection of health and safety of persons and domestic animals",
            "3.1(b)": "Adequate level of electromagnetic compatibility (EMC)",
            "3.1(c)": "Effective use of radio spectrum so as to avoid harmful interference",
        }
        for article in ["3.1(a)", "3.1(b)", "3.1(c)"]:
            arts_stds = [s for s in testing_standards if article in s.get("red_articles", [])]
            if arts_stds:
                red_articles.append({
                    "article": article,
                    "description": article_defs.get(article, ""),
                    "standards": [s["title"] for s in arts_stds],
                })

    doc_directives = []
    for dg in view["doc_guidance"]:
        if dg["on_doc"]:
            d = next((x for x in view["directives"] if x["id"] == dg["id"]), None)
            doc_directives.append({
                "name": dg["name"],
                "ce_ref": d["ce_ref"] if d else "",
                "ukca_ref": d["ukca_ref"] if d else "",
                "is_red": dg["id"] == "RED",
            })

    return {
        "product": product,
        "view": view,
        "meta": meta,
        "project": project,
        "testing_standards": testing_standards,
        "other_standards": other_standards,
        "doc_directives": doc_directives,
        "red_articles": red_articles,
        "is_complete": project.status == "complete",
        "all_tests_passed": total > 0 and passed == total,
        "passed": passed,
        "total": total,
    }


@app.get("/projects/{project_id}/doc", response_class=HTMLResponse)
def view_doc(project_id: int, request: Request, db: Session = Depends(get_db)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    data = _doc_data(db, project)
    return TEMPLATES.TemplateResponse(request, "doc.html", {
        "request": request, "app_name": APP_NAME, **data,
    })


# --------------------------------------------------------------------------- #
# Technical Construction File
# --------------------------------------------------------------------------- #
TECH_FILE_SECTIONS = [
    ("product_description", "Product description & technical specification",
     "Description of the product, its intended use, technical ratings and key features."),
    ("design_drawings", "Design drawings & schematics",
     "Block diagrams, circuit schematics, PCB layouts, mechanical drawings, BOM."),
    ("risk_assessment", "Risk assessment (EN ISO 12100 or equivalent)",
     "Hazard identification, risk estimation and risk reduction documentation."),
    ("test_reports", "Test reports & evidence",
     "All test reports from accredited labs demonstrating compliance with each applied standard."),
    ("labels_markings", "Labels, markings & rating plate",
     "Product label design showing CE/UKCA mark, warnings, ratings, model and manufacturer info."),
    ("user_instructions", "User instructions & safety information",
     "Instructions for safe installation, operation, maintenance and disposal in the language(s) of the target market."),
    ("bom_materials", "Bill of Materials & material declarations",
     "Complete BOM with supplier material declarations (RoHS), REACH SVHC screening results."),
    ("quality_control", "Quality control & production procedures",
     "Manufacturing quality control procedures, traceability, batch records."),
    ("declaration", "EU/UK Declaration of Conformity",
     "Signed Declaration of Conformity referencing all applicable directives and standards."),
    ("supplied_items", "Supplied accessories & packaging",
     "List of supplied accessories, packaging compliance, user information provided."),
]


def _ensure_tech_items(db: Session, project_id: int):
    """Create tech file section rows if they don't exist yet."""
    for key, name, desc in TECH_FILE_SECTIONS:
        existing = db.query(dbmodels.TechFileItem).filter_by(
            project_id=project_id, section_key=key).first()
        if existing is None:
            db.add(dbmodels.TechFileItem(
                project_id=project_id, section_key=key,
                section_name=name, description=desc))
    db.commit()


@app.get("/projects/{project_id}/techfile", response_class=HTMLResponse)
def tech_file(project_id: int, request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = db.get(dbmodels.Project, project_id)
    if not project:
        raise HTTPException(404)
    _ensure_tech_items(db, project_id)
    items = db.query(dbmodels.TechFileItem).filter_by(
        project_id=project_id).order_by(dbmodels.TechFileItem.id).all()

    # Auto-populate the product description from assessment data
    product = ProductInput(**json.loads(project.product_json))
    report = _assessment(db, product)

    return TEMPLATES.TemplateResponse(request, "tech_file.html", {
        "request": request, "app_name": APP_NAME, "project": project,
        "items": items, "product": product, "report": report, "user": user,
    })


@app.post("/projects/{project_id}/techfile/{item_id}")
async def update_tech_item(project_id: int, item_id: int, request: Request,
                           db: Session = Depends(get_db)):
    item = db.get(dbmodels.TechFileItem, item_id)
    if not item or item.project_id != project_id:
        raise HTTPException(404)
    form = await request.form()
    item.status = form.get("status", "pending")
    item.content = form.get("content", "")
    db.commit()
    return RedirectResponse(url=f"/projects/{project_id}/techfile#item-{item_id}", status_code=303)


@app.post("/projects/{project_id}/techfile/{item_id}/upload")
async def upload_tech_file(project_id: int, item_id: int,
                           db: Session = Depends(get_db), file: UploadFile = File(...)):
    item = db.get(dbmodels.TechFileItem, item_id)
    if not item or item.project_id != project_id:
        raise HTTPException(404)
    dest_dir = UPLOAD_DIR / f"project_{project_id}" / f"tech_{item.id}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "upload").name
    dest = dest_dir / safe_name
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    db.add(dbmodels.TechFileAttachment(
        item_id=item.id, filename=safe_name,
        stored_path=str(dest.relative_to(UPLOAD_DIR)),
        content_type=file.content_type or "", size_bytes=dest.stat().st_size,
    ))
    db.commit()
    return RedirectResponse(url=f"/projects/{project_id}/techfile#item-{item_id}", status_code=303)


@app.get("/projects/{project_id}/techfile/{item_id}/attachment/{aid}")
def download_tech_attachment(project_id: int, item_id: int, aid: int,
                             db: Session = Depends(get_db)):
    """Download a tech file attachment (forces download, not inline)."""
    att = db.get(dbmodels.TechFileAttachment, aid)
    if not att:
        raise HTTPException(404)
    from fastapi.responses import FileResponse
    path = UPLOAD_DIR / att.stored_path
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(str(path), filename=att.filename)


@app.post("/projects/{project_id}/techfile/{item_id}/attachment/{aid}/delete")
def delete_tech_attachment(project_id: int, item_id: int, aid: int,
                           db: Session = Depends(get_db)):
    att = db.get(dbmodels.TechFileAttachment, aid)
    if att:
        path = UPLOAD_DIR / att.stored_path
        if path.exists():
            path.unlink()
        db.delete(att)
        db.commit()
    return RedirectResponse(url=f"/projects/{project_id}/techfile#item-{item_id}", status_code=303)


# --------------------------------------------------------------------------- #
# Admin: Standards management & compliance timeline
# --------------------------------------------------------------------------- #
@app.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    from .config import IMPORT_DIR
    sources = db.query(dbmodels.Standard.source).distinct().all()
    source_counts = []
    for (src,) in sources:
        n = db.query(dbmodels.Standard).filter_by(source=src).count()
        with_dates = db.query(dbmodels.Standard).filter_by(source=src).filter(
            dbmodels.Standard.date_of_withdrawal.isnot(None)).count()
        source_counts.append({"source": src, "count": n, "with_dates": with_dates})

    existing_files = sorted(IMPORT_DIR.glob("*.xls*")) if IMPORT_DIR.exists() else []
    revisions = db.query(dbmodels.StandardRevision).order_by(
        dbmodels.StandardRevision.imported_at.desc()).limit(20).all()

    return TEMPLATES.TemplateResponse(request, "admin.html", {
        "request": request, "app_name": APP_NAME,
        "source_counts": source_counts,
        "existing_files": [f.name for f in existing_files],
        "revisions": revisions, "user": user,
    })


@app.post("/admin/upload-oj")
async def admin_upload_oj(request: Request, db: Session = Depends(get_db),
                          file: UploadFile = File(...)):
    """Upload an XLS/ODS file and show the column-mapping page."""
    from .config import IMPORT_DIR
    from .xls_parser import preview_columns

    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "upload.xlsx").name
    save_path = IMPORT_DIR / safe_name
    with save_path.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    try:
        preview = preview_columns(save_path)
    except Exception as e:
        return TEMPLATES.TemplateResponse(request, "admin.html", {
            "request": request, "app_name": APP_NAME,
            "error": f"Failed to read file: {e}",
            "source_counts": [], "existing_files": [], "revisions": [],
        })

    from .xls_parser import FIELDS
    directives = load_directives()["directives"]
    return TEMPLATES.TemplateResponse(request, "admin_map.html", {
        "request": request, "app_name": APP_NAME,
        "filename": safe_name, "fields": FIELDS,
        "columns": preview["columns"], "guesses": preview["guesses"],
        "num_rows": preview["num_rows"], "header_row_idx": preview["header_row_idx"],
        "directives": directives,
    })


@app.post("/admin/import-oj")
async def admin_import_oj(request: Request, db: Session = Depends(get_db)):
    """Import using the user's explicit column mapping."""
    from .config import IMPORT_DIR
    from .xls_parser import parse_with_mapping

    form = await request.form()
    filename = form.get("filename", "")
    header_row_idx = int(form.get("header_row_idx", "0"))
    directive_mode = form.get("directive_mode", "from_file")
    directive_override = form.get("directive_override", "")

    save_path = IMPORT_DIR / filename
    if not save_path.exists():
        raise HTTPException(404, "Uploaded file not found. Please upload again.")

    mapping = {}
    for field_id in ["standard_ref", "title", "date_effect", "date_withdrawal",
                      "directive", "replaced_by", "notes"]:
        val = form.get(field_id)
        if val and val != "":
            mapping[field_id] = int(val)

    if "standard_ref" not in mapping:
        return TEMPLATES.TemplateResponse(request, "admin.html", {
            "request": request, "app_name": APP_NAME,
            "error": "You must select a column for the standard reference number.",
            "source_counts": [], "existing_files": [], "revisions": [],
        })

    try:
        rows = parse_with_mapping(save_path, mapping, header_row_idx)
    except Exception as e:
        return TEMPLATES.TemplateResponse(request, "admin.html", {
            "request": request, "app_name": APP_NAME,
            "error": f"Failed to parse: {e}",
            "source_counts": [], "existing_files": [], "revisions": [],
        })

    if not rows:
        return TEMPLATES.TemplateResponse(request, "admin.html", {
            "request": request, "app_name": APP_NAME,
            "error": "No standard references found in the selected column.",
            "source_counts": [], "existing_files": [], "revisions": [],
        })

    if directive_mode == "manual" and directive_override:
        for row in rows:
            row["directive"] = directive_override

    from .diff_engine import find_existing_standard
    import_count = 0
    date_count = 0
    curated_updated = 0
    for row in rows:
        sid = row["standard_id"]
        if not sid:
            continue
        s = find_existing_standard(db, sid)
        if s is None:
            directive = row.get("directive", "").upper() or "UNKNOWN"
            s = dbmodels.Standard(
                id=sid, directive=directive,
                title=row.get("title") or sid,
                full_title=row.get("full_title") or row.get("title") or "",
                scope="", applies_under="",
                inherits_from=None,
                source="OJ_upload", notes="")
            db.add(s)
            db.flush()
            import_count += 1
        else:
            # Update existing standard (curated or OJ) with dates and title
            if row.get("title"):
                s.title = row["title"]
            if row.get("full_title") and len(row["full_title"]) > len(s.full_title or ""):
                s.full_title = row["full_title"]
            if directive_mode == "manual" and directive_override:
                s.directive = directive_override
            if s.source != "OJ_upload":
                curated_updated += 1
            import_count += 1

        # Always set dates from the parsed row (empty = clear old value)
        # This ensures that when a newer version has no withdrawal date,
        # any old incorrect date is cleared.
        s.date_of_effect = row.get("date_of_effect") or None
        s.date_of_withdrawal = row.get("date_of_withdrawal") or None
        if row.get("date_of_effect"):
            date_count += 1
        if row.get("date_of_withdrawal"):
            date_count += 1
        if row.get("replaced_by"):
            s.replaced_by = row["replaced_by"]
        db.flush()

    db.add(dbmodels.StandardRevision(
        name=filename, source="OJ_upload", count=import_count,
        notes=f"Parsed {import_count} standards, {date_count} date fields."))
    db.commit()

    return RedirectResponse(url=f"/admin?imported={import_count}&dates={date_count}", status_code=303)


@app.post("/admin/clear-oj")
def admin_clear_oj(db: Session = Depends(get_db)):
    """Delete all standards imported via OJ upload."""
    count = db.query(dbmodels.Standard).filter_by(source="OJ_upload").delete()
    db.query(dbmodels.StandardRevision).filter_by(source="OJ_upload").delete()
    db.commit()
    return RedirectResponse(url=f"/admin?cleared={count}", status_code=303)


@app.get("/admin/standards", response_class=HTMLResponse)
def standards_browser(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Browse all standards, filterable by directive, searchable."""
    from fastapi import Query
    
    selected = request.query_params.get("directive", "")
    query = request.query_params.get("q", "")
    
    # Build query
    q = db.query(dbmodels.Standard)
    if selected:
        q = q.filter(dbmodels.Standard.directive == selected)
    if query:
        like = f"%{query}%"
        q = q.filter(
            dbmodels.Standard.id.like(like) |
            dbmodels.Standard.title.like(like) |
            dbmodels.Standard.full_title.like(like)
        )
    
    all_stds = q.order_by(dbmodels.Standard.directive, dbmodels.Standard.id).all()
    
    # Get test counts per standard
    from sqlalchemy import func
    test_counts = {}
    for t in db.query(dbmodels.StandardTest.standard_id, func.count()).group_by(dbmodels.StandardTest.standard_id).all():
        test_counts[t[0]] = t[1]
    
    # Build display data
    from datetime import date
    today_str = date.today().strftime("%Y-%m-%d")
    
    standards = []
    for s in all_stds:
        display_name = s.title if s.title else s.id.replace("_", " ")
        title_text = s.full_title if s.full_title and s.full_title != s.title else ""
        withdrawn = bool(s.date_of_withdrawal and s.date_of_withdrawal <= today_str)
        source_short = {
            "curated": "Cur", "curated_part2": "P2", "curated_lvd_expansion": "LVDx",
            "curated_machinery_b": "MB", "curated_machinery_c": "MC",
            "OJ_upload": "OJ", "sample_OJ": "OJ",
        }.get(s.source, s.source[:4])
        standards.append({
            "id": s.id,
            "display_name": display_name,
            "title_text": title_text,
            "directive": s.directive,
            "test_count": test_counts.get(s.id, 0),
            "date_of_effect": s.date_of_effect or "",
            "date_of_withdrawal": s.date_of_withdrawal or "",
            "source": s.source,
            "source_short": source_short,
            "withdrawn": withdrawn,
        })
    
    # Build totals per directive
    totals = {"all": db.query(dbmodels.Standard).count()}
    for d in load_directives()["directives"]:
        totals[d["id"]] = db.query(dbmodels.Standard).filter_by(directive=d["id"]).count()
    
    directives = load_directives()["directives"]
    
    return TEMPLATES.TemplateResponse(request, "standards_browser.html", {
        "request": request, "app_name": APP_NAME,
        "standards": standards, "directives": directives,
        "selected_directive": selected, "query": query,
        "totals": totals, "user": user,
    })


@app.get("/admin/timeline", response_class=HTMLResponse)
def compliance_timeline(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Show a compliance timeline of standards with withdrawal/effect dates."""
    from datetime import date
    today = date.today()
    today_str = today.strftime("%Y-%m-%d")

    # Get ALL OJ-imported standards (not just those with withdrawal dates)
    all_imported = db.query(dbmodels.Standard).filter(
        dbmodels.Standard.source == "OJ_upload").all()

    items = []
    for s in all_imported:
        wd = s.date_of_withdrawal or ""
        eff = s.date_of_effect or ""
        # Determine status
        status = "current"
        if wd and wd <= today_str:
            status = "withdrawn"
        elif wd:
            try:
                wd_date = date.fromisoformat(wd)
                days_until = (wd_date - today).days
                if days_until <= 365:
                    status = "expiring"
            except (ValueError, TypeError):
                pass
        # No withdrawal date = always current

        # Build display name from stored title (full ref like EN 60335-1:2012+A15:2021)
        display_name = s.title if s.title else s.id.replace("_", " ")
        description = s.full_title if s.full_title and s.full_title != s.title else ""

        items.append({
            "id": s.id,
            "display_name": display_name,
            "title": description,
            "directive": s.directive,
            "date_of_effect": eff,
            "date_of_withdrawal": wd,
            "replaced_by": s.replaced_by or "",
            "status": status,
            "source": s.source,
        })

    # Sort: withdrawn first (by date), then expiring, then current
    items.sort(key=lambda x: (0 if x["status"] == "withdrawn" else
                               1 if x["status"] == "expiring" else 2,
                               x["date_of_withdrawal"] or "9999"))

    current = [i for i in items if i["status"] == "current"]
    expiring = [i for i in items if i["status"] == "expiring"]
    withdrawn = [i for i in items if i["status"] == "withdrawn"]

    return TEMPLATES.TemplateResponse(request, "timeline.html", {
        "request": request, "app_name": APP_NAME,
        "items": items, "current": current, "expiring": expiring,
        "withdrawn": withdrawn, "today": today_str, "user": user,
    })


# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# Diff engine & compliance calendar
# --------------------------------------------------------------------------- #
@app.post("/admin/preview-diff")
async def admin_preview_diff(request: Request, db: Session = Depends(get_db)):
    """Parse the file with the user's mapping and show what changed BEFORE importing."""
    from .config import IMPORT_DIR
    from .xls_parser import parse_with_mapping
    from .diff_engine import compute_diff

    form = await request.form()
    filename = form.get("filename", "")
    header_row_idx = int(form.get("header_row_idx", "0"))

    save_path = IMPORT_DIR / filename
    if not save_path.exists():
        raise HTTPException(404, "File not found. Upload again.")

    mapping = {}
    for field_id in ["standard_ref", "title", "date_effect", "date_withdrawal",
                      "directive", "replaced_by", "notes"]:
        val = form.get(field_id)
        if val and val != "":
            mapping[field_id] = int(val)

    directive_mode = form.get("directive_mode", "from_file")
    directive_override = form.get("directive_override", "")

    if "standard_ref" not in mapping:
        return TEMPLATES.TemplateResponse(request, "admin.html", {
            "request": request, "app_name": APP_NAME,
            "error": "You must select a standard reference column.",
            "source_counts": [], "existing_files": [], "revisions": [],
        })

    try:
        rows = parse_with_mapping(save_path, mapping, header_row_idx)
    except Exception as e:
        return TEMPLATES.TemplateResponse(request, "admin.html", {
            "request": request, "app_name": APP_NAME,
            "error": f"Parse error: {e}",
            "source_counts": [], "existing_files": [], "revisions": [],
        })

    if not rows:
        return TEMPLATES.TemplateResponse(request, "admin.html", {
            "request": request, "app_name": APP_NAME,
            "error": "No standards found in the selected column.",
            "source_counts": [], "existing_files": [], "revisions": [],
        })

    if directive_mode == "manual" and directive_override:
        for row in rows:
            row["directive"] = directive_override

    diff = compute_diff(db, rows)

    return TEMPLATES.TemplateResponse(request, "diff_report.html", {
        "request": request, "app_name": APP_NAME,
        "diff": diff, "filename": filename, "header_row_idx": header_row_idx,
        "mapping_json": json.dumps({"mapping": mapping, "directive_mode": directive_mode, "directive_override": directive_override}),
    })


@app.post("/admin/confirm-import")
async def admin_confirm_import(request: Request, db: Session = Depends(get_db)):
    """Import after the user has reviewed the diff report."""
    from .config import IMPORT_DIR
    from .xls_parser import parse_with_mapping

    form = await request.form()
    filename = form.get("filename", "")
    header_row_idx = int(form.get("header_row_idx", "0"))
    mapping_data = json.loads(form.get("mapping_json", "{}"))
    mapping = mapping_data.get("mapping", {})
    directive_mode = mapping_data.get("directive_mode", "from_file")
    directive_override = mapping_data.get("directive_override", "")

    save_path = IMPORT_DIR / filename
    if not save_path.exists():
        raise HTTPException(404, "File not found.")

    from .diff_engine import find_existing_standard
    rows = parse_with_mapping(save_path, mapping, header_row_idx)

    if directive_mode == "manual" and directive_override:
        for row in rows:
            row["directive"] = directive_override

    import_count = 0
    date_count = 0
    curated_updated = 0
    for row in rows:
        sid = row["standard_id"]
        if not sid:
            continue
        s = find_existing_standard(db, sid)
        if s is None:
            directive = row.get("directive", "").upper() or "UNKNOWN"
            s = dbmodels.Standard(
                id=sid, directive=directive,
                title=row.get("title") or sid,
                full_title=row.get("full_title") or row.get("title") or "",
                scope="", applies_under="",
                inherits_from=None,
                source="OJ_upload", notes="")
            db.add(s)
            db.flush()
            import_count += 1
        else:
            if row.get("title"):
                s.title = row["title"]
            if row.get("full_title") and len(row["full_title"]) > len(s.full_title or ""):
                s.full_title = row["full_title"]
            if directive_mode == "manual" and directive_override:
                s.directive = directive_override
            if s.source != "OJ_upload":
                curated_updated += 1
            import_count += 1

        # Always set dates from the parsed row (empty = clear old value)
        # This ensures that when a newer version has no withdrawal date,
        # any old incorrect date is cleared.
        s.date_of_effect = row.get("date_of_effect") or None
        s.date_of_withdrawal = row.get("date_of_withdrawal") or None
        if row.get("date_of_effect"):
            date_count += 1
        if row.get("date_of_withdrawal"):
            date_count += 1
        if row.get("replaced_by"):
            s.replaced_by = row["replaced_by"]
        db.flush()

    db.add(dbmodels.StandardRevision(
        name=filename, source="OJ_upload", count=import_count,
        notes=f"Imported {import_count} standards, {date_count} date fields."))
    db.commit()

    return RedirectResponse(url=f"/admin?imported={import_count}&dates={date_count}", status_code=303)


@app.get("/admin/calendar", response_class=HTMLResponse)
def compliance_calendar(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Visual month-by-month calendar of standard withdrawals (navigable)."""
    from datetime import date, timedelta

    today = date.today()
    today_str = today.strftime("%Y-%m-%d")

    # Get offset from query param (0 = current month, -12 = a year ago, etc.)
    offset = int(request.query_params.get("offset", "0"))
    months_per_page = 12
    total_months = 60  # 5 year range max

    # Calculate the start month based on offset
    start_month = today.month + offset
    start_year = today.year
    while start_month > 12:
        start_month -= 12
        start_year += 1
    while start_month < 1:
        start_month += 12
        start_year -= 1

    # Build month grid
    months = []
    for i in range(months_per_page):
        m = start_month + i
        y = start_year
        while m > 12:
            m -= 12
            y += 1
        months.append({
            "year": y,
            "month": m,
            "label": date(y, m, 1).strftime("%b %Y"),
            "standards": [],
        })

    # Get ALL standards with withdrawal or effect dates
    all_dated = db.query(dbmodels.Standard).filter(
        (dbmodels.Standard.date_of_withdrawal.isnot(None)) |
        (dbmodels.Standard.date_of_effect.isnot(None))).all()

    # Assign standards to months
    for s in all_dated:
        for date_field, event_type in [("date_of_withdrawal", "withdrawal"), ("date_of_effect", "new")]:
            d_val = getattr(s, date_field) or ""
            if not d_val or len(d_val) < 7:
                continue
            try:
                event_date = date.fromisoformat(d_val)
            except (ValueError, TypeError):
                continue

            for m in months:
                if m["year"] == event_date.year and m["month"] == event_date.month:
                    display = s.title if s.title else s.id.replace("_", " ")
                    days_until = (event_date - today).days
                    if event_type == "withdrawal":
                        if days_until < 0:
                            status = "past"
                        elif days_until <= 90:
                            status = "urgent"
                        elif days_until <= 365:
                            status = "soon"
                        else:
                            status = "future"
                    else:
                        status = "new"
                    m["standards"].append({
                        "id": s.id,
                        "display": display,
                        "title": s.full_title or "",
                        "date": d_val,
                        "days_until": days_until,
                        "status": status,
                        "event_type": event_type,
                        "replaced_by": s.replaced_by or "",
                    })

    # Stats
    past_count = sum(1 for s in all_dated if s.date_of_withdrawal and s.date_of_withdrawal <= today_str)
    total_in_view = sum(len(m["standards"]) for m in months)

    # Range label
    range_label = f"{months[0]['label']} - {months[-1]['label']}"

    # Navigation
    prev_offset = offset - months_per_page
    next_offset = offset + months_per_page
    today_offset = 0

    return TEMPLATES.TemplateResponse(request, "calendar.html", {
        "request": request, "app_name": APP_NAME,
        "months": months, "today": today_str, "past_count": past_count,
        "range_label": range_label, "total_in_view": total_in_view,
        "prev_offset": prev_offset, "next_offset": next_offset, "today_offset": today_offset,
        "user": user,
    })



# REST API (kept for programmatic use)
# --------------------------------------------------------------------------- #
@app.get("/api/part2-options")
def part2_options(db: Session = Depends(get_db)):
    """Return Part 2 standards grouped by parent, for the product form dropdown."""
    return get_part2_options(db)


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    return {
        "status": "ok",
        "directives": len(load_directives()["directives"]),
        "standards": db.query(dbmodels.Standard).count(),
        "tests": db.query(dbmodels.StandardTest).count(),
        "version": "0.2.0",
    }


@app.post("/api/assess")
def assess_product(product: ProductInput, db: Session = Depends(get_db)):
    return _assessment(db, product)
