"""
tests/test_explainer.py - Unit & CLI tests for explainer/explain.py.
Covers template mode, all 6 decision types, server view matching, --facts-only, and bad input.
"""

import json
import pytest

from explainer.explain import (
    extract_facts,
    format_template_explanation,
    load_jsonl,
    main,
    select_records,
    explain_facts,
)


SAMPLE_DECISIONS = [
    {
        "timestamp": 1000.10,
        "request_id": "proxy-conn-1-r1",
        "method": "GET",
        "url": "/dashboard",
        "decision": "MISS",
        "reason_code": "cache_miss",
        "upstream_bytes": 3283,
        "bytes_saved": 0,
        "latency_ms": 105.2,
        "upstream_conn_reused": False,
        "client_conn_id": "proxy-conn-1",
        "request_num_on_conn": 1,
    },
    {
        "timestamp": 1001.20,
        "request_id": "proxy-conn-2-r1",
        "method": "GET",
        "url": "/dashboard",
        "decision": "HIT",
        "reason_code": "fresh_within_max_age",
        "upstream_bytes": 0,
        "bytes_saved": 2923,
        "latency_ms": 1.4,
        "upstream_conn_reused": False,
        "client_conn_id": "proxy-conn-2",
        "request_num_on_conn": 1,
    },
    {
        "timestamp": 1002.30,
        "request_id": "proxy-conn-2-r2",
        "method": "GET",
        "url": "/api/slots.json",
        "decision": "REVALIDATED-304",
        "reason_code": "stale_revalidated_304",
        "upstream_bytes": 366,
        "bytes_saved": 350,
        "latency_ms": 102.5,
        "upstream_conn_reused": True,
        "client_conn_id": "proxy-conn-2",
        "request_num_on_conn": 2,
    },
    {
        "timestamp": 1003.40,
        "request_id": "proxy-conn-2-r3",
        "method": "GET",
        "url": "/static/css/style.css",
        "decision": "REVALIDATED-200",
        "reason_code": "stale_revalidated_200",
        "upstream_bytes": 910,
        "bytes_saved": 0,
        "latency_ms": 104.0,
        "upstream_conn_reused": True,
        "client_conn_id": "proxy-conn-2",
        "request_num_on_conn": 3,
    },
    {
        "timestamp": 1004.50,
        "request_id": "proxy-conn-3-r1",
        "method": "POST",
        "url": "/appointment",
        "decision": "BYPASS",
        "reason_code": "not_cacheable_method",
        "upstream_bytes": 680,
        "bytes_saved": 0,
        "latency_ms": 103.8,
        "upstream_conn_reused": True,
        "client_conn_id": "proxy-conn-3",
        "request_num_on_conn": 1,
    },
    {
        "timestamp": 1005.60,
        "request_id": "proxy-conn-4-r1",
        "method": "GET",
        "url": "/patient/report/123",
        "decision": "PRIVATE-NOBYPASS",
        "reason_code": "private_no_store",
        "upstream_bytes": 712,
        "bytes_saved": 0,
        "latency_ms": 106.1,
        "upstream_conn_reused": True,
        "client_conn_id": "proxy-conn-4",
        "request_num_on_conn": 1,
    },
]

SAMPLE_SERVER = [
    {
        "timestamp": 1005.55,
        "client_addr": "10.0.1.3:45000",
        "method": "GET",
        "path": "/patient/report/123",
        "status": 200,
        "bytes_sent": 712,
        "connection_id": "conn-9",
        "request_num_on_conn": 4,
        "reused_flag": True,
        "handling_time_ms": 1.2,
    }
]


@pytest.fixture
def temp_logs(tmp_path):
    p_log = tmp_path / "proxy_decisions.jsonl"
    s_log = tmp_path / "server_access.jsonl"
    p_log.write_text("\n".join(json.dumps(r) for r in SAMPLE_DECISIONS) + "\n", encoding="utf-8")
    s_log.write_text("\n".join(json.dumps(r) for r in SAMPLE_SERVER) + "\n", encoding="utf-8")
    return str(p_log), str(s_log)


