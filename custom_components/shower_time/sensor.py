"""Sensors: shower minutes, showers, litres and the learned model."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
)
from homeassistant.util import dt as dt_util
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ShowerTimeConfigEntry
from .entity import ShowerTimeEntity
from .ledger import currency_symbol


async def async_setup_entry(hass: HomeAssistant, entry: ShowerTimeConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    m = entry.runtime_data
    async_add_entities([MinutesSensor(m), ShowersSensor(m), LitresSensor(m), ShowerTemperatureSensor(m), FillSensor(m), ModelSensor(m),
                        ShowersTodaySensor(m), ShowerTimeTodaySensor(m), ShowerTimeWeekSensor(m), LastShowerSensor(m),
                        ReheatReadySensor(m), CurrentShowerSensor(m), ExpectedTodaySensor(m), ShowersTotalSensor(m),
                        ShowerTimeTotalSensor(m), ShowerEnergyTotalSensor(m), LegionellaSensor(m), HeatLossSensor(m),
                        OtherHotWaterTodaySensor(m), AdvisedTankTemperatureSensor(m)]
                       + ([ShowerCostTodaySensor(m), ShowerCostTotalSensor(m)] if m.price else []))


class MinutesSensor(ShowerTimeEntity, SensorEntity):
    """Main sensor; the card reads everything it needs from its attributes."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:shower-head"
    # The card reads these live; the database keeps only the small values that are useful in the history.
    _unrecorded_attributes = frozenset({
        "typical_shower_minutes", "full_tank_minutes", "full_reference_minutes", "full_reference_at", "hot_fraction",
        "tank_average", "cold_water_source", "outdoor_average", "flow", "shower_temperature_mode", "head_flow_source",
        "today_showers", "today_minutes", "today_cost", "today_electricity_kwh", "week_showers", "week_minutes",
        "week_cost", "today_baths", "today_bath_cost", "last", "currency", "currency_symbol", "hot_water_price_per_kwh", "cop", "cop_heat_pump", "cop_source", "since_reheat", "standing_loss_per_day",
        "reheat_full_at", "reheat_one_shower_at", "live_countdown", "low_threshold", "current_shower",
        "hot_water_use", "other_today", "forecast", "learned_at", "observations", "sensor_heights",
        "temperature_advice"})

    def __init__(self, manager) -> None:
        super().__init__(manager, "shower_minutes")

    @property
    def native_value(self):
        e = self.manager.current
        return round(e.minutes) if e else None

    @property
    def extra_state_attributes(self):
        m, e = self.manager, self.manager.current
        if e is None:
            return None
        p = m.params
        return {
            "showers": e.showers,
            "typical_shower_minutes": round(p["duration"]["v"]),
            "litres": round(e.liters, -1),
            "full_tank_minutes": round(e.full_minutes) if e.full_minutes is not None else None,
            "fill_percent": m.fill.fill_percent(),
            "full_reference_minutes": round(m.fill.ref_minutes()) if m.fill.ref_minutes() is not None else None,
            "full_reference_at": m.fill.full_ref_at,
            "hot_fraction": round(e.hot_fraction, 2),
            "tank_average": round(e.average, 1),
            "top_temperature": m.top_value,
            "bottom_temperature": m.bottom_value,
            "cold_water": round(e.cold, 1),
            "cold_water_source": m.cold_source(),
            "outdoor_average": m.ema_now,
            "flow": round(e.flow, 1),
            "shower_temperature": round(e.shower_temp, 1),
            "shower_temperature_mode": ("fixed" if m.temp_mode == "fixed" else ("sensed" if e.shower_temp_sensed else "reference")),
            "head_flow_source": m.head_flow()[1],
            "reheating": m.reheating,
            "showering": m.usage.showering,
            **{k: v for k, v in m.ledger.summary().items()},
            "currency": m.ledger.currency or None,
            "currency_symbol": currency_symbol(m.ledger.currency),
            "hot_water_price_per_kwh": round(m.ledger.tank_price, 3) if m.ledger.tank_price is not None else None,
            "cop": m.ledger.cop(m),
            "cop_heat_pump": m.ledger.cop_heat_pump(m)[0], "cop_source": m.ledger.cop_heat_pump(m)[1],
            "since_reheat": m.fill.since_reheat(),
            "standing_loss_per_day": m.fill.standing_loss_per_day(),
            "reheat_full_at": m.ledger.eta_full.isoformat(timespec="minutes") if m.ledger.eta_full else None,
            "reheat_one_shower_at": m.ledger.eta_one.isoformat(timespec="minutes") if m.ledger.eta_one else None,
            "live_countdown": m.usage.live_offset > 0,
            "low_threshold": m.low_minutes,
            "current_shower": m.ledger.running(m, dt_util.utcnow()),
            # after the shower stopped on the water meter the tank may still fall, or a tap run: hot water, no shower
            "hot_water_use": {"kind": "unknown" if m.usage.shower_stopped_at() else m.usage.use_kind(), "bathroom_signal": m.usage.bath_active(),
                              "water_meter": m.usage.water_active()} if m.usage.showering else None,
            "problems": m.health.problems(),
            "other_today": m.ledger.other_today(),
            "forecast": m.routine.forecast_attrs(),
            "learned_at": m.learner.last_learn,
            "observations": p["flow"]["n"],
            "sensor_heights": _sensor_fractions(p.get("geo")),
            "temperature_advice": m.advice.card(),
        }


