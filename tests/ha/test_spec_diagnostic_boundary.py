"""Independent SPEC probe: real public read and vendor timeout, external IO fake."""
import asyncio
from unittest.mock import patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from tests.ha.test_native_alarm_runtime import native
from tests.ha.test_unified_sync_runtime import unified, armed, assert_clean

LOGGER = 'custom_components.casio_abl100.native_sync'


async def test_connect_timeout_followed_by_internal_cleanup_error_retains_connect_boundary(unified, caplog):
    loop = asyncio.get_running_loop()
    original_call_at = loop.call_at
    def call_at(when, callback, *args, **kwargs):
        if getattr(callback, '__name__', '') == 'handle_timeout' and 29 < when - loop.time() <= 30:
            when = loop.time() + .01
        return original_call_at(when, callback, *args, **kwargs)
    original_responses = unified.wire.responses
    unified.wire.responses = lambda request: [] if unified.wire.stage(request) == 'connect' else original_responses(request)
    first_disconnect_fault = RuntimeError('SPEC_PRIVATE_CLEANUP_CANARY')
    disconnect_count = 0
    def before(stage, request):
        nonlocal disconnect_count
        if stage == 'disconnect':
            disconnect_count += 1
            if disconnect_count == 1:
                raise first_disconnect_fault
    unified.wire.before = before
    with patch.object(loop, 'call_at', call_at):
        task = await armed(unified)
        unified.wire.raw()
        with pytest.raises(HomeAssistantError) as caught:
            await task
    assert caught.value.__cause__ is first_disconnect_fault
    assert disconnect_count == 2  # unchanged vendor cleanup + owner cleanup
    assert unified.session.sync_cleanup_result == 'success'
    assert_clean(unified)
    rows = [r for r in caplog.records if r.name == LOGGER]
    assert len(rows) == 1 and rows[0].exc_info is None
    assert 'SPEC_PRIVATE_CLEANUP_CANARY' not in rows[0].getMessage()
    # A cleanup frame inside an already failed connect is not cleanup-only.
    assert 'stage=connect ' in rows[0].getMessage(), rows[0].getMessage()
