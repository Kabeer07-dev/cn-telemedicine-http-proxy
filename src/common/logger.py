"""
src/common/logger.py - Thread-safe JSONL access logger for CS3001 server and proxy.
"""

import json
import os
import threading
import time
from typing import Dict, Any, Optional


class JsonlLogger:
    """Thread-safe JSONL logger writing structured telemetry events."""

    def __init__(self, log_path: str):
        self.log_path = log_path
        self._lock = threading.Lock()
        log_dir = os.path.dirname(os.path.abspath(log_path))
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)

    def log(self, entry: Dict[str, Any]) -> None:
        """Appends a single JSON object line to the log file."""
        if "timestamp" not in entry:
            entry["timestamp"] = time.time()
        line = json.dumps(entry) + "\n"
        with self._lock:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line)

    def log_request(
        self,
        client_addr: str,
        method: str,
        path: str,
        status: int,
        bytes_sent: int,
        connection_id: str,
        request_num_on_conn: int,
        reused_flag: bool,
        handling_time_ms: float,
        extra: Optional[Dict[str, Any]] = None
    ) -> None:
        entry = {
            "timestamp": time.time(),
            "client_addr": client_addr,
            "method": method,
            "path": path,
            "status": status,
            "bytes_sent": bytes_sent,
            "connection_id": connection_id,
            "request_num_on_conn": request_num_on_conn,
            "reused_flag": reused_flag,
            "handling_time_ms": round(handling_time_ms, 3)
        }
        if extra:
            entry.update(extra)
        self.log(entry)
