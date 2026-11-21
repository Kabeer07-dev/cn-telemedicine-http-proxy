"""
src/common/http_parser.py - Raw byte-level HTTP/1.0 and HTTP/1.1 Parser & Serializer.
Standard library only: NO web frameworks or high-level HTTP client/server modules.
"""

from typing import Dict, Tuple, Optional, List
import re

MAX_URI_LENGTH = 4096
MAX_HEADER_SIZE = 8192
MAX_BODY_SIZE = 16 * 1024 * 1024  # 16 MB max payload limit
ALLOWED_METHODS = {"GET", "HEAD", "POST"}

STATUS_CODES = {
    200: "OK",
    301: "Moved Permanently",
    304: "Not Modified",
    400: "Bad Request",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    411: "Length Required",
    413: "Payload Too Large",
    414: "URI Too Long",
    431: "Request Header Fields Too Large",
    500: "Internal Server Error",
    502: "Bad Gateway",
    504: "Gateway Timeout",
    505: "HTTP Version Not Supported",
}

# RFC 7230 Section 3.3.3 / RFC 7232:
# Any response to a HEAD request and any response with a 1xx (Informational),
# 204 (No Content), or 304 (Not Modified) status code MUST NOT include a message body.
# A client or proxy MUST NOT attempt to read a body for these responses, even if
# Content-Length or Transfer-Encoding headers are present in the response headers.
NO_BODY_STATUS_CODES = {204, 304}


def response_expects_body(request_method: str, status_code: int) -> bool:
    """
    Returns False if the response MUST NOT have a message body per RFC 7230/7232:
    - Responses to HEAD requests
    - 1xx Informational responses
    - 204 No Content
    - 304 Not Modified
    Otherwise returns True.
    """
    if request_method.upper() == "HEAD":
        return False
    if 100 <= status_code < 200:
        return False
    if status_code in NO_BODY_STATUS_CODES:
        return False
    return True


class HttpError(Exception):
    """Represents an HTTP protocol or application error with a status code."""
    def __init__(self, status_code: int, message: str = "", headers: Optional[Dict[str, str]] = None):
        super().__init__(message or STATUS_CODES.get(status_code, "Error"))
        self.status_code = status_code
        self.message = message or STATUS_CODES.get(status_code, "Error")
        self.headers = headers or {}


class HttpRequest:
    """Represents a parsed HTTP request."""
    def __init__(
        self,
        method: str,
        path: str,
        query: str,
        version: str,
        headers: Dict[str, str],
        body: bytes = b"",
        raw_target: str = ""
    ):
        self.method = method.upper()
        self.path = path
        self.query = query
        self.version = version.upper()
        self.headers = headers  # keys stored in lower-case
        self.body = body
        self.raw_target = raw_target

    def get_header(self, name: str, default: Optional[str] = None) -> Optional[str]:
        return self.headers.get(name.lower(), default)

    def is_keep_alive(self) -> bool:
        conn = self.get_header("connection")
        if self.version == "HTTP/1.1":
            if conn and "close" in conn.lower():
                return False
            return True
        elif self.version == "HTTP/1.0":
            if conn and "keep-alive" in conn.lower():
                return True
            return False
        return False

    def __repr__(self) -> str:
        return f"<HttpRequest {self.method} {self.path} {self.version} body_len={len(self.body)}>"


class HttpResponse:
    """Represents an HTTP response to be formatted or that was parsed."""
    def __init__(
        self,
        status_code: int,
        reason: Optional[str] = None,
        headers: Optional[Dict[str, str]] = None,
        body: bytes = b"",
        version: str = "HTTP/1.1"
    ):
        self.status_code = status_code
        self.reason = reason or STATUS_CODES.get(status_code, "Unknown")
        self.version = version
        # Keep case as provided, but allow case-insensitive retrieval
        self.headers: Dict[str, str] = headers or {}
        self.body = body

    def set_header(self, name: str, value: str) -> None:
        # Remove any existing case variation
        to_del = [k for k in self.headers if k.lower() == name.lower()]
        for k in to_del:
            del self.headers[k]
        self.headers[name] = value

    def get_header(self, name: str, default: Optional[str] = None) -> Optional[str]:
        for k, v in self.headers.items():
            if k.lower() == name.lower():
                return v
        return default

    def to_bytes(self, include_body: bool = True) -> bytes:
        """Serializes the response to raw bytes conforming to RFC 7230."""
        # Status Line
        status_line = f"{self.version} {self.status_code} {self.reason}\r\n"
        
        # Build headers
        header_lines = []
        for name, value in self.headers.items():
            header_lines.append(f"{name}: {value}\r\n")
        
        header_bytes = (status_line + "".join(header_lines) + "\r\n").encode("iso-8859-1")
        if include_body and self.body:
            return header_bytes + self.body
        return header_bytes

    def __repr__(self) -> str:
        return f"<HttpResponse {self.status_code} {self.reason} body_len={len(self.body)}>"


