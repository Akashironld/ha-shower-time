"""The tank temperature advice (#15) in Home Assistant: read from the history at startup, the sensor (off by default),
what the card reads, the diagnostics, and kept over a restart."""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.shower_time.diagnostics import async_get_config_entry_diagnostics

from .conftest import DOMAIN, setup_entry
from .test_setup import _tank_history


async def test_advice_is_set_up_from_the_history_and_kept(hass: HomeAssistant, deps, freezer) -> None:
    await _tank_history(hass, freezer)
    entry = await setup_entry(hass, data={"tank_type": "weheat_wbl200"}, top=52.6, bottom=30.0)
    m = entry.runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    assert m.advice.backfilled
    assert m.advice.spans, "the reheat in the history is found"
    r = m.advice.result
    assert r["status"] == "learning_sensor_heights" and r["advised"] is None and r["sensor_heights_learned"] == 0

    # the sensor exists, off by default; the card reads the short version from the main sensor
    reg = er.async_get(hass)
    ent = reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_advised_tank_temperature")
    assert ent and reg.async_get(ent).disabled_by is not None
    main = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_shower_minutes"))
    card = main.attributes["temperature_advice"]
    assert card["status"] == r["status"] and card["days_needed"] == 28 and card["advised"] is None

    data = await async_get_config_entry_diagnostics(hass, entry)
    assert data["advice"]["result"]["status"] == r["status"] and data["advice"]["backfilled"]

    m._midnight(None)                                       # refreshed at midnight without trouble
    spans = list(m.advice.spans)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    m2 = entry.runtime_data
    assert m2 is not m and m2.advice.backfilled and m2.advice.spans == spans


async def test_advice_sensor_when_switched_on(hass: HomeAssistant, deps) -> None:
    reg = er.async_get(hass)
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    entry = MockConfigEntry(domain=DOMAIN, title="Hot water", unique_id="sensor.tank_top",
                            data={"top_sensor": "sensor.tank_top", "bottom_sensor": "sensor.tank_bottom",
                                  "tank_volume": 200, "temperature_mode": "auto", "profile": "generic",
                                  "flow_source": "unknown"})
    entry.add_to_hass(hass)
    reg.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_advised_tank_temperature", config_entry=entry,
                            suggested_object_id="hot_water_advised_tank_temperature")
    from .conftest import tank
    tank(hass, 55.0, 49.8)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    st = hass.states.get("sensor.hot_water_advised_tank_temperature")
    assert st is not None and st.state == "unknown"          # still learning: no number
    assert st.attributes["status"] in ("learning", "no_full_reheat")
    assert st.attributes["unit_of_measurement"] == "°C"
