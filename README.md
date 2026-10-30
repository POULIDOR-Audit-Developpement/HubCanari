# Canary Socle

App canari de validation du socle Hub (mécanismes en conditions réelles)

App fine générée par **INITIALISE v2** — socle POULIDOR `2.29.0`.

- API : `http://localhost:46900` (FastAPI, CRUD `/api/items`)
- Front : `http://localhost:46950` (React + @poulidor/hub-socle)

## Démarrage

```bash
cd frontend && npm install && npm run build && cd ..
printf 'APP_VERSION=0.1.0\n' > .env && python3 scripts/update_env.py
docker compose build && docker compose up -d
curl http://localhost:46900/api/health
```

Référence du pattern : `HUBsocle/docs/REFERENCE-APP-FINE.md`.
