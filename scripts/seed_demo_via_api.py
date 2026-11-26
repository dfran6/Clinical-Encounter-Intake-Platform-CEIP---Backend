"""Fill a hosted CEIP instance with a small, hand-written synthetic demo dataset.

It talks to the public HTTP API only (about 50 requests), so it works from anywhere and
needs no database access. Everything it creates is made up.

Usage (PowerShell):
    $env:SUPERADMIN_EMAIL="admin@example.com"
    $env:SUPERADMIN_PASSWORD="your-super-admin-password"
    $env:DEMO_PASSWORD="a-throwaway-demo-password"
    python seed_demo_via_api.py

Optional: $env:CEIP_API="https://ceip-backend.fastapicloud.dev"

macOS/Linux: use `export NAME=value` instead of `$env:NAME="value"`.

Requires: pip install httpx
Safe to re-run: existing clinics, users and patients (matched by name or email) are reused.
"""

import os
import sys
import time

import httpx
from dotenv import load_dotenv


load_dotenv()


API = os.environ.get("CEIP_API", "https://ceip-backend.fastapicloud.dev").rstrip("/") + "/api/v1"
SUPER_EMAIL = os.environ.get("SUPERADMIN_EMAIL")
SUPER_PASSWORD = os.environ.get("SUPERADMIN_PASSWORD")
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD")

if not (SUPER_EMAIL and SUPER_PASSWORD and DEMO_PASSWORD):
    sys.exit("Set SUPERADMIN_EMAIL, SUPERADMIN_PASSWORD and DEMO_PASSWORD first (see the top of this file).")
if len(DEMO_PASSWORD) < 8:
    sys.exit("DEMO_PASSWORD must be at least 8 characters.")

# Two clinics with different patients, so the tenant isolation demo is visible.
CLINICS = [
    {
        "name": "Northside Demo Clinic",
        "email": "contact@northside-demo.com",
        "address": "1 Demo Street, Lagos",
        "slug": "northside",
        "patients": [
            ("Amara Okafor", "F", "1981-04-12", "Patient presents with hypertension. Denies chest pain. Started lisinopril 10mg daily. BP 150/95, HR 88."),
            ("Tunde Bello", "M", "1974-09-03", "Follow-up for type 2 diabetes. Continue metformin 500 mg twice daily. BP 128/82, HR 76."),
            ("Ngozi Eze", "F", "1990-01-20", "Seen for high blood pressure. No chest pain. Prescribed amlodipine 5mg daily. BP 142/90."),
            ("Ibrahim Musa", "M", "1968-11-02", "Type 2 diabetes and hypertension. Started atorvastatin 20mg daily. HR 82."),
        ],
    },
    {
        "name": "Lakeview Demo Clinic",
        "email": "contact@lakeview-demo.com",
        "address": "9 Sample Road, Abuja",
        "slug": "lakeview",
        "patients": [
            ("Chidi Nwosu", "M", "1985-06-30", "Patient has hypertension. Continue lisinopril 20mg daily. BP 138/88."),
            ("Funke Adeyemi", "F", "1993-03-08", "Complains of chest pain. Started omeprazole 20mg daily. HR 90."),
            ("Sade Johnson", "F", "1977-12-15", "Type 2 diabetes, on metformin 1000 mg twice daily. Denies chest pain. BP 130/80."),
            # Deliberately hard: abbreviations the starter vocabulary does not know.
            ("Emeka Obi", "M", "1959-07-21", "Pt c/o SOB, hx of HTN, on ACEi. Taking aspirin 75mg daily. BP 160/100, HR 92."),
        ],
    },
]


def call(client, method, path, token=None, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    for attempt in (1, 2, 3):
        try:
            return client.request(method, f"{API}{path}", headers=headers, **kwargs)
        except httpx.TimeoutException:
            print(f"  timeout on {method} {path} (attempt {attempt}/3), retrying...")
            time.sleep(3)
    sys.exit(f"Gave up on {method} {path}. Is the backend awake and the URL right?")


def login(client, email, password):
    r = call(client, "POST", "/auth/login", json={"email": email, "password": password})
    if r.status_code != 200:
        sys.exit(f"Login failed for {email}: {r.status_code} {r.text[:200]}")
    return r.json()["access_token"]


def ensure_user(client, email, create):
    """Create a user; if it already exists (or creation is refused), carry on and try to log in."""
    r = create()
    if r.status_code in (200, 201):
        print(f"  created {email}")
    else:
        print(f"  {email}: not created ({r.status_code}); assuming it already exists")


def main():
    with httpx.Client(timeout=60) as client:
        print(f"Using {API}")
        super_token = login(client, SUPER_EMAIL, SUPER_PASSWORD)
        r = call(client, "GET", "/tenants/?limit=100&offset=0", super_token)
        existing = {t["name"]: t for t in r.json()} if r.status_code == 200 else {}
        accounts = []

        for clinic in CLINICS:
            print(f"\n{clinic['name']}")
            tenant = existing.get(clinic["name"])
            if tenant is None:
                r = call(client, "POST", "/tenants/", super_token, json={k: clinic[k] for k in ("name", "email", "address")})
                if r.status_code not in (200, 201):
                    sys.exit(f"Could not create clinic: {r.status_code} {r.text[:200]}")
                tenant = r.json()
                print("  created clinic")
            else:
                print("  clinic already exists")

            slug = clinic["slug"]
            records_email = f"records@{slug}-demo.com"
            clinician_email = f"clinician@{slug}-demo.com"
            auditor_email = f"auditor@{slug}-demo.com"

            ensure_user(client, records_email, lambda: call(
                client, "POST", f"/users/create_record_admin?tenant_id={tenant['id']}", super_token,
                json={"email": records_email, "password": DEMO_PASSWORD}))
            records_token = login(client, records_email, DEMO_PASSWORD)

            for email, role in ((clinician_email, "clinician"), (auditor_email, "auditor")):
                ensure_user(client, email, lambda email=email, role=role: call(
                    client, "POST", "/users/", records_token, json={"email": email, "password": DEMO_PASSWORD, "role": role}))

            token = login(client, clinician_email, DEMO_PASSWORD)
            r = call(client, "GET", "/patients/?limit=100&offset=0", token)
            have = {p["full_name"] for p in r.json()} if r.status_code == 200 else set()

            for name, sex, born, note_text in clinic["patients"]:
                if name in have:
                    print(f"  {name}: already there, skipped")
                    continue
                r = call(client, "POST", "/patients/", token, json={"full_name": name, "sex": sex, "birth_date": born})
                if r.status_code not in (200, 201):
                    print(f"  {name}: could not create ({r.status_code} {r.text[:120]})")
                    continue
                patient = r.json()
                r = call(client, "POST", f"/patients/{patient['id']}/encounters", token, json={})
                encounter = r.json()
                r = call(client, "POST", f"/encounters/{encounter['id']}/notes", token, json={"raw_text": note_text})
                note = r.json()
                r = call(client, "POST", f"/encounters/{encounter['id']}/notes/{note['id']}/extract", token)
                print(f"  {name}: patient, encounter, note saved; extraction {'ok' if r.status_code == 200 else 'failed ' + str(r.status_code)}")

            accounts += [("Records admin", records_email), ("Clinician", clinician_email), ("Auditor", auditor_email)]

        print("\nDemo accounts (all share the DEMO_PASSWORD you set):")
        for role, email in accounts:
            print(f"  {role:14} {email}")
        print("\nSign in as a clinician at each clinic and compare the patient lists.")


if __name__ == "__main__":
    main()