class ShowersSensor(ShowerTimeEntity, SensorEntity):
    _attr_entity_registry_enabled_default = False      # niche: switch it on when you want it
    # no state class: the shower minutes already have statistics; this is the same in whole showers
    _attr_icon = "mdi:shower"

    def __init__(self, manager) -> None:
        super().__init__(manager, "showers")

    @property
    def native_value(self):
        e = self.manager.current
        return e.showers if e else None


class LitresSensor(ShowerTimeEntity, SensorEntity):
    _attr_entity_registry_enabled_default = False      # niche: switch it on when you want it
    _attr_device_class = SensorDeviceClass.VOLUME_STORAGE      # a stock that goes up and down, not a meter
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:water-thermometer"

    def __init__(self, manager) -> None:
        super().__init__(manager, "hot_water")

    @property
    def native_value(self):                    # in steps of 10 L: finer than the estimate is not meaningful
        e = self.manager.current
        return int(round(e.liters, -1)) if e else None


class FillSensor(ShowerTimeEntity, SensorEntity):
    """How full the tank is: 100 % right after the last reheat, dropping with use and standing loss."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:water-boiler"

    def __init__(self, manager) -> None:
        super().__init__(manager, "fill_level")

    @property
    def native_value(self):
        return self.manager.fill.fill_percent()

    @property
    def extra_state_attributes(self):
        m = self.manager
        return {"full_reference_minutes": round(m.fill.ref_minutes()) if m.fill.ref_minutes() is not None else None,
                "full_reference_tank_average": round(m.fill.full_ref_avg, 1) if m.fill.full_ref_avg is not None else None,
                "full_reference_at": m.fill.full_ref_at}


class ShowerTemperatureSensor(ShowerTimeEntity, SensorEntity):
    """The temperature you shower at: set by you, or sensed from the learned heat and a known shower-head flow."""
    _attr_entity_registry_enabled_default = False      # niche: switch it on when you want it

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:thermometer-water"

    def __init__(self, manager) -> None:
        super().__init__(manager, "shower_temperature")

    @property
    def available(self) -> bool:
        e = self.manager.current
        return e is not None and (self.manager.temp_mode == "fixed" or e.shower_temp_sensed)

    @property
    def native_value(self):
        e = self.manager.current
        return round(e.shower_temp, 1) if e else None

    @property
    def extra_state_attributes(self):
        flow, source = self.manager.head_flow()
        return {"mode": "fixed" if self.manager.temp_mode == "fixed" else "sensed", "head_flow": flow, "head_flow_source": source}


class ModelSensor(ShowerTimeEntity, SensorEntity):
    """What has been learned so far (state: shower flow in L/min)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({"stratification", "sensor_heights", "cold_water_by_month", "cold_water_model", "observations",
                                        "last_learn_samples", "head_flow_learned", "head_flow_observations"})
    _attr_native_unit_of_measurement = "L/min"
    _attr_icon = "mdi:brain"

    def __init__(self, manager) -> None:
        super().__init__(manager, "model")

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self):
        return round(self.manager.params["flow"]["v"], 2)

    @property
    def extra_state_attributes(self):
        m = self.manager
        p = m.params
        return {
            "profile": m.profile,
            "flow_l_min": p["flow"]["v"],
            "temperature_mode": m.temp_mode,
            "reference_temperature": m.shower_temp,
            "head_flow_learned": p["head_flow"]["v"] if p["head_flow"]["n"] else None,
            "head_flow_observations": p["head_flow"]["n"],
            "typical_shower_minutes": p["duration"]["v"],
            "empty_factor_phi": p["phi"]["v"],
            "tank_type": m.tank_type,
            "sensor_heights": _heights(p.get("geo")),
            "standing_loss_k_per_h": p["loss"]["v"],
            "stratification": {k: v["v"] for k, v in p["w"].items()},
            "cold_water_by_month": p["cold"],
            "cold_water_model": {"a": p["cold_model"]["a"]["v"], "b": p["cold_model"]["b"]["v"],
                                 "samples": len(p.get("cold_samples", []))},
            "outdoor_average_3w": m.ema_now,
            "usual_full_temperature": p.get("full_temp"),
            "observations": {k: p[k]["n"] for k in ("flow", "phi", "loss", "duration")},
            "last_learn": m.learner.last_learn,
            "last_learn_samples": m.learner.last_samples,
        }



