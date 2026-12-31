"""
Check the acceptance gates that are hard to try by hand (SF-610).

Usage, against the running demo stack (docs/SPRINT6_DEMO.md):
    python scripts/acceptance_check.py --base https://<address> [--people 15]

CHECK_USERNAME (default: viewer) and CHECK_PASSWORD are an existing account.
The last check uses up the login limit of this address: nobody on the same
network can sign in for a minute afterwards.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

import httpx
import websockets

# Longer than the 10 s the server waits for the token.
SILENCE_SECONDS = 15
# Close codes of /ws/alerts (docs/api.md).
NO_TOKEN_IN_TIME = 4408
INVALID_TOKEN = 4401


async def closed_endpoints(client: httpx.AsyncClient) -> str | None:
    """Metrics, API docs and registration are not served on this address."""
    for path, expected in {"/metrics": 404, "/docs": 404, "/openapi.json": 404}.items():
        got = (await client.get(path)).status_code
        if got != expected:
            return f"GET {path}: {got}, expected {expected}"
    got = (await client.post("/api/v1/auth/register", json={})).status_code
    return None if got == 403 else f"register: {got}, expected 403"


async def _stream(base: str, first_message: dict | None, expected_code: int) -> str | None:
    url = base.replace("http", "ws", 1) + "/ws/alerts"
    async with websockets.connect(url) as ws:
        if first_message is not None:
            await ws.send(json.dumps(first_message))
        try:
            message = await asyncio.wait_for(ws.recv(), SILENCE_SECONDS)
        except websockets.ConnectionClosed:
            if ws.close_code == expected_code:
                return None
            return f"the server closed with {ws.close_code}, expected {expected_code}"
        except asyncio.TimeoutError:
            return "the server kept the connection open"
        return f"the server sent: {str(message)[:80]}"


async def stream_needs_a_login(client: httpx.AsyncClient) -> str | None:
    """The live stream sends nothing without a valid token and says why it closes."""
    base = str(client.base_url).rstrip("/")
    without, invalid = await asyncio.gather(
        _stream(base, None, NO_TOKEN_IN_TIME),
        _stream(base, {"type": "auth", "token": "invalid"}, INVALID_TOKEN),
    )
    if without:
        return f"without a token {without}"
    return f"with an invalid token {invalid}" if invalid else None


async def _login(client: httpx.AsyncClient, username: str, password: str) -> httpx.Response:
    body = {"username": username, "password": password}
    return await client.post("/api/v1/auth/login", json=body)


async def people_sign_in_together(
    client: httpx.AsyncClient, username: str, password: str, people: int
) -> str | None:
    """Everybody in the room signs in at the same moment."""
    answers = await asyncio.gather(*[_login(client, username, password) for _ in range(people)])
    codes = [answer.status_code for answer in answers]
    if set(codes) == {200}:
        return None
    if set(codes) == {200, 429}:
        return (
            f"{codes.count(429)} of {people} got 429; "
            f"raise SENTINELFLOW_RATE_LIMIT_LOGIN_FAILURES above {people}"
        )
    return f"answers: {sorted(set(codes))}, expected 200"


async def wrong_passwords_are_limited(client: httpx.AsyncClient, attempts: int) -> str | None:
    """Wrong passwords end in 429 with Retry-After."""
    for _ in range(attempts):
        answer = await _login(client, "acceptance-check", "not-the-password")
        if answer.status_code == 429:
            return None if answer.headers.get("retry-after") else "429 without Retry-After"
        if answer.status_code != 401:
            return f"answer {answer.status_code}, expected 401 or 429"
    return f"no 429 after {attempts} wrong passwords"


async def run(base: str, username: str, password: str, people: int, attempts: int) -> bool:
    async with httpx.AsyncClient(base_url=base, timeout=30) as client:
        checks = {
            "closed endpoints": closed_endpoints(client),
            "live stream needs a login": stream_needs_a_login(client),
            f"{people} people sign in together": people_sign_in_together(
                client, username, password, people
            ),
            "wrong passwords are limited": wrong_passwords_are_limited(client, attempts),
        }
        passed = True
        for name, check in checks.items():
            try:
                problem = await check
            except (httpx.HTTPError, OSError, websockets.WebSocketException) as e:
                problem = f"{type(e).__name__}: {e}"
            passed &= problem is None
            print(f"[{'FAIL' if problem else ' OK '}] {name}{f': {problem}' if problem else ''}")
        return passed


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the Sprint 6 acceptance gates.")
    parser.add_argument("--base", required=True, help="address of the demo, without a path")
    parser.add_argument("--people", type=int, default=15, help="simultaneous logins (default: 15)")
    parser.add_argument(
        "--attempts", type=int, default=100, help="wrong passwords to try at most (default: 100)"
    )
    args = parser.parse_args()
    password = os.environ.get("CHECK_PASSWORD")
    if not password:
        parser.error("set CHECK_PASSWORD")
    username = os.environ.get("CHECK_USERNAME") or "viewer"
    passed = asyncio.run(run(args.base.rstrip("/"), username, password, args.people, args.attempts))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
