"""Shower log, cost per shower and the reheat forecast.

Cost with dynamic tariffs: electricity is bought when the tank is *reheated*, not when you shower. The
ledger therefore keeps a price for the hot water in the tank (currency per kWh of heat): every bit of heat a
reheat adds is booked at the electricity price of that moment divided by the COP, blended with the heat that
was already in the tank. A shower costs the heat it takes out times that blended price.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import logging
from typing import Protocol

from homeassistant.components.recorder import get_instance, statistics
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import insights, model
from .const import DEFAULT_COP, LOG_DAYS, MAX_SHOWER_MINUTES, MIN_SHOWER_MINUTES



class LedgerHost(Protocol):
    """What the ledger reads from the rest of the integration (the manager) when it books a use or prices one.
    Read live at each call: the estimate, whether someone showers and the save request are the ones of that moment."""
    hass: HomeAssistant
    volume: float
    shower_temp: float
    params: dict
    estimate: model.Estimate | None
    reheating: bool
    heating: str | None                         # the reheat entity, when there is one
    showering: bool
    full_ref_avg: float | None                  # fill.FillLevel: the tank average at the last reheat
    price: str | None                           # price sensor
    energy: str | None                          # heat delivered to the tank (kWh)
    elec: str | None                            # electricity used for it (kWh)
    cop_manual: float | None

    def use_kind(self) -> str | None: ...
    def shower_stopped_at(self) -> datetime | None: ...
    def usual_full_avg(self) -> float | None: ...
    def drawn_now(self) -> float | None: ...
    def confirm_k(self) -> float: ...
    def fill_rate(self) -> float: ...
    def ema_on(self, day: str) -> float | None: ...
    def request_save(self) -> None: ...

_LOGGER = logging.getLogger(__name__)

HIDDEN_DROP = 0.5             # without a reheat entity: less heat than this share of the minutes' worth was hidden
REHEAT_LATE = 1.5             # a reheat this many times longer than the learned pace gives it: believe its own pace


def _today() -> datetime:
    return dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0)


def _since(entries: list[dict], since: datetime) -> list[dict]:
    key = since.isoformat(timespec="minutes")
    return [e for e in entries if e["start"] >= key]


def _recent(entries: list[dict]) -> list[dict]:
    """The entries of the last LOG_DAYS days."""
    cutoff = (dt_util.now() - timedelta(days=LOG_DAYS)).isoformat()
    return [e for e in entries if e["start"] >= cutoff]


def _cost(entries: list[dict]) -> float | None:
    """What the entries cost together: 0 without entries, None when none of them has a price."""
    costs = [e["cost"] for e in entries if e.get("cost") is not None]
    return round(sum(costs), 2) if costs else (0.0 if not entries else None)


def unit_factor(unit: str | None) -> tuple[float, str]:
    """What turns a price in ``unit`` ("ct/kWh", "EUR/MWh", ...) into main currency units per kWh, and its symbol.

    One place for parse_price (the live state) and the backfill (hourly statistics), so cents and MWh agree."""
    unit = str(unit or "")
    cur = unit.split("/")[0].strip()
    low = cur.lower()
    factor = 1.0
    if "mwh" in unit.lower():
        factor /= 1000
    if low in ("ct", "c", "cent", "cents", "¢"):         # cents per kWh
        return factor / 100, "€"
    if low in ("eur", "euro"):
        cur = "€"
    return factor, cur


SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£"}


def currency_symbol(cur: str | None) -> str | None:
    """What the card shows for a currency: the symbol of the common ISO codes, anything else as it is."""
    return SYMBOLS.get(cur, cur) if cur else None


def parse_price(state) -> tuple[float | None, str]:
    """Electricity price per kWh in main currency units, and the currency symbol."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None, ""
    try:
        value = float(state.state)
    except (TypeError, ValueError):
        return None, ""
    factor, cur = unit_factor(state.attributes.get("unit_of_measurement"))
    return value * factor, cur


