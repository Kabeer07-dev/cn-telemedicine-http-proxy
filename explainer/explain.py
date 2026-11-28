#!/usr/bin/env python3
"""
explainer/explain.py - Offline AI Explainer for Telemedicine Proxy Decisions.
Reads logs/proxy_decisions.jsonl and logs/server_access.jsonl, performs
deterministic fact extraction, and explains decisions via local Ollama
(plain HTTP to localhost:11434) with a deterministic [template mode] fallback.
Python standard library only.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

SYSTEM_PROMPT = (
    "Explain only using the provided facts. Never invent numbers or reasons. "
    "Use plain English suitable for a clinic receptionist. Max 3 sentences."
)

DEFAULT_PROXY_LOG = os.path.join("logs", "proxy_decisions.jsonl")
DEFAULT_SERVER_LOG = os.path.join("logs", "server_access.jsonl")
DEFAULT_OLLAMA_URL = "http://localhost:11434/api/chat"
DEFAULT_MODEL = "phi3:mini"


def load_jsonl(path: str) -> List[Dict[str, Any]]:
    """Loads valid JSON object records from a JSONL file, skipping blank/corrupt lines."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Log file not found: {path}")
    records: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
                if isinstance(obj, dict):
                    records.append(obj)
            except json.JSONDecodeError:
                continue
    return records


def select_records(
    records: List[Dict[str, Any]],
    url: Optional[str] = None,
    request_id: Optional[str] = None,
    decision: Optional[str] = None,
    last_n: int = 1,
) -> List[Dict[str, Any]]:
    """Selects matching proxy log records deterministically."""
    if last_n <= 0:
        raise ValueError("--last must be a positive integer")

    filtered = records
    if request_id is not None:
        filtered = [r for r in filtered if r.get("request_id") == request_id]
    if decision is not None:
        target_dec = decision.strip().upper()
        filtered = [r for r in filtered if str(r.get("decision", "")).upper() == target_dec]
    if url is not None:
        filtered = [
            r for r in filtered
            if r.get("url") == url or url in str(r.get("url", ""))
        ]
        # Prefer exact URL match if any exist
        exact = [r for r in filtered if r.get("url") == url]
        if exact:
            filtered = exact

    if not filtered:
        return []
    return filtered[-last_n:]


