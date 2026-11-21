"""
src/server/server.py - Multi-threaded HTTP/1.1 Server with Thread Pool and Bounded Queue.
Standard library only: socket, threading, queue, time, argparse, os, sys, typing.
"""

import socket
import threading
import queue
import time
import argparse
import os
import sys
import hashlib
import json
from typing import Dict, Any, Optional

from src.common.http_parser import (
    HttpRequest, HttpResponse, HttpError,
    parse_request_head, STATUS_CODES, MAX_BODY_SIZE
)
from src.common.socket_utils import (
    recv_headers, recv_exact_bytes, format_http_date
)
from src.common.logger import JsonlLogger
from src.server.routing import Router


class HttpServer:
    """Multi-threaded raw-socket HTTP/1.1 Server with persistent connections and fixed thread pool."""

    def __init__(
        self,
        bind_host: str = "10.0.3.2",
        port: int = 8000,
        threads: int = 16,
        queue_size: int = 128,
        keepalive_timeout: float = 5.0,
        max_requests_per_conn: int = 100,
        data_dir: Optional[str] = None,
        log_path: Optional[str] = None
    ):
        self.bind_host = bind_host
        self.port = port
        self.num_threads = threads
        self.queue_size = queue_size
        self.keepalive_timeout = keepalive_timeout
        self.max_requests_per_conn = max_requests_per_conn

        # Resolve paths
        root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.data_dir = data_dir or os.path.join(root_dir, "src", "server", "data")
        self.log_path = log_path or os.path.join(root_dir, "logs", "server_access.jsonl")

        self.logger = JsonlLogger(self.log_path)
        self.router = Router(self.data_dir, stats_provider=self.get_stats)

        # Thread pool and state
        self.work_queue: queue.Queue = queue.Queue(maxsize=self.queue_size)
        self.worker_threads = []
        self.running = False
        self.server_sock: Optional[socket.socket] = None

        # Telemetry & Metrics (protected by lock)
        self._stats_lock = threading.Lock()
        self.total_connections = 0
        self.active_connections = 0
        self.total_requests = 0
        self.status_counts: Dict[int, int] = {}
        self.start_time = time.time()

    def get_stats(self) -> Dict[str, Any]:
        with self._stats_lock:
            return {
                "server": "Telemedicine-HTTP/1.1",
                "uptime_seconds": round(time.time() - self.start_time, 2),
                "total_connections_accepted": self.total_connections,
                "active_connections": self.active_connections,
                "total_requests_served": self.total_requests,
                "status_code_distribution": dict(self.status_counts),
                "thread_pool_size": self.num_threads,
                "bounded_queue_depth": self.work_queue.qsize(),
                "keepalive_timeout_sec": self.keepalive_timeout,
                "max_requests_per_conn": self.max_requests_per_conn,
            }

    def _increment_request_stats(self, status: int):
        with self._stats_lock:
            self.total_requests += 1
            self.status_counts[status] = self.status_counts.get(status, 0) + 1

    def _worker_loop(self):
        """Worker thread loop dequeuing client sockets and handling HTTP requests."""
        while self.running:
            try:
                item = self.work_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            if item is None:
                # Sentinel to stop worker
                break

            client_sock, client_addr, conn_id = item
            with self._stats_lock:
                self.active_connections += 1

            try:
                self._handle_client_connection(client_sock, client_addr, conn_id)
            finally:
                with self._stats_lock:
                    self.active_connections -= 1
                try:
                    client_sock.close()
                except Exception:
                    pass
                self.work_queue.task_done()

    def _handle_client_connection(self, client_sock: socket.socket, client_addr: Tuple[str, int], conn_id: str):
        """Processes requests on an established TCP connection with Keep-Alive support."""
        client_str = f"{client_addr[0]}:{client_addr[1]}"
        client_sock.settimeout(self.keepalive_timeout)

        recv_buffer = bytearray()
        request_count = 0

        while self.running and request_count < self.max_requests_per_conn:
            t0 = time.time()
            head_bytes = b""
            try:
                head_bytes = recv_headers(client_sock, recv_buffer)
            except (socket.timeout, TimeoutError):
                # Clean timeout on idle keep-alive connection
                break
            except ConnectionResetError:
                break
            except HttpError as he:
                self._send_error_response(client_sock, client_str, conn_id, request_count + 1, he, t0)
                break
            except Exception as e:
                self._send_error_response(
                    client_sock, client_str, conn_id, request_count + 1,
                    HttpError(400, f"Malformed request: {e}"), t0
                )
                break

            if not head_bytes:
                # Clean connection close by client
                break

            request_count += 1
            is_reused = (request_count > 1)

            # Parse request headers
            req: Optional[HttpRequest] = None
            try:
                method, path, query, version, headers, raw_target = parse_request_head(head_bytes)
                body = b""
                if method == "POST":
                    cl_header = headers.get("content-length")
                    if cl_header is None:
                        raise HttpError(411, "Length Required: POST requests require Content-Length")
                    try:
                        content_length = int(cl_header)
                        if content_length < 0:
                            raise ValueError()
                    except ValueError:
                        raise HttpError(400, "Bad Request: Invalid Content-Length header")

                    body = recv_exact_bytes(client_sock, recv_buffer, content_length, MAX_BODY_SIZE)

                req = HttpRequest(method, path, query, version, headers, body, raw_target)
            except HttpError as he:
                self._send_error_response(client_sock, client_str, conn_id, request_count, he, t0, is_reused)
                break
            except Exception as e:
                self._send_error_response(
                    client_sock, client_str, conn_id, request_count,
                    HttpError(500, f"Internal Server Error: {e}"), t0, is_reused
                )
                break

            # Route and generate response
            resp: HttpResponse
            try:
                resp = self.router.handle_request(req)
            except HttpError as he:
                resp = self._make_error_response(he)
            except Exception as e:
                resp = self._make_error_response(HttpError(500, f"Internal Server Error: {e}"))

            # Determine Keep-Alive semantics
            keep_alive = req.is_keep_alive()
            remaining_reqs = self.max_requests_per_conn - request_count

            if remaining_reqs <= 0 or not self.running:
                keep_alive = False

            if keep_alive:
                resp.set_header("Connection", "keep-alive")
                resp.set_header("Keep-Alive", f"timeout={int(self.keepalive_timeout)}, max={remaining_reqs}")
            else:
                resp.set_header("Connection", "close")

            # Format and send response
            include_body = (req.method != "HEAD" and resp.status_code != 304)
            raw_resp = resp.to_bytes(include_body=include_body)

            try:
                client_sock.sendall(raw_resp)
            except Exception:
                # Client closed abruptly while sending
                break

            handling_ms = (time.time() - t0) * 1000.0
            self._increment_request_stats(resp.status_code)

            # JSONL Telemetry
            self.logger.log_request(
                client_addr=client_str,
                method=req.method,
                path=req.path,
                status=resp.status_code,
                bytes_sent=len(raw_resp),
                connection_id=conn_id,
                request_num_on_conn=request_count,
                reused_flag=is_reused,
                handling_time_ms=handling_ms
            )

            if not keep_alive:
                break

    def _make_error_response(self, he: HttpError) -> HttpResponse:
        """Constructs a compliant error HttpResponse object."""
        body_dict = {
            "error": True,
            "status": he.status_code,
            "message": he.message,
            "timestamp": format_http_date()
        }
        body = json.dumps(body_dict, indent=2).encode("utf-8")
        now_str = format_http_date()
        etag = f'"{hashlib.sha256(body).hexdigest()}"'
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(body)),
            "Date": now_str,
            "Server": "Telemedicine-HTTP/1.1",
            "Last-Modified": now_str,
            "ETag": etag,
            "Cache-Control": "no-store, no-cache",
        }
        if he.headers:
            headers.update(he.headers)
        standard_reason = STATUS_CODES.get(he.status_code, "Error")
        return HttpResponse(he.status_code, standard_reason, headers, body)

    def _send_error_response(
        self,
        sock: socket.socket,
        client_str: str,
        conn_id: str,
        req_num: int,
        he: HttpError,
        t0: float,
        is_reused: bool = False
    ):
        """Sends an error response directly over the socket and records telemetry."""
        resp = self._make_error_response(he)
        resp.set_header("Connection", "close")
        raw_resp = resp.to_bytes(include_body=True)
        try:
            sock.sendall(raw_resp)
        except Exception:
            pass

        self._increment_request_stats(he.status_code)
        handling_ms = (time.time() - t0) * 1000.0
        self.logger.log_request(
            client_addr=client_str,
            method="UNKNOWN",
            path="<malformed>",
            status=he.status_code,
            bytes_sent=len(raw_resp),
            connection_id=conn_id,
            request_num_on_conn=req_num,
            reused_flag=is_reused,
            handling_time_ms=handling_ms
        )

    def start(self):
        """Starts the server accept loop and worker thread pool."""
        self.running = True

        # Initialize worker threads
        for i in range(self.num_threads):
            t = threading.Thread(target=self._worker_loop, name=f"HttpWorker-{i+1}", daemon=True)
            t.start()
            self.worker_threads.append(t)

        # Create server listening socket
        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_sock.bind((self.bind_host, self.port))
        self.server_sock.listen(self.queue_size)

        print(f"[Telemedicine Server] Listening on http://{self.bind_host}:{self.port}")
        print(f"  Worker Threads:       {self.num_threads}")
        print(f"  Bounded Queue Size:   {self.queue_size}")
        print(f"  Keep-Alive Timeout:   {self.keepalive_timeout}s")
        print(f"  Max Reqs / Conn:      {self.max_requests_per_conn}")
        print(f"  Data Directory:       {self.data_dir}")
        print(f"  Access Log:           {self.log_path}")

        conn_counter = 0
        try:
            while self.running:
                try:
                    client_sock, client_addr = self.server_sock.accept()
                    client_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except (socket.timeout, OSError):
                    if not self.running:
                        break
                    continue

                try:
                    conn_counter += 1
                    conn_id = f"conn-{conn_counter}"
                    with self._stats_lock:
                        self.total_connections += 1

                    self.work_queue.put((client_sock, client_addr, conn_id), timeout=2.0)
                except queue.Full:
                    # Queue is full, send 503 Service Unavailable
                    self._send_error_response(
                        client_sock, f"{client_addr[0]}:{client_addr[1]}",
                        conn_id, 1, HttpError(503, "Service Unavailable (Queue Full)"), time.time()
                    )
                    try:
                        client_sock.close()
                    except Exception:
                        pass
                except Exception as e:
                    try:
                        client_sock.close()
                    except Exception:
                        pass

        except KeyboardInterrupt:
            print("\n[Telemedicine Server] Shutting down gracefully...")
        finally:
            self.stop()

    def stop(self):
        """Stops accept loop, terminates workers, and closes listening socket."""
        self.running = False
        if self.server_sock:
            try:
                self.server_sock.close()
            except Exception:
                pass

        # Unblock worker threads
        for _ in self.worker_threads:
            self.work_queue.put(None)

        for t in self.worker_threads:
            t.join(timeout=1.0)