class ShowerLedger:
    def __init__(self) -> None:
        self.log: list[dict] = []
        self.tank_price: float | None = None        # currency per kWh of heat in the tank
        self.currency: str = ""
        self._currency_warned = False
        self.cop_learned: float | None = None
        self.backfilled = False
        self.session_start: datetime | None = None
        self._avg_prev: float | None = None
        self._heat_start: tuple[datetime, float] | None = None   # when the reheat going on now began, tank average
        self.eta_full: datetime | None = None
        self.eta_one: datetime | None = None
        # running totals for Home Assistant's long-term statistics (showers logged live, never reset)
        self.totals: dict = {"showers": 0, "minutes": 0.0, "heat_kwh": 0.0, "electricity_kwh": 0.0, "cost": 0.0}
        self.covered_from: str | None = None        # local date from which the log holds every shower
        self.other: list[dict] = []                 # other hot water use: washing up, taps, a bath being filled

    def note_currency(self, cur: str) -> None:
        """The currency of the price sensor. The unit of the monetary sensors follows it, and a unit that changes
        mid-way breaks their long-term statistics: the first one known is kept (and saved), a later one ignored."""
        if not cur or cur == self.currency:
            return
        if not self.currency:
            self.currency = cur
        elif not self._currency_warned:
            self._currency_warned = True
            _LOGGER.warning("The price sensor now reports %s; keeping %s as the currency so the cost statistics "
                            "stay in one unit", cur, self.currency)

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict:
        return {"log": self.log, "tank_price": self.tank_price, "currency": self.currency,
                "cop_heat_pump": self.cop_learned, "backfilled": self.backfilled, "totals": self.totals,
                "covered_from": self.covered_from, "other": self.other}

    def load(self, d: dict | None) -> None:
        if not d:
            return
        self.log = d.get("log", [])
        self.tank_price = d.get("tank_price")
        self.currency = d.get("currency", "")
        self.cop_learned = d.get("cop_heat_pump")     # (before 0.11.2 "cop_learned" held the tank COP)
        self.backfilled = d.get("backfilled", False)
        self.totals.update(d.get("totals") or {})
        self.covered_from = d.get("covered_from")
        self.other = d.get("other", [])
        if self.covered_from is None and self.log:   # logs from before 0.10: complete from the day after the first one
            first = datetime.fromisoformat(self.log[0]["start"]).date()
            self.covered_from = (first + timedelta(days=1)).isoformat()

    # ------------------------------------------------------------------ COP and price
    def cop_heat_pump(self, m: LedgerHost) -> tuple[float, str]:
        """The heat pump's COP for hot water as its own meters (and app) see it, and where it comes from: filled
        in by the user, learned from the heat and electricity meters, or the default."""
        if m.cop_manual:
            return m.cop_manual, "manual"
        if self.cop_learned:
            return self.cop_learned, "learned"
        return DEFAULT_COP, "default"

    def cop(self, m: LedgerHost) -> float:
        """COP per kWh of heat that reaches the tank: many heat pumps' heat meters count more than arrives (pipes,
        coil); the model learned that ratio (veff_factor). This is what the cost of hot water is computed with."""
        veff = m.params["veff_factor"]["v"]
        return round(self.cop_heat_pump(m)[0] / (veff if veff > 0 else 1.0), 2)

    def price_now(self, m: LedgerHost) -> tuple[float | None, str]:
        if not m.price:
            return None, ""
        return parse_price(m.hass.states.get(m.price))

    async def async_refresh_cop(self, m: LedgerHost) -> None:
        """The heat pump's COP for hot water from its heat and electricity meters over 30 days (as its app shows
        it; ``cop`` turns it into a COP per kWh in the tank)."""
        if not (m.elec and m.energy):
            return
        end = dt_util.utcnow()
        start = end - timedelta(days=30)
        try:
            stats = await get_instance(m.hass).async_add_executor_job(
                statistics.statistics_during_period, m.hass, start, end, {m.elec, m.energy}, "day",
                {"energy": "kWh"}, {"change"})
            heat = sum(float(r.get("change") or 0) for r in stats.get(m.energy, []))
            elec = sum(float(r.get("change") or 0) for r in stats.get(m.elec, []))
            if elec > 3 and heat > elec:
                self.cop_learned = round(heat / elec, 2)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Could not compute the hot water COP")

    # ------------------------------------------------------------------ live hooks
    def on_estimate(self, m: LedgerHost, est: model.Estimate) -> None:
        """Book heat added by a reheat at the current price; update the reheat forecast."""
        avg = est.average
        prev = self._avg_prev
        self._avg_prev = avg
        heating = m.reheating or (prev is not None and avg - prev >= 0.3 and not m.showering)
        if heating and prev is not None and avg > prev:
            price, cur = self.price_now(m)
            if price is not None:
                add = (avg - prev) * m.volume * model.CP
                held = max(0.0, prev - est.empty_at) * m.volume * model.CP
                heat_price = price / self.cop(m)
                if self.tank_price is None or held <= 0:
                    self.tank_price = heat_price
                else:
                    self.tank_price = (held * self.tank_price + add * heat_price) / (held + add)
                self.note_currency(cur)
                m.request_save()
        self._forecast(m, est, heating)

    def _forecast(self, m: LedgerHost, est: model.Estimate, heating: bool) -> None:
        """When the tank is full again, and when it holds one shower, while a reheat runs.

        The pace is the learned one, over whole reheats. A reheat starts slowly (the coil warms the cold bottom
        first, and the sensors see that late), so its own pace so far only counts when it is faster, or when the
        reheat already runs well past the time the learned pace gave it. The target is the tank average the last
        few daily reheats ended at: the learned ``full_avg`` is pulled up by the weekly legionella heat-up. Past
        that target (a legionella heat-up) there is no telling when it stops: no forecast."""
        self.eta_full = self.eta_one = None
        now = dt_util.now()
        if not heating:
            self._heat_start = None
            return
        if self._heat_start is None:
            self._heat_start = (now, est.average)
        rate = m.params["reheat_rate"]
        learned = rate["v"] if rate["n"] >= 2 and rate["v"] > 0 else None
        start, avg0 = self._heat_start
        minutes = (now - start).total_seconds() / 60
        live = (est.average - avg0) / minutes if minutes >= 8 and est.average > avg0 + 1 else None
        if live is None and learned is None:
            return
        target = m.usual_full_avg() or m.params.get("full_avg") or (
            m.params["full_temp"] - 1.0 if m.params.get("full_temp") else m.full_ref_avg)
        if learned is None:
            pace = live
        elif live is None:
            pace = learned
        else:
            late = bool(target) and minutes > REHEAT_LATE * (target - avg0) / learned
            pace = live if late else max(learned, live)
        if pace <= 0:
            return
        if target and target > est.average:
            self.eta_full = now + timedelta(minutes=(target - est.average) / pace)
        need = est.empty_at + m.params["duration"]["v"] * est.per_minute
        self.eta_one = now if est.average >= need else now + timedelta(minutes=(need - est.average) / pace)

    def shower_ended(self, m: LedgerHost, start: datetime, end: datetime,
                     est: model.Estimate | None, min_minutes: float = MIN_SHOWER_MINUTES,
                     extra: dict | None = None) -> dict | None:
        """Log a finished shower; returns the log entry, or None when it was too short or too long. ``extra``:
        why it counts (heat measured, signals seen), kept for the diagnostics."""
        minutes = (end - start).total_seconds() / 60
        if not min_minutes <= minutes <= MAX_SHOWER_MINUTES or est is None:
            return None
        return self._add(m, start, minutes, est.per_minute, self.tank_price, "live", **(extra or {}))

    def running(self, m: LedgerHost, now: datetime) -> dict | None:
        """The shower going on right now (once recognised as one): minutes so far, and the heat it took from the tank
        so far with what that cost (as it is logged when it ends)."""
        if not m.showering or self.session_start is None or m.estimate is None or m.use_kind() != "shower":
            return None
        stopped = m.shower_stopped_at()               # a water meter saw the shower stop: the minutes stop too
        minutes = max(0.0, (min(now, stopped or now) - self.session_start).total_seconds() / 60)
        drawn = m.drawn_now()
        heat = self._shower_heat(m, minutes, m.estimate.per_minute, drawn)
        e = self._entry(m, self.session_start, "shower", minutes, heat, self.heat_price(m))
        return {"started": dt_util.as_local(self.session_start).isoformat(timespec="seconds"),
                **{k: e[k] for k in ("minutes", "heat_kwh", "electricity_kwh", "cost")}}

    def bath_ended(self, m: LedgerHost, start: datetime, duration: float, minutes: float,
                   est: model.Estimate, **extra) -> dict:
        """Log a bath as a session: ``minutes`` is its heat in shower minutes, ``duration`` how long it ran."""
        return self._add(m, start, minutes, est.per_minute, self.tank_price, "live", kind="bath",
                         duration=round(duration, 1), **extra)

    def estimated_ended(self, m: LedgerHost, start: datetime, minutes: float, est: model.Estimate) -> dict:
        """Log a session hidden by a gap in the tank readings: its length follows from the heat it took."""
        return self._add(m, start, minutes, est.per_minute, self.tank_price, "live", estimated=True)

    def heat_price(self, m: LedgerHost) -> float | None:
        """What a kWh of heat in the tank costs: the price it was heated at, else the electricity price now."""
        return self.tank_price if self.tank_price is not None else self._price_now(m)

    def _price_now(self, m: LedgerHost) -> float | None:
        price, cur = self.price_now(m)
        self.note_currency(cur)
        return price / self.cop(m) if price is not None else None

    def _entry(self, m: LedgerHost, start: datetime, kind: str, minutes: float, heat_kwh: float,
               price: float | None, **extra) -> dict:
        return {"start": dt_util.as_local(start).isoformat(timespec="minutes"), "kind": kind,
                "minutes": round(minutes, 1), "heat_kwh": round(heat_kwh, 2),
                "electricity_kwh": round(heat_kwh / self.cop(m), 2),
                "cost": round(heat_kwh * price, 2) if price is not None else None, **extra}

    @staticmethod
    def _shower_heat(m: LedgerHost, minutes: float, per_minute: float, drawn: float | None) -> float:
        """The heat (kWh) of a shower: what was measured leaving the tank (``drawn``, K) when that is known. Over the
        days it adds up to what the reheats put back, so to the electricity meter; minutes x a shower minute came
        out 45 % higher. Without a reheat entity a heat pump running during the shower goes unseen and hides most of
        the drop: a drop far too small for the minutes does not count then."""
        by_minutes = model.shower_heat_kwh(per_minute, minutes, m.volume)
        if drawn is None:
            return by_minutes
        heat = drawn * m.volume * model.CP
        return by_minutes if not m.heating and heat < HIDDEN_DROP * by_minutes else heat

    def _add(self, m: LedgerHost, start: datetime, minutes: float, per_minute: float,
             heat_price: float | None, source: str, kind: str = "shower", **extra) -> dict:
        price = heat_price if heat_price is not None else self._price_now(m)
        heat = self._shower_heat(m, minutes, per_minute, extra.get("drawn"))
        entry = self._entry(m, start, kind, minutes, heat, price, source=source, **extra)
        self.log = _recent(sorted(self.log + [entry], key=lambda e: e["start"]))
        if source == "live" and kind == "shower":        # a bath is other hot water in the totals (#10)
            t = self.totals
            t["showers"] += 1
            for key, digits in (("minutes", 1), ("heat_kwh", 3), ("electricity_kwh", 3), ("cost", 2)):
                if entry[key] is not None:
                    t[key] = round(t[key] + entry[key], digits)
        m.request_save()
        return entry

    def other_ended(self, m: LedgerHost, kind: str, start: datetime, minutes: float, heat_kwh: float,
                    **extra) -> dict:
        """Log hot water that was not a shower (washing up, a tap, a bucket), with what it cost."""
        entry = self._entry(m, start, kind, minutes, heat_kwh, self.heat_price(m), **extra)
        self.other = _recent(self.other) + [entry]
        m.request_save()
        return entry

    def other_today(self) -> dict:
        """Today's hot water that was not a shower: washing up, taps, buckets and baths."""
        t = _since(self.other + self.baths(), _today())
        return {"count": len(t), "heat_kwh": round(sum(e["heat_kwh"] for e in t), 2),
                "electricity_kwh": round(sum(e["electricity_kwh"] for e in t), 2), "cost": _cost(t),
                "by_kind": dict(Counter(e["kind"] for e in t))}

    # ------------------------------------------------------------------ summaries
    def showers(self) -> list[dict]:
        """The showers in the log. A bath is logged there too, as a session (the habits count its heat), but it is
        no shower: not in the shower counts, the last shower or the minutes showered (#10)."""
        return [e for e in self.log if e.get("kind", "shower") != "bath"]

    def baths(self) -> list[dict]:
        return [e for e in self.log if e.get("kind") == "bath"]

    def summary(self) -> dict:
        today = _today()
        showers = self.showers()
        t, w = _since(showers, today), _since(showers, today - timedelta(days=today.weekday()))
        baths = _since(self.baths(), today)
        return {
            "today_showers": len(t), "today_minutes": round(sum(e["minutes"] for e in t)), "today_cost": _cost(t),
            "today_electricity_kwh": round(sum(e["electricity_kwh"] for e in t), 2),
            "week_showers": len(w), "week_minutes": round(sum(e["minutes"] for e in w)), "week_cost": _cost(w),
            "today_baths": len(baths), "today_bath_cost": _cost(baths),
            "last": showers[-1] if showers else None,
        }

    def needs_reprice(self, m: LedgerHost) -> bool:
        """A price sensor was added after the log was filled from the history: price those entries again."""
        return bool(m.price) and any(e.get("cost") is None and e.get("source") == "history" for e in self.log)

    def reset_history(self) -> None:
        self.log = [e for e in self.log if e.get("source") != "history"]
        self.backfilled = False

    # ------------------------------------------------------------------ first run: fill from the history
    async def async_backfill(self, m: LedgerHost, rows: list[model.Row]) -> None:
        """Showers of the past week from the recorder, priced at the last reheat before each shower."""
        if self.backfilled or not rows:
            return
        cycles = model.find_cycles(rows, None)
        def cold_at(minute: int) -> float:
            local = dt_util.as_local(datetime.fromtimestamp(minute * 60, timezone.utc))
            return model.cold_for(m.params, local.month, local.timetuple().tm_yday, m.ema_on(local.date().isoformat()))
        # showers only: not washing up, and not heat that left without water (a heat pump starting a reheat)
        draws = [d for d in model.find_draws(rows) if MIN_SHOWER_MINUTES <= d.minutes <= MAX_SHOWER_MINUTES
                 and insights.draw_kind(m.params, rows, d.start, d.minutes, cold_at(d.start), m.confirm_k(),
                                        m.fill_rate(), model.shower_minute(m.params, cold_at(d.start), m.shower_temp,
                                                                           m.volume)) == "shower"]
        price_by_hour: dict[int, float] = {}
        cur = ""
        if m.price:
            st = m.hass.states.get(m.price)
            _, cur = parse_price(st)
            factor = unit_factor(st.attributes.get("unit_of_measurement"))[0] if st is not None else 1.0
            start = datetime.fromtimestamp(rows[0].minute * 60, timezone.utc)
            end = datetime.fromtimestamp(rows[-1].minute * 60, timezone.utc)
            try:
                stats = await get_instance(m.hass).async_add_executor_job(
                    statistics.statistics_during_period, m.hass, start, end, {m.price}, "hour", None, {"mean"})
                for r in stats.get(m.price, []):
                    ts = r["start"]
                    ts = ts.timestamp() if isinstance(ts, datetime) else float(ts)
                    if r.get("mean") is not None:
                        price_by_hour[int(ts // 60) // 60 * 60] = float(r["mean"]) * factor
            except Exception:  # noqa: BLE001
                _LOGGER.debug("No price statistics for the backfill")
        cop = self.cop(m)
        known = {e["start"] for e in self.log}
        for d in draws:
            before = [c for c in cycles if c.end < d.start]
            prices = []
            if before:
                c = before[-1]
                prices = [price_by_hour[h] for h in range(c.start // 60 * 60, c.end // 60 * 60 + 1, 60) if h in price_by_hour]
            if not prices and (d.start // 60 * 60) in price_by_hour:
                prices = [price_by_hour[d.start // 60 * 60]]
            heat_price = (sum(prices) / len(prices)) / cop if prices else None
            start = datetime.fromtimestamp(d.start * 60, timezone.utc)
            if dt_util.as_local(start).isoformat(timespec="minutes") in known:
                continue
            local = dt_util.as_local(start)
            est = model.estimate(m.params, d.top_start, d.bottom_start, volume=m.volume, shower_temp=m.shower_temp,
                                 month=local.month, doy=local.timetuple().tm_yday,
                                 ema=m.ema_on(local.date().isoformat()))
            drop = model.draw_drop(m.params, rows, d)
            self._add(m, start, d.minutes, est.per_minute, heat_price, "history",
                      **({"drawn": round(drop, 2)} if drop > 0 else {}))
        self.note_currency(cur)
        self.backfilled = True
        first = dt_util.as_local(datetime.fromtimestamp(rows[0].minute * 60, timezone.utc))
        self.covered_from = (first + timedelta(days=1)).date().isoformat()   # first complete day
        m.request_save()
