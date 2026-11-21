#!/usr/bin/env bash
# Wrapper or python script to generate content deterministically
""":"
exec python3 "$0" "$@"
"""

import os
import json
import hashlib

def create_deterministic_bytes(seed_str: str, target_size: int, header_prefix: bytes = b"") -> bytes:
    """Generates deterministic pseudo-random bytes matching a target size."""
    out = bytearray(header_prefix)
    block_num = 0
    while len(out) < target_size:
        h = hashlib.sha256(f"{seed_str}_{block_num}".encode("utf-8")).digest()
        out.extend(h)
        block_num += 1
    return bytes(out[:target_size])

def main():
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(root_dir, "src", "server", "data")
    os.makedirs(data_dir, exist_ok=True)

    # 1. Doctor Photos (6 images, 30-80 KB each)
    doc_dir = os.path.join(data_dir, "static", "images", "doctors")
    os.makedirs(doc_dir, exist_ok=True)
    doc_sizes = {
        "dr1.jpg": 45 * 1024,
        "dr2.jpg": 58 * 1024,
        "dr3.jpg": 72 * 1024,
        "dr4.jpg": 36 * 1024,
        "dr5.jpg": 64 * 1024,
        "dr6.jpg": 50 * 1024,
    }
    # Minimal JPEG header bytes: SOI (FF D8) + APP0 marker
    jpeg_header = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00"
    for name, size in doc_sizes.items():
        path = os.path.join(doc_dir, name)
        with open(path, "wb") as f:
            f.write(create_deterministic_bytes(name, size, jpeg_header))

    # 2. Icons (4 icons, 5-15 KB each)
    icon_dir = os.path.join(data_dir, "static", "images", "icons")
    os.makedirs(icon_dir, exist_ok=True)
    icon_sizes = {
        "ecg.png": 8 * 1024,
        "stethoscope.png": 12 * 1024,
        "pulse.png": 6 * 1024,
        "hospital.png": 14 * 1024,
    }
    # Minimal PNG magic bytes
    png_header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    for name, size in icon_sizes.items():
        path = os.path.join(icon_dir, name)
        with open(path, "wb") as f:
            f.write(create_deterministic_bytes(name, size, png_header))

    # 3. Logo (1 image, 20 KB)
    img_dir = os.path.join(data_dir, "static", "images")
    with open(os.path.join(img_dir, "logo.png"), "wb") as f:
        f.write(create_deterministic_bytes("clinic_logo", 20 * 1024, png_header))

    # 4. CSS (2 files)
    css_dir = os.path.join(data_dir, "static", "css")
    os.makedirs(css_dir, exist_ok=True)
    with open(os.path.join(css_dir, "style.css"), "w", encoding="utf-8") as f:
        f.write("""/* Global Telemedicine Stylesheet */
:root { --primary: #0066cc; --bg: #f4f7f6; --text: #222; }
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 20px; }
.header { display: flex; align-items: center; justify-content: space-between; border-bottom: 2px solid var(--primary); padding-bottom: 15px; }
.logo { height: 48px; }
""")
    with open(os.path.join(css_dir, "dashboard.css"), "w", encoding="utf-8") as f:
        f.write("""/* Telemedicine Dashboard Component Styles */
.dashboard-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 20px; margin-top: 20px; }
.card { background: #fff; border-radius: 8px; box-shadow: 0 2px 6px rgba(0,0,0,0.08); padding: 16px; }
.doctor-card img { width: 100%; height: 200px; object-fit: cover; border-radius: 4px; }
.icon { width: 24px; height: 24px; vertical-align: middle; margin-right: 8px; }
""")

    # 5. JS (2 files)
    js_dir = os.path.join(data_dir, "static", "js")
    os.makedirs(js_dir, exist_ok=True)
    with open(os.path.join(js_dir, "app.js"), "w", encoding="utf-8") as f:
        f.write("""// Telemedicine Core Client Application
console.log("[Telemed] Initializing client subsystems...");
window.addEventListener("DOMContentLoaded", () => {
    console.log("[Telemed] DOM ready. Fetching active clinic feeds...");
    fetch("/api/slots.json").then(r => r.json()).then(console.log).catch(console.error);
});
""")
    with open(os.path.join(js_dir, "telemed.js"), "w", encoding="utf-8") as f:
        f.write("""// Telemedicine Telemetry & Diagnostics Hook
function scheduleAppointment(patientId, doctorId, slot) {
    return fetch("/appointment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ patient_id: patientId, doctor_id: doctorId, slot: slot })
    }).then(res => res.json());
}
""")

    # 6. JSON APIs (3 files)
    api_dir = os.path.join(data_dir, "api")
    os.makedirs(api_dir, exist_ok=True)
    with open(os.path.join(api_dir, "slots.json"), "w", encoding="utf-8") as f:
        json.dump({
            "available_slots": [
                {"doctor_id": "dr1", "time": "09:00 AM", "room": "Consult-1"},
                {"doctor_id": "dr2", "time": "10:30 AM", "room": "Cardio-A"},
                {"doctor_id": "dr5", "time": "02:00 PM", "room": "Pediatrics-2"}
            ],
            "last_updated": "2026-11-21T10:00:00Z"
        }, f, indent=2)

    with open(os.path.join(api_dir, "clinic.json"), "w", encoding="utf-8") as f:
        json.dump({
            "clinic_name": "Rural Telemedicine Health Center #20",
            "region": "District North Subnet A",
            "bandwidth_tier": "Low-Bandwidth Satellite/Cellular",
            "active_station_ip": "10.0.1.2",
            "proxy_ip": "10.0.1.3",
            "upstream_server": "10.0.3.2"
        }, f, indent=2)

    with open(os.path.join(api_dir, "announcements.json"), "w", encoding="utf-8") as f:
        json.dump({
            "announcements": [
                {"id": 1, "priority": "high", "title": "Bandwidth conservation mode enabled during peak hours."},
                {"id": 2, "priority": "normal", "title": "Dr. Sarah Chen available for remote cardiology triage."}
            ]
        }, f, indent=2)

    # 7. PDFs (2 files, 300-500 KB each)
    pdf_dir = os.path.join(data_dir, "static", "docs")
    os.makedirs(pdf_dir, exist_ok=True)
    pdf_header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    with open(os.path.join(pdf_dir, "protocol.pdf"), "wb") as f:
        f.write(create_deterministic_bytes("telemed_protocol_v1", 340 * 1024, pdf_header))
    with open(os.path.join(pdf_dir, "clinical_guidelines.pdf"), "wb") as f:
        f.write(create_deterministic_bytes("guidelines_cardio_2026", 460 * 1024, pdf_header))

    # 8. Dashboard HTML (references exactly the 20 objects above)
    dashboard_html = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Telemedicine Rural Health Portal</title>
    <!-- 2 CSS Objects -->
    <link rel="stylesheet" href="/static/css/style.css">
    <link rel="stylesheet" href="/static/css/dashboard.css">
