// Telemedicine Portal UI Controller
(function () {
    function escapeHtml(str) {
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    async function loadFeeds() {
        const feeds = Array.isArray(window.TELEMED_FEEDS) ? window.TELEMED_FEEDS : [];
        const slotsUrl = feeds[0] || "/api/slots.json";
        const clinicUrl = feeds[1] || "/api/clinic.json";
        const annUrl = feeds[2] || "/api/announcements.json";

        // 1. Available slots
        try {
            const res = await fetch(slotsUrl);
            if (res.ok) {
                const slotsData = await res.json();
                const list = slotsData.available_slots || [];
                const slotSelect = document.getElementById("slot-select");
                list.forEach((entry) => {
                    const span = document.querySelector('[data-slot-for="' + entry.doctor_id + '"]');
                    if (span) {
                        span.textContent = entry.time + " · " + entry.room;
                    }
                    const btn = document.querySelector('.book-btn[data-doctor-id="' + entry.doctor_id + '"]');
                    if (btn) {
                        btn.setAttribute("data-slot", entry.time);
                    }
                    if (slotSelect && !Array.from(slotSelect.options).some((o) => o.value === entry.time)) {
                        const opt = document.createElement("option");
                        opt.value = entry.time;
                        opt.textContent = entry.time + " (" + entry.room + ")";
                        slotSelect.appendChild(opt);
                    }
                });
            }
        } catch (err) {
            console.error("[Telemed] Failed loading slots:", err);
        }

        // 2. Clinic info
        try {
            const res = await fetch(clinicUrl);
            const clinicDl = document.getElementById("clinic-info-list");
            const badge = document.getElementById("clinic-cache-badge");
            if (res.ok && clinicDl) {
                const c = await res.json();
                const xc = res.headers.get("X-Cache");
                if (badge && xc) {
                    badge.textContent = xc;
                }
                clinicDl.innerHTML =
                    "<dt>Clinic</dt><dd>" + escapeHtml(c.clinic_name) + "</dd>" +
                    "<dt>Region</dt><dd>" + escapeHtml(c.region) + "</dd>" +
                    "<dt>Link Tier</dt><dd>" + escapeHtml(c.bandwidth_tier) + "</dd>" +
                    "<dt>Network Path</dt><dd>" + escapeHtml(c.active_station_ip) + " &rarr; " +
                    escapeHtml(c.proxy_ip) + " &rarr; " + escapeHtml(c.upstream_server) + "</dd>";
            }
        } catch (err) {
            const clinicDl = document.getElementById("clinic-info-list");
            if (clinicDl) {
                clinicDl.innerHTML = "<dt>Status</dt><dd>Clinic network metadata unavailable (server unreachable).</dd>";
            }
        }

        // 3. Announcements
        try {
            const res = await fetch(annUrl);
            const ul = document.getElementById("announcements-list");
            const badge = document.getElementById("announcements-cache-badge");
            if (res.ok && ul) {
                const data = await res.json();
                const xc = res.headers.get("X-Cache");
                if (badge && xc) {
                    badge.textContent = xc;
                }
                const items = data.announcements || [];
                ul.innerHTML = items.map((a) => {
                    const cls = a.priority === "high" ? "announcement-priority high" : "announcement-priority";
                    return '<li><span class="' + cls + '">' + escapeHtml(a.priority || "info") + "</span>" +
                        escapeHtml(a.title) + "</li>";
                }).join("");
            }
        } catch (err) {
            const ul = document.getElementById("announcements-list");
            if (ul) {
                ul.innerHTML = "<li>Unable to load clinic announcements (server unreachable).</li>";
            }
        }
    }

    function wireInteractions() {
        // Doctor card "Book" buttons -> preselect doctor & scroll to booking form
        document.querySelectorAll(".book-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const docId = btn.getAttribute("data-doctor-id");
                const slot = btn.getAttribute("data-slot");
                const docSelect = document.getElementById("doctor-select");
                const slotSelect = document.getElementById("slot-select");
                if (docSelect && docId) {
                    docSelect.value = docId;
                }
                if (slotSelect && slot) {
                    slotSelect.value = slot;
                }
                const bookingSection = document.getElementById("booking");
                if (bookingSection) {
                    bookingSection.scrollIntoView({ behavior: "smooth" });
                }
                if (docSelect) {
                    docSelect.focus({ preventScroll: true });
                }
            });
        });

        // Booking form submission -> POST /appointment
        const form = document.getElementById("booking-form");
        const bookingBox = document.getElementById("booking-result");
        if (form && bookingBox) {
            form.addEventListener("submit", async (ev) => {
                ev.preventDefault();
                const patientId = (document.getElementById("patient-id-input").value || "123").trim();
                const doctorId = document.getElementById("doctor-select").value;
                const slot = document.getElementById("slot-select").value;

                bookingBox.className = "result-box";
                bookingBox.textContent = "Submitting appointment request...";
                try {
                    const res = await scheduleAppointment(patientId, doctorId, slot);
                    const d = res.data;
                    bookingBox.className = "result-box is-success";
                    bookingBox.innerHTML =
                        "<strong>Status:</strong> " + escapeHtml(d.status) + "<br>" +
                        "<strong>Appointment ID:</strong> <code>" + escapeHtml(d.appointment_id) + "</code><br>" +
                        "<strong>Slot:</strong> " + escapeHtml(d.slot) + " (" + escapeHtml(d.doctor_id) + ")" +
                        '<div class="result-meta"><strong>X-Cache:</strong> <code>' + escapeHtml(res.xCache) + "</code></div>";
                } catch (err) {
                    bookingBox.className = "result-box is-error";
                    bookingBox.textContent = "Could not confirm booking: hospital server is unreachable (" + err.message + ").";
                }
            });
        }

        // Medical report lookup -> GET /patient/report/123
        const reportBtn = document.getElementById("view-report-btn");
        const reportBox = document.getElementById("report-result");
        if (reportBtn && reportBox) {
            reportBtn.addEventListener("click", async () => {
                reportBox.className = "result-box";
                reportBox.textContent = "Fetching private medical record from origin...";
                try {
                    const res = await fetchMedicalReport("123");
                    const r = res.data;
                    const v = r.vital_signs || {};
                    reportBox.className = "result-box is-success";
                    reportBox.innerHTML =
                        "<strong>Patient:</strong> " + escapeHtml(r.name) + " (ID " + escapeHtml(r.patient_id) + ")<br>" +
                        "<strong>Diagnosis:</strong> " + escapeHtml(r.diagnosis) + "<br>" +
                        "<strong>Vitals:</strong> BP " + escapeHtml(v.blood_pressure || "n/a") +
                        " &middot; HR " + escapeHtml(v.heart_rate || "n/a") +
                        " &middot; SpO2 " + escapeHtml(v.spo2 || "n/a") + "<br>" +
                        "<strong>Doctor:</strong> " + escapeHtml(r.consulting_doctor || "n/a") +
                        '<div class="result-meta"><strong>Cache-Control:</strong> <code>' + escapeHtml(res.cacheControl) +
                        '</code> &nbsp; <strong>X-Cache:</strong> <code>' + escapeHtml(res.xCache) + "</code></div>";
                } catch (err) {
                    reportBox.className = "result-box is-error";
                    reportBox.textContent = "Could not load medical report: hospital server is unreachable (" + err.message + ").";
                }
            });
        }
    }

    window.addEventListener("DOMContentLoaded", () => {
        wireInteractions();
        loadFeeds();
    });
})();
