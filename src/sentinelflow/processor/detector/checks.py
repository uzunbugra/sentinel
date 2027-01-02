# =============================================================================
# SentinelFlow - Fraud Detection Engines
# =============================================================================
"""
Detection stage mixins for FraudDetectorService.

Each _check_* method inspects one transaction with a single engine and returns
a FraudAlert (or None). Mixed into the service class so the methods keep
access to the shared engines/stats via `self`.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, cast

from loguru import logger
from neo4j.exceptions import DriverError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from sentinelflow.geo import get_city_coordinates
from sentinelflow.ml.features import FeatureInputError
from sentinelflow.ml.serving import model_evidence, model_severity
from sentinelflow.ml.serving.scorer import parse_iso_timestamp
from sentinelflow.processor.graph_engine import TransactionData
from sentinelflow.text import fold_case

from .base import DetectorBase
from .types import BLACKLIST_KEYWORDS, FraudAlert, FraudType

# Short words that are also part of other ones ("Hacılar", "bacılar") count only at the
# beginning of a word. The rest also count inside: "superbahis".
_WORD_START = {"acil", "hemen", "gizli", "secret", "urgent"}
# Ordinary business words: joint-stock company, confidentiality, secretary.
_HARMLESS = re.compile(r"anonim (?=şirket|sirket|ortakl)|gizlilik|secretar")


def _find_keywords(description: str) -> list[str]:
    """Blacklist keywords in a description, in any case, with or without Turkish letters."""
    # A small "ı" is surely not an "i" ("acılı"); a capital "I" can be either.
    text = _HARMLESS.sub(" ", fold_case(description.replace("ı", "ï")))
    return [
        keyword
        for keyword in BLACKLIST_KEYWORDS
        if re.search(rf"\b{keyword}" if keyword in _WORD_START else keyword, text)
    ]


def _transaction_time(value: object) -> datetime:
    """Time of a transaction in UTC; now if it has none.

    Without an offset the time is UTC, as for the fraud model.
    Raises ``ValueError`` when the value is not a time.
    """
    if value is None or value == "":
        return datetime.now(timezone.utc)
    timestamp = value if isinstance(value, datetime) else parse_iso_timestamp(str(value))
    return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)


def _transaction_fields(tx_data: dict) -> dict[str, Any]:
    """What an alert repeats from its transaction."""
    try:
        amount = float(tx_data.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0  # still worth an alert; the fraud model reports the bad amount
    return {
        "transaction_id": str(tx_data.get("transaction_id") or ""),
        "sender_iban": tx_data.get("sender_iban") or "",
        "sender_name": tx_data.get("sender_name") or "",
        "sender_city": tx_data.get("sender_city") or "",
        "receiver_iban": tx_data.get("receiver_iban") or "",
        "receiver_name": tx_data.get("receiver_name") or "",
        "receiver_city": tx_data.get("receiver_city") or "",
        "amount": amount,
        "currency": tx_data.get("currency") or "TRY",
    }


class DetectionChecksMixin(DetectorBase):
    """The four fraud detection engines (graph, geo, blacklist, ML)."""

    def _check_circular_ring(self, tx_data: dict) -> FraudAlert | None:
        """
        ENGINE 1: Check for circular transaction rings using Neo4j.

        This detects patterns like: A → B → C → A
        Where money flows in a circle, potentially indicating money laundering.

        Args:
            tx_data: Transaction data dictionary

        Returns:
            FraudAlert if ring detected, None otherwise
        """
        if self._graph_engine is None:
            return None

        try:
            # Step 1: Add transaction to graph
            self._graph_engine.add_transaction(cast(TransactionData, tx_data))

            # Step 2: Check for rings that this transaction closes
            rings = self._graph_engine.detect_fraud_rings(
                sender_iban=tx_data.get("sender_iban"),
                min_hops=self.settings.fraud.circular_min_depth,
                max_hops=self.settings.fraud.circular_max_depth,
                transaction_id=tx_data.get("transaction_id"),
            )

            if rings:
                ring = rings[0]  # Take the first detected ring

                self.stats.circular_rings += 1

                return FraudAlert(
                    fraud_type=FraudType.CIRCULAR_RING,
                    severity="critical",
                    confidence=0.95,
                    **_transaction_fields(tx_data),
                    description=(
                        f"Circular transaction ring detected: {' → '.join(ring['path'][:4])}..."
                    ),
                    evidence={
                        "ring_id": ring["ring_id"],
                        "ring_path": ring["path"],
                        "total_amount": ring["total_amount"],
                        "transaction_count": ring["transaction_count"],
                    },
                )

        except Exception as e:
            if isinstance(e, DriverError):
                self._unreachable.add("graph")
            logger.error(f"Graph analysis error: {e}")
            self.stats.errors += 1

        return None

    def _check_impossible_travel(self, tx_data: dict) -> FraudAlert | None:
        """
        ENGINE 2: Check for impossible travel using Redis.

        Detects when a user makes transactions from locations that are
        physically impossible to travel between in the given time.

        Example: İstanbul at 12:00, Berlin at 12:10 (1,500 km in 10 min = 9,000 km/h!)

        Args:
            tx_data: Transaction data dictionary

        Returns:
            FraudAlert if impossible travel detected, None otherwise
        """
        if self._redis_client is None:
            return None

        try:
            sender_iban = tx_data.get("sender_iban", "")
            sender_city = tx_data.get("sender_city") or ""

            # Get coordinates for the city
            coords = get_city_coordinates(sender_city)
            if coords is None:
                # Unknown city, cannot check travel
                logger.debug(f"Unknown city: {sender_city}")
                return None

            latitude, longitude = coords

            try:
                timestamp = _transaction_time(tx_data.get("timestamp"))
            except ValueError:
                # Any other time could raise a false alert or hide a real one. The
                # fraud model rejects this transaction too and counts the error.
                logger.warning(f"Travel not checked, bad time: {tx_data.get('timestamp')!r}")
                return None

            # Check for impossible travel
            is_impossible, details = self._redis_client.check_impossible_travel(
                iban=sender_iban,
                new_city=sender_city,
                new_latitude=latitude,
                new_longitude=longitude,
                new_timestamp=timestamp,
                min_distance_km=self.settings.fraud.min_travel_distance_km,
                max_speed_kmh=self.settings.fraud.max_travel_speed_kmh,
            )

            # Update location for future checks; a failure must not drop the alert.
            try:
                self._redis_client.update_user_location(
                    iban=sender_iban,
                    city=sender_city,
                    latitude=latitude,
                    longitude=longitude,
                    timestamp=timestamp,
                    transaction_id=tx_data.get("transaction_id"),
                )
            except Exception as e:
                logger.error(f"Location not saved: {e}")
                self.stats.errors += 1

            if is_impossible and details:
                self.stats.impossible_travel += 1

                return FraudAlert(
                    fraud_type=FraudType.IMPOSSIBLE_TRAVEL,
                    severity="high",
                    confidence=0.90,
                    **_transaction_fields(tx_data),
                    description=(
                        f"Impossible travel detected: {details['from_city']} → {details['to_city']} "
                        f"({details['distance_km']} km in {details['time_elapsed_minutes']} min = "
                        f"{details['required_speed_kmh']} km/h)"
                    ),
                    evidence=details,
                )

        except Exception as e:
            if isinstance(e, (RedisConnectionError, RedisTimeoutError)):
                self._unreachable.add("geo")
            logger.error(f"Geo analysis error: {e}")
            self.stats.errors += 1

        return None

    def _check_blacklist_keywords(self, tx_data: dict) -> FraudAlert | None:
        """
        ENGINE 3: Check for blacklisted keywords in transaction descriptions.

        Flags transactions with suspicious terms like:
        - Gambling: "bahis", "kumar", "casino"
        - Crypto: "bitcoin", "kripto", "usdt"
        - Anonymity: "offshore", "anonim", "gizli"

        Args:
            tx_data: Transaction data dictionary

        Returns:
            FraudAlert if blacklist hit detected, None otherwise
        """
        found_keywords = _find_keywords(tx_data.get("description") or "")

        if found_keywords:
            self.stats.blacklist_hits += 1

            # Determine severity based on keyword type
            critical_keywords = ["casino", "kumar", "offshore", "anonymous"]
            is_critical = any(kw in critical_keywords for kw in found_keywords)

            return FraudAlert(
                fraud_type=FraudType.BLACKLIST_KEYWORD,
                severity="critical" if is_critical else "medium",
                confidence=0.85,
                **_transaction_fields(tx_data),
                description=(
                    f"Suspicious keywords detected in description: {', '.join(found_keywords)}"
                ),
                evidence={
                    "keywords_found": found_keywords,
                    "original_description": tx_data.get("description", ""),
                },
            )

        return None

    def _check_ml_model(self, tx_data: dict) -> FraudAlert | None:
        """
        ENGINE 4: Fraud model (contract §4.4-4.5).

        Scores the transaction against the fs-1 account history *before* it and
        then records it (ADR 0003 §4). No model → no score and no alert. A
        duplicate transaction id is scored but raises no second alert.

        Args:
            tx_data: Transaction data dictionary

        Returns:
            FraudAlert if the model score is at or above its threshold, None otherwise
        """
        try:
            scored = self._scorer.score(tx_data, record=True)
        except FeatureInputError as e:
            logger.warning(f"Transaction {tx_data.get('transaction_id')} not scored: {e}")
            self.stats.errors += 1
            return None
        except Exception:
            # A model failure must not drop the alerts the other engines already raised.
            logger.exception(f"Fraud model failed for {tx_data.get('transaction_id')}")
            self.stats.errors += 1
            return None

        if scored is None or scored.duplicate or not scored.result.is_fraud:
            return None

        self.stats.ml_model_hits += 1
        result = scored.result
        evidence = model_evidence(scored)
        return FraudAlert(
            fraud_type=FraudType.ML_MODEL,
            severity=model_severity(result.score).value,
            confidence=result.score,
            **_transaction_fields(tx_data),
            description=f"Fraud model flagged the transaction (score: {result.score:.2f})",
            evidence=evidence.model_dump(mode="json"),
            related_transactions=[scored.transaction_id],
            detector_version=result.model_version,
            evidence_records=[evidence],
        )
