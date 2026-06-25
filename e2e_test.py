"""End-to-end verification of the multi-page app via HTTP."""
import sys
import urllib.request
import urllib.parse
import json

import os
BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000")


def post(path, data, files=None):
    if files:
        # multipart
        boundary = "----testboundary1234"
        body = b""
        for k, v in data.items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k, (fn, content) in files.items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{fn}\"\r\n\r\n".encode()
            body += content + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(BASE + path, data=body, method="POST")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    else:
        body = urllib.parse.urlencode(data).encode()
        req = urllib.request.Request(BASE + path, data=body, method="POST")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    return urllib.request.urlopen(req)  # raises on error


def get(path):
    return urllib.request.urlopen(BASE + path).read().decode()


# 1. Dashboard (empty)
html = get("/")
assert "No projects yet" in html, "dashboard empty state failed"
print("✓ Dashboard empty state OK")

# 2. Create a toaster project
resp = post("/projects", {
    "product_name": "Kitchen Toaster",
    "product_type": "household_appliance",
    "power_source": "ac_mains",
    "ac_voltage": "230", "max_power_w": "900",
    "specific_product": "EN_60335_2_9", "environment": "residential",
    "wired_signal_ports": "on",
})
pid = resp.url.rstrip("/").split("/")[-1]
print(f"✓ Created project id={pid}")

# 3. Detail shows correct standards
html = get(f"/projects/{pid}")
for must in ["EN 60335-2-9", "EN IEC 60335-1", "EN 55014-1", "EN 55014-2"]:
    assert must in html, f"missing {must}"
print("✓ Toaster shows EN 60335-2-9 + Part 1 + EN 55014-1/-2")

# 4. Toggle a test to passed
post(f"/projects/{pid}/tests/EN_IEC_60335_1/60335_marking/status", {"passed": "on"})
print("✓ Toggled test to passed")

# 5. Open test detail + save results
assert "Test record" in get(f"/projects/{pid}/tests/EN_IEC_60335_1/60335_marking")
post(f"/projects/{pid}/tests/EN_IEC_60335_1/60335_marking", {
    "status": "passed", "lab": "Acme Test Lab",
    "results_summary": "Markings verified - PASS (ref LAB-2026-0421)",
    "notes": "Nameplate correct",
})
print("✓ Saved test record (status/lab/results/notes)")

# 6. Upload an attachment
post(f"/projects/{pid}/tests/EN_IEC_60335_1/60335_marking/upload",
     {}, files={"file": ("report.pdf", b"%PDF-1.4 fake report content")})
print("✓ Uploaded test report")

# 7. Verify in DB
from app.database import SessionLocal
from app import dbmodels
db = SessionLocal()
rec = db.query(dbmodels.TestRecord).filter_by(project_id=int(pid)).first()
assert rec.status == "passed", rec.status
assert rec.lab == "Acme Test Lab"
assert "LAB-2026-0421" in rec.results_summary
assert len(rec.attachments) == 1
att = rec.attachments[0]
assert att.filename == "report.pdf"
print(f"✓ DB verified: status={rec.status}, lab={rec.lab!r}, attachments={len(rec.attachments)} ({att.filename})")
db.close()

# 8. Dashboard shows project + tracking
html = get("/")
assert "Kitchen Toaster" in html
assert "tracked" in html
print("✓ Dashboard shows project + tracking badge")

# 9. Attachment download
aid = rec.attachments[0].id  # from above (re-open not needed)
data = urllib.request.urlopen(
    f"{BASE}/projects/{pid}/tests/EN_IEC_60335_1/60335_marking/attachment/{aid}").read()
assert b"fake report" in data
print("✓ Attachment downloads correctly")

print("\n🎉 ALL CHECKS PASSED — multi-page app works end-to-end.")
