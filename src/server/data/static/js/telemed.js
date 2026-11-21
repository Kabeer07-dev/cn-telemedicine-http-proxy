// Telemedicine Telemetry & Diagnostics Hook
function scheduleAppointment(patientId, doctorId, slot) {
    return fetch("/appointment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ patient_id: patientId, doctor_id: doctorId, slot: slot })
    }).then(res => res.json());
}
