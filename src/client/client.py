"""
src/client/client.py - High-precision Telemedicine HTTP/1.1 Benchmark Client.
Standard library only: socket, html.parser, time, argparse, re, sys, typing.
"""

import socket
import time
import argparse
import re
import sys
from html.parser import HTMLParser
from typing import List, Dict, Tuple, Optional, Any

from src.common.http_parser import (
    parse_response_head, response_expects_body
)
from src.common.socket_utils import (
    recv_headers, recv_exact_bytes
)
from src.client.metrics import PageLoadMetrics, ObjectMetric


class EmbeddedResourceExtractor(HTMLParser):
    """Parses HTML document to extract embedded asset URLs in document order."""

    def __init__(self):
        super().__init__()
        self.urls: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]):
        attr_dict = {k.lower(): (v or "") for k, v in attrs}
        if tag == "link" and attr_dict.get("rel", "").lower() == "stylesheet":
            href = attr_dict.get("href")
            if href and href not in self.urls:
                self.urls.append(href)
        elif tag == "script" and "src" in attr_dict:
            src = attr_dict.get("src")
            if src and src not in self.urls:
                self.urls.append(src)
        elif tag == "img" and "src" in attr_dict:
            src = attr_dict.get("src")
            if src and src not in self.urls:
                self.urls.append(src)
        elif tag == "a" and "href" in attr_dict:
            href = attr_dict.get("href")
            if href and (href.endswith(".pdf") or href.startswith("/static/")) and href not in self.urls:
                self.urls.append(href)

    def handle_data(self, data: str):
        # Scan inline scripts or JSON configuration arrays for embedded APIs
        found = re.findall(r'["\'](/api/[\w\.-]+\.json)["\']', data)
        for u in found:
            if u not in self.urls:
                self.urls.append(u)


def extract_embedded_urls(html_text: str) -> List[str]:
    """Extracts exactly all embedded resource URLs from the dashboard HTML."""
    parser = EmbeddedResourceExtractor()
    parser.feed(html_text)
    return parser.urls