def parse_request_head(head_bytes: bytes) -> Tuple[str, str, str, str, Dict[str, str], str]:
    """
    Parses request line and headers from the raw byte block before CRLF CRLF.
    Returns: (method, path, query, version, headers_dict, raw_target)
    Raises HttpError on syntax or specification violations.
    """
    if len(head_bytes) > MAX_HEADER_SIZE:
        raise HttpError(431, "Request Header Fields Too Large")

    try:
        head_text = head_bytes.decode("iso-8859-1")
    except UnicodeDecodeError:
        raise HttpError(400, "Bad Request: Header encoding invalid")

    lines = head_text.split("\r\n")
    if not lines or not lines[0]:
        raise HttpError(400, "Bad Request: Empty request line")

    request_line = lines[0]
    parts = request_line.split(" ")
    if len(parts) != 3:
        raise HttpError(400, "Bad Request: Malformed request line")

    method, raw_target, version = parts[0], parts[1], parts[2]

    # Validate URI length
    if len(raw_target) > MAX_URI_LENGTH:
        raise HttpError(414, "URI Too Long")

    # Validate HTTP Version
    if not re.match(r"^HTTP/\d+\.\d+$", version):
        raise HttpError(400, "Bad Request: Invalid HTTP version syntax")

    if version not in ("HTTP/1.0", "HTTP/1.1"):
        raise HttpError(505, "HTTP Version Not Supported")

    # Validate Method
    if method not in ALLOWED_METHODS:
        raise HttpError(405, "Method Not Allowed", {"Allow": ", ".join(sorted(ALLOWED_METHODS))})

    # Parse path and query
    if "?" in raw_target:
        path, query = raw_target.split("?", 1)
    else:
        path, query = raw_target, ""

    # Parse headers
    headers: Dict[str, str] = {}
    for line in lines[1:]:
        if not line:
            continue
        if ":" not in line:
            raise HttpError(400, "Bad Request: Malformed header line")
        name, val = line.split(":", 1)
        name = name.strip()
        val = val.strip()
        if not name:
            raise HttpError(400, "Bad Request: Empty header name")
        # RFC 7230: Header names are case-insensitive
        headers[name.lower()] = val

    # HTTP/1.1 requires Host header
    if version == "HTTP/1.1" and "host" not in headers:
        raise HttpError(400, "Bad Request: Missing Host header in HTTP/1.1")

    return method, path, query, version, headers, raw_target


def parse_response_head(head_bytes: bytes) -> Tuple[str, int, str, Dict[str, str]]:
    """
    Parses status line and headers from a raw response byte block.
    Returns: (version, status_code, reason, headers_dict)
    """
    try:
        head_text = head_bytes.decode("iso-8859-1")
    except UnicodeDecodeError:
        raise HttpError(502, "Bad Gateway: Invalid response encoding from upstream")

    lines = head_text.split("\r\n")
    if not lines or not lines[0]:
        raise HttpError(502, "Bad Gateway: Empty status line from upstream")

    status_line = lines[0]
    parts = status_line.split(" ", 2)
    if len(parts) < 2:
        raise HttpError(502, "Bad Gateway: Malformed status line from upstream")

    version = parts[0]
    try:
        status_code = int(parts[1])
    except ValueError:
        raise HttpError(502, "Bad Gateway: Invalid status code from upstream")
    
    reason = parts[2] if len(parts) > 2 else STATUS_CODES.get(status_code, "")

    headers: Dict[str, str] = {}
    for line in lines[1:]:
        if not line:
            continue
        if ":" not in line:
            continue
        name, val = line.split(":", 1)
        headers[name.strip().lower()] = val.strip()

    return version, status_code, reason, headers