def _sensor_fractions(geo: dict | None) -> dict | None:
    """Where the sensors sit as a share (0-1) of the water column, for the card; None without the layer model."""
    if not geo or geo.get("top") is None:
        return None
    bottom = geo.get("bottom")
    return {"top": float(geo["top"]), "bottom": float(bottom) if bottom is not None else None}


def _heights(geo: dict | None) -> dict | None:
    """Where the model puts the sensors (share of the water column from the bottom), and what it started from."""
    if not geo:
        return None
    return {"source": geo["source"], "learning": geo["learn"], "top": geo["top"], "bottom": geo["bottom"],
            "start": geo["start"], "deep_showers": geo["n"], "fit_error_k": geo.get("error")}


class _LogSensor(ShowerTimeEntity, SensorEntity):
    """Counters from the shower log; always available (zero when nothing happened yet), also while the tank
    sensor is briefly unavailable: the totals must not drop out of the long-term statistics."""

    _live = False


class ShowersTodaySensor(_LogSensor):
    # no state class: the long run is in "Showers total"
    _attr_icon = "mdi:counter"

    def __init__(self, manager) -> None:
        super().__init__(manager, "showers_today")

    @property
    def native_value(self):
        return self.manager.ledger.summary()["today_showers"]


class ShowerTimeTodaySensor(_LogSensor):
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:timer-outline"

    def __init__(self, manager) -> None:
        super().__init__(manager, "shower_time_today")

    @property
    def native_value(self):
        return self.manager.ledger.summary()["today_minutes"]


class ShowerTimeWeekSensor(_LogSensor):
    _attr_entity_registry_enabled_default = False      # niche: switch it on when you want it
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:calendar-week"

    def __init__(self, manager) -> None:
        super().__init__(manager, "shower_time_week")

    @property
    def native_value(self):
        return self.manager.ledger.summary()["week_minutes"]

    @property
    def extra_state_attributes(self):
        s = self.manager.ledger.summary()
        return {"showers": s["week_showers"], "cost": s["week_cost"], "currency": self.manager.ledger.currency or None}


