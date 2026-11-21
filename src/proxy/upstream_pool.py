"""
src/proxy/upstream_pool.py - Upstream Origin Connection Pool with Keep-Alive & Auto-Reconnect.
Standard library only: socket, select, threading, time, typing.
"""

import socket
import select
import threading
import time
from typing import Tuple, Optional, List


class UpstreamConnectionPool:
    """Manages raw TCP connections to the origin server with pooling and health checks."""

    def __init__(
        self,
        origin_host: str,
        origin_port: int,
        mode: str = "persistent",
        connect_timeout: float = 5.0
    ):
        self.origin_host = origin_host
        self.origin_port = origin_port
        self.mode = mode.lower()  # "persistent" or "close"
        self.connect_timeout = connect_timeout

        self._lock = threading.Lock()
        self._idle_sockets: List[Tuple[socket.socket, bytearray]] = []
        self.connections_opened = 0

    def _open_new_connection(self) -> socket.socket:
        """Opens a new raw TCP socket to the origin server."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(self.connect_timeout)
        sock.connect((self.origin_host, self.origin_port))
        with self._lock:
            self.connections_opened += 1
        return sock

    def _is_socket_healthy(self, sock: socket.socket) -> bool:
        """Checks whether an idle socket is still connected or has received a FIN from origin."""
        try:
            # Poll if socket is readable without blocking
            readable, _, errored = select.select([sock], [], [sock], 0)
            if errored:
                return False
            if readable:
                # If readable, peek 1 byte. If 0 bytes returned, peer sent EOF (FIN).
                peek_data = sock.recv(1, socket.MSG_PEEK)
                if not peek_data:
                    return False
            return True
        except (socket.error, OSError):
            return False

    def acquire(self) -> Tuple[socket.socket, bytearray, bool]:
        """
        Acquires a connection to upstream origin.
        Returns: (socket, buffer, is_reused)
        """
        if self.mode == "close":
            sock = self._open_new_connection()
            return sock, bytearray(), False

        # Persistent mode: attempt to pop an existing healthy socket
        while True:
            item: Optional[Tuple[socket.socket, bytearray]] = None
            with self._lock:
                if self._idle_sockets:
                    item = self._idle_sockets.pop()

            if item is None:
                # No idle socket available, establish a new one
                sock = self._open_new_connection()
                return sock, bytearray(), False

            sock, buf = item
            if self._is_socket_healthy(sock):
                return sock, buf, True
            else:
                try:
                    sock.close()
                except Exception:
                    pass

    def release(self, sock: socket.socket, buf: bytearray, close_connection: bool = False):
        """Returns socket to idle pool or closes it."""
        if self.mode == "close" or close_connection:
            try:
                sock.close()
            except Exception:
                pass
            return

        # In persistent mode, return to idle pool
        with self._lock:
            self._idle_sockets.append((sock, buf))

    def close_all(self):
        """Closes all idle connections in the pool."""
        with self._lock:
            while self._idle_sockets:
                sock, _ = self._idle_sockets.pop()
                try:
                    sock.close()
                except Exception:
                    pass

    def reset(self):
        """Closes all connections and resets connection counters."""
        self.close_all()
        with self._lock:
            self.connections_opened = 0
