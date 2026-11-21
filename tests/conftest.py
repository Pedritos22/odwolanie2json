from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = REPO_ROOT / "config"
DATA_DIR = REPO_ROOT / "data" / "hacknation-2026"


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def organizer_data() -> Path:
    """Dane organizatora (scripts/fetch_data.sh). Test bez danych jest pomijany."""
    if not (DATA_DIR / "dane").is_dir():
        pytest.skip("brak data/hacknation-2026 (uruchom scripts/fetch_data.sh)")
    return DATA_DIR