def main():
    parser = argparse.ArgumentParser(description="Multi-threaded HTTP/1.1 Telemedicine Server")
    parser.add_argument("--bind", "--host", dest="bind", default="10.0.3.2", help="Bind IP address (default: 10.0.3.2)")
    parser.add_argument("--port", type=int, default=8000, help="Port (default: 8000)")
    parser.add_argument("--threads", type=int, default=16, help="Thread pool worker count (default: 16)")
    parser.add_argument("--queue-size", type=int, default=128, help="Bounded queue size (default: 128)")
    parser.add_argument("--keepalive-timeout", type=float, default=5.0, help="Keep-alive idle timeout (s)")
    parser.add_argument("--max-requests-per-conn", type=int, default=100, help="Max requests per connection")
    parser.add_argument("--data-dir", default=None, help="Path to static data directory")
    parser.add_argument("--access-log", default=None, help="Path to JSONL access log")

    args = parser.parse_args()

    server = HttpServer(
        bind_host=args.bind,
        port=args.port,
        threads=args.threads,
        queue_size=args.queue_size,
        keepalive_timeout=args.keepalive_timeout,
        max_requests_per_conn=args.max_requests_per_conn,
        data_dir=args.data_dir,
        log_path=args.access_log
    )
    server.start()


if __name__ == "__main__":
    main()
