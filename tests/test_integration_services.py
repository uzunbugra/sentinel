# =============================================================================
# SentinelFlow - Integration Tests (require live Redis / Neo4j)
# =============================================================================
"""
Smoke tests against real backing services.

Run with the services up (``docker-compose up -d redis neo4j``):

    pytest tests/ -m integration

Tests skip automatically when the target service is not reachable, so the
plain unit-test run stays green without infrastructure. The CI "Integration
Tests" job provisions Redis + Neo4j and exercises these for real.
"""

import os
import socket
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

pytestmark = pytest.mark.integration


def _reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2.0):
            return True
    except OSError:
        return False


class TestRedisGeo:
    """Impossible-travel detection against a real Redis."""

    @pytest.fixture()
    def geo(self):
        from sentinelflow.processor.redis_geo import RedisGeoClient

        host = os.getenv("REDIS_HOST", "localhost")
        port = int(os.getenv("REDIS_PORT", "6379"))
        if not _reachable(host, port):
            pytest.skip(f"Redis not reachable at {host}:{port}")

        client = RedisGeoClient(host=host, port=port)
        yield client
        client.close()

    def test_impossible_travel_flagged(self, geo):
        # Unique IBAN per run; entries expire via TTL so no cleanup is needed.
        iban = f"TR-ITEST-{uuid4().hex[:12]}"
        t0 = datetime.now(timezone.utc) - timedelta(minutes=10)

        geo.update_user_location(iban, "Istanbul", 41.0082, 28.9784, timestamp=t0)

        impossible, details = geo.check_impossible_travel(
            iban,
            "Tokyo",
            35.6762,
            139.6503,
            new_timestamp=t0 + timedelta(minutes=1),
        )

        assert impossible is True
        assert details is not None
        assert details["required_speed_kmh"] > details["max_allowed_speed_kmh"]

    def test_realistic_travel_not_flagged(self, geo):
        iban = f"TR-ITEST-{uuid4().hex[:12]}"
        t0 = datetime.now(timezone.utc) - timedelta(minutes=10)

        geo.update_user_location(iban, "Ankara", 39.9334, 32.8597, timestamp=t0)

        impossible, details = geo.check_impossible_travel(
            iban,
            "Ankara",
            39.9400,
            32.8600,
            new_timestamp=t0 + timedelta(minutes=30),
        )

        assert impossible is False
        assert details is not None
        assert details["required_speed_kmh"] <= details["max_allowed_speed_kmh"]


