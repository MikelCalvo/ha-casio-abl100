"""Explicit read button; no scheduled polling or watch control."""
import asyncio

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from . import DOMAIN, MODEL


class _InteractiveError(HomeAssistantError):
    """Fixed catalog error with a safe fallback outside HA's context."""

    def __str__(self):
        try:
            return super().__str__()
        except HomeAssistantError:
            return 'Interactive watch action unavailable or failed'


def _error(key):
    return _InteractiveError(translation_domain=DOMAIN, translation_key=key)


def _cancelled():
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError


def _reserved(session):
    controller = session.interactive_session
    return controller is not None and (
        controller.active or (controller.root is not None and not controller.root.done())
    )


def _retry_veto_available(session):
    observer = session.auto_reader
    return (observer is not None and observer.mode == 'retained'
            and observer.retained_retry_actionable)


def _admit_one_shot(session):
    _cancelled()
    if _retry_veto_available(session) or _reserved(session):
        session._veto_retained_retry()
    if _reserved(session):
        raise _error('interactive_busy')


class ReadStepsButton(ButtonEntity):
    _attr_has_entity_name = True
    entity_description = ButtonEntityDescription(
        key='read_steps', translation_key='read_steps', icon='mdi:sync',
        entity_category=EntityCategory.DIAGNOSTIC,
    )

    def __init__(self, session):
        self.session = session
        self._attr_unique_id = f'{session.identity}_read_steps'
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, session.identity)}, name='Casio ABL-100WE', model=MODEL, manufacturer='Casio')

    @property
    def available(self):
        return not _reserved(self.session) or _retry_veto_available(self.session)

    @property
    def extra_state_attributes(self):
        expiry = self.session.step_wait_expires_at
        return {'phase': self.session.step_phase,
                'wait_expires_at': expiry.isoformat() if expiry is not None else None}

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.session.subscribe(self.async_write_ha_state))

    async def async_press(self):
        _admit_one_shot(self.session)
        await self.session.read()


class ReadAlarmsButton(ButtonEntity):
    """Explicitly initiate one complete read; never write watch settings."""
    _attr_has_entity_name = True
    entity_description = ButtonEntityDescription(
        key='read_alarms', translation_key='read_alarms', icon='mdi:sync',
        entity_category=EntityCategory.DIAGNOSTIC,
    )

    def __init__(self, session):
        self.session = session
        self._attr_unique_id = f'{session.identity}_read_alarms'
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, session.identity)}, name='Casio ABL-100WE',
            model=MODEL, manufacturer='Casio',
        )

    @property
    def available(self):
        return not _reserved(self.session) or _retry_veto_available(self.session)

    @property
    def extra_state_attributes(self):
        expiry = self.session.alarm_wait_expires_at
        return {'phase': self.session.alarm_phase,
                'wait_expires_at': expiry.isoformat() if expiry is not None else None}

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.session.subscribe(self.async_write_ha_state))

    async def async_press(self):
        _admit_one_shot(self.session)
        await self.session.read_alarms()


class ReadTimeZonesButton(ReadAlarmsButton):
    """One manual configuration group, native ESPHome only."""
    entity_description = ButtonEntityDescription(
        key='read_time_zones', translation_key='read_time_zones', icon='mdi:sync',
        entity_category=EntityCategory.DIAGNOSTIC,
    )

    def __init__(self, session):
        super().__init__(session)
        self._attr_unique_id = f'{session.identity}_read_time_zones'

    @property
    def extra_state_attributes(self):
        expiry = self.session.zone_wait_expires_at
        return {'phase': self.session.zone_phase,
                'wait_expires_at': expiry.isoformat() if expiry is not None else None}

    async def async_press(self):
        _admit_one_shot(self.session)
        await self.session.read_time_zones()


class ReadAllButton(ReadAlarmsButton):
    """One native connection for all supported read groups."""
    entity_description = ButtonEntityDescription(
        key='read_all', translation_key='read_all', icon='mdi:sync',
    )

    def __init__(self, session):
        super().__init__(session)
        self._attr_unique_id = f'{session.identity}_read_all'

    @property
    def extra_state_attributes(self):
        expiry = self.session.sync_wait_expires_at
        return {'phase': self.session.sync_phase,
                'wait_expires_at': expiry.isoformat() if expiry is not None else None,
                'result': self.session.sync_result,
                'group_results': dict(self.session.sync_group_results),
                'cleanup_result': self.session.sync_cleanup_result}

    async def async_press(self):
        _admit_one_shot(self.session)
        await self.session.read_all()


