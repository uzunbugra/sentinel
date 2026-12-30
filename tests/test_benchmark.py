"""Tests for scripts/benchmark.py and its compose override (SF-603), without services."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import httpx
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("benchmark", ROOT / "scripts" / "benchmark.py")
assert _spec and _spec.loader
benchmark = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(benchmark)


def _rows(count: int = 20, marker_every: int = 10) -> list[dict]:
    return benchmark.workload("T", count, accounts=50, marker_every=marker_every, seed=1)


def _api_result(service_p95: float, concurrency: int = 1) -> dict:
    latency = {"n": 10, "p50_ms": 1.0, "p95_ms": service_p95, "p99_ms": 9.0, "max_ms": 9.0}
    return {
        "concurrency": concurrency,
        "transactions": 10,
        "errors": 0,
        "alerts": 0,
        "tx_per_s": 100.0,
        "latency": latency,
        "service": latency,
    }


class TestWorkload:
    def test_same_seed_gives_the_same_transactions(self) -> None:
        assert _rows() == _rows()

    def test_sender_never_pays_itself(self) -> None:
        assert all(r["sender_iban"] != r["receiver_iban"] for r in _rows(200))

    def test_last_transaction_is_always_a_marker(self) -> None:
        assert benchmark.markers(_rows(25)) == {"T-000010", "T-000020", "T-000025"}

    def test_only_the_marker_text_is_blacklisted(self) -> None:
        from sentinelflow.processor.detector.types import BLACKLIST_KEYWORDS

        flagged = {
            r["transaction_id"]
            for r in _rows()
            if any(k in r["description"].lower() for k in BLACKLIST_KEYWORDS)
        }
        assert flagged == benchmark.markers(_rows())


class TestAlertResult:
    def test_latency_and_throughput(self) -> None:
        rows = _rows(20)
        sent = {r["transaction_id"]: 100.0 for r in rows}
        # A non-marker alert is a latency sample too, but does not end the burst.
        received = {"T-000003": 100.1, "T-000010": 101.0, "T-000020": 102.0, "OTHER": 1.0}
        result = benchmark.alert_result(rows, sent, received)
        assert result["tx_per_s"] == 10.0
        assert result["alerted_transactions"] == 3
        assert result["lost_alerts"] == 0
        assert result["latency"]["max_ms"] == 2000.0

    def test_lost_marker_is_counted_and_hides_the_throughput(self) -> None:
        rows = _rows(20)
        sent = {r["transaction_id"]: 100.0 for r in rows}
        result = benchmark.alert_result(rows, sent, {"T-000010": 101.0})
        assert result["lost_alerts"] == 1
        assert result["tx_per_s"] is None

    def test_no_alert_at_all(self) -> None:
        rows = _rows(20)
        result = benchmark.alert_result(rows, {r["transaction_id"]: 1.0 for r in rows}, {})
        assert (result["lost_alerts"], result["latency"]) == (2, None)


async def test_api_run_counts_failures_and_unscored_answers(monkeypatch) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-API-Key"] == "key"
        number = int(json.loads(request.content)["transaction_id"][-2:])
        if number == 1:
            return httpx.Response(500, text="broken")
        score = None if number == 2 else 0.5
        alerts = [{}] if number == 3 else None
        return httpx.Response(
            200, json={"fraud_score": score, "alerts": alerts, "processing_time_ms": 4.0}
        )

    client = httpx.AsyncClient
    monkeypatch.setattr(
        benchmark.httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(answer), **kwargs),
    )
    result = await benchmark.run_api("http://api", "key", _rows(10), concurrency=3)
    assert (result["errors"], result["alerts"], result["latency"]["n"]) == (2, 1, 8)
    assert result["service"]["p95_ms"] == 4.0


class TestReport:
    def _report(self, *service_p95: float) -> dict:
        runs = [{"api": [_api_result(p), _api_result(99.0, concurrency=10)]} for p in service_p95]
        kafka = {
            "rate": None,
            "alerted_transactions": 0,
            "send_errors": 1,
            "transactions": 5,
            "lost_alerts": 2,
        }
        runs[0]["kafka"] = [{**kafka, "tx_per_s": None, "latency": None}]
        return {
            "label": "test",
            "started_at": "2027-01-04T10:00:00+00:00",
            "commit": "abc",
            "hardware": benchmark.hardware(),
            "stack": {"api_version": "2.4.1", "model": "m"},
            "parameters": {"accounts": 50, "marker_every": 10, "seed": 1},
            "service_target": benchmark.service_target(runs),
            "runs": runs,
        }

    def test_target_uses_the_worst_single_client_run(self) -> None:
        target = self._report(5.0, 31.0, 6.0)["service_target"]
        assert (target["worst_p95_ms"], target["passed"]) == (31.0, False)

    def test_missed_target_is_written_as_missed(self) -> None:
        assert "TUTMADI" in benchmark.markdown(self._report(31.0))
        assert "TUTMADI" not in benchmark.markdown(self._report(30.0))

    def test_failed_measurement_has_no_numbers(self) -> None:
        text = benchmark.markdown(self._report(5.0))
        assert "5 işlem birden | 1 | 0 | 0 | — | — | — | — | 3 |" in text

    def test_no_api_run_means_no_target(self) -> None:
        assert benchmark.service_target([{"kafka": []}]) is None


def test_api_path_needs_a_key(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.delenv("SENTINELFLOW_API_KEY", raising=False)
    assert benchmark.main(["--path", "api", "--out", str(tmp_path)]) == 1
    assert "SENTINELFLOW_API_KEY" in capsys.readouterr().err


class _ComposeLoader(yaml.SafeLoader):
    """Reads compose files; ``!override`` and ``!reset`` do not matter here."""


_ComposeLoader.add_multi_constructor("!", lambda loader, suffix, node: None)


def _volumes(path: str) -> dict[str, str]:
    data = yaml.load((ROOT / path).read_text(encoding="utf-8"), Loader=_ComposeLoader)
    return {key: value["name"] for key, value in data["volumes"].items()}


@pytest.mark.parametrize("volume", sorted(_volumes("docker-compose.yml")))
def test_benchmark_stack_has_its_own_volumes(volume: str) -> None:
    assert _volumes("deploy/bench/compose.bench.yml")[volume].startswith("sentinelflow-bench-")
