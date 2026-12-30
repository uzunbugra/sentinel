#!/usr/bin/env python3
# =============================================================================
# SentinelFlow - Performance Benchmark (SF-603)
# =============================================================================
"""
Measures the two ingestion paths of a running stack and writes a report.

* ``api``   : ``POST /api/v1/transactions``, a fixed number of parallel clients that
  each send the next transaction when the previous one is answered.
* ``kafka`` : ``transactions`` topic -> detector -> ``alerts`` topic. Latency at a
  steady rate, then the throughput of a burst that is sent as fast as possible.

The workload is seeded: accounts are drawn from a fixed pool, so the account
history and the graph fill up as they do in use. Marker transactions carry a
blacklisted keyword and therefore *must* raise an alert; a marker without one
counts as lost. At the steady rate every transaction is a marker (each one is a
latency sample), elsewhere every ``--marker-every``-th.

Run it on a disposable stack, it stores alerts and graph data. See
docs/PERFORMANCE.md for the commands. The API key is read from SENTINELFLOW_API_KEY.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import statistics
import sys
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition

from sentinelflow.ml.training.metrics import latency_summary

# ADR 0003 §8: features + state + model + explanation, inside the API process.
SERVICE_SCORE_P95_MS = 30.0
MARKER_TEXT = "kumar"
CITIES = ("İstanbul", "Ankara", "İzmir", "Bursa", "Antalya", "Adana")


class BenchmarkError(RuntimeError):
    """The stack is not ready or the measurement is not usable."""


# --- workload ------------------------------------------------------------------------


def workload(prefix: str, count: int, *, accounts: int, marker_every: int, seed: int) -> list[dict]:
    """``count`` transactions between ``accounts`` accounts; the last one is a marker."""
    rng = random.Random(seed)
    rows = []
    for i in range(1, count + 1):
        sender, receiver = rng.sample(range(accounts), 2)
        marker = i % marker_every == 0 or i == count
        rows.append(
            {
                "transaction_id": f"{prefix}-{i:06d}",
                "sender_iban": f"TR{sender:024d}",
                "sender_name": f"Bench Hesap {sender}",
                # One city per account: no impossible-travel alerts.
                "sender_city": CITIES[sender % len(CITIES)],
                "receiver_iban": f"TR{receiver:024d}",
                "receiver_name": f"Bench Hesap {receiver}",
                "receiver_city": CITIES[receiver % len(CITIES)],
                "amount": round(rng.uniform(50, 25_000), 2),
                "currency": "TRY",
                "description": MARKER_TEXT if marker else "Kira",
            }
        )
    return rows


def markers(rows: Sequence[Mapping[str, Any]]) -> set[str]:
    return {r["transaction_id"] for r in rows if r["description"] == MARKER_TEXT}


def _stamped(row: Mapping[str, Any]) -> dict[str, Any]:
    return {**row, "timestamp": datetime.now(timezone.utc).isoformat()}


# --- results -------------------------------------------------------------------------


def summary(samples_ms: Sequence[float]) -> dict[str, float] | None:
    if not samples_ms:
        return None
    result = latency_summary([s * 1e6 for s in samples_ms])
    return {k: v if k == "n" else round(v, 2) for k, v in result.items()}


def alert_result(
    rows: Sequence[Mapping[str, Any]], sent: Mapping[str, float], received: Mapping[str, float]
) -> dict[str, Any]:
    """Latency and lost markers from send and first-alert times (seconds)."""
    expected = markers(rows)
    seen = [t for t in sent if t in received]
    last_marker = max((received[t] for t in expected if t in received), default=None)
    lost = len(expected - received.keys())
    duration = last_marker - min(sent.values()) if last_marker is not None else None
    return {
        "transactions": len(rows),
        "alerted_transactions": len(seen),
        "markers": len(expected),
        "lost_alerts": lost,
        # The detector works in order and the last transaction is a marker, so its
        # alert means that everything before it was processed.
        "tx_per_s": round(len(rows) / duration, 1) if duration and not lost else None,
        "latency": summary([(received[t] - sent[t]) * 1000 for t in seen]),
    }


# --- API path ------------------------------------------------------------------------


async def run_api(url: str, key: str, rows: Sequence[dict], concurrency: int) -> dict[str, Any]:
    client_ms: list[float] = []
    server_ms: list[float] = []
    errors = alerts = 0
    queue: Iterator[dict] = iter(rows)

    async with httpx.AsyncClient(
        base_url=url, headers={"X-API-Key": key}, timeout=30, trust_env=False
    ) as client:

        async def worker() -> None:
            nonlocal errors, alerts
            for row in queue:
                start = time.perf_counter()
                try:
                    response = await client.post("/api/v1/transactions", json=_stamped(row))
                    elapsed = (time.perf_counter() - start) * 1000
                    body = response.json() if response.status_code == 200 else None
                except (httpx.HTTPError, ValueError):
                    body = None
                if body is None or body["fraud_score"] is None:
                    errors += 1
                    continue
                client_ms.append(elapsed)
                server_ms.append(body["processing_time_ms"])
                alerts += bool(body["alerts"])

        start = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        duration = time.perf_counter() - start

    return {
        "concurrency": concurrency,
        "transactions": len(rows),
        "errors": errors,
        "alerts": alerts,
        "tx_per_s": round(len(client_ms) / duration, 1),
        "latency": summary(client_ms),
        "service": summary(server_ms),
    }


def api_info(url: str) -> dict[str, Any]:
    health = httpx.get(f"{url}/api/v1/system/health", timeout=10, trust_env=False).json()
    model = health["components"]["ml_model"]
    if model["status"] != "healthy":
        raise BenchmarkError(f"the API has no fraud model: {model}")
    return {"api_version": health["version"], "model": model.get("message")}


# --- Kafka path ----------------------------------------------------------------------


class AlertListener:
    """Records when the first alert of each transaction arrives."""

    def __init__(self, servers: str, topic: str) -> None:
        self.received: dict[str, float] = {}
        self._stop = threading.Event()
        self._consumer = Consumer(
            {
                "bootstrap.servers": servers,
                "group.id": f"sentinelflow-bench-{uuid4().hex}",
                "enable.auto.commit": False,
                "fetch.wait.max.ms": 10,
            }
        )
        metadata = self._consumer.list_topics(topic, timeout=15).topics[topic]
        if metadata.error or not metadata.partitions:
            raise BenchmarkError(f"Kafka topic {topic!r} is missing, is the detector running?")
        # Explicit end offsets: nothing sent after this line can be missed.
        partitions = []
        for number in metadata.partitions:
            _, end = self._consumer.get_watermark_offsets(TopicPartition(topic, number), timeout=15)
            partitions.append(TopicPartition(topic, number, end))
        self._consumer.assign(partitions)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            message = self._consumer.poll(0.1)
            if message is None or message.error():
                continue
            now = time.perf_counter()
            self.received.setdefault(json.loads(message.value())["transaction_id"], now)

    def wait_for(self, ids: set[str], idle_timeout: float) -> None:
        """Until every id has arrived, or none arrives for ``idle_timeout`` seconds."""
        missing, last_progress = len(ids), time.monotonic()
        while missing and time.monotonic() - last_progress < idle_timeout:
            time.sleep(0.05)
            left = len(ids - self.received.keys())
            if left < missing:
                missing, last_progress = left, time.monotonic()

    def close(self) -> None:
        self._stop.set()
        self._thread.join()
        self._consumer.close()


class KafkaBench:
    def __init__(self, servers: str, topic_in: str, topic_out: str, timeout: float) -> None:
        self._topic = topic_in
        self._timeout = timeout
        self._failed = 0
        self._producer = Producer({"bootstrap.servers": servers, "linger.ms": 0, "acks": "all"})
        self._listener = AlertListener(servers, topic_out)

    def _on_delivery(self, error: Any, _message: Any) -> None:
        self._failed += error is not None

    def _send(self, row: Mapping[str, Any]) -> float:
        now = time.perf_counter()
        self._producer.produce(
            self._topic, json.dumps(_stamped(row)).encode(), callback=self._on_delivery
        )
        self._producer.poll(0)
        return now

    def warm_up(self, rows: Sequence[dict]) -> None:
        """Probe until the detector answers: it joins its group some seconds after start."""
        deadline = time.monotonic() + self._timeout
        for row in rows:
            self._send(row)
            self._producer.flush(5)
            time.sleep(1)
            if row["transaction_id"] in self._listener.received:
                return
            if time.monotonic() > deadline:
                break
        raise BenchmarkError("no alert for the probe transactions, is the detector running?")

    def run(self, rows: Sequence[dict], rate: float | None) -> dict[str, Any]:
        """``rate`` in transactions per second, or ``None`` to send as fast as possible."""
        self._failed = 0
        sent: dict[str, float] = {}
        start = time.perf_counter()
        for i, row in enumerate(rows):
            if rate:
                # Fixed schedule: a slow send does not lower the offered rate.
                time.sleep(max(0.0, start + i / rate - time.perf_counter()))
            sent[row["transaction_id"]] = self._send(row)
        self._producer.flush(self._timeout)
        self._listener.wait_for(markers(rows), self._timeout)
        result = alert_result(rows, sent, self._listener.received)
        return {"rate": rate, "send_errors": self._failed, **result}

    def close(self) -> None:
        self._listener.close()


# --- report --------------------------------------------------------------------------


def hardware() -> dict[str, Any]:
    """CPU and memory of the machine (on Docker Desktop: of its Linux VM)."""
    cpu, memory = platform.processor() or platform.machine(), None
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
        kib = int(Path("/proc/meminfo").read_text().split()[1])
        memory = round(kib / 1024**2, 1)
    except (OSError, ValueError, IndexError):
        pass
    return {
        "cpu": cpu,
        "cores": os.cpu_count(),
        "memory_gib": memory,
        "os": platform.platform(),
        "python": platform.python_version(),
    }


def service_target(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """ADR 0003 §8 against the worst single-client run (one transaction at a time)."""
    values = [
        r["service"]["p95_ms"]
        for run in runs
        for r in run.get("api", [])
        if r["concurrency"] == 1 and r["service"]
    ]
    if not values:
        return None
    worst = max(values)
    return {
        "worst_p95_ms": worst,
        "goal_p95_ms": SERVICE_SCORE_P95_MS,
        "passed": worst <= SERVICE_SCORE_P95_MS,
    }


LATENCIES = ("p50_ms", "p95_ms", "p99_ms")


def _measurements(run: Mapping[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Name and table values of every measurement in one repetition."""
    for r in run.get("api", []):
        for where, key in (("istemciden", "latency"), ("API içinde", "service")):
            name = f"`POST /transactions`, {r['concurrency']} istemci, {where}"
            yield name, {**{k: r[k] for k in ("alerts", "tx_per_s", "errors")}, **(r[key] or {})}
    for r in run.get("kafka", []):
        mode = f"sabit {r['rate']:g} işlem/sn" if r["rate"] else f"{r['transactions']} işlem birden"
        yield f"Kafka → detector → alarm, {mode}", {
            "alerts": r["alerted_transactions"],
            "tx_per_s": r["tx_per_s"],
            "errors": r["send_errors"] + r["lost_alerts"],
            **(r["latency"] or {}),
        }


