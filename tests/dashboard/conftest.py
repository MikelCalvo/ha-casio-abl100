"""Give real HA dashboard tests an empty per-test config directory."""

import pytest


@pytest.fixture
def hass_config_dir(tmp_path):
    root = tmp_path / 'ha-config'
    (root / '.storage').mkdir(parents=True)
    return str(root)
