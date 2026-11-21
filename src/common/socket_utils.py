"""
src/common/socket_utils.py - Socket streaming, buffering, and HTTP Date helpers.
Standard library only: socket, select, email.utils, datetime, time.
"""

import socket
import email.utils
from datetime import datetime, timezone
from typing import Optional, Tuple
from src.common.http_parser import HttpError, MAX_HEADER_SIZE, MAX_BODY_SIZE


def format_http_date(dt: Optional[datetime] = None) -> str:
    """Formats a datetime into IMF-fixdate format (RFC 7231 / RFC 5322)."""
    if dt is None:
        return email.utils.formatdate(usegmt=True)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return email.utils.format_datetime(dt, usegmt=True)


def parse_http_date(date_str: str) -> Optional[datetime]:
    """Parses an IMF-fixdate string into a UTC datetime object."""
    try:
        parsed = email.utils.parsedate_to_datetime(date_str)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except Exception:
        return None


def recv_headers(sock: socket.socket, buffer: bytearray, max_size: int = MAX_HEADER_SIZE) -> bytes:
    """
    Reads from sock into buffer until b"\r\n\r\n" is encountered.
    Returns the raw header bytes (including the trailing CRLF CRLF).
    Removes the returned header bytes from buffer, preserving any leftover body bytes.
    Returns b"" if connection closed cleanly before any data was read.
    """
    sep = b"\r\n\r\n"
    while True:
        idx = buffer.find(sep)
        if idx != -1:
            head = bytes(buffer[:idx + 4])
            del buffer[:idx + 4]
            return head

        if len(buffer) > max_size:
            raise HttpError(431, "Request Header Fields Too Large")

        try:
            chunk = sock.recv(4096)
        except (socket.timeout, TimeoutError):
            raise
        except (ConnectionResetError, BrokenPipeError):
            return b""
        except Exception:
            return b""

        if not chunk:
            # Socket closed by peer
            if len(buffer) == 0:
                return b""
            # Client closed while sending headers without ending CRLF CRLF
            raise HttpError(400, "Bad Request: Incomplete headers received before EOF")

        buffer.extend(chunk)


def recv_exact_bytes(sock: socket.socket, buffer: bytearray, n: int, max_allowed: int = MAX_BODY_SIZE) -> bytes:
    """
    Reads exactly n bytes. Uses existing bytes in buffer first, then reads from socket.
    Removes the consumed bytes from buffer.
    """
    if n > max_allowed:
        raise HttpError(413, "Payload Too Large")

    if n <= 0:
        return b""

    # If we already have enough in buffer
    if len(buffer) >= n:
        body = bytes(buffer[:n])
        del buffer[:n]
        return body

    # Otherwise read more
    needed = n - len(buffer)
    chunks = [bytes(buffer)]
    del buffer[:]

    collected = len(chunks[0])
    while collected < n:
        to_read = min(4096, n - collected)
        try:
            chunk = sock.recv(to_read)
        except (socket.timeout, TimeoutError):
            raise
        except Exception as e:
            raise HttpError(400, f"Client disconnected while reading body: {e}")

        if not chunk:
            raise HttpError(400, f"Client sent partial body ({collected}/{n} bytes received)")

        chunks.append(chunk)
        collected += len(chunk)

    return b"".join(chunks)
