from datetime import UTC, datetime

from rootsense.analysis.bm25 import BM25, tokenize
from rootsense.analysis.logs import extract_events, extract_signatures, filter_by_terms, normalise
from rootsense.analysis.metrics import detect_anomalies


def rec(msg: str, level: str = "ERROR", logger: str = "orders.api", sec: int = 0) -> dict:
    return {
        "ts": datetime(2026, 1, 1, 0, 0, sec, tzinfo=UTC).isoformat(),
        "level": level,
        "logger": logger,
        "message": msg,
    }


def test_normalise_strips_ids_and_durations_but_keeps_errno():
    assert normalise("OSError: [Errno 28] No space left on device: '/r/ord_ab12.json'") == (
        "OSError: [Errno 28] No space left on device: '/r/<order_id>.json'"
    )
    assert normalise("slow query 347ms: SELECT 1") == "slow query <n>ms: SELECT <n>"
    assert normalise("Error 111 connecting to redis:6379.") == "Error 111 connecting to redis:<n>."
    assert normalise("line one\nline two") == "line one"


def test_signatures_group_and_flag_new():
    window = [rec("pool timeout 30.0", sec=s) for s in range(5)] + [
        rec("deprecated", "WARNING", sec=1),
        rec("ok", "INFO"),
    ]
    baseline = [rec("deprecated", "WARNING")]
    sigs = extract_signatures(window, baseline)
    assert [s.signature for s in sigs] == ["pool timeout <n>", "deprecated"]  # new first, INFO ignored
    assert sigs[0].count == 5 and sigs[0].is_new and not sigs[1].is_new
    assert sigs[0].first_seen.second == 0 and sigs[0].last_seen.second == 4


def test_events_and_term_filter():
    rs = [rec("deploy finished version=2.8.0", "INFO", "deploy"), rec("QueuePool limit reached")]
    assert extract_events(rs) == [f"{rs[0]['ts']} deploy finished version=2.8.0"]
    assert filter_by_terms(rs, "queuepool") == [rs[1]]
    assert filter_by_terms(rs, None) == rs


def _points(name: str, values: list[float]) -> list[dict]:
    return [{name: v} for v in values]


def test_anomaly_detected_despite_baseline_spike():
    baseline = _points("latency_p95_ms", [80, 85, 82, 300, 84, 81])  # one warm-up outlier
    window = _points("latency_p95_ms", [400, 420, 390])
    [a] = detect_anomalies(window, baseline)
    assert a.metric == "latency_p95_ms" and a.change_pct > 300


def test_tiny_absolute_move_on_zero_baseline_is_ignored():
    # 0 -> 0.1 in-use connections is "+10000%" but meaningless (seen in the first real run)
    assert detect_anomalies(_points("db_pool_in_use", [0.1, 0.2, 0.0]), _points("db_pool_in_use", [0, 0, 0, 0])) == []


def test_noise_is_not_an_anomaly():
    baseline = _points("rps", [20, 21, 19, 20, 22])
    assert detect_anomalies(_points("rps", [21, 20, 22]), baseline) == []


def test_bm25_ranks_relevant_doc_first():
    docs = [
        tokenize("redis connection refused cache"),
        tokenize("disk full errno no space"),
        tokenize("deploy config"),
    ]
    scores = BM25(docs).scores(tokenize("No space left on device"))
    assert scores.index(max(scores)) == 1
