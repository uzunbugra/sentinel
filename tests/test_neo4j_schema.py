"""The schema file of compose creates what the detector creates."""

from __future__ import annotations

from pathlib import Path

from sentinelflow.processor.graph_engine.cypher import CONSTRAINT_STATEMENTS, INDEX_STATEMENTS

SCHEMA = Path(__file__).parent.parent / "scripts" / "init_neo4j_schema.cypher"


def _statements(text: str) -> list[str]:
    code = " ".join(line for line in text.splitlines() if not line.strip().startswith("//"))
    return [" ".join(part.split()) for part in code.split(";") if part.strip()]


def test_the_schema_file_matches_the_engine() -> None:
    in_file = _statements(SCHEMA.read_text(encoding="utf-8"))
    created = [statement for statement in in_file if statement.startswith("CREATE")]
    engine = [" ".join(s.split()) for s in (*CONSTRAINT_STATEMENTS, *INDEX_STATEMENTS)]
    assert created == engine
    assert all(s.startswith("DROP") for s in in_file if s not in created)