class LastShowerSensor(_LogSensor):
    _unrecorded_attributes = frozenset({"log"})
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:shower-head"

    def __init__(self, manager) -> None:
        super().__init__(manager, "last_shower")

    @property
    def native_value(self):
        last = self.manager.ledger.summary()["last"]
        return round(last["minutes"]) if last else None

    @property
    def extra_state_attributes(self):
        last = self.manager.ledger.summary()["last"]
        if not last:
            return None
        return {**last, "currency": self.manager.ledger.currency or None,
                "log": self.manager.ledger.log[-20:]}


class ShowerCostTodaySensor(_LogSensor):
    """Cost of today's showers, at the price of the electricity that heated the water."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_icon = "mdi:cash"
    _attr_suggested_display_precision = 2

    def __init__(self, manager) -> None:
        super().__init__(manager, "shower_cost_today")

    @property
    def native_unit_of_measurement(self):
        return self.manager.ledger.currency or "€"

    @property
    def native_value(self):
        return self.manager.ledger.summary()["today_cost"]


class ReheatReadySensor(_LogSensor):
    """While the tank reheats: when it is full again (attribute: when there is enough for one shower)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, manager) -> None:
        super().__init__(manager, "reheat_ready")

    @property
    def native_value(self):
        return self.manager.ledger.eta_full

    @property
    def extra_state_attributes(self):
        eta = self.manager.ledger.eta_one
        return {"one_shower_at": eta.isoformat(timespec="minutes") if eta else None}


class CurrentShowerSensor(_LogSensor):
    """Minutes of the shower going on right now (0 when nobody showers); attributes: cost so far."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:shower-head"

    def __init__(self, manager) -> None:
        super().__init__(manager, "current_shower")

    @property
    def native_value(self):
        r = self.manager.ledger.running(self.manager, dt_util.utcnow())
        return r["minutes"] if r else 0

    @property
    def extra_state_attributes(self):
        r = self.manager.ledger.running(self.manager, dt_util.utcnow())
        return {**(r or {}), "currency": self.manager.ledger.currency or None}


class ExpectedTodaySensor(ShowerTimeEntity, SensorEntity):
    """Shower minutes still expected today, from the household's habits; attributes: will the water last."""
    _attr_entity_registry_enabled_default = False      # niche: switch it on when you want it

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, manager) -> None:
        super().__init__(manager, "expected_today")

    @property
    def available(self) -> bool:
        return self.manager.routine.forecast() is not None

    @property
    def native_value(self):
        f = self.manager.routine.forecast()
        return round(f.expected_minutes) if f else None

    @property
    def extra_state_attributes(self):
        return {**(self.manager.routine.forecast_attrs() or {}), "days_learned": self.manager.routine.habits["days"]}


class _TotalSensor(_LogSensor):
    """Never-decreasing totals of logged showers, for Home Assistant's long-term statistics."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    key = ""

    @property
    def native_value(self):
        return self.manager.ledger.totals[self.key]


class ShowersTotalSensor(_TotalSensor):
    _attr_entity_registry_enabled_default = False      # niche: switch it on when you want it
    _attr_icon = "mdi:counter"
    key = "showers"

    def __init__(self, manager) -> None:
        super().__init__(manager, "showers_total")


class ShowerTimeTotalSensor(_TotalSensor):
    _attr_entity_registry_enabled_default = False      # niche: switch it on when you want it
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:timer-outline"
    key = "minutes"

    def __init__(self, manager) -> None:
        super().__init__(manager, "shower_time_total")


class ShowerEnergyTotalSensor(_TotalSensor):
    """Electricity used to heat the shower water (usable in the energy dashboard as an individual device)."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:lightning-bolt"
    key = "electricity_kwh"

    def __init__(self, manager) -> None:
        super().__init__(manager, "shower_energy_total")


