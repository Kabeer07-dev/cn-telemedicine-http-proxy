"""
tests/test_server_compliance.py - Real socket compliance tests for HTTP/1.1 Server.
Standard library socket & pytest only.
"""

import socket
import threading
import time
import json
import pytest
from src.server.server import HttpServer
from src.common.socket_utils import recv_headers, recv_exact_bytes, format_http_date
from src.common.http_parser import response_expects_body


def get_free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def server_instance():
    port = get_free_port()
    server = HttpServer(
        bind_host="127.0.0.1",
        port=port,
        threads=4,
        keepalive_timeout=2.0,
        max_requests_per_conn=10
    )
    t = threading.Thread(target=server.start, daemon=True)
    t.start()
    time.sleep(0.3)  # Allow socket bind
    yield ("127.0.0.1", port)
    server.stop()


def send_raw_request(host: str, port: int, raw_bytes: bytes, timeout: float = 3.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect((host, port))
    s.sendall(raw_bytes)
    
    buf = bytearray()
    head = recv_headers(s, buf)
    # Parse status and headers
    lines = head.decode("iso-8859-1").split("\r\n")
    status_line = lines[0]
    parts = status_line.split(" ")
    status_code = int(parts[1])
    reason = " ".join(parts[2:]) if len(parts) > 2 else ""
    
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()

    body = b""
    cl = headers.get("content-length")
    method = raw_bytes.split(b" ")[0].decode()
    if cl and response_expects_body(method, status_code):
        body = recv_exact_bytes(s, buf, int(cl))

    return s, status_code, reason, headers, body


def test_get_dashboard_200(server_instance):
    host, port = server_instance
    req = f"GET /dashboard HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
    s, status, reason, headers, body = send_raw_request(host, port, req)
    s.close()

    assert status == 200
    assert reason == "OK"
    assert "content-length" in headers
    assert int(headers["content-length"]) == len(body)
    assert "date" in headers
    assert headers["server"] == "Telemedicine-HTTP/1.1"
    assert "text/html" in headers["content-type"]
    assert "last-modified" in headers
    assert "etag" in headers
    assert headers["etag"].startswith('"') and headers["etag"].endswith('"')
    assert "public, max-age=300" in headers["cache-control"]
    assert b"Rural Telemedicine Portal" in body


def test_head_dashboard_no_body(server_instance):
    host, port = server_instance
    req = f"HEAD /dashboard HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
    s, status, reason, headers, body = send_raw_request(host, port, req)
    s.close()

    assert status == 200
    assert "content-length" in headers
    assert int(headers["content-length"]) > 0  # Content-Length matches resource size
    assert len(body) == 0  # But 0 body bytes transferred
    assert "date" in headers
    assert "etag" in headers


def test_post_appointment_200(server_instance):
    host, port = server_instance
    payload = json.dumps({"patient_id": "456", "doctor_id": "dr2", "slot": "10:30 AM"}).encode()
    req = (
        f"POST /appointment HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n\r\n"
    ).encode() + payload

    s, status, reason, headers, body = send_raw_request(host, port, req)
    s.close()

    assert status == 200
    assert "date" in headers
    assert "no-store" in headers["cache-control"]
    data = json.loads(body.decode())
    assert data["status"] == "confirmed"
    assert data["patient_id"] == "456"


def test_redirect_old_portal_301(server_instance):
    host, port = server_instance
    req = f"GET /old-portal HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
    s, status, reason, headers, body = send_raw_request(host, port, req)
    s.close()

    assert status == 301
    assert "date" in headers
    assert headers["location"] == "/dashboard"


def test_retired_doctor_404_standard_reason(server_instance):
    host, port = server_instance
    req = f"GET /doctors/retired.jpg HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
    s, status, reason, headers, body = send_raw_request(host, port, req)
    s.close()

    assert status == 404
    assert reason == "Not Found"  # Standard reason phrase
    assert "date" in headers
    data = json.loads(body.decode())
    assert data["status"] == 404


def test_patient_report_private_no_store(server_instance):
    host, port = server_instance
    req = f"GET /patient/report/123 HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
    s, status, reason, headers, body = send_raw_request(host, port, req)
    s.close()

    assert status == 200
    assert "date" in headers
    assert headers["cache-control"] == "private, no-store"
    data = json.loads(body.decode())
    assert data["patient_id"] == "123"
    assert data.get("synthetic_data") is True
    assert "telemetry_rtt_tier" not in data


def test_conditional_get_precedence(server_instance):
    host, port = server_instance
    # 1. Fetch resource to obtain current ETag
    req1 = f"GET /dashboard HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
    s1, status1, reason1, headers1, body1 = send_raw_request(host, port, req1)
    s1.close()
    etag = headers1["etag"]

    # 2. Conditional GET matching If-None-Match -> 304 Not Modified with NO body
    req2 = f"GET /dashboard HTTP/1.1\r\nHost: {host}:{port}\r\nIf-None-Match: {etag}\r\n\r\n".encode()
    s2, status2, reason2, headers2, body2 = send_raw_request(host, port, req2)
    s2.close()
    assert status2 == 304
    assert reason2 == "Not Modified"
    assert "date" in headers2
    assert len(body2) == 0

    # 3. If-None-Match mismatches, but If-Modified-Since matches
    # RFC 7232: If-None-Match takes precedence! Must return 200 OK.
    req3 = (
        f"GET /dashboard HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"If-None-Match: \"non-matching-etag\"\r\n"
        f"If-Modified-Since: {format_http_date()}\r\n\r\n"
    ).encode()
    s3, status3, reason3, headers3, body3 = send_raw_request(host, port, req3)
    s3.close()
    assert status3 == 200
    assert len(body3) > 0

    # 4. Only If-Modified-Since matching (current/future date) -> 304 Not Modified
    req4 = (
        f"GET /dashboard HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"If-Modified-Since: {format_http_date()}\r\n\r\n"
    ).encode()
    s4, status4, reason4, headers4, body4 = send_raw_request(host, port, req4)
    s4.close()
    assert status4 == 304
    assert len(body4) == 0


def test_rfc7230_no_body_responses():
    # Verify response_expects_body logic for HEAD, 1xx, 204, 304
    assert response_expects_body("HEAD", 200) is False
    assert response_expects_body("HEAD", 404) is False
    assert response_expects_body("GET", 304) is False
    assert response_expects_body("GET", 204) is False
    assert response_expects_body("GET", 100) is False
    assert response_expects_body("GET", 101) is False
    assert response_expects_body("GET", 200) is True
    assert response_expects_body("POST", 200) is True


def test_keep_alive_connection_reuse(server_instance):
    host, port = server_instance
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(3.0)
    s.connect((host, port))
    buf = bytearray()

    # Request 1 on persistent connection
    req1 = f"GET /dashboard HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
    s.sendall(req1)
    head1 = recv_headers(s, buf)
    assert b"200 OK" in head1
    assert b"Date:" in head1
    assert b"Connection: keep-alive" in head1
    assert b"Keep-Alive: timeout=" in head1
    # Read body
    cl1 = int([l.split(":")[1].strip() for l in head1.decode().split("\r\n") if l.lower().startswith("content-length:")][0])
    body1 = recv_exact_bytes(s, buf, cl1)
    assert len(body1) == cl1

    # Request 2 on SAME socket
    req2 = f"GET /api/clinic.json HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
    s.sendall(req2)
    head2 = recv_headers(s, buf)
    assert b"200 OK" in head2
    assert b"Connection: keep-alive" in head2
    cl2 = int([l.split(":")[1].strip() for l in head2.decode().split("\r\n") if l.lower().startswith("content-length:")][0])
    body2 = recv_exact_bytes(s, buf, cl2)
    assert b"Rural Telemedicine Health Center" in body2

    # Request 3 with Connection: close
    req3 = f"GET /_stats HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: close\r\n\r\n".encode()
    s.sendall(req3)
    head3 = recv_headers(s, buf)
    assert b"200 OK" in head3
    assert b"Connection: close" in head3
    cl3 = int([l.split(":")[1].strip() for l in head3.decode().split("\r\n") if l.lower().startswith("content-length:")][0])
    body3 = recv_exact_bytes(s, buf, cl3)
    stats = json.loads(body3.decode())
    assert stats["total_requests_served"] >= 3

    # Socket should now be closed by the server
    trailing = s.recv(1024)
    assert len(trailing) == 0
    s.close()


def test_malformed_requests_dont_crash_server(server_instance):
    host, port = server_instance
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2.0)
    s.connect((host, port))
    
    # Send garbage
    s.sendall(b"RANDOM_GARBAGE_PAYLOAD\r\n\r\n")
    buf = bytearray()
    head = recv_headers(s, buf)
    assert b"400 Bad Request" in head
    assert b"Date:" in head
    s.close()

    # Verify server is still alive by connecting and sending a valid request
    s2, status, reason, headers, body = send_raw_request(host, port, f"GET /_stats HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
    s2.close()
    assert status == 200


def test_path_traversal_protection(server_instance):
    host, port = server_instance
    req = f"GET /../../../../etc/passwd HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
    s, status, reason, headers, body = send_raw_request(host, port, req)
    s.close()
    assert status == 404
    assert reason == "Not Found"
    assert "date" in headers
    assert b"root:" not in body
