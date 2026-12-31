"""Admission control: never run more requests at once than there are database connections.

A request keeps its connection from its first query until it finishes, and needs a worker thread for each step.
Without a limit, a burst can fill the thread pool with requests waiting for a connection while the requests holding
the connections wait for a thread, and nothing moves until the pool timeout. Extra requests queue here instead.
"""

import asyncio

from starlette.types import ASGIApp, Receive, Scope, Send


class ConcurrencyLimit:
    def __init__(self, app: ASGIApp, limit: int, exempt: frozenset[str] = frozenset({"/health"})):
        self.app = app
        self.exempt = exempt
        self._slots = asyncio.Semaphore(limit)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in self.exempt:
            await self.app(scope, receive, send)
            return
        async with self._slots:
            await self.app(scope, receive, send)