class ShowerCostTotalSensor(_TotalSensor):
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:cash"
    key = "cost"

    def __init__(self, manager) -> None:
        super().__init__(manager, "shower_cost_total")

    @property
    def native_unit_of_measurement(self):
        return self.manager.ledger.currency or "€"


class LegionellaSensor(_LogSensor):
    """The last time the whole tank was at the legionella temperature."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:bacteria-outline"

    def __init__(self, manager) -> None:
        super().__init__(manager, "legionella_last")

    @property
    def native_value(self):
        at = self.manager.legionella.at
        return dt_util.parse_datetime(at) if at else None

    @property
    def extra_state_attributes(self):
        m = self.manager
        return {"temperature": m.legionella.temp, "max_days": m.legionella.days, "overdue": m.legionella.overdue()}


class HeatLossSensor(ShowerTimeEntity, SensorEntity):
    """What the tank loses to its surroundings right now (W), from its measured heat-loss coefficient."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:home-thermometer-outline"
    _unrecorded_attributes = frozenset({"last_measurement"})

    def __init__(self, manager) -> None:
        super().__init__(manager, "heat_loss")

    @property
    def available(self) -> bool:
        return self.manager.heat.heat_loss_now() is not None

    @property
    def native_value(self):
        return self.manager.heat.heat_loss_now()

    @property
    def extra_state_attributes(self):
        st = self.manager.heat.loss
        last = self.manager.heat.loss_samples[-1] if self.manager.heat.loss_samples else None
        return {"coefficient_w_per_k": st.get("ua_recent"), "baseline_w_per_k": st.get("ua_baseline"),
                "ratio": st.get("ratio"), "raised": st.get("raised"), "leak_like": st.get("leak_like"),
                "measurements": st.get("measurements"), "last_measurement": last}


class OtherHotWaterTodaySensor(_LogSensor):
    """Hot water used today that was not a shower (washing up, taps, a bath being filled): heat taken from the
    tank; attributes: how often, electricity and cost."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:water-pump"
    _unrecorded_attributes = frozenset({"recent", "by_kind"})

    def __init__(self, manager) -> None:
        super().__init__(manager, "other_hot_water_today")

    @property
    def native_value(self):
        return self.manager.ledger.other_today()["heat_kwh"]

    @property
    def extra_state_attributes(self):
        return {**self.manager.ledger.other_today(), "currency": self.manager.ledger.currency or None,
                "recent": self.manager.ledger.other[-10:]}


class AdvisedTankTemperatureSensor(ShowerTimeEntity, SensorEntity):
    """The lowest daily reheat target with which the tank lasts until the next reheat on ~95 % of the days (#15).
    Only advice: Shower Time never sets the heat pump. Unknown while it is still learning; the attributes say why
    and show the calculation."""

    _attr_entity_registry_enabled_default = False      # niche: switch it on when you want it
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:thermometer-check"
    _unrecorded_attributes = frozenset({"saving", "needed_minutes", "margin_minutes", "full_minutes_now",
                                        "full_minutes_advised", "typical_full_minutes", "floor", "cold_water",
                                        "heat_loss_w_per_k", "heat_loss_source", "sensor_heights_learned",
                                        "sensor_heights_needed", "days_needed", "cycles", "ran_out_days",
                                        "advised_winter", "tank_set", "schedule", "legionella_overdue", "provisional"})

    def __init__(self, manager) -> None:
        super().__init__(manager, "advised_tank_temperature")

    @property
    def native_value(self):
        # a number only as advice: what to set (ok), or that the current target is needed (keep). Not lower because
        # the tank ran out or legionella is overdue is no advised temperature: unknown, the status says why
        r = self.manager.advice.result
        return r.get("advised") if r.get("status") in ("ok", "keep") else None

    @property
    def extra_state_attributes(self):
        return {**self.manager.advice.result, "currency": self.manager.ledger.currency or None,
                "legionella_temperature": self.manager.legionella.temp}
