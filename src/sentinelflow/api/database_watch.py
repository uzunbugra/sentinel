"""Keep up with a database that comes late, goes away and comes back.

After a restart of the computer the API can be ready before PostgreSQL. It then
prepares the schema and loads the account history as soon as the database answers.
From then on ``/system/health`` tells whether it still does.
"""

from __future__ import annotations

import asyncio
import signal

from loguru import logger
from sqlalchemy import text

from sentinelflow.api.routes.transactions import _ingestion
from sentinelflow.api.state import state
from sentinelflow.repository.transaction_repository import persist_history

CHECK_SECONDS = 5.0
ANSWER_SECONDS = 10.0


def load_history() -> bool:
    return persist_history(state.scorer)


def _ping() -> bool:
    from sentinelflow.database.postgres import get_engine

    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception as e:
        if state.db_answers:
            logger.error(f"The database does not answer: {e}")
        return False


async def check_database() -> None:
    """One look at the database: see if it answers, and prepare it if that is still to do."""
    from sentinelflow.database.migrate import SchemaError

    ping = asyncio.ensure_future(asyncio.to_thread(_ping))
    done, _ = await asyncio.wait({ping}, timeout=ANSWER_SECONDS)
    if not done:  # a frozen server: nothing ends this wait, and a second ping would hang too
        logger.error(f"The database has not answered for {ANSWER_SECONDS:.0f} seconds")
        state.db_answers = False
    answers = await ping
    if answers and not state.db_answers:
        logger.info("The database answers again")
    state.db_answers = answers  # before the next log: a long outage is one line
    if state.db_initialized or not answers:
        return
    try:
        if not await asyncio.to_thread(state.init_database):
            return
    except SchemaError as e:
        # The same as at startup, where this error ends the API: it must not run on.
        logger.critical(f"The API stops: {e}")
        signal.raise_signal(signal.SIGTERM)
        return
    # Where transactions are ingested: none comes in while the history is replaced.
    loaded = await asyncio.get_running_loop().run_in_executor(_ingestion, load_history)
    state.db_initialized = loaded  # False: once more, from the start


async def watch_database() -> None:
    """Runs as long as the API."""
    while True:
        await asyncio.sleep(CHECK_SECONDS)
        try:
            await check_database()
        except Exception as e:
            logger.error(f"Database check failed: {e}")
