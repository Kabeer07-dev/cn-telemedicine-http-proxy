"""
tests/test_http_parser.py - Unit tests for hand-written HTTP parser and error handling.
"""

import pytest
from src.common.http_parser import (
    HttpRequest, HttpResponse, HttpError,
    parse_request_head, parse_response_head,
    MAX_URI_LENGTH, MAX_HEADER_SIZE
)
from src.common.socket_utils import recv_headers, recv_exact_bytes


class DummySocket:
    """Mock socket feeding chunks for partial recv testing."""
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def recv(self, bufsize):
        if not self.chunks:
            return b""
        chunk = self.chunks.pop(0)
        if len(chunk) > bufsize:
            self.chunks.insert(0, chunk[bufsize:])
            return chunk[:bufsize]
        return chunk


def test_parse_valid_get_http11():
    raw = b"GET /dashboard HTTP/1.1\r\nHost: 10.0.3.2:8000\r\nUser-Agent: test\r\n\r\n"
    method, path, query, version, headers, raw_target = parse_request_head(raw)
    assert method == "GET"
    assert path == "/dashboard"
    assert query == ""
    assert version == "HTTP/1.1"
    assert headers["host"] == "10.0.3.2:8000"
    assert headers["user-agent"] == "test"
    assert raw_target == "/dashboard"


def test_parse_valid_get_with_query():
    raw = b"GET /api/search?q=cardio&limit=5 HTTP/1.0\r\n\r\n"
    method, path, query, version, headers, raw_target = parse_request_head(raw)
    assert method == "GET"
    assert path == "/api/search"
    assert query == "q=cardio&limit=5"
    assert version == "HTTP/1.0"


def test_parse_post_with_content_length():
    raw = b"POST /appointment HTTP/1.1\r\nHost: 10.0.3.2:8000\r\nContent-Length: 15\r\nContent-Type: application/json\r\n\r\n"
    method, path, query, version, headers, raw_target = parse_request_head(raw)
    assert method == "POST"
    assert headers["content-length"] == "15"


def test_error_missing_host_in_http11():
    raw = b"GET /dashboard HTTP/1.1\r\nUser-Agent: test\r\n\r\n"
    with pytest.raises(HttpError) as exc:
        parse_request_head(raw)
    assert exc.value.status_code == 400
    assert "Host header" in exc.value.message


def test_error_method_not_allowed_405():
    raw = b"DELETE /api/slots.json HTTP/1.1\r\nHost: 10.0.3.2:8000\r\n\r\n"
    with pytest.raises(HttpError) as exc:
        parse_request_head(raw)
    assert exc.value.status_code == 405
    assert "Allow" in exc.value.headers
    assert "GET" in exc.value.headers["Allow"]


def test_error_uri_too_long_414():
    long_uri = "/test?" + ("a" * (MAX_URI_LENGTH + 10))
    raw = f"GET {long_uri} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode("iso-8859-1")
    with pytest.raises(HttpError) as exc:
        parse_request_head(raw)
    assert exc.value.status_code == 414


def test_error_version_not_supported_505():
    raw = b"GET /dashboard HTTP/2.0\r\nHost: localhost\r\n\r\n"
    with pytest.raises(HttpError) as exc:
        parse_request_head(raw)
    assert exc.value.status_code == 505


def test_error_header_too_large_431():
    huge_header = b"X-Big: " + (b"A" * (MAX_HEADER_SIZE + 100)) + b"\r\n"
    raw = b"GET / HTTP/1.1\r\nHost: localhost\r\n" + huge_header + b"\r\n"
    with pytest.raises(HttpError) as exc:
        parse_request_head(raw)
    assert exc.value.status_code == 431


def test_partial_recv_handling():
    # Simulate data arriving in fragments across multiple socket recvs
    chunks = [
        b"GET /dash",
        b"board HTTP/1.1\r",
        b"\nHost: 10.0.3.2",
        b":8000\r\n\r\nRemainderPayload"
    ]
    sock = DummySocket(chunks)
    buffer = bytearray()
    head = recv_headers(sock, buffer)
    assert head == b"GET /dashboard HTTP/1.1\r\nHost: 10.0.3.2:8000\r\n\r\n"
    assert bytes(buffer) == b"RemainderPayload"

    # Consume remainder body bytes
    body = recv_exact_bytes(sock, buffer, 16)
    assert body == b"RemainderPayload"
    assert len(buffer) == 0


def test_response_serialization():
    resp = HttpResponse(200, "OK", {"Content-Type": "text/html", "Content-Length": "12"}, b"Hello World\n")
    raw = resp.to_bytes(include_body=True)
    assert b"HTTP/1.1 200 OK\r\n" in raw
    assert b"Content-Type: text/html\r\n" in raw
    assert b"Content-Length: 12\r\n" in raw
    assert raw.endswith(b"\r\n\r\nHello World\n")

    # Test HEAD serialization (include_body=False)
    raw_head = resp.to_bytes(include_body=False)
    assert raw_head.endswith(b"\r\n\r\n")
    assert b"Hello World\n" not in raw_head
