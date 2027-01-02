---
description: "Use when editing backend FastAPI, SQLAlchemy, JWT auth, route modules, or application configuration. Covers async patterns, role helpers, and backend layering."
name: "Backend Guidelines"
applyTo:
  - "backend/*.py"
  - "backend/routes/**/*.py"
---

# Backend Guidelines

- Keep backend flows async end-to-end: `async def`, `AsyncSession`, awaited Hub calls, and awaited database operations.
- Preserve the existing layering: the gabarit is a thin app, and the socle package (`hub_socle`) provides every cross-cutting layer.
  - app route handlers in the app's own backend/routes/ package, wired through `create_app(routers=[...])` in [backend/main.py](../../backend/main.py); the socle's core routes live in `hub_socle.routes`
  - auth and role helpers in `hub_socle.auth`
  - Hub client logic in `hub_socle.hub_client`
  - ORM models in `hub_socle.models_core`, on the `Base` of `hub_socle.database` (the app declares its business models on that same `Base`)
  - response and payload schemas in `hub_socle.schemas_core`
- Prefer existing dependency helpers such as `get_db`, `require_role`, `require_any_role`, and `require_service_account` over inline auth or session plumbing.
- When adding or changing API behavior, update the matching tests in [backend/tests](../../backend/tests) and treat [docs/API.md](../../docs/API.md) as the source for endpoint documentation.
- Emit a realtime event wherever server-side data changes: `from hub_socle.events import emit_event`, then `emit_event("<domain>_changed", payload)` in the handler or background job, paired with one test asserting the event (model: the socle's test suite of `hub_socle.events`, incremental ASGI harness). Full convention: the app's `realtime-live-events` skill.
- Configuration behavior is non-trivial in `hub_socle.config`: preserve the `APP_HOST`, `HUB_HOST`, and local-IP fallback chain unless the task explicitly changes deployment semantics.
- If the change touches backup, Hub messages, or remote deployment flows, consult the dedicated docs first:
  - [docs/BACKUP_RESTORE.md](../../docs/BACKUP_RESTORE.md)
  - [docs/HUB_MESSAGES.md](../../docs/HUB_MESSAGES.md)
  - [docs/REMOTE_APPS.md](../../docs/REMOTE_APPS.md)