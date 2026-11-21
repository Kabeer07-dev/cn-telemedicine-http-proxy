"""
src/server/routing.py - Request routing, MIME resolution, cache headers, and conditional GET.
Standard library only: os, json, hashlib, mimetypes, datetime, typing.
"""

import os
import json
import hashlib
import mimetypes
from datetime import datetime, timezone
from typing import Dict, Any, Tuple, Optional
from src.common.http_parser import HttpRequest, HttpResponse, HttpError
from src.common.socket_utils import format_http_date, parse_http_date

# Ensure mime types are registered
mimetypes.init()
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/pdf", ".pdf")
mimetypes.add_type("image/jpeg", ".jpg")
mimetypes.add_type("image/jpeg", ".jpeg")
mimetypes.add_type("image/png", ".png")


class Router:
    """Handles URL routing, static file retrieval, cache policy, and conditional GET."""

    def __init__(self, data_dir: str, stats_provider=None):
        self.data_dir = os.path.realpath(data_dir)
        self.stats_provider = stats_provider

    def handle_request(self, req: HttpRequest) -> HttpResponse:
        path = req.path

        # 1. API endpoint: POST /appointment
        if req.method == "POST" and path == "/appointment":
            return self._handle_post_appointment(req)

        # 2. Redirect: GET/HEAD /old-portal -> 301 to /dashboard
        if path == "/old-portal":
            return self._handle_redirect_old_portal()

        # 3. Explicit Mock 404: GET/HEAD /doctors/retired.jpg
        if path in ("/doctors/retired.jpg", "/static/images/doctors/retired.jpg"):
            raise HttpError(404, "Doctor retired and not found")

        # 4. Telemedicine private patient report: GET/HEAD /patient/report/123
        if path == "/patient/report/123":
            return self._handle_patient_report(req)

        # 5. Server telemetry: GET/HEAD /_stats
        if path == "/_stats":
            return self._handle_server_stats(req)

        # 6. Static / File endpoints: GET or HEAD
        if req.method in ("GET", "HEAD"):
            return self._handle_static_or_dashboard(req)

        # If method not matched
        raise HttpError(405, "Method Not Allowed", {"Allow": "GET, HEAD, POST"})

    def _handle_post_appointment(self, req: HttpRequest) -> HttpResponse:
        """Handles POST appointment booking, strictly uncacheable."""
        try:
            body_data = json.loads(req.body.decode("utf-8")) if req.body else {}
        except Exception:
            body_data = {"raw": req.body.decode("iso-8859-1", errors="replace")}

        patient_id = body_data.get("patient_id", "123")
        doc_id = body_data.get("doctor_id", "dr1")
        slot = body_data.get("slot", "09:00 AM")

        confirmation = {
            "status": "confirmed",
            "appointment_id": f"APT-{patient_id}-{hashlib.md5(str(datetime.now().timestamp()).encode()).hexdigest()[:6]}",
            "patient_id": patient_id,
            "doctor_id": doc_id,
            "slot": slot,
            "timestamp": format_http_date(),
            "notice": "Rural telemedicine consult confirmed. Bandwidth reserved on Subnet A."
        }
        resp_body = json.dumps(confirmation, indent=2).encode("utf-8")
        etag = f'"{hashlib.sha256(resp_body).hexdigest()}"'
        now_str = format_http_date()

        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(resp_body)),
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "Date": now_str,
            "Server": "Telemedicine-HTTP/1.1",
            "Last-Modified": now_str,
            "ETag": etag,
        }
        return HttpResponse(200, "OK", headers, resp_body)

    def _handle_redirect_old_portal(self) -> HttpResponse:
        """Returns 301 Moved Permanently to /dashboard."""
        body = b"<!DOCTYPE html><html><body><h1>301 Moved Permanently</h1><p>Redirecting to <a href=\"/dashboard\">/dashboard</a></p></body></html>\n"
        now_str = format_http_date()
        etag = f'"{hashlib.sha256(body).hexdigest()}"'
        headers = {
            "Location": "/dashboard",
            "Content-Type": "text/html; charset=utf-8",
            "Content-Length": str(len(body)),
            "Date": now_str,
            "Server": "Telemedicine-HTTP/1.1",
            "Last-Modified": now_str,
            "ETag": etag,
            "Cache-Control": "public, max-age=3600"
        }
        return HttpResponse(301, "Moved Permanently", headers, body)

    def _handle_patient_report(self, req: HttpRequest) -> HttpResponse:
        """Handles sensitive patient medical records - MUST NEVER BE CACHED."""
        report = {
            "patient_id": "123",
            "name": "Jane Doe",
            "diagnosis": "Cardiovascular Hypertension (Stage 1)",
            "telemetry_rtt_tier": "Rural Satellite Link (Subnet A)",
            "vital_signs": {
                "blood_pressure": "138/88 mmHg",
                "heart_rate": "74 bpm",
                "spo2": "98%"
            },
            "timestamp": format_http_date(),
            "consulting_doctor": "Dr. Sarah Chen (Cardiology)"
        }
        body = json.dumps(report, indent=2).encode("utf-8")
        now_str = format_http_date()
        etag = f'"{hashlib.sha256(body).hexdigest()}"'
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(body)),
            "Cache-Control": "private, no-store",
            "Pragma": "no-cache",
            "Date": now_str,
            "Server": "Telemedicine-HTTP/1.1",
            "Last-Modified": now_str,
            "ETag": etag,
        }
        return HttpResponse(200, "OK", headers, body)

    def _handle_server_stats(self, req: HttpRequest) -> HttpResponse:
        """Returns JSON telemetry regarding accepted connections and requests served."""
        if self.stats_provider:
            stats = self.stats_provider()
        else:
            stats = {"status": "operational"}
        body = json.dumps(stats, indent=2).encode("utf-8")
        now_str = format_http_date()
        etag = f'"{hashlib.sha256(body).hexdigest()}"'
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(body)),
            "Cache-Control": "no-cache, no-store",
            "Date": now_str,
            "Server": "Telemedicine-HTTP/1.1",
            "Last-Modified": now_str,
            "ETag": etag,
        }
        return HttpResponse(200, "OK", headers, body)

    def _handle_static_or_dashboard(self, req: HttpRequest) -> HttpResponse:
        """Serves dashboard or static files with strict path validation and conditional GET."""
        req_path = req.path
        if req_path in ("/", "/dashboard"):
            rel_file = "dashboard.html"
        else:
            rel_file = req_path.lstrip("/")

        # Path traversal guard: ensure resolved path stays inside self.data_dir
        target_path = os.path.realpath(os.path.join(self.data_dir, rel_file))
        if not target_path.startswith(self.data_dir) or not os.path.exists(target_path) or os.path.isdir(target_path):
            raise HttpError(404, f"Resource {req_path} not found")

        # Read file bytes & metadata
        try:
            stat_res = os.stat(target_path)
            with open(target_path, "rb") as f:
                content = f.read()
        except Exception as e:
            raise HttpError(500, f"Error reading resource: {e}")

        # Compute strong ETag and Last-Modified
        etag = f'"{hashlib.sha256(content).hexdigest()}"'
        mtime_dt = datetime.fromtimestamp(stat_res.st_mtime, tz=timezone.utc)
        last_modified_str = format_http_date(mtime_dt)
        now_str = format_http_date()

        # Determine MIME Content-Type
        mime_type, _ = mimetypes.guess_type(target_path)
        if not mime_type:
            mime_type = "application/octet-stream"
        if mime_type.startswith("text/") or mime_type in ("application/javascript", "application/json"):
            content_type = f"{mime_type}; charset=utf-8"
        else:
            content_type = mime_type

        # Determine Cache-Control policy based on requirement:
        # - static assets: public, max-age=300
        # - /api/slots.json: no-cache
        # - announcements and clinic JSON: public, max-age=30
        # - PDFs: public, max-age=60
        norm_path = "/" + rel_file.replace("\\", "/")
        if norm_path == "/api/slots.json":
            cache_control = "no-cache"
        elif norm_path in ("/api/clinic.json", "/api/announcements.json"):
            cache_control = "public, max-age=30"
        elif norm_path.endswith(".pdf"):
            cache_control = "public, max-age=60"
        else:
            cache_control = "public, max-age=300"

        # Check Conditional GET
        # Rule: If-None-Match takes precedence over If-Modified-Since
        inm = req.get_header("if-none-match")
        ims = req.get_header("if-modified-since")

        if inm:
            # If client ETag matches our ETag
            clean_inm = inm.strip()
            # Handle weak tag prefix or wildcard
            if clean_inm == "*" or clean_inm == etag or clean_inm == etag.strip('"'):
                headers = {
                    "Content-Type": content_type,
                    "Content-Length": str(len(content)),
                    "Date": now_str,
                    "Server": "Telemedicine-HTTP/1.1",
                    "Last-Modified": last_modified_str,
                    "ETag": etag,
                    "Cache-Control": cache_control,
                }
                return HttpResponse(304, "Not Modified", headers, b"")
        elif ims:
            ims_dt = parse_http_date(ims)
            if ims_dt is not None:
                # Compare file mtime (truncated to seconds precision)
                mtime_sec = int(stat_res.st_mtime)
                ims_sec = int(ims_dt.timestamp())
                if mtime_sec <= ims_sec:
                    headers = {
                        "Content-Type": content_type,
                        "Content-Length": str(len(content)),
                        "Date": now_str,
                        "Server": "Telemedicine-HTTP/1.1",
                        "Last-Modified": last_modified_str,
                        "ETag": etag,
                        "Cache-Control": cache_control,
                    }
                    return HttpResponse(304, "Not Modified", headers, b"")

        # 200 OK Response
        headers = {
            "Content-Type": content_type,
            "Content-Length": str(len(content)),
            "Date": now_str,
            "Server": "Telemedicine-HTTP/1.1",
            "Last-Modified": last_modified_str,
            "ETag": etag,
            "Cache-Control": cache_control,
        }
        return HttpResponse(200, "OK", headers, content)