def _table(runs: Sequence[Mapping[str, Any]]) -> list[str]:
    by_name: dict[str, list[dict[str, Any]]] = {}
    for run in runs:
        for name, values in _measurements(run):
            by_name.setdefault(name, []).append(values)

    def cells(values: Mapping[str, Any]) -> str:
        numbers = [values.get(k) for k in (*LATENCIES, "tx_per_s")]
        shown = ["—" if v is None else f"{v:.1f}" for v in numbers]
        return " | ".join(
            [str(values.get("n", 0)), str(values["alerts"]), *shown, str(values["errors"])]
        )

    lines = [
        "| Ölçüm | Tekrar | örnek | alarm | p50 (ms) | p95 (ms) | p99 (ms) | işlem/sn | hata |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, rows in by_name.items():
        lines += [f"| {name} | {i} | {cells(row)} |" for i, row in enumerate(rows, 1)]
        median: dict[str, Any] = {
            k: sum(r.get(k, 0) for r in rows) for k in ("n", "alerts", "errors")
        }
        for k in (*LATENCIES, "tx_per_s"):
            known = [r[k] for r in rows if r.get(k) is not None]
            median[k] = statistics.median(known) if known else None
        lines.append(f"| {name} | **medyan** | {cells(median)} |")
    return lines


def markdown(report: Mapping[str, Any]) -> str:
    hw, params, target = report["hardware"], report["parameters"], report["service_target"]
    lines = [
        f"# Performans ölçümü: {report['label']}",
        "",
        f"- Tarih: {report['started_at']} · commit: `{report['commit']}`",
        f"- Donanım: {hw['cpu']}, {hw['cores']} çekirdek, {hw['memory_gib']} GiB · {hw['os']}",
        f"- Yük: {params['accounts']} hesap, her {params['marker_every']} işlemde bir kesin alarm "
        f"(sabit hızda her işlem), tohum {params['seed']}",
    ]
    if report["stack"]:
        lines.append(f"- API {report['stack']['api_version']} · model: {report['stack']['model']}")
    if target:
        lines += [
            "",
            f"**Servis skoru p95 (tek istemci, API içinde, en kötü tekrar): "
            f"{target['worst_p95_ms']} ms; hedef ≤ {target['goal_p95_ms']:.0f} ms "
            f"(ADR 0003 §8): {'geçti' if target['passed'] else 'TUTMADI'}.**",
        ]
    lines += ["", *_table(report["runs"]), ""]
    lines.append(
        "Medyan satırında örnek, alarm ve hata toplamdır. "
        "Alarm: alarm üreten işlem. Hata: başarısız istek veya kayıp alarm."
    )
    return "\n".join(lines) + "\n"


# --- command line ----------------------------------------------------------------------


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="SentinelFlow performance benchmark (SF-603)")
    parser.add_argument("--path", choices=["all", "api", "kafka"], default="all")
    parser.add_argument("--runs", type=int, default=3, help="repetitions of every measurement")
    parser.add_argument("--api-count", type=int, default=1000)
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1, 10])
    parser.add_argument("--rate", type=float, default=20.0, help="steady Kafka rate, tx/s")
    parser.add_argument("--steady-count", type=int, default=200)
    parser.add_argument("--burst-count", type=int, default=500)
    parser.add_argument("--accounts", type=int, default=20_000)
    parser.add_argument("--marker-every", type=int, default=10)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--timeout", type=float, default=60.0, help="seconds without an alert")
    parser.add_argument("--api-url", default=os.getenv("BENCH_API_URL", "http://localhost:8000"))
    parser.add_argument(
        "--kafka-servers", default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    )
    parser.add_argument("--commit", default=os.getenv("BENCH_COMMIT", "bilinmiyor"))
    parser.add_argument("--label", default="olcum", help="name of the report files")
    parser.add_argument("--out", type=Path, default=Path("reports/performance"))
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> dict[str, Any]:
    key = os.getenv("SENTINELFLOW_API_KEY", "")
    use_api, use_kafka = args.path != "kafka", args.path != "api"
    if use_api and not key:
        raise BenchmarkError("SENTINELFLOW_API_KEY is not set")
    started = datetime.now(timezone.utc)
    prefix = f"BENCH-{started:%Y%m%d%H%M%S}"
    seeds = iter(range(args.seed, args.seed + 10_000))

    def rows(name: str, count: int, marker_every: int = args.marker_every) -> list[dict]:
        return workload(
            f"{prefix}-{name}",
            count,
            accounts=args.accounts,
            marker_every=marker_every,
            seed=next(seeds),
        )

    stack = api_info(args.api_url) if use_api else None
    kafka = (
        KafkaBench(args.kafka_servers, "transactions", "alerts", args.timeout)
        if use_kafka
        else None
    )
    runs: list[dict[str, Any]] = []
    try:
        if use_api:
            asyncio.run(run_api(args.api_url, key, rows("api-warmup", 100), 1))
        if kafka:
            kafka.warm_up(rows("kafka-warmup", 200, 1))
        for number in range(1, args.runs + 1):
            result: dict[str, Any] = {}
            if use_api:
                result["api"] = [
                    asyncio.run(
                        run_api(args.api_url, key, rows(f"api{number}-{c}", args.api_count), c)
                    )
                    for c in args.concurrency
                ]
            if kafka:
                result["kafka"] = [
                    kafka.run(rows(f"steady{number}", args.steady_count, 1), args.rate),
                    kafka.run(rows(f"burst{number}", args.burst_count), None),
                ]
            runs.append(result)
            print(f"run {number}/{args.runs}: {json.dumps(result)}", file=sys.stderr)
    finally:
        if kafka:
            kafka.close()

    names = ["accounts", "marker_every", "seed", "api_count", "concurrency"]
    names += ["rate", "steady_count", "burst_count"]
    return {
        "label": args.label,
        "started_at": started.isoformat(timespec="seconds"),
        "commit": args.commit,
        "hardware": hardware(),
        "stack": stack,
        "parameters": {name: getattr(args, name) for name in names},
        "service_target": service_target(runs),
        "runs": runs,
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    target = args.out / args.label
    try:
        # Before the measurement, so an unwritable directory does not cost a run.
        args.out.mkdir(parents=True, exist_ok=True)
        target.with_suffix(".json").touch()
    except OSError as exc:
        print(f"cannot write the report: {exc}", file=sys.stderr)
        return 1
    try:
        report = run(args)
    except (BenchmarkError, httpx.HTTPError, KafkaException) as exc:
        print(f"benchmark failed: {exc}", file=sys.stderr)
        return 1
    text = markdown(report)
    target.with_suffix(".json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    target.with_suffix(".md").write_text(text, encoding="utf-8")
    print(text)
    # A missed target is a result, not a failure of the script.
    return 0


if __name__ == "__main__":
    sys.exit(main())
