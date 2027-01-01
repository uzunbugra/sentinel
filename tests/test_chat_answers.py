"""The help assistant says what the code does and understands its own suggestions."""

from __future__ import annotations

import asyncio

import pytest

from sentinelflow.api.routes import chat
from sentinelflow.contracts import FraudType


def _answer(message: str, context: dict | None = None) -> chat.ChatResponse:
    return asyncio.run(chat.chat(chat.ChatMessage(message=message, context=context), _user=None))


def test_every_suggested_question_has_an_answer() -> None:
    """Follow the suggestions from the first ones on, like a user who only clicks."""
    todo = asyncio.run(chat.get_suggestions(_user=None)) + ["bilinmeyen soru", "neden", "Merhaba"]
    seen: set[str] = set()
    while todo:
        question = todo.pop()
        if question in seen:
            continue
        seen.add(question)
        answer = _answer(question)
        todo += answer.suggestions
        assert answer.confidence > 0
        assert answer.response != chat.UNKNOWN or question == "bilinmeyen soru"


@pytest.mark.parametrize(
    "fraud_type", ["circular_ring", "impossible_travel", "blacklist_keyword", "ml_model"]
)
def test_every_alert_type_of_the_detectors_is_explained(fraud_type: str) -> None:
    knowledge = chat.FRAUD_KNOWLEDGE[FraudType(fraud_type).value]
    assert knowledge["title"] in _answer(chat.TYPES_QUESTION).response
    assert knowledge["description"] in _answer(f"{fraud_type} nedir?").response


def test_the_model_answer_names_the_real_model() -> None:
    from sentinelflow.ml.serving import build_scorer

    service = build_scorer().service
    service.load()
    assert service.metadata is not None
    answer = _answer("Modeliniz ne?").response
    assert service.metadata.model_family in answer.lower()
    for other in ("isolation", "xgboost", "autoencoder"):
        assert other not in answer.lower()


@pytest.mark.parametrize(
    ("message", "intent"),
    [
        ("Merhaba, döngüsel transfer nedir?", "fraud_explain"),
        ("Yapay zeka kullanıyor musunuz", "fraud_explain"),
        ("MASAK eşiği ne kadar?", "masak"),
        ("Hi", "greeting"),
        ("Tarihi işlemler", "unknown"),
        ("Türkiye nerede", "unknown"),
        ("detail", "unknown"),
    ],
)
def test_words_are_not_found_inside_other_words(message: str, intent: str) -> None:
    assert chat.detect_intent(message)[0] == intent


@pytest.mark.parametrize(
    "context", [{"fraud_type": "ml_model"}, {"alert": {"fraud_type": "ml_model"}}]
)
def test_why_suspicious_explains_the_given_alert_type(context: dict) -> None:
    assert "LightGBM" in _answer("Bu işlem neden şüpheli?", context).response


@pytest.mark.parametrize(
    "context", [{}, {"alert": "x"}, {"fraud_type": ["a"]}, {"fraud_type": "x"}]
)
def test_why_suspicious_without_a_known_type(context: dict) -> None:
    answer = _answer("Bu işlem neden şüpheli?", context)
    assert answer.confidence > 0
    assert "Alarmlar sayfası" in answer.response
