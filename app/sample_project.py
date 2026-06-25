"""Create a sample complete project to demonstrate the DoC feature.

Creates a 'Smart WiFi Plug' project with manufacturer info and ALL tests
marked as passed, so you can see a completed project + Declaration of Conformity.

    python3 -m app.sample_project          # Linux/macOS
    py -m app.sample_project                # Windows
"""

import json
from datetime import date

from .database import SessionLocal, init_db
from . import dbmodels
from .models import ProductInput


SAMPLE_PRODUCT = ProductInput(
    product_name="Smart WiFi Plug SP-WiFi-13A",
    product_type="it_equipment",
    power_source="ac_mains",
    voltage_type="ac",
    ac_voltage=230.0,
    max_power_w=13 * 230 / 1000,  # 13A plug
    frequency_hz="50/60",
    equipment_class="class_2",
    intended_user="consumer",
    moving_parts_power="none",
    rohs_category="3",
    wireless_technologies=["wifi_2_4", "bluetooth_le"],
    wired_signal_ports=True,
    has_battery=False,
    body_worn=False,
)

SAMPLE_META = {
    "manufacturer_name": "Acme Smart Home Ltd",
    "manufacturer_address": "Unit 5, Trident Park, Cardiff Way",
    "manufacturer_country": "United Kingdom",
    "brand_name": "Acme",
    "product_model": "SP-WiFi-13A",
    "product_type_desc": "Smart WiFi plug, 13A BS 1363, indoor use, remote control via WiFi 2.4GHz & Bluetooth LE",
    "serial_or_batch": "See product label (format: SPWF-YYWW-XXXXX)",
    "tech_file_location": "Acme Smart Home Ltd, Cardiff, UK",
    "doc_number": "DoC-2026-001",
    "signatory_name": "James Mitchell",
    "signatory_role": "Head of Product Compliance",
    "signatory_place": "Cardiff, UK",
    "signatory_date": str(date.today()),
    "notified_body_name": "",  # self-certified
    "notified_body_number": "",
    "nb_certificate_ref": "",
}


def run():
    init_db()
    db = SessionLocal()
    try:
        # Check if it already exists
        existing = db.query(dbmodels.Project).filter_by(name=SAMPLE_PRODUCT.product_name).first()
        if existing:
            print(f"Sample project already exists (id={existing.id}). Delete it first if you want to recreate.")
            return

        # Create project
        from .config import DEFAULT_USER_EMAIL
        user = db.query(dbmodels.User).filter_by(email=DEFAULT_USER_EMAIL).first()
        project = dbmodels.Project(
            owner_id=user.id if user else None,
            name=SAMPLE_PRODUCT.product_name,
            product_json=SAMPLE_PRODUCT.model_dump_json(),
            meta_json=json.dumps(SAMPLE_META),
            status="complete",
        )
        db.add(project)
        db.commit()
        db.refresh(project)

        # Run assessment to find all applicable tests
        from .engine import load_data, assess
        d, s, sc = load_data()
        report = assess(SAMPLE_PRODUCT, d, s, sc)

        # Mark ALL tests as passed
        count = 0
        for dr in report.applicable_directives:
            for st in dr.standards:
                for t in st.tests:
                    rec = dbmodels.TestRecord(
                        project_id=project.id,
                        directive_id=dr.id,
                        standard_id=st.id,
                        test_id=t.id,
                        status="passed",
                        lab="Element Materials Technology (Notified Body not required for LVD/RED)",
                        test_date="2026-05-15",
                        results_summary=f"PASS - {t.name} completed within specification limits.",
                    )
                    db.add(rec)
                    count += 1

        db.commit()

        print(f"Created sample project '{SAMPLE_PRODUCT.product_name}' (id={project.id})")
        print(f"  Status: complete")
        print(f"  Tests: {count} all marked as passed")
        print(f"  Manufacturer: {SAMPLE_META['manufacturer_name']}")
        print(f"\nView the Declaration of Conformity at:")
        print(f"  http://localhost:8000/projects/{project.id}/doc")
    finally:
        db.close()


if __name__ == "__main__":
    run()
