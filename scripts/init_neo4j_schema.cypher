// =============================================================================
// Neo4j Schema Initialization - SentinelFlow
// =============================================================================
// Docker Compose runs this via neo4j-init after Neo4j is healthy (safe to rerun).
// Manual rerun: docker compose run --rm neo4j-init
//
// The detector creates the same schema when it starts
// (src/sentinelflow/processor/graph_engine/cypher.py); a test compares the two.
//
// Model: (:User {iban, name, city})-[:SENT {transaction_id, amount, currency, timestamp}]->(:User)

CREATE CONSTRAINT user_iban_unique IF NOT EXISTS
FOR (u:User) REQUIRE u.iban IS UNIQUE;

CREATE INDEX user_name_index IF NOT EXISTS
FOR (u:User) ON (u.name);

CREATE INDEX user_city_index IF NOT EXISTS
FOR (u:User) ON (u.city);

CREATE INDEX sent_timestamp_index IF NOT EXISTS
FOR ()-[r:SENT]-() ON (r.timestamp);

// Until v2.5.0 this file made a schema for labels that nothing ever wrote.
DROP CONSTRAINT account_id_unique IF EXISTS;
DROP CONSTRAINT transaction_id_unique IF EXISTS;
DROP CONSTRAINT customer_id_unique IF EXISTS;
DROP INDEX account_iban_index IF EXISTS;
DROP INDEX transaction_timestamp_index IF EXISTS;
DROP INDEX transaction_amount_index IF EXISTS;
DROP INDEX customer_name_index IF EXISTS;
DROP INDEX transaction_fraud_index IF EXISTS;
