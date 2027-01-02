---
description: "Use when editing React components, Vite frontend logic, TanStack Query hooks, or frontend styling. Covers API wrappers, context usage, and theme conventions."
name: "Frontend Guidelines"
applyTo:
  - "frontend/src/**/*.js"
  - "frontend/src/**/*.jsx"
---

# Frontend Guidelines

- Keep API access centralized through the socle hooks `@poulidor/hub-socle/hooks/useApiQuery.js` and `@poulidor/hub-socle/hooks/useApiMutation.js` (wired in [frontend/src/main.jsx](../../frontend/src/main.jsx); usage patterns in the [frontend-crud-page](../../.opencode/skills/frontend-crud-page/SKILL.md) skill). Add a shared hook before introducing repeated `fetch` logic in components.
- Default to **optimistic updates with automatic rollback** for any mutation that changes a list/object already on screen. Use `optimisticUpdate` (or `optimisticUpdates`) on `useApiMutation`; fall back to `invalidateKeys` only for fire-and-forget actions (jobs, seeds, anything where the UI does not depend on the next response). See [docs/DATA_FETCHING.md](../../docs/DATA_FETCHING.md) and the [react-list-rendering](../../.opencode/skills/react-list-rendering/SKILL.md) skill.
- Any screen that displays server-changeable data (another user's mutation, background job, import) subscribes via `useLiveEvents` (`@poulidor/hub-socle/hooks/useLiveEvents.js`) with a `useMemo`-ized mapping; the backend pairs each change with `emit_event` + one test. Full convention: the [realtime-live-events](../../.opencode/skills/realtime-live-events/SKILL.md) skill — keep `refetchInterval` for connection/status indicators only.
- Resolve runtime config through `@poulidor/hub-socle/context/ConfigContext.jsx` and authentication state through `@poulidor/hub-socle/context/AuthContext.jsx` (both provided by the socle, wired in [frontend/src/main.jsx](../../frontend/src/main.jsx)).
- Match the existing component style in [frontend/src/main.jsx](../../frontend/src/main.jsx), the pages under [frontend/src/routes](../../frontend/src/routes), and [frontend/src/components](../../frontend/src/components): function components, hooks for local state, and minimal abstraction unless repetition is real.
- Treat React state and TanStack Query data as immutable, and key every `.map(...)` row by a stable unique id rather than the array index. Details and patterns live in the [react-list-rendering](../../.opencode/skills/react-list-rendering/SKILL.md) skill.
- Preserve the theme mechanism already in use: `data-theme` on the root element, theme persistence in local storage, and visual tokens in [frontend/src/styles/app.css](../../frontend/src/styles/app.css).
- Keep endpoint paths relative to the configured API base and use [docs/API.md](../../docs/API.md) as the contract reference when UI changes depend on backend behavior.
- Validate non-trivial frontend changes with `cd frontend && npm run build`. It runs `npm run lint` first (ESLint: `no-undef`, unused vars, rules of hooks): any lint error fails the build — locally and in the Docker image — so an undefined identifier (e.g. a socle hook used without its import) can never reach a deployed bundle. `npm run lint:classes` remains a separate, post-build check (phantom CSS classes vs HUBCSS).