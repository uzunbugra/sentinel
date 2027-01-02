# =============================================================================
# SentinelFlow - Detector Runtime Loop
# =============================================================================
"""Kafka consumption loops, transaction processing and the live dashboard."""

from __future__ import annotations

import hashlib
import json
import signal
import time
from datetime import datetime, timezone
from typing import Any

from confluent_kafka import KafkaError, Message
from loguru import logger
from rich.live import Live
from rich.panel import Panel
from rich.table import Table

from sentinelflow.contracts.transaction import MAX_ID_LENGTH

from .checks import DetectionChecksMixin
from .publishing import AlertPublishingMixin
from .types import FraudAlert


def _with_defaults(tx_data: dict, msg: Message) -> dict:
    """Fill the fields that the Kafka contract leaves optional (``TransactionKafkaMessage``).

    From the message and not at random: Kafka can deliver it again, and then it must
    be the same transaction. Without an id of its own each one would be taken for the
    one before, and no alert of the same type would be stored after the first.
    """
    tx_data = dict(tx_data)
    if not tx_data.get("transaction_id") or not tx_data.get("timestamp"):
        kind, milliseconds = msg.timestamp()
        known = kind != 0  # TIMESTAMP_NOT_AVAILABLE
        when = datetime.fromtimestamp(milliseconds / 1000 if known else time.time(), timezone.utc)
        tx_data["timestamp"] = tx_data.get("timestamp") or when.isoformat()
        # The time too: in a topic that was created again the offsets start again.
        place = f"{msg.topic()}-{msg.partition()}-{msg.offset()}-{milliseconds}"
        tx_data["transaction_id"] = tx_data.get("transaction_id") or place
    tx_data["currency"] = tx_data.get("currency") or "TRY"

    # Cut to the column, two ids with the same beginning would be one transaction.
    tid = str(tx_data["transaction_id"])
    if len(tid) > MAX_ID_LENGTH:
        digest = hashlib.sha256(tid.encode()).hexdigest()[:16]
        tid = f"{tid[: MAX_ID_LENGTH - 17]}-{digest}"
    tx_data["transaction_id"] = tid
    return tx_data


