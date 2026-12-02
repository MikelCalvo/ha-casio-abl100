"""Complete optional time mappings; only three explicit selectors in daily use."""
import copy
import json

import pytest

from tests.dashboard.test_generator import registry, generator, ENTRY, IDENTITY, references
from tests.dashboard.test_streamlined import modern_registry, walk

# Frozen original eight identities, independent of the generator's inventory.
DOMAINS = {
    "primary_time_draft": "datetime", "primary_time_zone_draft": "select",
    "secondary_standard_offset_draft": "number", **dict.fromkeys((
        "sync_primary_time", "apply_primary_time_draft", "apply_secondary_offset_draft",
        "discard_clock_draft", "read_clock_configuration"), "button"),
}
SETTING_DOMAINS = dict.fromkeys(
    ("primary_time_zone", "secondary_time_zone", "time_format_setting"), "select"
)


def extra_rows(domains):
    return [dict(config_entry_id=ENTRY, platform="casio_abl100",
                 unique_id=f"{IDENTITY}_{key}", entity_id=f"{domain}.renamed_{key}",
                 disabled_by=None) for key, domain in domains.items()]


def rows(*, settings=False, legacy_clock=True, modern=True):
    return ((modern_registry() if modern else registry())
            + (extra_rows(DOMAINS) if legacy_clock else [])
            + (extra_rows(SETTING_DOMAINS) if settings else []))


def ids(data):
    return {r["unique_id"].removeprefix(IDENTITY + "_"): r["entity_id"]
            for r in data if r["config_entry_id"] == ENTRY}


@pytest.mark.parametrize("lang", ["es", "en"])
@pytest.mark.parametrize("legacy_clock", [False, True])
def test_daily_time_group_is_exactly_three_compact_select_dialog_buttons(lang, legacy_clock):
    data = rows(settings=True, legacy_clock=legacy_clock)
    before = copy.deepcopy(data)
    dashboard = generator().build_dashboard(data, ENTRY, lang)
    assert data == before
    assert dashboard == generator().build_dashboard(list(reversed(data)), ENTRY, lang)
    main = dashboard["views"][0]["cards"][0]["cards"]
    group = main[1]
    assert group["type"] == "horizontal-stack", "One compact time group before activity"
    assert len(group["cards"]) == 3
    labels = (["Hora principal", "Hora secundaria", "Formato 12/24 h"] if lang == "es"
              else ["Primary time", "Secondary time", "12/24h format"])
    mapped = ids(data)
    for card, key, label in zip(group["cards"], SETTING_DOMAINS, labels, strict=True):
        assert card["type"] == "button"
        assert card["entity"] == mapped[key]
        assert card["name"] == label
        assert card["show_state"] is True
        assert card["show_icon"] is False and card["show_name"] is True
        assert card["tap_action"]["action"] == "more-info"
        assert set(card["tap_action"]) == {"action", "confirmation"}
        confirmation = card["tap_action"]["confirmation"]
        assert set(confirmation) == {"text"}, "No confirmation exemptions"
        assert ("elegir" if lang == "es" else "choosing") in confirmation["text"].lower()
        assert ("envía" if lang == "es" else "sends") in confirmation["text"].lower()
        if key == "primary_time_zone":
            assert ("hora actual de Home Assistant" if lang == "es"
                    else "current Home Assistant time") in confirmation["text"]
        assert card["hold_action"] == card["double_tap_action"] == {"action": "none"}
    assert main[2]["title"] == ("Tu actividad" if lang == "es" else "Your activity")
    assert len([n for n in walk(dashboard["views"][0])
                if n.get("entity", "").startswith("select.")]) == 3
    legacy_refs = {mapped[k] for k in DOMAINS if k in mapped} & set(references(dashboard))
    assert legacy_refs == ({mapped['read_clock_configuration']} if legacy_clock else set())
    assert not any(k in json.dumps(group) for k in (
        "call-service", "perform-action", "datetime.", "number.", "attribute", "toggle"))


