"""Diagnostics download: everything needed to reproduce a user's situation, nothing private.

Attach the downloaded file to a GitHub issue. It contains the settings (entity ids, no credentials), what
has been learned, the current estimate, the shower log, the tank readings of the last 48 hours at a
5-minute grid (so the situation can be replayed in the model's test simulator), what the bathroom signal
and water meter showed in that time, and what the card showed: the minutes, whether hot water was in use and
as what, and whether it counted as a shower (so a tester's "it said 20 minutes and ran cold" can be checked).
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import timedelta
from typing import Any

from homeassistant.components.recorder import get_instance, history
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from . import ShowerTimeConfigEntry
from .const import DOMAIN

HOURS = 48              # how far back the readings, the signals and what the card showed go
# what the card showed, by entity key: the minutes, hot water in use (with what it looked like) and a shower
SHOWN = (("minutes", "shower_minutes", None), ("in_use", "showering", "kind"), ("shower", "shower_active", None))


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ShowerTimeConfigEntry) -> dict[str, Any]:
    m = entry.runtime_data
    integration = await async_get_integration(hass, DOMAIN)
    e = m.estimate

    def unit(entity: str | None) -> str | None:
        st = hass.states.get(entity) if entity else None
        return st.attributes.get("unit_of_measurement") if st else None

    readings: list[list] = []
    end = dt_util.utcnow()
    start = end - timedelta(hours=HOURS)
    try:
        series = await m.learner.fetch_series(start, end)
        rows = await hass.async_add_executor_job(m.learner.rows, series, start, end)
        for r in rows[::5]:
            readings.append([r.minute, round(r.top, 1), None if r.bottom is None else round(r.bottom, 1), int(r.heating)])
    except Exception as err:  # noqa: BLE001 - diagnostics must always download
        readings = [["error", str(err)]]
    signals: dict[str, list] = {}
    for name, entity in (("bathroom", m.bath), ("water_meter", m.water)):
        if entity:
            try:
                signals[name] = await _changes(hass, entity, start, end)
            except Exception as err:  # noqa: BLE001
                signals[name] = [["error", str(err)]]
    reg = er.async_get(hass)
    shown: dict[str, list] = {}
    for name, key, attr in SHOWN:
        entity = reg.async_get_entity_id(_platform(key), DOMAIN, f"{entry.entry_id}_{key}")
        if not entity:
            shown[name] = [["missing", "no such entity"]]
            continue
        try:
            shown[name] = await _changes(hass, entity, start, end, attr) or [["missing", "no recorder history"]]
        except Exception as err:  # noqa: BLE001
            shown[name] = [["error", str(err)]]

    return {
        "versions": {"integration": str(integration.version), "home_assistant": HA_VERSION},
        "config": {**entry.data, **entry.options},
        "units": {"top": unit(m.top), "bottom": unit(m.bottom), "outdoor": unit(m.outdoor), "price": unit(m.price),
                  "water": unit(m.water)},
        "live": {
            "top": m.top_value, "bottom": m.bottom_value, "bottom_away": m.bottom_away, "reheating": m.reheating, "showering": m.usage.showering,
            "live_offset_min": round(m.usage.live_offset, 2), "estimate": asdict(e) if e else None,
            "hot_top": m.hot_top, "blur": round(m.blur, 3),
            "fill_percent": m.fill.fill_percent(), "full_reference_minutes": m.fill.ref_minutes(),
            "full_reference_avg": m.fill.full_ref_avg, "full_reference_at": m.fill.full_ref_at,
            "fulls": m.fill.fulls, "typical_full_minutes": m.fill.typical_full(),
            "since_reheat": m.fill.since_reheat(), "standing_loss_per_day": m.fill.standing_loss_per_day(),
            "outdoor_average_3w": m.ema_now, "cold_source": m.cold_source(), "head_flow": m.head_flow(),
        },
        "learned": {"params": m.params, "processed_until_minute": m.learner.processed_until, "last_learn": m.learner.last_learn,
                    "last_samples": m.learner.last_samples, "last_cycle": asdict(m.learner.last_cycle) if m.learner.last_cycle else None},
        "ledger": {"cop": m.ledger.cop(m), "cop_heat_pump": m.ledger.cop_heat_pump(m),
                   "cop_learned": m.ledger.cop_learned, "tank_price": m.ledger.tank_price,
                   "currency": m.ledger.currency, "summary": m.ledger.summary(), "log": m.ledger.log[-30:],
                   "totals": m.ledger.totals, "covered_from": m.ledger.covered_from},
        "habits": m.routine.habits,
        "reheats": {"log": m.routine.reheat_log, "since": m.routine.reheat_since},
        "forecast": f.as_dict() if (f := m.routine.forecast()) else None,
        "heat_loss": {"status": m.heat.loss, "samples": m.heat.loss_samples[-30:], "drip_nights": m.heat.drip_nights, "watts_now": m.heat.heat_loss_now()},
        "legionella": {"last": m.legionella.at, "checked": m.legionella.checked, "covered_since": m.legionella.since, "overdue": m.legionella.overdue(),
                       "temperature": m.legionella.temp, "days": m.legionella.days},
        "health": {"learn_failures": m.learner.learn_failures},
        "advice": m.advice.diagnostics(),
        "hot_water_use": {"bathroom_signal": m.bath, "signal_kind": m.usage.bath_signal.kind if m.usage.bath_signal else None,
                          "water_meter": m.water, "water_kind": m.usage.water_signal.kind if m.usage.water_signal else None,
                          "water_flow": round(m.usage.water_signal.flow, 2) if m.usage.water_signal else None,
                          "problems": m.health.problems(), "incomplete_days": m.routine.habits.get("skip", []),
                          "confirm_k": m.usage.confirm_k(), "use_stats": m.usage.use_stats, "coil_events": m.usage.coil_events,
                          "other": m.ledger.other[-30:]},
        "run_outs": {"columns": ["minutes_before", "top_c", "bottom_c", "minutes_shown", "water_l_min"],
                     "events": [{**r, **_logged_as(r["minute"], m.ledger.log + m.ledger.other)} for r in m.usage.run_outs]},
        "tank_readings_48h_5min": {"columns": ["minute_since_epoch_utc", "top_c", "bottom_c", "reheating"],
                                   "rows": readings},
        "signals_48h": {"columns": ["minute_since_epoch_utc", "value"], **signals},
        "shown_48h": {"columns": ["minute_since_epoch_utc", "value", "kind (in_use only)"], **shown},
    }


def _platform(key: str) -> str:
    return "sensor" if key == "shower_minutes" else "binary_sensor"


def _logged_as(minute: float, entries: list[dict]) -> dict:
    """What the use a run-out fell in was logged as in the end (the run-out notes what it looked like then): the
    entry that ran at that minute, or ended at most 20 minutes before it (the tank reports late) (#10)."""
    best = None
    for x in entries:
        start = dt_util.parse_datetime(x.get("start") or "")
        if start is None:
            continue
        s = start.timestamp() / 60
        e = s + float(x.get("minutes") or 0)
        if s - 5 <= minute <= e + 20 and (best is None or abs(minute - e) < best[0]):
            best = (abs(minute - e), x)
    if best is None:
        return {}
    x = best[1]
    return {"logged_as": x.get("kind"), "logged_start": x.get("start"), **({"rule": x["rule"]} if x.get("rule") else {})}


async def _changes(hass: HomeAssistant, entity: str, start, end, attr: str | None = None) -> list[list]:
    """The values an entity reported in a period: the last one of every minute. With ``attr``, also every update
    where only that attribute changed (a use first unknown, then a shower, while the sensor stays on), with it."""
    if attr is None:
        res = await get_instance(hass).async_add_executor_job(
            history.state_changes_during_period, hass, start, end, entity, True, False, None, True)
    else:                       # state_changes_during_period leaves out updates of the attributes alone
        res = await get_instance(hass).async_add_executor_job(
            history.get_significant_states, hass, start, end, [entity], None, True, False, False, False)
    by_minute: dict[int, list] = {}
    for st in res.get(entity, []):
        try:
            value: float | str = round(float(st.state), 2)
        except ValueError:
            value = st.state
        at = st.last_updated if attr else st.last_changed
        by_minute[int(at.timestamp() // 60)] = [value] + ([st.attributes.get(attr)] if attr else [])
    return [[minute, *v] for minute, v in sorted(by_minute.items())]