class RuntimeMixin(AlertPublishingMixin, DetectionChecksMixin):
    """Main processing loop and real-time statistics dashboard."""

    def _process_transaction(self, tx_data: dict) -> None:
        """
        Process a single transaction through all fraud detection engines.

        This is the core processing logic that:
        1. Runs graph analysis (Neo4j) for circular rings
        2. Runs geo analysis (Redis) for impossible travel
        3. Runs NLP analysis for blacklisted keywords
        4. Scores it with the fraud model (and records the account history)
        5. Publishes any detected fraud as alerts

        Args:
            tx_data: Transaction data dictionary
        """
        self.stats.transactions_processed += 1
        # PostgreSQL cannot store NUL; without it the alert and the history can be saved.
        tx_data = {
            k: v.replace("\x00", "") if isinstance(v, str) else v for k, v in tx_data.items()
        }
        alerts: list[FraudAlert] = []

        # =====================================================================
        # ENGINE 1: Graph Analysis (Neo4j) - Circular Rings
        # =====================================================================
        ring_alert = self._check_circular_ring(tx_data)
        if ring_alert:
            alerts.append(ring_alert)

        # =====================================================================
        # ENGINE 2: Geo Analysis (Redis) - Impossible Travel
        # =====================================================================
        travel_alert = self._check_impossible_travel(tx_data)
        if travel_alert:
            alerts.append(travel_alert)

        # =====================================================================
        # ENGINE 3: NLP Analysis - Blacklist Keywords
        # =====================================================================
        blacklist_alert = self._check_blacklist_keywords(tx_data)
        if blacklist_alert:
            alerts.append(blacklist_alert)

        # =====================================================================
        # ENGINE 4: Fraud model (LightGBM artifact, fs-1 features)
        # =====================================================================
        ml_alert = self._check_ml_model(tx_data)
        if ml_alert:
            alerts.append(ml_alert)

        # =====================================================================
        # Publish all detected fraud alerts
        # =====================================================================
        for alert in alerts:
            self.stats.fraud_detected += 1
            self._publish_alert(alert)
            self._print_alert(alert)

    def _create_stats_table(self) -> Table:
        """Create a rich table with detector statistics."""
        table = Table(title="[*] SentinelFlow Fraud Detector", expand=True)

        table.add_column("Metric", style="cyan", no_wrap=True)
        table.add_column("Value", style="green", justify="right")

        table.add_row("[>] Transactions Processed", f"{self.stats.transactions_processed:,}")
        table.add_row("[!] Fraud Detected", f"[red]{self.stats.fraud_detected:,}[/red]")
        table.add_row("   +-- Circular Rings", f"{self.stats.circular_rings:,}")
        table.add_row("   +-- Impossible Travel", f"{self.stats.impossible_travel:,}")
        table.add_row("   +-- Blacklist Hits", f"{self.stats.blacklist_hits:,}")
        table.add_row(
            "   +-- Fraud Model",
            f"[bright_magenta]{self.stats.ml_model_hits:,}[/bright_magenta]",
        )
        table.add_row("[x] Errors", f"{self.stats.errors:,}")
        table.add_row("[T] Uptime", f"{self.stats.uptime_seconds:.0f}s")
        meta = self._scorer.service.metadata
        model = (
            meta.model_version if meta else f"[yellow]{self._scorer.service.status.value}[/yellow]"
        )
        table.add_row("[ML] Model", model)
        table.add_row("[ML] History", f"{self._scorer.history.recorded:,} recorded")

        # PostgreSQL status
        pg_status = (
            "[green]connected[/green]" if self._alert_writer else "[yellow]disabled[/yellow]"
        )
        table.add_row("[DB] PostgreSQL", pg_status)

        fraud_rate = self.stats.fraud_rate * 100
        rate_color = "green" if fraud_rate < 5 else "yellow" if fraud_rate < 10 else "red"
        table.add_row("[~] Fraud Rate", f"[{rate_color}]{fraud_rate:.2f}%[/{rate_color}]")

        return table

    def start(self, show_dashboard: bool = True, metrics_port: int = 0) -> None:
        """
        Start the fraud detector service.

        This runs the main processing loop that:
        1. Consumes transactions from Kafka
        2. Runs fraud detection
        3. Publishes alerts

        Args:
            show_dashboard: Whether to show real-time stats dashboard
            metrics_port: Port for Prometheus metrics (0 = off)
        """
        self._running = True

        # Handle graceful shutdown
        def signal_handler(sig: int, frame: Any) -> None:
            logger.info("Shutdown signal received...")
            self._running = False

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        # Initialize connections
        self.console.print(
            Panel.fit(
                "[bold blue]SentinelFlow[/bold blue]\n"
                "[dim]Real-Time Fraud Detection System[/dim]\n"
                "[yellow]Fraud Detector Service[/yellow]",
                border_style="blue",
            )
        )

        if metrics_port:
            self.metrics.serve(metrics_port)
            logger.info(f"Prometheus metrics on port {metrics_port}")

        logger.info("Initializing connections...")
        self._init_kafka_consumer()
        self._init_kafka_producer()
        self._init_graph_engine()
        self._init_redis_client()
        self._init_alert_writer()
        self._init_history()
        self._init_fraud_model()

        logger.info("Fraud Detector Service started!")
        logger.info(f"Consuming from: {self.topic_in}")
        logger.info(f"Publishing alerts to: {self.topic_out}")

        # Main processing loop
        try:
            if show_dashboard:
                self._run_with_dashboard()
            else:
                self._run_without_dashboard()
        except Exception as e:
            logger.exception(f"Fatal error in detector: {e}")
        finally:
            self._close_connections()
            self.console.print("\n[green][+] Detector service stopped gracefully[/green]")

    def _handle_next_message(self) -> None:
        """Wait briefly for one Kafka message and process it."""
        msg = self._consumer.poll(timeout=0.1)
        if msg is None:
            return
        if msg.error():
            if msg.error().code() != KafkaError._PARTITION_EOF:
                logger.error(f"Kafka error: {msg.error()}")
                self.stats.errors += 1
            return
        try:
            tx_data = _with_defaults(json.loads(msg.value().decode("utf-8")), msg)
            with self.metrics.processing_seconds.time():
                self._process_transaction(tx_data)
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON: {e}")
            self.stats.errors += 1
        except Exception as e:
            logger.error(f"Processing error: {e}")
            self.stats.errors += 1

    def _run_with_dashboard(self) -> None:
        """Run with real-time stats dashboard."""
        with Live(console=self.console, refresh_per_second=1) as live:
            while self._running:
                live.update(self._create_stats_table())
                self._handle_next_message()

    def _run_without_dashboard(self) -> None:
        """Run without dashboard (log-based output)."""
        last_log_time, logged = time.time(), 0
        while self._running:
            self._handle_next_message()
            processed = self.stats.transactions_processed
            if processed != logged and time.time() - last_log_time > 10:
                logger.info(
                    f"Stats: {processed} processed, {self.stats.fraud_detected} fraud detected"
                )
                last_log_time, logged = time.time(), processed