@pytest.mark.parametrize("lang", ["es", "en"])
def test_only_read_only_clock_recovery_survives_in_daily_view(lang):
    data = rows()
    dashboard = generator().build_dashboard(data, ENTRY, lang)
    main, = dashboard['views']
    mapped = ids(data)
    assert {mapped[k] for k in DOMAINS} & set(references(main)) == {mapped['read_clock_configuration']}
    recovery, = [n for n in walk(main) if n.get('entity') == mapped['read_clock_configuration']
                 and n.get('type') == 'button']
    assert recovery['tap_action']['action'] == 'toggle'


@pytest.mark.parametrize("mapping", [DOMAINS, SETTING_DOMAINS], ids=["old8", "new3"])
@pytest.mark.parametrize("fault", ["partial", "duplicate", "disabled", "domain", "identity", "id_collision", "invalid_id"])
def test_partial_or_invalid_complete_optional_mapping_refuses(mapping, fault):
    data = registry() + extra_rows(mapping)
    if fault == "partial":
        data.pop()
    elif fault == "duplicate":
        data.append(copy.deepcopy(data[-1]))
    elif fault == "disabled":
        data[-1]["disabled_by"] = "user"
    elif fault == "domain":
        data[-1]["entity_id"] = "sensor.wrong"
    elif fault == "identity":
        data[-1]["unique_id"] = "different_" + next(reversed(mapping))
    elif fault == "id_collision":
        data[-1]["entity_id"] = data[-2]["entity_id"]
    else:
        data[-1]["entity_id"] = "select.bad__id"
    with pytest.raises(ValueError) as error:
        generator().build_dashboard(data, ENTRY)
    assert str(error.value) in generator().ERROR_MESSAGES


@pytest.mark.parametrize("missing", SETTING_DOMAINS)
def test_every_new_setting_is_required_when_any_is_present(missing):
    data = [r for r in rows(settings=True)
            if r["unique_id"] != f"{IDENTITY}_{missing}"]
    with pytest.raises(ValueError):
        generator().build_dashboard(data, ENTRY)


@pytest.mark.parametrize("key", SETTING_DOMAINS)
def test_each_new_setting_has_selected_entry_platform_identity_domain_validation(key):
    for patch in ({"disabled_by": "integration"}, {"entity_id": "sensor.wrong"},
                  {"unique_id": f"other_{key}"}, {"platform": "foreign"}):
        data = rows(settings=True)
        next(r for r in data if r["unique_id"] == f"{IDENTITY}_{key}").update(patch)
        with pytest.raises(ValueError):
            generator().build_dashboard(data, ENTRY)


def test_longest_suffix_wins_and_foreign_selects_never_supply_selected_controls():
    data = rows(settings=True)
    for row in data:
        if row["config_entry_id"] == ENTRY:
            # The shorter old time_format suffix occurs in this valid identity.
            assert type(row["unique_id"]) is str
            row["unique_id"] = row["unique_id"].replace(IDENTITY, "retained_time_format")
    foreign = [dict(r, config_entry_id="other-entry", unique_id="foreign_" + key,
                    entity_id="select.foreign_" + key)
               for r, key in zip(extra_rows(SETTING_DOMAINS), SETTING_DOMAINS, strict=True)]
    panel = generator().build_dashboard(data + foreign, ENTRY)
    assert not any("foreign" in r for r in references(panel))
    assert {r["entity_id"] for r in extra_rows(SETTING_DOMAINS)} <= set(references(panel))
    selected_without_new = [r for r in data if r["entity_id"] not in
                            {s["entity_id"] for s in extra_rows(SETTING_DOMAINS)}]
    assert generator().build_dashboard(selected_without_new + foreign, ENTRY) == (
        generator().build_dashboard(selected_without_new, ENTRY))


def test_connection_activity_alarm_sections_are_unchanged_by_new_settings():
    module = generator()
    legacy = module.build_dashboard(rows(legacy_clock=False), ENTRY)
    compact = module.build_dashboard(rows(settings=True, legacy_clock=False), ENTRY)
    old_cards = legacy["views"][0]["cards"][0]["cards"]
    new_cards = compact["views"][0]["cards"][0]["cards"]
    assert new_cards[:1] == old_cards[:1]
    assert new_cards[2:] == old_cards[1:]
