// Telemedicine Portal Network Helpers (raw HTTP/1.1 relative endpoints)
async function scheduleAppointment(patientId, doctorId, slot) {
    const res = await fetch("/appointment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ patient_id: patientId, doctor_id: doctorId, slot: slot })
    });
    if (!res.ok) {
        throw new Error("Server returned HTTP " + res.status);
    }
    const data = await res.json();
    return {
        data: data,
        xCache: res.headers.get("X-Cache") || "DIRECT (no proxy)",
        cacheControl: res.headers.get("Cache-Control") || "n/a"
    };
}

async function fetchMedicalReport(patientId) {
    const res = await fetch("/patient/report/" + encodeURIComponent(patientId));
    if (!res.ok) {
        throw new Error("Server returned HTTP " + res.status);
    }
    const data = await res.json();
    return {
        data: data,
        xCache: res.headers.get("X-Cache") || "DIRECT (no proxy)",
        cacheControl: res.headers.get("Cache-Control") || "n/a"
    };
}