def _match_server_record(
    proxy_rec: Dict[str, Any],
    server_records: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Finds the closest corresponding origin server access record, if any."""
    if proxy_rec.get("decision") == "HIT":
        return None
    p_ts = proxy_rec.get("timestamp")
    p_url = proxy_rec.get("url")
    p_method = proxy_rec.get("method")
    if p_ts is None or not server_records:
        return None

    lat_sec = float(proxy_rec.get("latency_ms", 0.0)) / 1000.0
    max_window = max(2.0, lat_sec + 1.0)

    best: Optional[Dict[str, Any]] = None
    best_diff = float("inf")
    for s in server_records:
        if s.get("path") != p_url or s.get("method") != p_method:
            continue
        s_ts = s.get("timestamp")
        if s_ts is None:
            continue
        diff = float(p_ts) - float(s_ts)
        if -0.2 <= diff <= max_window and abs(diff) < best_diff:
            best_diff = abs(diff)
            best = s

    if not best:
        return None
    return {
        "status": best.get("status"),
        "bytes_sent": int(best.get("bytes_sent", 0)),
        "connection_id": best.get("connection_id"),
        "reused_flag": bool(best.get("reused_flag", False)),
        "handling_time_ms": float(best.get("handling_time_ms", 0.0)),
    }


def extract_facts(
    proxy_rec: Dict[str, Any],
    server_records: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Deterministically computes structured facts from a proxy decision record."""
    decision = str(proxy_rec.get("decision", "UNKNOWN"))
    reason_code = str(proxy_rec.get("reason_code", "unknown"))
    private_no_store = (
        reason_code == "private_no_store"
        or decision == "PRIVATE-NOBYPASS"
    )

    server_view = None
    if server_records:
        server_view = _match_server_record(proxy_rec, server_records)

    return {
        "request_id": str(proxy_rec.get("request_id", "")),
        "method": str(proxy_rec.get("method", "GET")),
        "url": str(proxy_rec.get("url", "")),
        "decision": decision,
        "reason_code": reason_code,
        "bytes_saved": int(proxy_rec.get("bytes_saved", 0)),
        "upstream_bytes": int(proxy_rec.get("upstream_bytes", 0)),
        "latency_ms": round(float(proxy_rec.get("latency_ms", 0.0)), 3),
        "upstream_conn_reused": bool(proxy_rec.get("upstream_conn_reused", False)),
        "private_or_no_store": private_no_store,
        "server_view": server_view,
    }


def format_template_explanation(facts: Dict[str, Any]) -> str:
    """Produces a deterministic plain-English explanation (max 3 sentences) from facts."""
    decision = facts["decision"]
    reason = facts["reason_code"]
    method = facts["method"]
    url = facts["url"]
    saved = facts["bytes_saved"]
    up_bytes = facts["upstream_bytes"]
    lat = facts["latency_ms"]
    reused = facts["upstream_conn_reused"]
    conn_note = " over a reused hospital connection" if reused else " over a new hospital connection"

    if decision == "HIT":
        body = (
            f"The clinic proxy served {url} directly from its local cache in {lat:.1f} ms. "
            f"No hospital WAN traffic was needed ({up_bytes:,} upstream bytes), saving {saved:,} bytes."
        )
    elif decision == "MISS":
        body = (
            f"The clinic proxy did not have {url} in its cache, so it fetched {up_bytes:,} bytes from the hospital server in {lat:.1f} ms{conn_note}. "
            f"A copy was saved in the clinic cache for future requests."
        )
    elif decision == "REVALIDATED-304":
        body = (
            f"The clinic proxy verified with the hospital server that {url} had not changed (304 Not Modified) in {lat:.1f} ms{conn_note}. "
            f"Only {up_bytes:,} header bytes crossed the WAN, saving {saved:,} bytes."
        )
    elif decision == "REVALIDATED-200":
        body = (
            f"The clinic proxy checked {url} with the hospital server and found updated content. "
            f"It downloaded {up_bytes:,} fresh bytes in {lat:.1f} ms{conn_note} and updated the clinic cache."
        )
    elif decision == "PRIVATE-NOBYPASS":
        body = (
            f"The patient report {url} was fetched fresh from the hospital ({up_bytes:,} bytes in {lat:.1f} ms{conn_note}) "
            f"because it is private and is never stored in the clinic cache."
        )
    elif decision == "BYPASS":
        if method == "POST" or reason == "not_cacheable_method":
            body = (
                f"The {method} request to {url} bypassed the clinic cache because form submissions must go directly to the hospital server. "
                f"It transferred {up_bytes:,} bytes in {lat:.1f} ms{conn_note}."
            )
        else:
            body = (
                f"The {method} request to {url} bypassed the clinic cache ({reason}) and went directly to the hospital server. "
                f"It transferred {up_bytes:,} bytes in {lat:.1f} ms{conn_note}."
            )
    else:
        body = (
            f"The {method} request to {url} resulted in decision {decision} ({reason}) in {lat:.1f} ms "
            f"with {up_bytes:,} upstream bytes and {saved:,} bytes saved."
        )

    return f"[template mode] {body}"


def query_ollama(
    facts: Dict[str, Any],
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    timeout: float = 10.0,
) -> Optional[str]:
    """Sends ONLY extracted facts to local Ollama via plain HTTP. Returns None if unreachable."""
    payload = {
        "model": model,
        "stream": False,
        "options": {"temperature": 0.1},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Facts:\n{json.dumps(facts, indent=2)}"},
        ],
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        ollama_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            resp_obj = json.loads(resp.read().decode("utf-8"))
            msg = resp_obj.get("message", {})
            content = msg.get("content") or resp_obj.get("response")
            if isinstance(content, str) and content.strip():
                return content.strip()
            return None
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return None


def explain_facts(
    facts: Dict[str, Any],
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    template_only: bool = False,
) -> str:
    """Explains one fact dictionary using Ollama or deterministic [template mode] fallback."""
    if not template_only:
        llm_text = query_ollama(facts, model=model, ollama_url=ollama_url)
        if llm_text:
            return llm_text
    return format_template_explanation(facts)


def run_interactive(
    proxy_records: List[Dict[str, Any]],
    server_records: List[Dict[str, Any]],
    model: str,
    ollama_url: str,
    facts_only: bool,
    template_only: bool,
) -> int:
    """Interactive selector over recent proxy decisions."""
    recent = proxy_records[-15:]
    if not recent:
        print("No records found in proxy log.", file=sys.stderr)
        return 1

    print("Recent proxy decisions:")
    for idx, rec in enumerate(recent, start=1):
        print(
            f"  [{idx:2d}] {rec.get('request_id', ''):18s} "
            f"{rec.get('method', ''):4s} {rec.get('url', ''):36s} "
            f"{rec.get('decision', ''):16s} ({rec.get('latency_ms', 0):.1f} ms)"
        )

    choice = input("Enter number (1-{}) or URL substring [default=last]: ".format(len(recent))).strip()
    if not choice:
        selected = [recent[-1]]
    elif choice.isdigit() and 1 <= int(choice) <= len(recent):
        selected = [recent[int(choice) - 1]]
    else:
        selected = select_records(proxy_records, url=choice, last_n=1)
        if not selected:
            print(f"No matching record for '{choice}'.", file=sys.stderr)
            return 1

    facts_list = [extract_facts(r, server_records) for r in selected]
    if facts_only:
        print(json.dumps(facts_list, indent=2))
        return 0

    for facts in facts_list:
        print(f"--- {facts['request_id']} | {facts['method']} {facts['url']} ({facts['decision']}) ---")
        print(explain_facts(facts, model=model, ollama_url=ollama_url, template_only=template_only))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline AI explainer for clinic caching proxy decisions."
    )
    parser.add_argument("--proxy-log", default=DEFAULT_PROXY_LOG, help="Path to proxy_decisions.jsonl")
    parser.add_argument("--server-log", default=DEFAULT_SERVER_LOG, help="Path to server_access.jsonl")
    parser.add_argument("--url", default=None, help="Filter by URL path (e.g. /patient/report/123)")
    parser.add_argument("--request-id", default=None, help="Select specific request_id")
    parser.add_argument("--decision", default=None, help="Filter by decision (e.g. HIT, MISS, REVALIDATED-304)")
    parser.add_argument("--last", type=int, default=1, help="Number of most recent matching records (default: 1)")
    parser.add_argument("--interactive", action="store_true", help="Interactively choose a log record")
    parser.add_argument("--facts-only", action="store_true", help="Print extracted facts as JSON only")
    parser.add_argument("--template-only", action="store_true", help="Skip Ollama and use template mode")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Ollama model name (default: phi3:mini)")
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL, help="Ollama HTTP API endpoint")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        proxy_records = load_jsonl(args.proxy_log)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    server_records: List[Dict[str, Any]] = []
    if args.server_log and os.path.exists(args.server_log):
        try:
            server_records = load_jsonl(args.server_log)
        except Exception:
            server_records = []

    if args.interactive:
        return run_interactive(
            proxy_records,
            server_records,
            model=args.model,
            ollama_url=args.ollama_url,
            facts_only=args.facts_only,
            template_only=args.template_only,
        )

    try:
        selected = select_records(
            proxy_records,
            url=args.url,
            request_id=args.request_id,
            decision=args.decision,
            last_n=args.last,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if not selected:
        print("No matching proxy decision records found.", file=sys.stderr)
        return 1

    facts_list = [extract_facts(rec, server_records) for rec in selected]
    if args.facts_only:
        print(json.dumps(facts_list, indent=2))
        return 0

    for facts in facts_list:
        print(f"[{facts['request_id']}] {facts['method']} {facts['url']} -> {facts['decision']}")
        print(explain_facts(facts, model=args.model, ollama_url=args.ollama_url, template_only=args.template_only))
    return 0


if __name__ == "__main__":
    sys.exit(main())
