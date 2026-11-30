"""
src/proxy/proxy.py - Multi-threaded Caching Proxy for Low-Bandwidth Telemedicine.
Standard library only: socket, threading, queue, time, argparse, os, sys, json, typing.
"""

import socket
import threading
import queue
import time
import argparse
import os
import sys
import json
from typing import Dict, Any, Optional, Tuple

from src.common.http_parser import (
    HttpRequest, HttpResponse, HttpError,
    parse_request_head, parse_response_head,
    response_expects_body, STATUS_CODES, MAX_BODY_SIZE
)
from src.common.socket_utils import (
    recv_headers, recv_exact_bytes, format_http_date
)
from src.common.logger import JsonlLogger
from src.proxy.cache_store import CacheStore, CacheEntry
from src.proxy.upstream_pool import UpstreamConnectionPool

HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade"
}


class CachingProxy:
    """Multi-threaded raw-socket caching proxy with persistent upstream connection pooling."""

    def __init__(
        self,
        listen_host: str = "10.0.1.3",
        listen_port: int = 8080,
        origin_host: str = "10.0.3.2",
        origin_port: int = 8000,
        policy: str = "honor",
        upstream_mode: str = "persistent",
        threads: int = 16,
        queue_size: int = 128,
        keepalive_timeout: float = 5.0,
        max_cache_mb: float = 50.0,
        log_path: Optional[str] = None
    ):
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.origin_host = origin_host
        self.origin_port = origin_port
        self.policy = policy.lower()
        self.upstream_mode = upstream_mode.lower()
        self.num_threads = threads
        self.queue_size = queue_size
        self.keepalive_timeout = keepalive_timeout

        root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.log_path = log_path or os.path.join(root_dir, "logs", "proxy_decisions.jsonl")
        self.logger = JsonlLogger(self.log_path)

        self.cache = CacheStore(max_cache_mb=max_cache_mb, policy=self.policy)
        self.upstream_pool = UpstreamConnectionPool(
            origin_host=self.origin_host,
            origin_port=self.origin_port,
            mode=self.upstream_mode,
            connect_timeout=self.keepalive_timeout
        )

        # Telemetry metrics
        self._stats_lock = threading.Lock()
        self.client_connections_accepted = 0
        self.active_client_connections = 0
        self.hits = 0
        self.misses = 0
        self.count_304 = 0
        self.revalidated_200_count = 0
        self.bypass_count = 0
        self.bytes_saved = 0
        self.total_requests = 0

        self.work_queue: queue.Queue = queue.Queue(maxsize=self.queue_size)
        self.worker_threads = []
        self.running = False
        self.listen_sock: Optional[socket.socket] = None

    def get_stats(self) -> Dict[str, Any]:
        with self._stats_lock:
            total_cache_lookups = self.hits + self.misses + self.count_304 + self.revalidated_200_count
            hit_ratio = round((self.hits + self.count_304) / total_cache_lookups, 4) if total_cache_lookups > 0 else 0.0
            return {
                "hits": self.hits,
                "misses": self.misses,
                "count_304": self.count_304,
                "revalidated_200_count": self.revalidated_200_count,
                "bypass_count": self.bypass_count,
                "hit_ratio": hit_ratio,
                "bytes_saved": self.bytes_saved,
                "upstream_connections_opened": self.upstream_pool.connections_opened,
                "client_connections_accepted": self.client_connections_accepted,
                "active_client_connections": self.active_client_connections,
                "policy": self.policy,
                "upstream_mode": self.upstream_mode,
                "cached_items_count": len(self.cache._store),
                "cache_bytes_used": self.cache.current_bytes
            }

    def reset(self):
        """Resets cache store and all telemetry counters."""
        self.cache.clear()
        self.upstream_pool.reset()
        with self._stats_lock:
            self.client_connections_accepted = 0
            self.hits = 0
            self.misses = 0
            self.count_304 = 0
            self.revalidated_200_count = 0
            self.bypass_count = 0
            self.bytes_saved = 0
            self.total_requests = 0

    def _worker_loop(self):
        while self.running:
            try:
                item = self.work_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            if item is None:
                break

            client_sock, client_addr, conn_id = item
            with self._stats_lock:
                self.active_client_connections += 1

            try:
                self._handle_client_connection(client_sock, client_addr, conn_id)
            finally:
                with self._stats_lock:
                    self.active_client_connections -= 1
                try:
                    client_sock.close()
                except Exception:
                    pass
                self.work_queue.task_done()

    def _handle_client_connection(self, client_sock: socket.socket, client_addr: Tuple[str, int], conn_id: str):
        client_str = f"{client_addr[0]}:{client_addr[1]}"
        client_sock.settimeout(self.keepalive_timeout)

        recv_buffer = bytearray()
        request_count = 0

        while self.running:
            t0 = time.time()
            head_bytes = b""
            try:
                head_bytes = recv_headers(client_sock, recv_buffer)
            except (socket.timeout, TimeoutError):
                break
            except ConnectionResetError:
                break
            except HttpError as he:
                self._send_error_to_client(client_sock, he)
                break
            except Exception:
                break

            if not head_bytes:
                break

            request_count += 1
            is_reused = (request_count > 1)
            req_id = f"{conn_id}-r{request_count}"

            # Parse client request
            req: Optional[HttpRequest] = None
            try:
                method, path, query, version, headers, raw_target = parse_request_head(head_bytes)
                body = b""
                if method == "POST":
                    cl_header = headers.get("content-length")
                    if cl_header is None:
                        if path == "/_proxy/reset":
                            content_length = 0
                        else:
                            raise HttpError(411, "Length Required")
                    else:
                        content_length = int(cl_header)
                    body = recv_exact_bytes(client_sock, recv_buffer, content_length)

                req = HttpRequest(method, path, query, version, headers, body, raw_target)
            except HttpError as he:
                self._send_error_to_client(client_sock, he)
                break
            except Exception as e:
                self._send_error_to_client(client_sock, HttpError(400, f"Bad Request: {e}"))
                break

            # Handle management endpoints directly at proxy
            if req.path == "/_proxy/stats":
                self._respond_proxy_stats(client_sock, req)
                if not req.is_keep_alive():
                    break
                continue
            elif req.path == "/_proxy/reset":
                self.reset()
                resp = HttpResponse(200, "OK", {
                    "Content-Type": "application/json; charset=utf-8",
                    "Content-Length": "28",
                    "Date": format_http_date(),
                    "Server": "Telemedicine-Proxy/1.1",
                    "Connection": "keep-alive" if req.is_keep_alive() else "close"
                }, b'{"status": "reset_success"}\n')
                client_sock.sendall(resp.to_bytes())
                if not req.is_keep_alive():
                    break
                continue

            # Process proxy request through cache / origin
            resp, decision, reason_code, upstream_bytes, saved_bytes, upstream_reused = self._process_request(req)

            # Keep-Alive negotiation
            keep_alive = req.is_keep_alive() and self.running
            resp.set_header("Connection", "keep-alive" if keep_alive else "close")
            resp.set_header("Via", "1.1 clinic-proxy")

            include_body = response_expects_body(req.method, resp.status_code)
            raw_resp = resp.to_bytes(include_body=include_body)

            try:
                client_sock.sendall(raw_resp)
            except Exception:
                break

            latency_ms = (time.time() - t0) * 1000.0

            # Log decision
            self.logger.log({
                "timestamp": time.time(),
                "request_id": req_id,
                "method": req.method,
                "url": req.path,
                "decision": decision,
                "reason_code": reason_code,
                "upstream_bytes": upstream_bytes,
                "bytes_saved": saved_bytes,
                "latency_ms": round(latency_ms, 3),
                "upstream_conn_reused": upstream_reused,
                "client_conn_id": conn_id,
                "request_num_on_conn": request_count
            })

            if not keep_alive:
                break

    def _process_request(self, req: HttpRequest) -> Tuple[HttpResponse, str, str, int, int, bool]:
        """
        Executes proxy caching logic according to policy and cacheability rules.
        Returns: (response, decision, reason_code, upstream_bytes, bytes_saved, upstream_reused)
        """
        method = req.method
        path = req.path

        # 1. Non-cacheable methods (e.g. POST)
        if method not in ("GET", "HEAD"):
            with self._stats_lock:
                self.bypass_count += 1
            resp, up_bytes, reused = self._forward_upstream(req)
            resp.set_header("X-Cache", "BYPASS")
            return resp, "BYPASS", "not_cacheable_method", up_bytes, 0, reused

        # 2. Policy: no-cache (pure pass-through baseline)
        if self.policy == "no-cache":
            with self._stats_lock:
                self.bypass_count += 1
            resp, up_bytes, reused = self._forward_upstream(req)
            resp.set_header("X-Cache", "BYPASS")
            return resp, "BYPASS", "policy_no_cache", up_bytes, 0, reused

        # 3. Cache lookup
        cached = self.cache.get(path)

        # -------------------------------------------------------------
        # POLICY: HONOR
        # -------------------------------------------------------------
        if self.policy == "honor":
            if cached and cached.is_fresh():
                # Cache HIT! Zero upstream traffic
                with self._stats_lock:
                    self.hits += 1
                    saved = len(cached.body)
                    self.bytes_saved += saved

                # Check if client sent conditional GET that matches cached entry
                client_inm = req.get_header("if-none-match")
                if client_inm and cached.etag and (client_inm.strip() in (cached.etag, "*")):
                    # Client requested conditional validation, answer 304 directly
                    resp = HttpResponse(304, "Not Modified", dict(cached.headers), b"")
                    resp.set_header("X-Cache", "HIT")
                    resp.set_header("Age", str(cached.age_seconds()))
                    resp.set_header("Date", format_http_date())
                    return resp, "HIT", "fresh_within_max_age", 0, saved, False

                # Return cached 200 response
                resp = HttpResponse(200, "OK", dict(cached.headers), cached.body)
                resp.set_header("X-Cache", "HIT")
                resp.set_header("Age", str(cached.age_seconds()))
                return resp, "HIT", "fresh_within_max_age", 0, saved, False

            # Stale or no_cache entry: Revalidate with upstream
            if cached:
                return self._revalidate_with_upstream(req, cached)

            # Not in cache: Cache MISS
            return self._fetch_miss_from_upstream(req)

        # -------------------------------------------------------------
        # POLICY: REVALIDATE-ALWAYS
        # -------------------------------------------------------------
        elif self.policy == "revalidate-always":
            if cached:
                return self._revalidate_with_upstream(req, cached)
            else:
                return self._fetch_miss_from_upstream(req)

        # Fallback
        resp, up_bytes, reused = self._forward_upstream(req)
        resp.set_header("X-Cache", "BYPASS")
        return resp, "BYPASS", "policy_bypass", up_bytes, 0, reused

    def _revalidate_with_upstream(self, req: HttpRequest, cached: CacheEntry) -> Tuple[HttpResponse, str, str, int, int, bool]:
        """Sends conditional GET upstream to revalidate cached asset."""
        cond_headers = dict(req.headers)
        if cached.etag:
            cond_headers["if-none-match"] = cached.etag
        if cached.last_modified:
            cond_headers["if-modified-since"] = cached.last_modified

        cond_req = HttpRequest(
            method=req.method,
            path=req.path,
            query=req.query,
            version=req.version,
            headers=cond_headers,
            body=b"",
            raw_target=req.raw_target
        )

        upstream_resp, up_bytes, reused = self._forward_upstream(cond_req)

        if upstream_resp.status_code == 304:
            # 304 Not Modified: Cache is fresh! Serve cached body
            with self._stats_lock:
                self.count_304 += 1
                saved = len(cached.body)
                self.bytes_saved += saved

            self.cache.update_revalidated(req.path, upstream_resp.headers)
            resp = HttpResponse(200, "OK", dict(cached.headers), cached.body)
            # If the client itself sent a conditional header that matches, send 304 to client
            client_inm = req.get_header("if-none-match")
            if client_inm and cached.etag and (client_inm.strip() in (cached.etag, "*")):
                resp = HttpResponse(304, "Not Modified", dict(cached.headers), b"")

            resp.set_header("X-Cache", "REVALIDATED-304")
            resp.set_header("Age", "0")
            return resp, "REVALIDATED-304", "stale_revalidated_304", up_bytes, saved, reused

        elif upstream_resp.status_code == 200:
            # 200 OK: Content updated on origin! Update cache store
            with self._stats_lock:
                self.revalidated_200_count += 1

            if req.method != "HEAD":
                self.cache.put(req.path, upstream_resp.status_code, upstream_resp.headers, upstream_resp.body)
            upstream_resp.set_header("X-Cache", "REVALIDATED-200")
            upstream_resp.set_header("Age", "0")
            return upstream_resp, "REVALIDATED-200", "stale_revalidated_200", up_bytes, 0, reused

        else:
            # Other status code (e.g. 404)
            upstream_resp.set_header("X-Cache", "BYPASS")
            return upstream_resp, "BYPASS", "status_not_cacheable", up_bytes, 0, reused

    def _fetch_miss_from_upstream(self, req: HttpRequest) -> Tuple[HttpResponse, str, str, int, int, bool]:
        """Fetches resource on cache miss and stores it if cacheable."""
        upstream_resp, up_bytes, reused = self._forward_upstream(req)

        if upstream_resp.status_code == 200:
            if req.method == "HEAD":
                with self._stats_lock:
                    self.bypass_count += 1
                upstream_resp.set_header("X-Cache", "MISS")
                upstream_resp.set_header("Age", "0")
                return upstream_resp, "MISS", "head_method_not_stored", up_bytes, 0, reused

            stored, reason = self.cache.put(
                req.path, upstream_resp.status_code, upstream_resp.headers, upstream_resp.body
            )
            if stored:
                with self._stats_lock:
                    self.misses += 1
                upstream_resp.set_header("X-Cache", "MISS")
                upstream_resp.set_header("Age", "0")
                return upstream_resp, "MISS", "cache_miss", up_bytes, 0, reused
            else:
                # Private or no-store (e.g. /patient/report/123)
                with self._stats_lock:
                    self.bypass_count += 1
                upstream_resp.set_header("X-Cache", "PRIVATE-NOBYPASS")
                return upstream_resp, "PRIVATE-NOBYPASS", "private_no_store", up_bytes, 0, reused

        # Non-200 (301, 404, etc.)
        with self._stats_lock:
            self.bypass_count += 1
        upstream_resp.set_header("X-Cache", "BYPASS")
        return upstream_resp, "BYPASS", "status_not_cacheable", up_bytes, 0, reused

    def _forward_upstream(self, req: HttpRequest) -> Tuple[HttpResponse, int, bool]:
        """
        Sends HTTP request to origin server via pooled connection, stripping hop-by-hop headers.
        Returns: (HttpResponse, upstream_bytes_received, connection_reused)
        """
        # Strip hop-by-hop headers from outgoing request
        out_headers = {}
        for k, v in req.headers.items():
            if k.lower() not in HOP_BY_HOP_HEADERS and k.lower() != "host":
                out_headers[k] = v
        out_headers["Host"] = f"{self.origin_host}:{self.origin_port}"
        out_headers["Connection"] = "keep-alive" if self.upstream_mode == "persistent" else "close"

        # Build raw request
        query_part = f"?{req.query}" if req.query else ""
        req_line = f"{req.method} {req.path}{query_part} HTTP/1.1\r\n"
        h_lines = [f"{k}: {v}\r\n" for k, v in out_headers.items()]
        raw_out = (req_line + "".join(h_lines) + "\r\n").encode("iso-8859-1")
        if req.body:
            raw_out += req.body

        # Acquire connection
        attempts = 0
        sock: Optional[socket.socket] = None
        buf = bytearray()
        reused = False

        while attempts < 2:
            attempts += 1
            try:
                sock, buf, reused = self.upstream_pool.acquire()
            except Exception as e:
                # Origin unreachable
                return self._make_gateway_error(502, f"Bad Gateway (Connection failed: {e})"), 0, False

            try:
                sock.sendall(raw_out)
                head_bytes = recv_headers(sock, buf)
                if not head_bytes:
                    # Stale pooled socket closed by origin, retry once with a fresh socket
                    if reused:
                        self.upstream_pool.release(sock, buf, close_connection=True)
                        continue
                    raise HttpError(502, "Bad Gateway (Empty response from origin)")

                version, status_code, reason, resp_headers = parse_response_head(head_bytes)
                body = b""
                # Read body if response expects one
                if response_expects_body(req.method, status_code):
                    cl = resp_headers.get("content-length")
                    if cl is not None:
                        body = recv_exact_bytes(sock, buf, int(cl))
                    else:
                        # If no Content-Length, read until EOF
                        chunks = [bytes(buf)]
                        del buf[:]
                        while True:
                            c = sock.recv(4096)
                            if not c:
                                break
                            chunks.append(c)
                        body = b"".join(chunks)

                total_upstream_bytes = len(head_bytes) + len(body)

                # Check if origin wants to close connection
                origin_conn = resp_headers.get("connection", "").lower()
                close_up = ("close" in origin_conn or self.upstream_mode == "close")
                self.upstream_pool.release(sock, buf, close_connection=close_up)

                # Filter hop-by-hop headers from origin response
                clean_headers = {}
                for k, v in resp_headers.items():
                    if k.lower() not in HOP_BY_HOP_HEADERS:
                        clean_headers[k] = v

                return HttpResponse(status_code, reason, clean_headers, body), total_upstream_bytes, reused

            except (socket.timeout, TimeoutError):
                if sock:
                    self.upstream_pool.release(sock, buf, close_connection=True)
                return self._make_gateway_error(504, "Gateway Timeout"), 0, reused
            except Exception as e:
                if sock:
                    self.upstream_pool.release(sock, buf, close_connection=True)
                if reused and attempts == 1:
                    # Retry once with a new connection
                    continue
                return self._make_gateway_error(502, f"Bad Gateway ({e})"), 0, reused

        return self._make_gateway_error(502, "Bad Gateway (Upstream error)"), 0, reused

    def _make_gateway_error(self, code: int, msg: str) -> HttpResponse:
        body = json.dumps({"error": True, "status": code, "message": msg}, indent=2).encode("utf-8")
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(body)),
            "Date": format_http_date(),
            "Server": "Telemedicine-Proxy/1.1",
            "X-Cache": "BYPASS"
        }
        return HttpResponse(code, STATUS_CODES.get(code, "Error"), headers, body)

    def _respond_proxy_stats(self, sock: socket.socket, req: HttpRequest):
        stats_data = self.get_stats()
        body = json.dumps(stats_data, indent=2).encode("utf-8")
        resp = HttpResponse(200, "OK", {
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(body)),
            "Date": format_http_date(),
            "Server": "Telemedicine-Proxy/1.1",
            "Cache-Control": "no-cache, no-store",
            "Connection": "keep-alive" if req.is_keep_alive() else "close"
        }, body)
        try:
            sock.sendall(resp.to_bytes())
        except Exception:
            pass

    def _send_error_to_client(self, sock: socket.socket, he: HttpError):
        body = json.dumps({"error": True, "status": he.status_code, "message": he.message}, indent=2).encode("utf-8")
        resp = HttpResponse(he.status_code, STATUS_CODES.get(he.status_code, "Error"), {
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(body)),
            "Date": format_http_date(),
            "Server": "Telemedicine-Proxy/1.1",
            "Connection": "close"
        }, body)
        try:
            sock.sendall(resp.to_bytes())
        except Exception:
            pass

    def start(self):
        self.running = True

        for i in range(self.num_threads):
            t = threading.Thread(target=self._worker_loop, name=f"ProxyWorker-{i+1}", daemon=True)
            t.start()
            self.worker_threads.append(t)

        self.listen_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listen_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listen_sock.bind((self.listen_host, self.listen_port))
        self.listen_sock.listen(self.queue_size)

        print(f"[Caching Proxy] Listening on http://{self.listen_host}:{self.listen_port}")
        print(f"  Upstream Origin:      http://{self.origin_host}:{self.origin_port}")
        print(f"  Caching Policy:       {self.policy}")
        print(f"  Upstream Mode:        {self.upstream_mode}")
        print(f"  Worker Threads:       {self.num_threads}")
        print(f"  Keep-Alive Timeout:   {self.keepalive_timeout}s")
        print(f"  Decision Log:         {self.log_path}")

        conn_counter = 0
        try:
            while self.running:
                try:
                    client_sock, client_addr = self.listen_sock.accept()
                    client_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except (socket.timeout, OSError):
                    if not self.running:
                        break
                    continue

                conn_counter += 1
                conn_id = f"proxy-conn-{conn_counter}"
                with self._stats_lock:
                    self.client_connections_accepted += 1

                try:
                    self.work_queue.put((client_sock, client_addr, conn_id), timeout=2.0)
                except queue.Full:
                    client_sock.close()

        except KeyboardInterrupt:
            print("\n[Caching Proxy] Shutting down gracefully...")
        finally:
            self.stop()

    def stop(self):
        self.running = False
        if self.listen_sock:
            try:
                self.listen_sock.close()
            except Exception:
                pass
        self.upstream_pool.close_all()
        for _ in self.worker_threads:
            self.work_queue.put(None)
        for t in self.worker_threads:
            t.join(timeout=1.0)


