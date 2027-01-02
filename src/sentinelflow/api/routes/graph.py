# =============================================================================
# SentinelFlow - Graph API Routes (Neo4j Integration)
# =============================================================================
"""
Graph visualization and fraud ring detection API endpoints.

Endpoints:
- GET /api/v1/graph/data - Get the transaction network
- GET /api/v1/graph/rings - Get detected fraud rings
- GET /api/v1/graph/account/{iban} - Get account transaction network

Without Neo4j they answer 503. The handlers are plain ``def``: the Neo4j driver
blocks, so they run in the thread pool and a slow query does not stop the API.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query
from loguru import logger
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinelflow.api.deps import get_db_session
from sentinelflow.auth.dependencies import require_viewer
from sentinelflow.contracts import User
from sentinelflow.database.models import AlertModel
from sentinelflow.processor.graph_engine import is_query_timeout

router = APIRouter(prefix="/graph", tags=["Graph"])

T = TypeVar("T")


# =============================================================================
# Schemas
# =============================================================================


class GraphNode(BaseModel):
    """Node in the transaction graph."""

    id: str
    label: str
    group: int = Field(default=0, description="0=receiver, 1=has an open alert, 2=sender")
    amount_total: float = Field(
        default=0.0,
        description="Sum of the amounts sent, whatever their currency; "
        "use amounts_by_currency to show money",
    )
    amounts_by_currency: dict[str, float] = Field(
        default_factory=dict, description="Amounts sent per currency (ISO 4217)"
    )
    tx_count: int = 0
    city: str | None = None
    is_fraud: bool = Field(default=False, description="Has an alert that was not dismissed")


class GraphEdge(BaseModel):
    """Edge (transaction) in the graph."""

    source: str
    target: str
    amount: float
    currency: str = "TRY"
    timestamp: str
    color: str | None = None
    is_fraud: bool = Field(default=False, description="Has an alert that was not dismissed")


class GraphData(BaseModel):
    """Complete graph data for visualization."""

    nodes: list[GraphNode]
    links: list[GraphEdge]
    metadata: dict[str, Any] = Field(default_factory=dict)


class FraudRing(BaseModel):
    """Detected fraud ring."""

    ring_id: str
    accounts: list[str]
    total_amount: float = Field(
        description="Sum of the payments, whatever their currency; "
        "use amounts_by_currency to show money"
    )
    amounts_by_currency: dict[str, float] = Field(
        default_factory=dict, description="Payments per currency (ISO 4217)"
    )
    transaction_count: int
    detected_at: str
    severity: str = "high"


# =============================================================================
# Neo4j Connection (lazy loaded)
# =============================================================================


_graph_engine = None


def get_graph_engine():
    """Get or create graph engine connection."""
    global _graph_engine

    if _graph_engine is None:
        from sentinelflow.processor.graph_engine import GraphEngine

        _graph_engine = GraphEngine()
        logger.info("GraphEngine connected for API")

    return _graph_engine


def _ask_graph(ask: Callable[[Any], T]) -> T:
    """Run ``ask`` with the graph engine; a failure is a 503 or 504, never invented data."""
    try:
        return ask(get_graph_engine())
    except Exception as e:
        logger.error(f"Graph database request failed: {e}")
        if is_query_timeout(e):
            raise HTTPException(status_code=504, detail="Graph query took too long") from e
        raise HTTPException(status_code=503, detail="Graph database not available") from e


# Filled with an extra condition or with nothing.
_PAYMENTS_QUERY = """
    MATCH (s:User)-[t:SENT]->(r:User)
    WHERE t.timestamp > datetime($since) %s
    RETURN s.iban AS sender, r.iban AS receiver,
           s.name AS sender_name, r.name AS receiver_name,
           s.city AS sender_city, r.city AS receiver_city,
           t.amount AS amount, coalesce(t.currency, 'TRY') AS currency,
           t.timestamp AS timestamp,
           t.transaction_id AS transaction_id
    ORDER BY t.timestamp DESC
    LIMIT $limit
