# =============================================================================
# SentinelFlow - Graph Engine Cypher Statements
# =============================================================================
"""
Cypher templates used by the GraphEngine.

Keeping the (often multi-line) queries in one place makes the engine methods
readable and the queries easy to review. Parameters are ALWAYS passed
separately to avoid Cypher injection; only structural values (hop counts)
are interpolated by the builder functions below.
"""

from __future__ import annotations

# -----------------------------------------------------------------------------
# Schema Setup
# -----------------------------------------------------------------------------

CONSTRAINT_STATEMENTS = [
    # Unique IBAN constraint
    """
    CREATE CONSTRAINT user_iban_unique IF NOT EXISTS
    FOR (u:User) REQUIRE u.iban IS UNIQUE
    """,
]

INDEX_STATEMENTS = [
    # Index on User name for search
    """
    CREATE INDEX user_name_index IF NOT EXISTS
    FOR (u:User) ON (u.name)
    """,
    # Index on User city
    """
    CREATE INDEX user_city_index IF NOT EXISTS
    FOR (u:User) ON (u.city)
    """,
    # The graph page asks for the last 24 hours; without this every payment is read
    """
    CREATE INDEX sent_timestamp_index IF NOT EXISTS
    FOR ()-[r:SENT]-() ON (r.timestamp)
    """,
]

# -----------------------------------------------------------------------------
# Transaction Ingestion
# -----------------------------------------------------------------------------

ADD_TRANSACTION_QUERY = """
// MERGE sender node
MERGE (sender:User {iban: $sender_iban})
ON CREATE SET
    sender.name = COALESCE($sender_name, 'Unknown'),
    sender.city = COALESCE($sender_city, 'Unknown'),
    sender.created_at = datetime()
ON MATCH SET
    sender.name = COALESCE($sender_name, sender.name),
    sender.city = COALESCE($sender_city, sender.city)

// MERGE receiver node
MERGE (receiver:User {iban: $receiver_iban})
ON CREATE SET
    receiver.name = COALESCE($receiver_name, 'Unknown'),
    receiver.city = COALESCE($receiver_city, 'Unknown'),
    receiver.created_at = datetime()
ON MATCH SET
    receiver.name = COALESCE($receiver_name, receiver.name),
    receiver.city = COALESCE($receiver_city, receiver.city)

// Kafka can deliver a transaction twice: MERGE stores it once
MERGE (sender)-[r:SENT {transaction_id: $transaction_id}]->(receiver)
ON CREATE SET
    r.amount = $amount,
    r.currency = $currency,
    r.timestamp = datetime($timestamp),
    r.description = $description,
    r.fraud_type = $fraud_type,
    r.ring_id = $ring_id,
    r.created_at = datetime()

RETURN elementId(r) as relationship_id
"""

ADD_TRANSACTIONS_BATCH_QUERY = """
UNWIND $transactions AS tx

MERGE (sender:User {iban: tx.sender_iban})
ON CREATE SET
    sender.name = COALESCE(tx.sender_name, 'Unknown'),
    sender.city = COALESCE(tx.sender_city, 'Unknown')

MERGE (receiver:User {iban: tx.receiver_iban})
ON CREATE SET
    receiver.name = COALESCE(tx.receiver_name, 'Unknown'),
    receiver.city = COALESCE(tx.receiver_city, 'Unknown')

MERGE (sender)-[r:SENT {transaction_id: tx.transaction_id}]->(receiver)
ON CREATE SET
    r.amount = tx.amount,
    r.currency = tx.currency,
    r.timestamp = datetime(tx.timestamp),
    r.description = tx.description,
    r.fraud_type = tx.fraud_type,
    r.ring_id = tx.ring_id

RETURN count(*) AS created
"""

# -----------------------------------------------------------------------------
# Fraud Ring Detection
# -----------------------------------------------------------------------------


