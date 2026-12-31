"""The live stream gate of scripts/acceptance_check.py against a server that misbehaves."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import httpx
import pytest
import websockets

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "acceptance_check.py"
spec = importlib.util.spec_from_file_location("acceptance_check", SCRIPT)
acceptance_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acceptance_check)


def _check(without: int | str, invalid: int | str, monkeypatch) -> str | None:
    """Each answer is a close code, or a message sent before closing correctly."""
    monkeypatch.setattr(acceptance_check, "SILENCE_SECONDS", 2)

    async def serve(ws) -> None:
        try:
            json.loads(await asyncio.wait_for(ws.recv(), 0.2))
            answer = invalid
        except asyncio.TimeoutError:
            answer = without
        if isinstance(answer, str):
            await ws.send(answer)
        else:
            await ws.close(answer)

    async def run() -> str | None:
        async with websockets.serve(serve, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
                return await acceptance_check.stream_needs_a_login(client)

    return asyncio.run(run())


def test_the_two_expected_close_codes_pass(monkeypatch) -> None:
    assert _check(4408, 4401, monkeypatch) is None


@pytest.mark.parametrize(
    ("without", "invalid", "problem"),
    [
        (1011, 4401, "without a token the server closed with 1011, expected 4408"),
        (4408, 1011, "with an invalid token the server closed with 1011, expected 4401"),
        (4401, 4401, "without a token the server closed with 4401, expected 4408"),
        (4408, "alert", "with an invalid token the server sent: alert"),
    ],
)
def test_any_other_ending_fails(without, invalid, problem, monkeypatch) -> None:
    assert _check(without, invalid, monkeypatch) == problem
