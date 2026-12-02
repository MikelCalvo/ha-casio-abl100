"""Finite primary time zone target presets; not observed watch city."""
from homeassistant.components.select import SelectEntity, SelectEntityDescription
from .clock_editing import ClockEntity, PROFILES


class PrimaryZoneDraft(ClockEntity, SelectEntity):
    _attr_options = list(PROFILES)

    def __init__(self, session):
        super().__init__(session, 'primary_time_zone_draft')
        self.entity_description = SelectEntityDescription(key='primary_time_zone_draft', translation_key='primary_time_zone_draft')

    @property
    def current_option(self):
        return self.session.clock_draft.primary_time_zone

    async def async_select_option(self, option):
        self.session.stage_primary_time_zone(option)
        self.async_write_ha_state()


class TimeFormatSetting(ClockEntity, SelectEntity):
    _attr_options = ['12h', '24h']

    @property
    def capability_attributes(self):
        return {**SelectEntity.capability_attributes.fget(self),
                **super().capability_attributes}

    def __init__(self, session):
        super().__init__(session, 'time_format_setting')
        self.entity_description = SelectEntityDescription(
            key='time_format_setting', translation_key='time_format_setting')

    @property
    def current_option(self):
        snapshot = self.session.basic_settings_snapshot
        return snapshot.time_format if snapshot is not None else None

    @property
    def extra_state_attributes(self):
        stamp = self.session.basic_settings_last_sync
        return {**super().extra_state_attributes, 'target_only': False,
                'fresh': self.session.basic_settings_fresh,
                'last_read': stamp.isoformat() if stamp else None,
                'value_semantics': 'observed_configuration_not_running_clock'}

    async def async_select_option(self, option):
        await self.session.select_time_format(option)
        self.async_write_ha_state()


class NamedTimeZoneSetting(ClockEntity, SelectEntity):
    @property
    def capability_attributes(self):
        return {**SelectEntity.capability_attributes.fget(self),
                **super().capability_attributes}

    def __init__(self, session, *, primary):
        from .named_clock_profiles import PRIMARY_PROFILES, SECONDARY_PROFILES
        self.primary = primary
        key = 'primary_time_zone' if primary else 'secondary_time_zone'
        super().__init__(session, key)
        self.entity_description = SelectEntityDescription(key=key, translation_key=key)
        self._attr_options = list(PRIMARY_PROFILES if primary else SECONDARY_PROFILES)

    @property
    def current_option(self):
        from .named_clock_profiles import observed_profile
        return observed_profile(self.session.zone_snapshot, primary=self.primary,
            association=getattr(self.session, '_zone_intents', {}).get(self.primary))

    @property
    def extra_state_attributes(self):
        from .named_clock_profiles import profile_source
        stamp = self.session.zone_last_sync
        return {**super().extra_state_attributes, 'target_only': False,
                'fresh': self.session.zones_fresh,
                'last_read': stamp.isoformat() if stamp else None,
                'profile_source': profile_source(self.session.zone_snapshot, primary=self.primary,
                    association=getattr(self.session, '_zone_intents', {}).get(self.primary)),
                'value_semantics': 'compatible_named_configuration_not_city_identity'}

    async def async_select_option(self, option):
        await self.session.select_time_zone(option, primary=self.primary)
        self.async_write_ha_state()


class AutoTimeSetting(ClockEntity, SelectEntity):
    _attr_options = ['enabled', 'disabled']

    def __init__(self, session):
        super().__init__(session, 'auto_time_setting')
        self.entity_description = SelectEntityDescription(
            key='auto_time_setting', translation_key='auto_time_setting')

    @property
    def capability_attributes(self):
        return {**SelectEntity.capability_attributes.fget(self), **super().capability_attributes}

    @property
    def current_option(self):
        value = self.session.auto_time_snapshot
        if value is None or value.enabled is None:
            return None
        return 'enabled' if value.enabled else 'disabled'

    @property
    def extra_state_attributes(self):
        stamp = self.session.auto_time_last_sync
        return {**super().extra_state_attributes, 'target_only': False,
                'fresh': self.session.auto_time_fresh,
                'last_read': stamp.isoformat() if stamp else None}

    async def async_select_option(self, option):
        await self.session.select_auto_time(option)
        self.async_write_ha_state()


async def async_setup_entry(hass, entry, async_add_entities):
    session = entry.runtime_data
    async_add_entities([PrimaryZoneDraft(session), TimeFormatSetting(session),
                        NamedTimeZoneSetting(session, primary=True),
                        NamedTimeZoneSetting(session, primary=False), AutoTimeSetting(session)])