"""
_LATEST_PAYMENTS = _PAYMENTS_QUERY % ""
_PAYMENTS_AMONG = _PAYMENTS_QUERY % "AND s.iban IN $accounts AND r.iban IN $accounts"


def _payments_to_draw(session: Session, since: datetime, limit: int) -> list[dict[str, Any]]:
    """Payments among the accounts of new alerts, at most half of ``limit``, then the latest."""

    def ask(query: str, **params: Any) -> list[dict[str, Any]]:
        params["since"] = since.isoformat()
        return _ask_graph(lambda engine: engine.query(query, params))

    latest = ask(_LATEST_PAYMENTS, limit=limit)
    accounts = _alerted_accounts(session, since, count=limit // 4)
    records = ask(_PAYMENTS_AMONG, accounts=accounts, limit=limit // 2) if accounts else []
    drawn = {record["transaction_id"] for record in records}
    records += [record for record in latest if record["transaction_id"] not in drawn]
    return records[:limit]


def _add_sent(node: GraphNode, record: dict[str, Any]) -> None:
    """Count a payment of this account; currencies are never added together."""
    amount, currency = record["amount"], record["currency"]
    node.tx_count += 1
    node.amount_total += amount
    node.amounts_by_currency[currency] = node.amounts_by_currency.get(currency, 0.0) + amount


def _open_alerts(session: Session, transaction_ids: list[str]) -> list[AlertModel]:
    """The alerts of these transactions that nobody dismissed."""
    query = select(AlertModel).where(
        AlertModel.transaction_id.in_(transaction_ids), AlertModel.is_dismissed.is_(False)
    )
    return list(session.scalars(query))


def _alerted_accounts(session: Session, since: datetime, count: int) -> list[str]:
    """The accounts of the newest alerts that nobody dismissed, whole money rings included."""
    query = (
        select(AlertModel)
        .where(AlertModel.detected_at >= since, AlertModel.is_dismissed.is_(False))
        .order_by(AlertModel.detected_at.desc())
        .limit(count)
    )
    alerts = list(session.scalars(query))
    return sorted(
        {iban for alert in alerts for iban in (alert.sender_iban, alert.receiver_iban)}
        | _ring_accounts(alerts)
    )


def _ring_accounts(alerts: list[AlertModel]) -> set[str]:
    return {
        iban
        for alert in alerts
        for item in alert.evidence or []
        for iban in (item.get("details") or {}).get("ring_path") or []
    }


def _mark_alerts(
    session: Session,
    records: list[dict[str, Any]],
    nodes: dict[str, GraphNode],
    edges: list[GraphEdge],
) -> None:
    """Mark what the detector found: payments with an alert, and both of their accounts.

    The alert of a money ring belongs to the payment that closed it, so its other
    accounts are marked too. ``edges`` are in the order of ``records``.
    """
    ids = [record["transaction_id"] for record in records if record.get("transaction_id")]
    alerts = _open_alerts(session, ids)
    alerted = {alert.transaction_id for alert in alerts}
    accounts = _ring_accounts(alerts)
    for record, edge in zip(records, edges):
        if record.get("transaction_id") in alerted:
            edge.is_fraud, edge.color = True, "#ef4444"
            accounts |= {edge.source, edge.target}
    for iban in accounts & nodes.keys():
        nodes[iban].is_fraud, nodes[iban].group = True, 1


# =============================================================================
# Endpoints
# =============================================================================


@router.get("/data", response_model=GraphData)
def get_graph_data(
    limit: int = Query(default=100, ge=1, le=1000),
    hours: int = Query(default=24, ge=1, le=168),
    include_fraud_only: bool = Query(default=False),
    _user: User = Depends(require_viewer),
    session: Session = Depends(get_db_session),
) -> GraphData:
    """
    Get transaction network graph data for visualization.

    Returns nodes (accounts) and links (transactions) for force-directed graph: the
    payments among the accounts of the newest alerts, at most half of ``limit``, and
    then the latest ones. Else a busy hour shows unrelated pairs and no whole ring.
    """
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    records = _payments_to_draw(session, since, limit)
    nodes_map: dict[str, GraphNode] = {}
    edges: list[GraphEdge] = []

    for record in records:
        sender_id = record["sender"]
        receiver_id = record["receiver"]

        if sender_id not in nodes_map:
            nodes_map[sender_id] = GraphNode(
                id=sender_id,
                label=record["sender_name"] or sender_id,
                group=2,
                city=record["sender_city"],
            )

        if receiver_id not in nodes_map:
            nodes_map[receiver_id] = GraphNode(
                id=receiver_id,
                label=record["receiver_name"] or receiver_id,
                group=0,
                city=record["receiver_city"],
            )

        _add_sent(nodes_map[sender_id], record)

        edges.append(
            GraphEdge(
                source=sender_id,
                target=receiver_id,
                amount=record["amount"],
                currency=record["currency"],
                timestamp=str(record["timestamp"]),
                color="#334155",
            )
        )

    _mark_alerts(session, records, nodes_map, edges)

    if include_fraud_only:
        fraud_nodes = {n.id for n in nodes_map.values() if n.is_fraud}
        edges = [e for e in edges if e.source in fraud_nodes and e.target in fraud_nodes]
        nodes_map = {k: v for k, v in nodes_map.items() if k in fraud_nodes}

    return GraphData(
        nodes=list(nodes_map.values()),
        links=edges,
        metadata={
            "total_nodes": len(nodes_map),
            "total_edges": len(edges),
            "fraud_nodes": sum(1 for n in nodes_map.values() if n.is_fraud),
            "time_range_hours": hours,
        },
    )


@router.get("/rings", response_model=list[FraudRing])
def get_fraud_rings(
    min_depth: int = Query(default=3, ge=2, le=10),
    max_depth: int = Query(default=5, ge=3, le=10),
    hours: int = Query(default=168, ge=1, le=8760),
    limit: int = Query(default=10, ge=1, le=50),
    _user: User = Depends(require_viewer),
) -> list[FraudRing]:
    """
    Get fraud rings (circular transaction patterns) of the last ``hours``.

    The defaults are those of the detector. 504 when the search takes too long.
    """
    rings = _ask_graph(
        lambda engine: engine.detect_all_rings(
            min_hops=min_depth, max_hops=max_depth, limit=limit, time_window_hours=hours
        )
    )

    return [
        FraudRing(
            ring_id=ring["ring_id"],
            accounts=ring["path"],
            total_amount=ring["total_amount"],
            amounts_by_currency=ring["amounts_by_currency"],
            transaction_count=ring["transaction_count"],
            detected_at=ring["detected_at"],
            severity=ring["severity"],
        )
        for ring in rings
    ]


@router.get("/account/{iban}")
def get_account_network(
    iban: str,
    depth: int = Query(default=2, ge=1, le=4),
    _user: User = Depends(require_viewer),
    session: Session = Depends(get_db_session),
) -> GraphData:
    """
    Get transaction network centered on a specific account.

    The accounts up to ``depth`` payments away and the payments among them: at most
    200, this account's own first and then the latest.
    """
    # SAFETY: `depth` FastAPI Query(ge=1, le=4) ile int olarak doğrulanmıştır.
    # Neo4j değişken desen derinliğini parametrize etmeyi desteklemediği için f-string gereklidir.
    query = f"""
    MATCH (start:User {{iban: $iban}})-[:SENT*0..{depth}]-(near:User)
    WITH start, collect(DISTINCT near) AS accounts
    UNWIND accounts AS s
    MATCH (s)-[t:SENT]->(r) WHERE r IN accounts
    RETURN s.iban AS sender, r.iban AS receiver,
           s.name AS sender_name, r.name AS receiver_name,
           t.amount AS amount, coalesce(t.currency, 'TRY') AS currency,
           t.timestamp AS timestamp,
           t.transaction_id AS transaction_id
    ORDER BY (s = start OR r = start) DESC, t.timestamp DESC
    LIMIT 200
    """

    records = _ask_graph(lambda engine: engine.query(query, {"iban": iban}))

    if not records:
        raise HTTPException(status_code=404, detail=f"Account {iban} not found")

    nodes_map: dict[str, GraphNode] = {}
    edges: list[GraphEdge] = []

    for record in records:
        sender_id = record["sender"]
        receiver_id = record["receiver"]

        is_center = record["sender"] == iban or record["receiver"] == iban

        if sender_id not in nodes_map:
            nodes_map[sender_id] = GraphNode(
                id=sender_id,
                label=record["sender_name"] or sender_id,
                group=2 if record["sender"] == iban else 0,
            )

        if receiver_id not in nodes_map:
            nodes_map[receiver_id] = GraphNode(
                id=receiver_id,
                label=record["receiver_name"] or receiver_id,
                group=2 if record["receiver"] == iban else 0,
            )

        _add_sent(nodes_map[sender_id], record)

        edges.append(
            GraphEdge(
                source=sender_id,
                target=receiver_id,
                amount=record["amount"],
                currency=record["currency"],
                timestamp=str(record["timestamp"]),
                color="#3b82f6" if is_center else "#334155",
            )
        )

    _mark_alerts(session, records, nodes_map, edges)

    return GraphData(
        nodes=list(nodes_map.values()),
        links=edges,
        metadata={
            "center_account": iban,
            "depth": depth,
        },
    )
