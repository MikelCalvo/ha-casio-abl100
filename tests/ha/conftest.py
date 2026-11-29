"""Give the real Home Assistant plugin an empty per-test config directory."""

import pytest


@pytest.fixture
def hass_config_dir(tmp_path):
    root = tmp_path / 'ha-config'
    # Include the directory used by HA Store and inherited journal fixtures.
    (root / '.storage').mkdir(parents=True)
    return str(root)