def main():
    parser = argparse.ArgumentParser(description="Raw-socket Caching Proxy for Telemedicine")
    parser.add_argument("--listen", "--bind", "--host", dest="listen", default="10.0.1.3:8080",
                        help="Listen host:port (default: 10.0.1.3:8080)")
    parser.add_argument("--port", type=int, default=None, help="Listen port override")
    parser.add_argument("--upstream", "--server-host", dest="upstream", default="10.0.3.2:8000",
                        help="Upstream origin host:port (default: 10.0.3.2:8000)")
    parser.add_argument("--server-port", type=int, default=None, help="Upstream origin port override")
    parser.add_argument("--policy", choices=["honor", "revalidate-always", "no-cache"], default="honor",
                        help="Cache policy: honor | revalidate-always | no-cache")
    parser.add_argument("--upstream-mode", choices=["persistent", "close"], default="persistent",
                        help="Upstream connection mode: persistent | close")
    parser.add_argument("--threads", type=int, default=16, help="Worker thread count")
    parser.add_argument("--queue-size", type=int, default=128, help="Bounded queue size")
    parser.add_argument("--keepalive-timeout", type=float, default=5.0, help="Keep-alive timeout (s)")
    parser.add_argument("--max-cache-mb", type=float, default=50.0, help="Max cache size in MB")
    parser.add_argument("--log-path", default=None, help="Path to JSONL decision log")

    args = parser.parse_args()

    # Parse listen host and port
    if ":" in args.listen:
        listen_host, listen_port_str = args.listen.split(":", 1)
        listen_port = int(listen_port_str)
    else:
        listen_host = args.listen
        listen_port = args.port or 8080

    if args.port:
        listen_port = args.port

    # Parse upstream host and port
    if ":" in args.upstream:
        origin_host, origin_port_str = args.upstream.split(":", 1)
        origin_port = int(origin_port_str)
    else:
        origin_host = args.upstream
        origin_port = args.server_port or 8000

    if args.server_port:
        origin_port = args.server_port

    proxy = CachingProxy(
        listen_host=listen_host,
        listen_port=listen_port,
        origin_host=origin_host,
        origin_port=origin_port,
        policy=args.policy,
        upstream_mode=args.upstream_mode,
        threads=args.threads,
        queue_size=args.queue_size,
        keepalive_timeout=args.keepalive_timeout,
        max_cache_mb=args.max_cache_mb,
        log_path=args.log_path
    )
    proxy.start()


if __name__ == "__main__":
    main()