</head>
<body>
    <header class="header">
        <!-- 1 Logo Object -->
        <img src="/static/images/logo.png" alt="Portal Logo" class="logo">
        <h1>Rural Telemedicine Portal</h1>
        <div class="status-indicator">
            <!-- 4 Icon Objects -->
            <img src="/static/images/icons/hospital.png" alt="Hospital" class="icon">
            <img src="/static/images/icons/stethoscope.png" alt="Stethoscope" class="icon">
            <img src="/static/images/icons/pulse.png" alt="Pulse" class="icon">
            <img src="/static/images/icons/ecg.png" alt="ECG" class="icon">
        </div>
    </header>

    <main class="dashboard-grid">
        <!-- 6 Doctor Photo Objects -->
        <div class="card doctor-card">
            <img src="/static/images/doctors/dr1.jpg" alt="Dr. 1">
            <h3>Dr. Sarah Chen</h3>
            <p>Cardiology Specialist</p>
        </div>
        <div class="card doctor-card">
            <img src="/static/images/doctors/dr2.jpg" alt="Dr. 2">
            <h3>Dr. Marcus Vance</h3>
            <p>Internal Medicine</p>
        </div>
        <div class="card doctor-card">
            <img src="/static/images/doctors/dr3.jpg" alt="Dr. 3">
            <h3>Dr. Elena Rostova</h3>
            <p>Neurology Consultant</p>
        </div>
        <div class="card doctor-card">
            <img src="/static/images/doctors/dr4.jpg" alt="Dr. 4">
            <h3>Dr. Tariq Al-Mansoor</h3>
            <p>Emergency Tele-Triage</p>
        </div>
        <div class="card doctor-card">
            <img src="/static/images/doctors/dr5.jpg" alt="Dr. 5">
            <h3>Dr. Priya Patel</h3>
            <p>Pediatric Care</p>
        </div>
        <div class="card doctor-card">
            <img src="/static/images/doctors/dr6.jpg" alt="Dr. 6">
            <h3>Dr. David Kim</h3>
            <p>Radiology & Diagnostics</p>
        </div>

        <!-- 2 PDF Documentation Links -->
        <div class="card docs-card">
            <h3>Clinical Documentation</h3>
            <ul>
                <li><a href="/static/docs/protocol.pdf">Emergency Tele-Consult Protocol (PDF)</a></li>
                <li><a href="/static/docs/clinical_guidelines.pdf">Clinical Guidelines 2026 (PDF)</a></li>
            </ul>
        </div>
    </main>

    <!-- 3 JSON Data Endpoints referenced by scripts -->
    <script>
        window.TELEMED_FEEDS = [
            "/api/slots.json",
            "/api/clinic.json",
            "/api/announcements.json"
        ];
    </script>
    <!-- 2 JS Objects -->
    <script src="/static/js/app.js"></script>
    <script src="/static/js/telemed.js"></script>
</body>
</html>
"""
    with open(os.path.join(data_dir, "dashboard.html"), "w", encoding="utf-8") as f:
        f.write(dashboard_html)

    print(f"[OK] Deterministically generated static fixtures in {data_dir}:")
    print("  - 1 Dashboard HTML (/dashboard)")
    print("  - 6 Doctor Photos (static/images/doctors/) [30-80 KB]")
    print("  - 4 Icons (static/images/icons/) [5-15 KB]")
    print("  - 1 Logo (static/images/logo.png)")
    print("  - 2 Stylesheets (static/css/)")
    print("  - 2 JavaScript bundles (static/js/)")
    print("  - 3 JSON feeds (api/)")
    print("  - 2 PDF protocols (static/docs/) [300-500 KB]")
    print("  Total embedded objects: 20 (Total page load: 21 requests)")

if __name__ == "__main__":
    main()
