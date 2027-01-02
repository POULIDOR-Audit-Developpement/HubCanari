"""Settings extra du module validation — typage et lecture via get_settings()."""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

import os

import main  # noqa: F401  # déclenche register_settings_extra (+ cache_clear)
from hub_socle.config import get_settings


def test_validation_settings_typed():
    settings = get_settings()
    assert settings.M2M_PEER_SLUG == os.environ["M2M_PEER_SLUG"]
    assert isinstance(settings.VALIDATION_CHECK_TIMEOUT, float)
    assert settings.VALIDATION_CHECK_TIMEOUT == float(os.environ["VALIDATION_CHECK_TIMEOUT"])
    assert settings.VALIDATION_ALLOW_FULL is True  # env de test : "true"
    assert settings.NOTIF_TEST_USER == "banc-test"