class TelemedBenchmarkClient:
    """Raw-socket page-load client supporting nonpersistent, persistent, and proxy modes."""

    def __init__(
        self,
        mode: str = "persistent",
        target: Optional[str] = None,
        use_client_cache: bool = False,
        timeout: float = 10.0
    ):
        self.mode = mode.lower()  # "nonpersistent", "persistent", "proxy"
        self.timeout = timeout if timeout > 10.0 else 30.0
        self.use_client_cache = use_client_cache

        # Determine target host and port
        if target:
            if ":" in target:
                self.host, port_str = target.split(":", 1)
                self.port = int(port_str)
            else:
                self.host = target
                self.port = 8080 if self.mode == "proxy" else 8000
        else:
            if self.mode == "proxy":
                self.host = "10.0.1.3"
                self.port = 8080
            else:
                self.host = "10.0.3.2"
                self.port = 8000

        # In-memory client cache for --client-cache: url -> (etag, last_modified)
        self.client_cache: Dict[str, Dict[str, str]] = {}
        self.cached_embedded_urls: List[str] = []

    def _open_connection(self) -> Tuple[socket.socket, float]:
        """Opens raw TCP socket with TCP_NODELAY and measures connect latency with retry for lossy links."""
        last_exc = None
        for attempt in range(3):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(self.timeout)

            t0 = time.perf_counter()
            try:
                sock.connect((self.host, self.port))
                connect_dur = time.perf_counter() - t0
                return sock, connect_dur
            except Exception as e:
                try:
                    sock.close()
                except Exception:
                    pass
                last_exc = e
                time.sleep(0.15 * (attempt + 1))
        raise last_exc

    def _fetch_resource(
        self,
        sock: socket.socket,
        buf: bytearray,
        path: str,
        keep_alive: bool = True
    ) -> Tuple[ObjectMetric, bytes, Dict[str, str]]:
        """
        Transmits raw GET request and receives full response.
        Returns: (ObjectMetric, response_body, response_headers)
        """
        # Formulate request headers
        req_headers = [
            f"Host: {self.host}:{self.port}",
            f"User-Agent: Telemed-Benchmark/1.0",
            f"Connection: {'keep-alive' if keep_alive else 'close'}"
        ]

        if self.use_client_cache and path in self.client_cache:
            c = self.client_cache[path]
            if "etag" in c:
                req_headers.append(f"If-None-Match: {c['etag']}")
            if "last_modified" in c:
                req_headers.append(f"If-Modified-Since: {c['last_modified']}")

        req_bytes = f"GET {path} HTTP/1.1\r\n" + "\r\n".join(req_headers) + "\r\n\r\n"
        raw_req = req_bytes.encode("iso-8859-1")

        t_send0 = time.perf_counter()
        sock.sendall(raw_req)

        # Receive head
        head_bytes = recv_headers(sock, buf)
        t_ttfb = time.perf_counter()
        ttfb_ms = (t_ttfb - t_send0) * 1000.0

        version, status_code, reason, resp_headers = parse_response_head(head_bytes)

        body = b""
        if response_expects_body("GET", status_code):
            cl = resp_headers.get("content-length")
            if cl is not None:
                body = recv_exact_bytes(sock, buf, int(cl))

        t_end = time.perf_counter()
        total_ms = (t_end - t_send0) * 1000.0
        total_bytes = len(head_bytes) + len(body)

        x_cache = resp_headers.get("x-cache")

        # Update client cache validators
        if self.use_client_cache and status_code == 200:
            val = {}
            if "etag" in resp_headers:
                val["etag"] = resp_headers["etag"]
            if "last_modified" in resp_headers:
                val["last_modified"] = resp_headers["last_modified"]
            if val:
                self.client_cache[path] = val

        metric = ObjectMetric(
            url=path,
            status_code=status_code,
            connect_time_ms=0.0,
            ttfb_ms=ttfb_ms,
            total_time_ms=total_ms,
            bytes_received=total_bytes,
            x_cache=x_cache,
            reused=False
        )

        return metric, body, resp_headers

    def run_page_load(self) -> PageLoadMetrics:
        """Executes full page load (/dashboard + 20 embedded assets)."""
        metrics = PageLoadMetrics(mode=self.mode, target=f"{self.host}:{self.port}")
        metrics.start()

        if self.mode == "nonpersistent":
            self._run_nonpersistent(metrics)
        else:
            self._run_persistent(metrics)

        metrics.finish()
        return metrics

    def _run_nonpersistent(self, metrics: PageLoadMetrics):
        """Fetches dashboard and 20 objects using a new TCP connection for each request."""
        # 1. Fetch /dashboard
        sock, conn_dur = self._open_connection()
        metrics.record_connect(conn_dur)
        buf = bytearray()
        metric_dash, body_dash, _ = self._fetch_resource(sock, buf, "/dashboard", keep_alive=False)
        metric_dash.connect_time_ms = round(conn_dur * 1000.0, 3)
        metrics.record_object(metric_dash)
        sock.close()

        # Parse or reuse cached embedded object URLs
        if body_dash:
            self.cached_embedded_urls = extract_embedded_urls(body_dash.decode("utf-8", errors="replace"))
        embedded_urls = self.cached_embedded_urls

        # 2. Fetch all embedded objects sequentially
        for url in embedded_urls:
            last_err = None
            for attempt in range(3):
                sock, conn_dur = self._open_connection()
                metrics.record_connect(conn_dur)
                buf = bytearray()
                try:
                    m, _, _ = self._fetch_resource(sock, buf, url, keep_alive=False)
                    m.connect_time_ms = round(conn_dur * 1000.0, 3)
                    metrics.record_object(m)
                    last_err = None
                    break
                except (socket.timeout, TimeoutError, ConnectionResetError, BrokenPipeError) as e:
                    last_err = e
                    time.sleep(0.2 * (attempt + 1))
                finally:
                    try:
                        sock.close()
                    except Exception:
                        pass
            if last_err is not None:
                raise last_err

    def _run_persistent(self, metrics: PageLoadMetrics):
        """Fetches dashboard and 20 objects over ONE persistent TCP connection."""
        sock, conn_dur = self._open_connection()
        metrics.record_connect(conn_dur)
        buf = bytearray()

        # 1. Fetch /dashboard
        metric_dash, body_dash, _ = self._fetch_resource(sock, buf, "/dashboard", keep_alive=True)
        metric_dash.connect_time_ms = round(conn_dur * 1000.0, 3)
        metric_dash.reused = False
        metrics.record_object(metric_dash)

        # Parse or reuse cached embedded object URLs
        if body_dash:
            self.cached_embedded_urls = extract_embedded_urls(body_dash.decode("utf-8", errors="replace"))
        embedded_urls = self.cached_embedded_urls

        # 2. Fetch all embedded objects sequentially on the SAME socket
        for i, url in enumerate(embedded_urls):
            is_last = (i == len(embedded_urls) - 1)
            try:
                m, _, _ = self._fetch_resource(sock, buf, url, keep_alive=not is_last)
            except (socket.timeout, TimeoutError, ConnectionResetError, BrokenPipeError):
                try:
                    sock.close()
                except Exception:
                    pass
                sock, conn_dur = self._open_connection()
                metrics.record_connect(conn_dur)
                buf = bytearray()
                m, _, _ = self._fetch_resource(sock, buf, url, keep_alive=not is_last)
            m.connect_time_ms = 0.0
            m.reused = True
            metrics.record_object(m)

        try:
            sock.close()
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description="Telemedicine HTTP/1.1 Page Load Benchmark Client")
    parser.add_argument("--mode", choices=["nonpersistent", "persistent", "proxy"], default="persistent",
                        help="Connection mode: nonpersistent | persistent | proxy")
    parser.add_argument("--target", default=None, help="Target host:port (defaults based on mode)")
    parser.add_argument("--visit", choices=["cold", "warm"], default="cold",
                        help="Visit type: cold | warm (warm performs untimed warmup first)")
    parser.add_argument("--client-cache", action="store_true", help="Enable client-side validator cache (IMS/INM)")
    parser.add_argument("--json", action="store_true", help="Output JSON result only")
    parser.add_argument("--timeout", type=float, default=35.0, help="Socket timeout (s)")

    args = parser.parse_args()

    client = TelemedBenchmarkClient(
        mode=args.mode,
        target=args.target,
        use_client_cache=args.client_cache,
        timeout=args.timeout
    )

    # If warm visit requested, do one untimed warmup first
    if args.visit == "warm":
        _ = client.run_page_load()

    # Timed run
    metrics = client.run_page_load()

    if args.json:
        print(metrics.to_json())
    else:
        print(metrics.summary_table())


if __name__ == "__main__":
    main()
