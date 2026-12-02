"""Run the cold-load witness in a fresh interpreter, not after pytest collection."""
import os
from pathlib import Path
import re
import subprocess
import sys


def test_cold_clock_import_and_tzif_stay_off_ha_loop(tmp_path):
    root = Path(__file__).resolve().parents[2]
    environment = {
        'PATH': os.defpath,
        'HOME': str(tmp_path),
        'TMPDIR': str(tmp_path),
        'TZ': 'UTC',
        'PYTHONPATH': str(root),
        'PYTHONDONTWRITEBYTECODE': '1',
    }
    result = subprocess.run(
        [sys.executable, '-B', '-m', 'pytest', '-p', 'no:cacheprovider', '-o',
         'asyncio_mode=auto', '--disable-socket', '--allow-unix-socket', '-q', '-s',
         '--basetemp', str(tmp_path / 'cold-ha'),
         'tests/ha/_auto_cold_start_probe.py'],
        cwd=root, env=environment, timeout=90, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    # The source-loader probe delegates to the actual I/O. Require positive
    # witnesses as well, so dropping preload entirely cannot pass on this tree.
    for module in ('native_clock_edit', 'format_write'):
        assert re.search(rf"\('{module}', '\.(?:py|pyc)', False,", result.stdout), result.stdout
    assert "tzif=[('Madrid', False), ('Paris', False)]" in result.stdout, result.stdout