def test_all_decision_types_template_mode():
    for rec in SAMPLE_DECISIONS:
        facts = extract_facts(rec, SAMPLE_SERVER)
        text = format_template_explanation(facts)
        assert text.startswith("[template mode]")
        assert rec["url"] in text

    # Specific semantic checks
    hit_text = format_template_explanation(extract_facts(SAMPLE_DECISIONS[1]))
    assert "local cache" in hit_text
    assert "2,923" in hit_text

    miss_text = format_template_explanation(extract_facts(SAMPLE_DECISIONS[0]))
    assert "3,283" in miss_text
    assert "did not have" in miss_text

    r304_text = format_template_explanation(extract_facts(SAMPLE_DECISIONS[2]))
    assert "304 Not Modified" in r304_text
    assert "350" in r304_text

    r200_text = format_template_explanation(extract_facts(SAMPLE_DECISIONS[3]))
    assert "updated content" in r200_text
    assert "910" in r200_text

    bypass_text = format_template_explanation(extract_facts(SAMPLE_DECISIONS[4]))
    assert "POST" in bypass_text
    assert "bypassed" in bypass_text

    priv_facts = extract_facts(SAMPLE_DECISIONS[5], SAMPLE_SERVER)
    assert priv_facts["private_or_no_store"] is True
    assert priv_facts["server_view"] is not None
    assert priv_facts["server_view"]["status"] == 200
    priv_text = format_template_explanation(priv_facts)
    assert "private" in priv_text
    assert "never stored" in priv_text


def test_fallback_when_ollama_unreachable():
    facts = extract_facts(SAMPLE_DECISIONS[1])
    out = explain_facts(facts, ollama_url="http://127.0.0.1:19999/api/chat")
    assert out.startswith("[template mode]")


def test_cli_facts_only_and_filters(temp_logs, capsys):
    p_log, s_log = temp_logs
    rc = main([
        "--proxy-log", p_log,
        "--server-log", s_log,
        "--url", "/patient/report/123",
        "--facts-only",
    ])
    assert rc == 0
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert len(parsed) == 1
    assert parsed[0]["decision"] == "PRIVATE-NOBYPASS"
    assert parsed[0]["private_or_no_store"] is True
    assert parsed[0]["server_view"]["connection_id"] == "conn-9"

    rc2 = main([
        "--proxy-log", p_log,
        "--server-log", s_log,
        "--request-id", "proxy-conn-2-r2",
        "--ollama-url", "http://127.0.0.1:19999/api/chat",
    ])
    assert rc2 == 0
    out2 = capsys.readouterr().out
    assert "[template mode]" in out2
    assert "304 Not Modified" in out2


def test_bad_inputs(tmp_path, temp_logs, capsys):
    p_log, s_log = temp_logs

    # 1. Missing proxy log file
    rc_missing = main(["--proxy-log", str(tmp_path / "does_not_exist.jsonl")])
    assert rc_missing != 0

    # 2. Invalid --last value
    rc_bad_last = main(["--proxy-log", p_log, "--last", "0"])
    assert rc_bad_last != 0

    # 3. No matching URL
    rc_nomatch = main(["--proxy-log", p_log, "--url", "/nonexistent/path"])
    assert rc_nomatch != 0

    # 4. Corrupt JSONL lines mixed with valid line
    corrupt_log = tmp_path / "corrupt.jsonl"
    corrupt_log.write_text(
        "{bad json line\n" + json.dumps(SAMPLE_DECISIONS[1]) + "\nnot-json\n",
        encoding="utf-8",
    )
    recs = load_jsonl(str(corrupt_log))
    assert len(recs) == 1
    assert recs[0]["decision"] == "HIT"

    # 5. Unknown decision type in template formatter does not crash
    unknown_facts = extract_facts({"url": "/x", "decision": "WEIRD", "reason_code": "other"})
    txt = format_template_explanation(unknown_facts)
    assert txt.startswith("[template mode]")
    assert "WEIRD" in txt

    # 6. Empty select_records check
    assert select_records(recs, request_id="missing-id") == []
