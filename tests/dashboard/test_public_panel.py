"""Public panel layout and the separation between read controls and edits."""

from tests.dashboard.test_auto_time_controls import ROWS
from tests.dashboard.test_clock_controls import rows


def public_rows():
    return rows(settings=True) + ROWS
