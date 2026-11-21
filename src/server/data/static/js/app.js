// Telemedicine Core Client Application
console.log("[Telemed] Initializing client subsystems...");
window.addEventListener("DOMContentLoaded", () => {
    console.log("[Telemed] DOM ready. Fetching active clinic feeds...");
    fetch("/api/slots.json").then(r => r.json()).then(console.log).catch(console.error);
});
