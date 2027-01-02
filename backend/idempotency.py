# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""
Middleware d'idempotence des créations de backup — audit du 12/12/2026, p.10
(décision SAVE : reprise automatique des créations encodées dans la file du Hub).

Le Hub rejoue les créations échouées avec l'en-tête `Idempotency-Key`
(`backup-<id>`). Ce middleware mémorise, par chemin et par clé, la réponse 2xx
d'origine et la rejoue telle quelle : une même clé produit la même archive,
jamais une seconde création. Les requêtes sans clé (applications tierces,
clients historiques) restent transparentes.

- Les requêtes concurrentes de même clé sont sérialisées par un verrou dédié
  (revue du 12/12, mineur n°7) : une seule exécution côté serveur.
- Le store est borné (évincement FIFO au-delà du plafond) ; les entrées sont
  minuscules et la redondance n'est pas un but (conception chantier 2, §5.3).
"""
import asyncio
from typing import Optional


class IdempotencyMiddleware:
    """Rejoue la réponse mémorisée pour une même `Idempotency-Key` (2xx only)."""

    MAX_STORE_ENTRIES = 500
    MAX_LOCKS = 1000

    def __init__(self, app, store: Optional[dict] = None):
        self.app = app
        # (chemin, clé) -> (status, corps, en-têtes de réponse d'origine)
        self._store = store if store is not None else {}
        # Verrous par clé : sérialise les requêtes concurrentes identiques.
        self._locks: dict = {}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        key = headers.get("idempotency-key")
        if not key:
            await self.app(scope, receive, send)
            return

        cache_key = (scope["path"], key)
        cached = self._store.get(cache_key)
        if cached is not None:
            await self._replay(send, cached)
            return

        if len(self._locks) > self.MAX_LOCKS:
            # Ne garder que les verrous effectivement détenus.
            self._locks = {k: v for k, v in self._locks.items() if v.locked()}
        lock = self._locks.setdefault(cache_key, asyncio.Lock())
        async with lock:
            cached = self._store.get(cache_key)
            if cached is not None:
                await self._replay(send, cached)
                return

            status_holder: dict = {}
            body_parts: list = []

            async def send_wrapper(message):
                if message["type"] == "http.response.start":
                    status_holder["status"] = message["status"]
                    status_holder["headers"] = list(message.get("headers", []))
                elif message["type"] == "http.response.body":
                    body_parts.append(message.get("body", b""))
                await send(message)

            await self.app(scope, receive, send_wrapper)

            status = status_holder.get("status")
            if status is not None and 200 <= status < 300:
                if len(self._store) >= self.MAX_STORE_ENTRIES:
                    for old_key in list(self._store)[: self.MAX_STORE_ENTRIES // 10]:
                        del self._store[old_key]
                self._store[cache_key] = (
                    status, b"".join(body_parts), status_holder["headers"]
                )

    @staticmethod
    async def _replay(send, cached: tuple) -> None:
        status, body, resp_headers = cached
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": list(resp_headers),
        })
        await send({"type": "http.response.body", "body": body})
