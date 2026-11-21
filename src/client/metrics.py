"""
src/client/metrics.py - High-precision telemetry and page load metrics.
Standard library only: time, json, statistics, typing.
"""

import time
import json
import statistics
from typing import Dict, Any, List, Optional


class ObjectMetric:
    """Telemetry recorded for an individual fetched resource."""

    def __init__(
        self,
        url: str,
        status_code: int,
        connect_time_ms: float,
        ttfb_ms: float,
        total_time_ms: float,
        bytes_received: int,
        x_cache: Optional[str] = None,
        reused: bool = False
    ):
        self.url = url
        self.status_code = status_code
        self.connect_time_ms = round(connect_time_ms, 3)
        self.ttfb_ms = round(ttfb_ms, 3)
        self.total_time_ms = round(total_time_ms, 3)
        self.bytes_received = bytes_received
        self.x_cache = x_cache
        self.reused = reused

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "status": self.status_code,
            "connect_ms": self.connect_time_ms,
            "ttfb_ms": self.ttfb_ms,
            "total_ms": self.total_time_ms,
            "bytes": self.bytes_received,
            "x_cache": self.x_cache,
            "conn_reused": self.reused
        }


class PageLoadMetrics:
    """Aggregates end-to-end page load performance metrics."""

    def __init__(self, mode: str, target: str):
        self.mode = mode
        self.target = target
        self.start_time: float = 0.0
        self.end_time: float = 0.0
        self.connections_opened: int = 0
        self.objects: List[ObjectMetric] = []
        self._connect_times: List[float] = []

    def start(self):
        self.start_time = time.perf_counter()

    def record_connect(self, duration_sec: float):
        self.connections_opened += 1
        self._connect_times.append(duration_sec * 1000.0)

    def record_object(self, obj: ObjectMetric):
        self.objects.append(obj)

    def finish(self):
        self.end_time = time.perf_counter()

    @property
    def page_load_time_ms(self) -> float:
        if self.end_time > self.start_time:
            return round((self.end_time - self.start_time) * 1000.0, 3)
        return 0.0

    @property
    def total_bytes_received(self) -> int:
        return sum(o.bytes_received for o in self.objects)

    def status_distribution(self) -> Dict[str, int]:
        dist: Dict[str, int] = {}
        for o in self.objects:
            s = str(o.status_code)
            dist[s] = dist.get(s, 0) + 1
        return dist

    def x_cache_distribution(self) -> Dict[str, int]:
        dist: Dict[str, int] = {}
        for o in self.objects:
            if o.x_cache:
                dist[o.x_cache] = dist.get(o.x_cache, 0) + 1
        return dist

    def latency_stats(self) -> Dict[str, float]:
        latencies = [o.total_time_ms for o in self.objects]
        if not latencies:
            return {"mean_ms": 0.0, "p95_ms": 0.0, "min_ms": 0.0, "max_ms": 0.0}

        mean_val = round(statistics.mean(latencies), 3)
        sorted_lat = sorted(latencies)
        idx_95 = int(0.95 * len(sorted_lat))
        p95_val = round(sorted_lat[min(idx_95, len(sorted_lat) - 1)], 3)
        return {
            "mean_ms": mean_val,
            "p95_ms": p95_val,
            "min_ms": round(sorted_lat[0], 3),
            "max_ms": round(sorted_lat[-1], 3)
        }

    def requests_per_second(self) -> float:
        plt_sec = (self.end_time - self.start_time)
        if plt_sec > 0:
            return round(len(self.objects) / plt_sec, 2)
        return 0.0

    def to_dict(self) -> Dict[str, Any]:
        l_stats = self.latency_stats()
        return {
            "mode": self.mode,
            "target": self.target,
            "page_load_time_ms": self.page_load_time_ms,
            "connections_opened": self.connections_opened,
            "total_requests": len(self.objects),
            "bytes_received": self.total_bytes_received,
            "status_code_distribution": self.status_distribution(),
            "x_cache_distribution": self.x_cache_distribution(),
            "mean_object_latency_ms": l_stats["mean_ms"],
            "p95_object_latency_ms": l_stats["p95_ms"],
            "requests_per_second": self.requests_per_second(),
            "objects": [o.to_dict() for o in self.objects]
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    def summary_table(self) -> str:
        l_stats = self.latency_stats()
        lines = [
            f"=== Page Load Summary ({self.mode.upper()}) ===",
            f"  Target:                  {self.target}",
            f"  Page Load Time (PLT):    {self.page_load_time_ms:.2f} ms ({self.page_load_time_ms / 1000.0:.3f} s)",
            f"  TCP Connections Opened:  {self.connections_opened}",
            f"  Total Requests:          {len(self.objects)}",
            f"  Total Bytes Received:    {self.total_bytes_received:,} bytes",
            f"  Status Codes:            {dict(self.status_distribution())}",
        ]
        if self.x_cache_distribution():
            lines.append(f"  X-Cache Breakdown:       {dict(self.x_cache_distribution())}")
        lines.extend([
            f"  Mean Object Latency:     {l_stats['mean_ms']:.2f} ms",
            f"  P95 Object Latency:      {l_stats['p95_ms']:.2f} ms",
            f"  Throughput:              {self.requests_per_second():.2f} req/s"
        ])
        return "\n".join(lines)
