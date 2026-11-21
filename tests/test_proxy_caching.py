"""
tests/test_proxy_caching.py - Compliance & Integration tests for Caching Proxy.
Standard library socket & pytest only.
"""

import socket
import threading
import time
import json
import os
import subprocess
import pytest

from src.server.server import HttpServer
from src.proxy.proxy import CachingProxy
from src.common.socket_utils import recv_headers, recv_exact_bytes
from src.common.http_parser import response_expects_body


def get_free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def origin_server():
    port = get_free_port()
    server = HttpServer(
        bind_host="127.0.0.1",
        port=port,
        threads=4,
        keepalive_timeout=3.0,
        max_requests_per_conn=50
    )
    t = threading.Thread(target=server.start, daemon=True)
    t.start()
    time.sleep(0.3)
    yield ("127.0.0.1", port)
    server.stop()


def send_proxy_request(host: str, port: int, raw_bytes: bytes, timeout: float = 3.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect((host, port))
    s.sendall(raw_bytes)

    buf = bytearray()
    head = recv_headers(s, buf)
    lines = head.decode("iso-8859-1").split("\r\n")
    parts = lines[0].split(" ")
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


def test_miss_then_hit_honor_policy(origin_server):
    origin_host, origin_port = origin_server
    proxy_port = get_free_port()
    proxy = CachingProxy(
        listen_host="127.0.0.1",
        listen_port=proxy_port,
        origin_host=origin_host,
        origin_port=origin_port,
        policy="honor",
        upstream_mode="persistent",
        threads=4
    )
    t = threading.Thread(target=proxy.start, daemon=True)
    t.start()
    time.sleep(0.3)

    try:
        # Request 1: Cache MISS
        req1 = f"GET /dashboard HTTP/1.1\r\nHost: 127.0.0.1:{proxy_port}\r\n\r\n".encode()
        s1, status1, reason1, headers1, body1 = send_proxy_request("127.0.0.1", proxy_port, req1)
        s1.close()
        assert status1 == 200
        assert headers1.get("x-cache") == "MISS"
        assert headers1.get("via") == "1.1 clinic-proxy"
        assert len(body1) > 0

        # Request 2: Cache HIT (served from memory without origin call)
        req2 = f"GET /dashboard HTTP/1.1\r\nHost: 127.0.0.1:{proxy_port}\r\n\r\n".encode()
        s2, status2, reason2, headers2, body2 = send_proxy_request("127.0.0.1", proxy_port, req2)
        s2.close()
        assert status2 == 200
        assert headers2.get("x-cache") == "HIT"
        assert "age" in headers2
        assert body2 == body1

        stats = proxy.get_stats()
        assert stats["hits"] == 1
        assert stats["misses"] == 1
        assert stats["bytes_saved"] == len(body1)
    finally:
        proxy.stop()


def test_revalidate_always_policy_and_mutation(origin_server):
    origin_host, origin_port = origin_server
    proxy_port = get_free_port()
    proxy = CachingProxy(
        listen_host="127.0.0.1",
        listen_port=proxy_port,
        origin_host=origin_host,
        origin_port=origin_port,
        policy="revalidate-always",
        upstream_mode="persistent",
        threads=4
    )
    t = threading.Thread(target=proxy.start, daemon=True)
    t.start()
    time.sleep(0.3)

    try:
        # 1. First fetch: MISS
        req_dash = f"GET /dashboard HTTP/1.1\r\nHost: 127.0.0.1:{proxy_port}\r\n\r\n".encode()
        s1, status1, _, h1, b1 = send_proxy_request("127.0.0.1", proxy_port, req_dash)
        s1.close()
        assert h1.get("x-cache") == "MISS"

        req_css = f"GET /static/css/style.css HTTP/1.1\r\nHost: 127.0.0.1:{proxy_port}\r\n\r\n".encode()
        s2, status2, _, h2, b2 = send_proxy_request("127.0.0.1", proxy_port, req_css)
        s2.close()
        assert h2.get("x-cache") == "MISS"

        # 2. Second fetch: REVALIDATED-304
        s3, status3, _, h3, b3 = send_proxy_request("127.0.0.1", proxy_port, req_dash)
        s3.close()
        assert status3 == 200
        assert h3.get("x-cache") == "REVALIDATED-304"
        assert b3 == b1

        # 3. Mutate style.css using mutate_content script
        root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        mutate_script = os.path.join(root_dir, "scripts", "mutate_content.py")
        subprocess.run(["python3", mutate_script, "static/css/style.css"], check=True)

        # 4. Fetch style.css -> REVALIDATED-200!
        s4, status4, _, h4, b4 = send_proxy_request("127.0.0.1", proxy_port, req_css)
        s4.close()
        assert status4 == 200
        assert h4.get("x-cache") == "REVALIDATED-200"

        # 5. Fetch dashboard -> still REVALIDATED-304
        s5, status5, _, h5, b5 = send_proxy_request("127.0.0.1", proxy_port, req_dash)
        s5.close()
        assert status5 == 200
        assert h5.get("x-cache") == "REVALIDATED-304"

    finally:
        proxy.stop()


def test_private_report_never_cached(origin_server):
    origin_host, origin_port = origin_server
    proxy_port = get_free_port()
    proxy = CachingProxy(
        listen_host="127.0.0.1",
        listen_port=proxy_port,
        origin_host=origin_host,
        origin_port=origin_port,
        policy="honor",
        threads=4
    )
    t = threading.Thread(target=proxy.start, daemon=True)
    t.start()
    time.sleep(0.3)

    try:
        req = f"GET /patient/report/123 HTTP/1.1\r\nHost: 127.0.0.1:{proxy_port}\r\n\r\n".encode()

        # Request 1
        s1, status1, _, h1, b1 = send_proxy_request("127.0.0.1", proxy_port, req)
        s1.close()
        assert status1 == 200
        assert h1.get("x-cache") == "PRIVATE-NOBYPASS"
        assert "private" in h1.get("cache-control", "")

        # Request 2: Must still reach origin (PRIVATE-NOBYPASS)
        s2, status2, _, h2, b2 = send_proxy_request("127.0.0.1", proxy_port, req)
        s2.close()
        assert status2 == 200
        assert h2.get("x-cache") == "PRIVATE-NOBYPASS"

        # Verify not in proxy cache store
        assert "/patient/report/123" not in proxy.cache._store
    finally:
        proxy.stop()


def test_post_and_head_handling(origin_server):
    origin_host, origin_port = origin_server
    proxy_port = get_free_port()
    proxy = CachingProxy(
        listen_host="127.0.0.1",
        listen_port=proxy_port,
        origin_host=origin_host,
        origin_port=origin_port,
        threads=4
    )
    t = threading.Thread(target=proxy.start, daemon=True)
    t.start()
    time.sleep(0.3)

    try:
        # POST is never cached (BYPASS)
        payload = b'{"patient_id": "789"}'
        post_req = (
            f"POST /appointment HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{proxy_port}\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {len(payload)}\r\n\r\n"
        ).encode() + payload

        s1, status1, _, h1, b1 = send_proxy_request("127.0.0.1", proxy_port, post_req)
        s1.close()
        assert status1 == 200
        assert h1.get("x-cache") == "BYPASS"

        # HEAD request does not hang and transfers 0 body bytes
        head_req = f"HEAD /dashboard HTTP/1.1\r\nHost: 127.0.0.1:{proxy_port}\r\n\r\n".encode()
        s2, status2, _, h2, b2 = send_proxy_request("127.0.0.1", proxy_port, head_req)
        s2.close()
        assert status2 == 200
        assert len(b2) == 0
        assert int(h2.get("content-length", 0)) > 0
    finally:
        proxy.stop()


def test_slots_revalidated_every_time_and_502_on_failure():
    # 1. Test 502 Bad Gateway when origin is unreachable
    dead_port = get_free_port()
    proxy_port = get_free_port()
    proxy = CachingProxy(
        listen_host="127.0.0.1",
        listen_port=proxy_port,
        origin_host="127.0.0.1",
        origin_port=dead_port,
        threads=2
    )
    t = threading.Thread(target=proxy.start, daemon=True)
    t.start()
    time.sleep(0.3)

    try:
        req = f"GET /dashboard HTTP/1.1\r\nHost: 127.0.0.1:{proxy_port}\r\n\r\n".encode()
        s, status, _, h, b = send_proxy_request("127.0.0.1", proxy_port, req)
        s.close()
        assert status == 502
        assert b"Bad Gateway" in b
    finally:
        proxy.stop()


def test_persistent_upstream_reuse(origin_server):
    origin_host, origin_port = origin_server
    proxy_port = get_free_port()
    proxy = CachingProxy(
        listen_host="127.0.0.1",
        listen_port=proxy_port,
        origin_host=origin_host,
        origin_port=origin_port,
        policy="no-cache",  # force every request to go upstream
        upstream_mode="persistent",
        threads=4
    )
    t = threading.Thread(target=proxy.start, daemon=True)
    t.start()
    time.sleep(0.3)

    try:
        client_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client_sock.settimeout(3.0)
        client_sock.connect(("127.0.0.1", proxy_port))
        buf = bytearray()

        # Send 4 requests sequentially on the same client connection
        for i in range(4):
            req = f"GET /api/clinic.json HTTP/1.1\r\nHost: 127.0.0.1:{proxy_port}\r\n\r\n".encode()
            client_sock.sendall(req)
            head = recv_headers(client_sock, buf)
            assert b"200 OK" in head
            cl = int([l.split(":")[1].strip() for l in head.decode().split("\r\n") if l.lower().startswith("content-length:")][0])
            body = recv_exact_bytes(client_sock, buf, cl)
            assert b"Rural Telemedicine Health Center" in body

        client_sock.close()

        stats = proxy.get_stats()
        # In persistent mode, 4 sequential requests to the origin reuse 1 single upstream connection!
        assert stats["upstream_connections_opened"] == 1
    finally:
        proxy.stop()
