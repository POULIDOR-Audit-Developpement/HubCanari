"""Canary Socle — app fine sur socle hub-socle."""
from hub_socle import create_app, register_settings_extra

# Enregistrer les champs Settings métier AVANT d'importer les routes
# (elles capturent settings = get_settings() au niveau module — sinon la
# capture est "stale" et lève AttributeError au runtime, ticket C2 2.22.4).
register_settings_extra({
    "ITEMS_MAX_NAME_LENGTH": (int, 120),
    # Version socle attendue (alignée par scripts/sync_socle_version.py) ;
    # défaut = paquet importé → alignée par construction si .env muet.
    "APP_SOCLE_VERSION": (str, __import__("hub_socle").__version__),
    # Validation socle (module validation/) — cf. .env.example
    "M2M_PEER_SLUG": (str, "telephonie"),
    "VALIDATION_ALLOW_FULL": (bool, False),
    "VALIDATION_CHECK_TIMEOUT": (float, 10.0),
    "NOTIF_TEST_USER": (str, "banc-test"),
})

# Le socle monte un CRUD démo /api/items (hub_socle.routes.items, table
# "items" du registry) AVANT les routers métier — le premier enregistrement
# gagne le matching. L'app définit le sien : on vide le router démo AVANT
# create_app. Robuste toutes versions FastAPI (>= 0.141 représente les
# include_router par des _IncludedRouter paresseux : filtrer
# app.router.routes APRÈS create_app devient un no-op).
from hub_socle.routes.items import router as _demo_items_router  # noqa: E402

_demo_items_router.routes.clear()

from routes.items import router as items_router  # noqa: E402
from routes.validation import router as validation_router  # noqa: E402

app = create_app(routers=[items_router, validation_router])