# [weight, [[amount, currency], ...], [time, ...]] of the payments ``rels``. Amounts are added as shares
# of the limit of their currency. Lists are compared from their first item, so max() keeps
# the payments with the largest weight.
_AMOUNTS = """[
        REDUCE(weight = 0.0, r IN rels |
            weight + r.amount / coalesce($limits[coalesce(r.currency, 'TRY')], $other_limit)),
        [r IN rels | [r.amount, coalesce(r.currency, 'TRY')]],
        [r IN rels | r.timestamp]
    ]"""


def _distinct(nodes: str) -> str:
    """No account twice: A → B → A → B → A is two people paying each other, not a ring."""
    return f"ALL(n IN {nodes} WHERE SINGLE(m IN {nodes} WHERE m = n))"


def fraud_rings_query(min_hops: int, max_hops: int) -> str:
    """Rings that start at an account, with ``$transaction_id`` only those that start with it."""
    return f"""
    MATCH (start:User {{iban: $start_iban}})-[first:SENT]->(second:User)
    WHERE ($transaction_id IS NULL OR first.transaction_id = $transaction_id)
      AND first.timestamp > datetime() - duration({{hours: $time_window_hours}})

    // The way back to the start
    MATCH rest = (second)-[others:SENT*{min_hops - 1}..{max_hops - 1}]->(start)
    WHERE ALL(r IN others WHERE
        r.timestamp > datetime() - duration({{hours: $time_window_hours}})
    )
      AND {_distinct("nodes(rest)")}

    // Repeated payments between the same accounts are one ring: the largest one
    WITH [start.iban] + [n IN nodes(rest) | n.iban] AS ibans, [first] + others AS rels
    WITH ibans, max({_AMOUNTS}) AS largest
    RETURN ibans, largest[0] AS weight, largest[1] AS amounts, largest[2] AS times,
           size(ibans) - 1 AS ring_size
    ORDER BY weight DESC
    LIMIT 100
    """


def all_rings_query(min_hops: int, max_hops: int) -> str:
    """Full-graph ring scan of the last ``$time_window_hours``."""
    return f"""
    MATCH path = (a:User)-[rels:SENT*{min_hops}..{max_hops}]->(a)
    WHERE ALL(r IN rels WHERE
        r.timestamp > datetime() - duration({{hours: $time_window_hours}})
    )
    // A cycle is found once per member it starts from; keep only the copy
    // that starts at the smallest IBAN, so each ring is listed once.
      AND ALL(n IN nodes(path) WHERE a.iban <= n.iban)
      AND {_distinct("nodes(path)[1..]")}

    // Repeated payments between the same accounts are one ring: the largest one
    WITH [n IN nodes(path) | n.iban] AS ibans, max({_AMOUNTS}) AS largest
    WHERE largest[0] >= $min_weight
    RETURN ibans, largest[0] AS weight, largest[1] AS amounts, largest[2] AS times,
           size(ibans) - 1 AS ring_size
    ORDER BY weight DESC
    LIMIT $limit
    """


# -----------------------------------------------------------------------------
# Utility Queries
# -----------------------------------------------------------------------------

USER_TRANSACTIONS_QUERY = """
MATCH (u:User {iban: $iban})-[s:SENT]->(other:User)
RETURN
    u.iban AS sender_iban,
    u.name AS sender_name,
    other.iban AS receiver_iban,
    other.name AS receiver_name,
    s.amount AS amount,
    s.timestamp AS timestamp,
    s.transaction_id AS transaction_id
ORDER BY s.timestamp DESC
LIMIT $limit

UNION

MATCH (other:User)-[s:SENT]->(u:User {iban: $iban})
RETURN
    other.iban AS sender_iban,
    other.name AS sender_name,
    u.iban AS receiver_iban,
    u.name AS receiver_name,
    s.amount AS amount,
    s.timestamp AS timestamp,
    s.transaction_id AS transaction_id
ORDER BY s.timestamp DESC
LIMIT $limit
"""

GRAPH_STATS_QUERY = """
MATCH (u:User)
WITH count(u) AS user_count
MATCH ()-[s:SENT]->()
RETURN
    user_count,
    count(s) AS transaction_count,
    sum(s.amount) AS total_volume
"""

CLEAR_ALL_QUERY = "MATCH (n) DETACH DELETE n"
