"""The Streamlit panel shows the alerts of the Kafka topic and nothing else."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).parents[1] / "src/sentinelflow/dashboard/app.py"
A, B, C = "TR330006100519786457841326", "TR330006100519786457849999", "TR640001200123400000000001"


def alert(fraud_type: str, **fields) -> dict:
    return {
        "alert_id": f"ALERT-{fraud_type}",
        "fraud_type": fraud_type,
        "severity": "high",
        "confidence": 0.9,
        "amount": 1500.0,
        "currency": "EUR",
        "description": "casino <script>alert(1)</script>",
        "detected_at": "2026-12-31T12:00:00+00:00",
        "evidence": {},
        **fields,
    }


class Message:
    def __init__(self, value: bytes) -> None:
        self._value = value

    def error(self) -> None:
        return None

    def value(self) -> bytes:
        return self._value


@pytest.fixture()
def panel(monkeypatch):
    """Run the page: the given messages arrive on the first poll, the second one ends it."""

    def run(*messages: bytes) -> tuple[AppTest, list]:
        created: list = []

        class FakeConsumer:
            def __init__(self, config: dict) -> None:
                created.append(config)
                self.polls = 0

            def subscribe(self, topics: list[str]) -> None:
                assert topics == ["alerts"]

            def assignment(self) -> list[int]:
                return [0]

            def list_topics(self, timeout: float) -> None:
                pass

            def consume(self, num_messages: int, timeout: float) -> list[Message]:
                import streamlit as st

                self.polls += 1
                if self.polls > 1:
                    st.stop()
                return [Message(value) for value in messages]

        monkeypatch.setattr("confluent_kafka.Consumer", FakeConsumer)
        return AppTest.from_file(str(APP), default_timeout=30).run(), created

    return run


def text(app: AppTest) -> str:
    assert not app.exception
    return "\n".join(block.value for block in app.markdown)


def test_starts_without_invented_alerts(panel) -> None:
    app, _ = panel()
    assert "No alerts yet" in app.info[0].value
    assert not app.session_state.dashboard.alerts
    assert "Neo4j" not in text(app)


def test_shows_the_alerts_of_the_topic(panel) -> None:
    ring = {"ring_path": [A, B, C, A], "amounts_by_currency": {"TRY": 3.0, "USD": 2.0}}
    alerts = [alert("ml_model"), alert("circular_ring", evidence=ring), alert("blacklist_keyword")]
    app, created = panel(b"not json", *(json.dumps(a).encode() for a in alerts))

    state = app.session_state.dashboard
    assert [a["fraud_type"] for a in state.alerts][::-1] == [a["fraud_type"] for a in alerts]
    assert (state.model_alerts, state.fraud_rings, state.blacklist_hits) == (1, 1, 1)
    page = text(app)
    assert "1,500.00 EUR" in page
    assert "<script>" not in page
    # One consumer for the whole session: a new one each time never receives anything.
    assert len(created) == 1


def test_a_sample_alert_is_marked(panel) -> None:
    app, _ = panel()
    app.sidebar.button[0].click().run()
    assert "DEMO" in text(app)


def test_ring_panel_keeps_currencies_apart() -> None:
    def page() -> None:
        from sentinelflow.dashboard.components import ring_stats_panel

        ring_stats_panel({"total_amount": 5.0, "amounts_by_currency": {"TRY": 3.0, "USD": 2.0}})

    app = AppTest.from_function(page).run()
    assert app.metric[2].value == "3.00 TRY + 2.00 USD"