class InteractiveButton(ReadAlarmsButton):
    """One explicit native action; close never takes the lifetime mutex."""

    def __init__(self, session, action):
        super().__init__(session)
        self.action = action
        key = f'{action}_interactive'
        self.entity_description = ButtonEntityDescription(
            key=key, translation_key=key,
            icon={'connect': 'mdi:bluetooth-connect', 'read': 'mdi:sync',
                  'close': 'mdi:bluetooth-off'}[action],
        )
        self._attr_unique_id = f'{session.identity}_{key}'

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(
            self.session.entry.async_on_state_change(self.async_write_ha_state)
        )

    def _operable(self):
        return (not self.session.closed and self.session.entry is not None
                and self.session.entry.state is ConfigEntryState.LOADED)

    @property
    def available(self):
        # HA filters unavailable entities before async_press. A veto is a
        # supported action even when the ordinary watch operation is not.
        return self._action_available() or _retry_veto_available(self.session)

    def _action_available(self):
        controller = self.session.interactive_session
        if self.action == 'close':
            # Cleanup remains callable while unload has revoked new work.
            return _reserved(self.session)
        if not self._operable():
            return False
        if self.action == 'connect':
            return not (_reserved(self.session) or self.session.tasks or self.session.lock.locked())
        return controller is not None and bool(controller.usable)

    @property
    def extra_state_attributes(self):
        return None

    async def async_press(self):
        _cancelled()
        veto_only_close = (self.action == 'close' and not _reserved(self.session)
                           and _retry_veto_available(self.session))
        if veto_only_close or self.action != 'close':
            self.session._veto_retained_retry()
        if veto_only_close:
            return  # Cancel only the retry; do not act on the terminal watch owner.
        if self.action != 'close':
            if not self._operable():
                raise _error(f'interactive_{self.action}_failed')
            if self.action == 'connect':
                if not self._action_available():
                    raise _error('interactive_busy')
            else:
                controller = self.session.interactive_session
                if controller is None or not controller.active or controller.close_reason is not None:
                    raise _error('interactive_not_connected')
                if controller.phase in ('reading', 'applying'):
                    raise _error('interactive_busy')
                if not controller.usable:
                    raise _error('interactive_not_connected')
        try:
            await getattr(self.session, f'{self.action}_interactive')()
        except asyncio.CancelledError:
            _cancelled()
            raise _error(f'interactive_{self.action}_failed') from None
        except Exception:
            _cancelled()
            raise _error(f'interactive_{self.action}_failed') from None


async def async_setup_entry(hass, entry, async_add_entities):
    from .clock_editing import ClockEntity, ACTIONS
    from .alarm_editing import DraftEntity, operable

    class ClockButton(ClockEntity, ButtonEntity):
        def __init__(self, session, action):
            super().__init__(session, action)
            self.action = action
            self.entity_description = ButtonEntityDescription(key=action, translation_key=action)
            if action == 'read_clock_configuration':
                self._attr_entity_category = EntityCategory.DIAGNOSTIC

        @property
        def available(self):
            return operable(self.session) if self.action != 'discard_clock_draft' else super().available

        async def async_press(self):
            _cancelled()
            try:
                if self.action == 'discard_clock_draft':
                    self.session.discard_clock_draft()
                else:
                    await getattr(self.session, self.action)()
            except asyncio.CancelledError:
                _cancelled()
                raise _error('clock_action_failed') from None
            except Exception:
                raise _error('clock_action_failed') from None

    async_add_entities([ClockButton(entry.runtime_data, action) for action in ACTIONS])

    class AlarmDraftButton(DraftEntity, ButtonEntity):
        def __init__(self, session, action):
            self.action = action
            key = f'{action}_alarm_draft'
            super().__init__(session, key)
            self.entity_description = ButtonEntityDescription(key=key, translation_key=key)

        @property
        def available(self):
            # Admission errors must reach real button.press, not HA's skipped
            # unavailable-entity path (which can report HTTP 200).
            return operable(self.session) if self.action == 'apply' else super().available

        async def async_press(self):
            _cancelled()
            if self.action == 'discard':
                await self.session.async_discard_alarm_draft()
                return
            try:
                await self.session.apply_alarm_draft()
            except asyncio.CancelledError:
                _cancelled()
                raise _error('alarm_apply_failed') from None
            except HomeAssistantError as error:
                if error.translation_domain == DOMAIN and error.translation_key in {
                        'alarm_apply_disconnected', 'alarm_apply_busy', 'alarm_apply_empty',
                        'alarm_apply_reconciliation', 'alarm_apply_conflict', 'alarm_draft_save_failed'}:
                    raise
                raise _error('alarm_apply_failed') from None
            except Exception:
                raise _error('alarm_apply_failed') from None

    async_add_entities([ReadStepsButton(entry.runtime_data), ReadAlarmsButton(entry.runtime_data),
                        ReadTimeZonesButton(entry.runtime_data), ReadAllButton(entry.runtime_data),
                        *(InteractiveButton(entry.runtime_data, action)
                          for action in ('connect', 'read', 'close')),
                        *(AlarmDraftButton(entry.runtime_data, action) for action in ('apply', 'discard'))])
