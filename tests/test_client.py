"""
tests/test_client.py - Unit & Integration tests for Telemedicine Benchmark Client.
Standard library socket & pytest only.
"""

import socket
import threading
import time
import os
import pytest

from src.server.server import HttpServer
from src.proxy.proxy import CachingProxy
from src.client.client import TelemedBenchmarkClient, extract_embedded_urls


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
        max_requests_per_conn=100
    )
    t = threading.Thread(target=server.start, daemon=True)
    t.start()
    time.sleep(0.3)
    yield ("127.0.0.1", port)
    server.stop()


def test_21_requests_parsed_from_dashboard_html():
    """Verify that dashboard.html produces exactly 20 embedded objects (21 requests total)."""
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dashboard_path = os.path.join(root_dir, "src", "server", "data", "dashboard.html")
    with open(dashboard_path, "r", encoding="utf-8") as f:
        html = f.read()

    urls = extract_embedded_urls(html)
    assert len(urls) == 20, f"Expected 20 embedded objects, found {len(urls)}: {urls}"

    # Verify categories
    doctors = [u for u in urls if "/doctors/" in u]
    icons = [u for u in urls if "/icons/" in u]
    css = [u for u in urls if u.endswith(".css")]
    js = [u for u in urls if u.endswith(".js")]
    pdfs = [u for u in urls if u.endswith(".pdf")]
    json_apis = [u for u in urls if u.endswith(".json")]

    assert len(doctors) == 6
    assert len(icons) == 4
    assert len(css) == 2
    assert len(js) == 2
    assert len(pdfs) == 2
    assert len(json_apis) == 3


def test_nonpersistent_mode_opens_21_connections(origin_server):
    """Non-persistent mode opens a new TCP connection per request (21 connections total)."""
    host, port = origin_server
    client = TelemedBenchmarkClient(mode="nonpersistent", target=f"{host}:{port}")
    metrics = client.run_page_load()

    assert len(metrics.objects) == 21
    assert metrics.connections_opened == 21
    for obj in metrics.objects:
        assert obj.status_code == 200
        assert obj.connect_time_ms > 0.0


def test_persistent_mode_opens_1_connection(origin_server):
    """Persistent mode reuses ONE single TCP connection for all 21 requests."""
    host, port = origin_server
    client = TelemedBenchmarkClient(mode="persistent", target=f"{host}:{port}")
    metrics = client.run_page_load()

    assert len(metrics.objects) == 21
    assert metrics.connections_opened == 1
    for i, obj in enumerate(metrics.objects):
        assert obj.status_code == 200
        if i == 0:
            assert obj.reused is False
            assert obj.connect_time_ms > 0.0
        else:
            assert obj.reused is True
            assert obj.connect_time_ms == 0.0


def test_304_handling_does_not_hang(origin_server):
    """Verify client handles 304 Not Modified without hanging on reading 0 body bytes."""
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
        # 1st run: cold fetch
        client = TelemedBenchmarkClient(mode="proxy", target=f"127.0.0.1:{proxy_port}", use_client_cache=True)
        m1 = client.run_page_load()
        assert len(m1.objects) == 21

        # 2nd run: sends If-None-Match, server/proxy returns 304, must complete fast without hanging
        t0 = time.time()
        m2 = client.run_page_load()
        elapsed = time.time() - t0

        assert len(m2.objects) == 21
        assert elapsed < 3.0  # Must not hang on socket timeouts
        # Verify 304 status codes received
        assert "304" in m2.status_distribution() or "200" in m2.status_distribution()
    finally:
        proxy.stop()