class TestGraphEngine:
    """Circular money-ring detection against a real Neo4j."""

    @pytest.fixture()
    def engine(self):
        from sentinelflow.processor.graph_engine import GraphEngine

        uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
        hostport = uri.split("//", 1)[-1]
        host, _, port = hostport.partition(":")
        if not _reachable(host, int(port or "7687")):
            pytest.skip(f"Neo4j not reachable at {uri}")

        engine = GraphEngine()
        engine.setup_constraints()
        yield engine
        engine.close()

    @staticmethod
    def _txn(sender: str, receiver: str, ts: datetime) -> dict:
        return {
            "transaction_id": str(uuid4()),
            "sender_iban": sender,
            "sender_name": "ITest Sender",
            "sender_city": "Istanbul",
            "receiver_iban": receiver,
            "receiver_name": "ITest Receiver",
            "receiver_city": "Ankara",
            "amount": 10000.0,
            "timestamp": ts.isoformat(),
            "description": "itest flow",
        }

    def test_circular_ring_detected(self, engine):
        ibans = [f"TR{uuid4().hex[:24].upper()}" for _ in range(3)]
        base_time = datetime.now(timezone.utc)

        legs = [(ibans[0], ibans[1]), (ibans[1], ibans[2]), (ibans[2], ibans[0])]
        for hour, (sender, receiver) in enumerate(legs):
            engine.add_transaction(self._txn(sender, receiver, base_time + timedelta(hours=hour)))

        try:
            rings = engine.detect_fraud_rings(sender_iban=ibans[0], min_hops=3, max_hops=3)

            assert rings, "3-hop circular ring A -> B -> C -> A should be detected"
            paths = [set(ring["path"]) for ring in rings]
            assert any(set(ibans) <= path for path in paths)
        finally:
            # Remove only this test's nodes; unique IBANs keep it isolated.
            engine.query(
                "MATCH (u:User) WHERE u.iban IN $ibans DETACH DELETE u",
                {"ibans": ibans},
            )

    @pytest.fixture()
    def pay(self, engine):
        """Pay between the accounts "A", "B", ...; returns the rings that the payment closes."""
        ibans: dict[str, str] = {}
        clock = datetime.now(timezone.utc) - timedelta(hours=1)

        def _pay(sender: str, receiver: str, **fields) -> list[dict]:
            for name in (sender, receiver):
                ibans.setdefault(name, f"TR-{name}-{uuid4().hex[:12]}")
            tx = {**self._txn(ibans[sender], ibans[receiver], clock), **fields}
            engine.add_transaction(tx)
            return engine.detect_fraud_rings(
                sender_iban=tx["sender_iban"], transaction_id=tx["transaction_id"]
            )

        _pay.ibans = ibans
        yield _pay
        engine.query(
            "MATCH (u:User) WHERE u.iban IN $ibans DETACH DELETE u",
            {"ibans": list(ibans.values())},
        )

    def test_the_neighbourhood_has_every_payment_among_its_accounts(
        self, engine, pay, monkeypatch, mock_db_session
    ):
        """The far side of a ring of five lies between two accounts that are two hops away."""
        from fastapi.testclient import TestClient

        from sentinelflow.api.app import app
        from sentinelflow.api.routes import graph

        for leg in ("AB", "BC", "CD", "DE", "EA", "CX", "XY"):
            pay(*leg)
        monkeypatch.setattr(graph, "_graph_engine", engine)
        data = TestClient(app).get(f"/api/v1/graph/account/{pay.ibans['A']}").json()
        name = {iban: key for key, iban in pay.ibans.items()}
        links = [name[link["source"]] + name[link["target"]] for link in data["links"]]
        assert sorted(links) == ["AB", "BC", "CD", "DE", "EA"]
        assert set(links[:2]) == {"AB", "EA"}  # its own payments come first

    def test_two_accounts_paying_each_other_are_no_ring(self, pay):
        assert [pay(*leg) for leg in ("AB", "BA", "AB", "BA", "AB")] == [[]] * 5

    def test_only_the_payment_that_closes_the_ring_reports_it(self, pay):
        assert pay("A", "B") == pay("B", "C") == []
        (ring,) = pay("C", "A")
        assert ring["path"] == [pay.ibans[name] for name in "CABC"]
        assert ring["transaction_count"] == 3

        assert pay("A", "Shop") == pay("Shop", "Farm") == []

    def test_repeated_payments_are_one_ring(self, pay):
        for amount in (100.0, 200.0):
            pay("A", "B", amount=amount)
            pay("B", "C", amount=amount)
        (ring,) = pay("C", "A", amount=50.0)
        assert ring["total_amount"] == 450.0

    def test_ring_amounts_are_kept_apart_by_currency(self, engine, pay):
        pay("A", "B", amount=1.0, currency="EUR")  # smaller than the next one
        pay("A", "B", amount=1e12, currency="USD")
        pay("B", "C", amount=30.0)
        (alert,) = pay("C", "A", amount=20.0, currency="USD")
        assert alert["amounts_by_currency"] == {"USD": 1e12 + 20, "TRY": 30.0}
        listed = {ring["ring_id"]: ring for ring in engine.detect_all_rings(limit=5)}
        assert listed[alert["ring_id"]]["amounts_by_currency"] == alert["amounts_by_currency"]
        assert listed[alert["ring_id"]]["total_amount"] == 1e12 + 50

    @pytest.mark.parametrize(
        ("legs", "severity"),
        [
            ([("JPY", 100_001)], "high"),
            ([("USD", 90_000)], "critical"),
            ([("TRY", 100_000)], "high"),
            ([("TRY", 100_001)], "critical"),
            ([("TRY", 60_000), ("USD", 700)], "high"),  # 60% and 35% of their limits
            ([("TRY", 60_000), ("USD", 900)], "critical"),
            ([("XXX", 90_000)], "critical"),  # unknown worth
        ],
    )
    def test_ring_severity_depends_on_the_currency(self, pay, legs, severity):
        legs = [*legs, ("TRY", 0), ("TRY", 0)][:3]
        for (sender, receiver), (currency, amount) in zip(("AB", "BC", "CA"), legs):
            rings = pay(sender, receiver, amount=amount, currency=currency)
        assert [ring["severity"] for ring in rings] == [severity]

    def test_rings_are_listed_by_their_worth(self, engine, pay):
        """5e9 dollars are more than 9e10 yen."""
        for sender, receiver in ("AB", "BC", "CA"):
            (dollars,) = pay(sender, receiver, amount=5e9, currency="USD") or (None,)
        for sender, receiver in ("DE", "EF", "FD"):
            (yen,) = pay(sender, receiver, amount=9e10, currency="JPY") or (None,)
        listed = [ring["ring_id"] for ring in engine.detect_all_rings(limit=5)]
        assert listed.index(dollars["ring_id"]) < listed.index(yen["ring_id"])

    def test_payments_stored_without_a_currency_are_lira(self, engine, pay):
        pay("A", "B", amount=5.0)
        engine.query(
            "MATCH (:User {iban: $iban})-[r:SENT]->() REMOVE r.currency", {"iban": pay.ibans["A"]}
        )
        pay("B", "C", amount=5.0)
        (ring,) = pay("C", "A", amount=5.0)
        assert ring["amounts_by_currency"] == {"TRY": 15.0}

    def test_ring_list_and_alert_agree(self, engine, pay):
        # Not in the order of the IBANs: the list used to sort the accounts.
        pay("A", "C")
        pay("C", "B")
        closed = (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat()
        # The list starts with the largest total.
        (alert,) = pay("B", "A", amount=1e12, timestamp=closed)
        listed = {ring["ring_id"]: ring for ring in engine.detect_all_rings(limit=5)}
        assert listed[alert["ring_id"]]["path"] == [pay.ibans[name] for name in "ACBA"]
        assert listed[alert["ring_id"]]["detected_at"] == alert["detected_at"] == closed

    def test_ring_list_covers_the_given_time(self, engine, pay):
        two_days_ago = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        for sender, receiver in ("AB", "BC", "CA"):
            pay(sender, receiver, amount=1e13, timestamp=two_days_ago)
        path = [pay.ibans[name] for name in "ABCA"]
        listed = [
            path in [ring["path"] for ring in engine.detect_all_rings(time_window_hours=hours)]
            for hours in (24, 72)
        ]
        assert listed == [False, True]

    def test_a_long_search_is_stopped(self, engine, pay, monkeypatch):
        """Six accounts that paid each other 15 times have far too many paths to follow."""
        from sentinelflow.processor.graph_engine import engine as module

        monkeypatch.setattr(module, "QUERY_TIMEOUT_SECONDS", 0.5)
        monkeypatch.setattr(module, "RING_CHECK_TIMEOUT_SECONDS", 0.5)
        names = "ABCDEF"
        for name in names:
            pay(name, name)  # names the account
        engine.query(
            """
            MATCH (a:User), (b:User) WHERE a.iban IN $ibans AND b.iban IN $ibans AND a <> b
            UNWIND range(1, 15) AS i
            CREATE (a)-[:SENT {transaction_id: 'ITEST-' + i, amount: 1.0, timestamp: datetime()}]->(b)
            """,
            {"ibans": [pay.ibans[name] for name in names]},
        )
        for search in (
            lambda: engine.detect_all_rings(max_hops=6),
            lambda: engine.detect_fraud_rings(pay.ibans["A"], max_hops=6),
        ):
            with pytest.raises(Exception) as stopped:
                search()
            assert module.is_query_timeout(stopped.value)

    def test_resent_transaction_is_stored_once(self, engine, pay):
        for _ in range(2):
            pay("A", "B", transaction_id="ITEST-RESENT", sender_name=None, amount=None)
        rows = engine.query(
            "MATCH (:User {iban: $iban})-[r:SENT]->() RETURN r.amount AS amount",
            {"iban": pay.ibans["A"]},
        )
        assert rows == [{"amount": 0.0}]

    def test_a_payment_without_names_keeps_the_known_ones(self, engine, pay):
        pay("A", "B")
        nameless = dict.fromkeys(
            ("sender_name", "sender_city", "receiver_name", "receiver_city"), None
        )
        pay("A", "B", **nameless)
        pay("B", "C", **nameless)
        rows = engine.query(
            "MATCH (u:User) WHERE u.iban IN $ibans RETURN u.name AS name, u.city AS city "
            "ORDER BY u.iban",
            {"ibans": list(pay.ibans.values())},
        )
        assert rows == [
            {"name": "ITest Sender", "city": "Istanbul"},
            {"name": "ITest Receiver", "city": "Ankara"},
            {"name": "Unknown", "city": "Unknown"},
        ]

    def test_schema_fits_the_community_edition(self, engine):
        """Payments are found by their time, and no start logs a refused constraint."""
        from loguru import logger

        warnings: list[str] = []
        sink = logger.add(warnings.append, level="WARNING")
        try:
            engine.setup_constraints()
        finally:
            logger.remove(sink)
        assert warnings == []
        names = {row["name"] for row in engine.query("SHOW INDEXES YIELD name")}
        assert {"user_iban_unique", "sent_timestamp_index"} <= names

    def test_linear_flow_has_no_ring(self, engine):
        ibans = [f"TR{uuid4().hex[:24].upper()}" for _ in range(3)]
        base_time = datetime.now(timezone.utc)

        for hour, (sender, receiver) in enumerate(zip(ibans, ibans[1:])):
            engine.add_transaction(self._txn(sender, receiver, base_time + timedelta(hours=hour)))

        try:
            rings = engine.detect_fraud_rings(sender_iban=ibans[0])
            paths = [set(ring["path"]) for ring in rings]
            assert not any(set(ibans) <= path for path in paths)
        finally:
            engine.query(
                "MATCH (u:User) WHERE u.iban IN $ibans DETACH DELETE u",
                {"ibans": ibans},
            )
