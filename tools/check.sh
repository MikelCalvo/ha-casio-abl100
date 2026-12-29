#!/usr/bin/env bash
# Keep stub imports out of the process that runs the Home Assistant plugin.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
unset PYTHONOPTIMIZE PYTEST_DISABLE_PLUGIN_AUTOLOAD
export PYTHONDONTWRITEBYTECODE=1
python=${PYTHON:-python}

PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$python" -B -m pytest -p pytest_asyncio.plugin \
  -p no:cacheprovider --asyncio-mode=auto -q tests/protocol tests/ha tests/dashboard \
  '--ignore-glob=tests/ha/*runtime*.py' '--ignore-glob=tests/dashboard/*runtime*.py' \
  --ignore=tests/ha/test_spec_diagnostic_boundary.py

"$python" -B -m pytest -p no:cacheprovider --asyncio-mode=auto \
  --disable-socket --allow-unix-socket -q \
  tests/dashboard/*runtime*.py tests/ha/test_auto_*runtime.py \
  tests/ha/test_automatic_status_runtime.py tests/ha/test_retained_retry_service_runtime.py \
  tests/ha/test_sync_failure_diagnostic_runtime.py tests/ha/test_native_auto_time_setting_runtime.py \
  tests/ha/test_alarm_write_safety_runtime.py tests/ha/test_first_native_fault_runtime.py \
  tests/ha/test_initial_connect_fault_runtime.py tests/ha/test_unified_link_lifetime_runtime.py \
  tests/ha/test_retained_handoff_runtime.py tests/ha/test_spec_diagnostic_boundary.py \
  tests/ha/test_usability_composition_runtime.py tests/ha/test_native_zone_acceptance_runtime.py \
  tests/ha/test_observations_runtime.py
