"""Advice for the tank temperature (#15): how low the daily reheat target can go while the tank still lasts until the
next reheat on ~95 % of the days, and what that saves in a year. Only advice: nothing here sets the heat pump.

The demand is measured per reheat cycle: the hot water used between the end of one reheat and the start of the next
(showers in minutes, other hot water by its heat) plus what the tank loses standing in that time. With a fixed reheat
schedule (the first target: a Weheat Sparrow on ``Schedule``) a cycle is the time to the next scheduled reheat, which
is exactly what a lower target has to bridge. Per day the largest cycle counts; the advice covers the 95th percentile
of those over at least four weeks, plus a margin (a fifth more, or one usual shower when that is more), and is the
lowest whole degree at which the learned tank model (``model.estimate``) gives that from a full tank. Never below
the shower temperature + 7 K, never above what the tank is heated to now.

Pure: no Home Assistant here. ``TankAdvice`` owns the reheat spans it is fed and the cycles booked from them (with the
shower log as it was then: the log keeps two weeks, the cycles three months) and reaches the rest of the integration
only through ``AdviceHost``; the manager feeds it the reheats it reads from the history and hands it the clock."""
from __future__ import annotations

from datetime import date, timedelta
import logging
import math
from typing import Any, Callable, Protocol

from . import model
from .clock import Clock, at as _at
from .insights import ROOM_TEMP

_LOGGER = logging.getLogger(__name__)

DAYS_FIRST = 14                 # days with a booked cycle before there is a provisional advice (the busiest day)
DAYS_NEEDED = 28                # ... and before it is the advice proper (95 % of the days)
CYCLES_KEPT_DAYS = 90
SPANS_KEPT_DAYS = 20
SPAN_JOIN = 30                  # minutes: reheats this close are one (a reheat in pieces, a sensor gap in it)
CYCLE_MAX_HOURS = 72            # longer without a reheat is no daily pattern (holiday mode, the pump off)
CYCLE_SETTLE = 30               # minutes after a cycle ended before it is booked: the use running then is logged
PERCENTILE = 0.95
MARGIN_SHARE = 0.2              # margin: a fifth more ...
FLOOR_ABOVE_SHOWER = 7.0        # K: the outlet stays clearly hotter than the shower
RAN_OUT_SHARE = 0.05            # more days than this that ran out: the demand is not known, no lower advice
COP_GAIN = (0.015, 0.03)        # share less electricity per K lower target (heat pump COP), as a range
SCHEDULE_MIN_DAYS = 7
SCHEDULE_SHARE = 0.8            # days with a reheat starting within an hour of the usual hour: a fixed schedule
FULLS_MEDIAN = 5

# what can stand in the way of an advice, in the order it is checked
NO_BOTTOM, LEARNING_HEIGHTS, LEARNING, NO_FULL = "no_bottom_sensor", "learning_sensor_heights", "learning", "no_full_reheat"
RAN_OUT, LEGIONELLA, KEEP, OK = "ran_out", "legionella_overdue", "keep", "ok"
WAITING = (NO_BOTTOM, LEARNING_HEIGHTS, LEARNING, NO_FULL)       # no number yet


# --------------------------------------------------------------------------- pure helpers

def reheat_spans(rows: list) -> list[list[int]]:
    """Reheats as [start, end) in minutes since the epoch, from rows with a ``heating`` flag (model.Row)."""
    spans: list[list[int]] = []
    start = last = None
    for r in rows:
        if r.heating:
            if start is None:
                start = r.minute
            last = r.minute
        elif start is not None:
            spans.append([start, last + 1])
            start = None
    if start is not None:
        spans.append([start, last + 1])
    return merge_spans([], spans)


def merge_spans(old: list, new: list, join: int = SPAN_JOIN) -> list[list[int]]:
    """Both lists as one, sorted, with spans that overlap or lie within ``join`` minutes of each other joined."""
    out: list[list[int]] = []
    for s, e in sorted([int(x[0]), int(x[1])] for x in list(old) + list(new) if x and x[1] >= x[0]):
        if out and s - out[-1][1] <= join:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def percentile(values: list[float], q: float) -> float:
    """Nearest rank: the smallest value with at least a share ``q`` of the values at or below it."""
    s = sorted(values)
    return s[max(0, math.ceil(q * len(s)) - 1)]


def median(values: list[float]) -> float | None:
    s = sorted(values)
    if not s:
        return None
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def margin(need: float, typical: float) -> float:
    """Room on top of the 95th percentile: a fifth more, or one usual shower when that is more."""
    return max(MARGIN_SHARE * need, typical)


def lowest(lo: float, hi: float, fits: Callable[[int], bool]) -> int | None:
    """The lowest whole degree from ``lo`` up to ``hi`` (both included, rounded inwards) that fits."""
    for t in range(math.ceil(lo - 1e-9), math.floor(hi + 1e-9) + 1):
        if fits(t):
            return t
    return None


def schedule_kind(starts: dict[str, list[float]]) -> str:
    """``fixed`` when nearly every day has a reheat starting within an hour of the usual hour, else ``irregular``;
    ``unknown`` with less than a week. ``starts``: local day -> local hours (0-24) at which reheats started."""
    days = [hours for hours in starts.values() if hours]
    if len(days) < SCHEDULE_MIN_DAYS:
        return "unknown"
    count = [0] * 24
    for hours in days:
        for h in {int(x) % 24 for x in hours}:
            count[h] += 1
    usual = max(range(24), key=lambda h: count[h])
    near = lambda x: min(abs(x - usual), 24 - abs(x - usual)) <= 1.0
    hit = sum(1 for hours in days if any(near(x) for x in hours))
    return "fixed" if hit >= SCHEDULE_SHARE * len(days) else "irregular"


def cycle_demand(c: dict, kwh_per_minute: float, loss_minutes_per_h: float) -> float:
    """Shower minutes a cycle took from the tank: its showers, its other hot water and its standing loss."""
    other = c["other_kwh"] / kwh_per_minute if kwh_per_minute > 0 else 0.0
    return c["showers"] + other + loss_minutes_per_h * c["hours"]


def daily_peaks(cycles: list[dict], demand: Callable[[dict], float]) -> dict[str, float]:
    out: dict[str, float] = {}
    for c in cycles:
        out[c["day"]] = max(out.get(c["day"], 0.0), demand(c))
    return out


def savings(lower_by: float, ua: float | None, cop: float, elec_year: float | None, price: float | None,
            cop_known: bool) -> dict:
    """What a target ``lower_by`` K lower saves in a year: less standing loss (``ua`` W/K, through the tank COP
    ``cop``), and when the hot water COP is known the heat pump working at a lower temperature (``COP_GAIN`` of the
    hot water electricity ``elec_year`` per K, as a range). kWh electricity and, with a ``price`` per kWh, money."""
    standing_heat = ua * lower_by * 8.76 if ua else 0.0           # W/K x K x 8760 h / 1000
    standing = standing_heat / cop if cop > 0 else 0.0
    lo = hi = 0.0
    if cop_known and elec_year:
        lo, hi = elec_year * lower_by * COP_GAIN[0], elec_year * lower_by * COP_GAIN[1]
    kwh = [round(standing + lo), round(standing + hi)]
    return {"standing_heat_kwh": round(standing_heat), "standing_kwh": round(standing, 1),
            "cop_kwh": [round(lo), round(hi)] if cop_known and elec_year else None,
            "kwh": kwh, "cost": [round(kwh[0] * price), round(kwh[1] * price)] if price is not None else None}


# --------------------------------------------------------------------------- the part that keeps state

class AdviceHost(Protocol):
    """What the advice reads from the rest of the integration (the manager)."""
    bottom: str | None
    params: dict
    volume: float
    shower_temp: float
    ema_now: float | None
    estimate: model.Estimate | None
    ledger: Any                                 # ledger.ShowerLedger: the shower log, COP and price
    fill: Any                                   # fill.FillLevel: the tank after recent reheats
    legionella: Any                             # habits.Legionella
    heat: Any                                   # learning.HeatLoss: the measured heat-loss coefficient
    routine: Any                                # habits.Habits: the days the log is incomplete
    usage: Any                                  # usage.UseTracker: the run-outs

    def draw_flow(self) -> float | None: ...
    def request_save(self) -> None: ...


class TankAdvice:
    """The reheat spans and cycles the advice is built on, and the advice itself (``result``, kept until the next
    ``refresh``: at midnight, after the history was read, at startup)."""

    def __init__(self, host: AdviceHost, clock: Clock) -> None:
        self.h = host
        self.clock = clock
        self.spans: list[list[int]] = []
        self.cycles: list[dict] = []
        self.booked_until = 0                   # minute the last booked cycle ended (a reheat started)
        self.backfilled = False                 # the reheats of the whole history were read once
        self.result: dict = {"status": LEARNING, "advised": None, "days": 0, "days_needed": DAYS_FIRST}

    # ------------------------------------------------------------------ persistence
    def load(self, stored: dict | None) -> None:
        """What was stored; anything unreadable is dropped (the advice then learns again, nothing else breaks)."""
        if not isinstance(stored, dict):
            return
        try:
            self.spans = merge_spans([], [[int(x[0]), int(x[1])] for x in stored.get("spans") or []
                                          if isinstance(x, list) and len(x) == 2])
            self.cycles = [c for c in stored.get("cycles") or [] if _cycle_ok(c)]
            self.booked_until = int(stored.get("booked_until") or 0)
            self.backfilled = bool(stored.get("backfilled"))
        except (TypeError, ValueError):
            _LOGGER.warning("Stored data of the tank temperature advice is unreadable; it starts learning again")
            self.spans, self.cycles, self.booked_until, self.backfilled = [], [], 0, False

    def to_dict(self) -> dict:
        return {"spans": self.spans, "cycles": self.cycles, "booked_until": self.booked_until,
                "backfilled": self.backfilled}

    # ------------------------------------------------------------------ feeding
    def note_reheats(self, spans: list[list[int]], until: int, backfill: bool = False) -> None:
        """Reheats read from the history up to minute ``until``: book the cycles that ended, then refresh. A
        backfill counts as done once it found reheats (an empty history is tried again at the next start)."""
        try:
            self.spans = merge_spans(self.spans, spans)
            if backfill and spans:
                self.backfilled = True
            self._book(until)
            self._prune()
        except Exception:  # noqa: BLE001 - the advice must never break the learning it is fed from
            _LOGGER.exception("Could not book the reheat cycles for the tank temperature advice")
        self.refresh()
        self.h.request_save()

    def _local_day(self, minute: float) -> str:
        return self.clock.as_local(_at(minute)).date().isoformat()

    def _book(self, until: int) -> None:
        """Every cycle between two reheats whose closing reheat is over (it ended before ``until`` and a while
        ago) and that overlaps no booked cycle: the nightly windows overlap, and a backfill may come after them."""
        limit = min(until, self.clock.utcnow().timestamp() / 60 - CYCLE_SETTLE)
        for a, b in zip(self.spans, self.spans[1:]):
            start, end = a[1], b[0]
            if b[1] >= limit or end <= start:
                continue                        # the closing reheat may still be going on: its use is not all in
            if any(c["start"] < end and start < c["end"] for c in self.cycles):
                continue
            self.cycles.append(self._cycle(start, end, b[1]))
            self.booked_until = max(self.booked_until, end)
        self.cycles.sort(key=lambda c: c["start"])

    def _cycle(self, start: int, end: int, closed: int) -> dict:
        """The cycle from the end of a reheat (``start``) to the start of the next (``end``). Hot water used during
        that next reheat (until ``closed``) counts too: it was drawn from what was left, the reheat had only begun;
        so every use counts in exactly one cycle."""
        ledger = self.h.ledger
        showers = other = 0.0
        for e, logged in [(x, True) for x in ledger.log] + [(x, False) for x in ledger.other]:
            t = self.clock.parse(e.get("start") or "")
            if t is None or not start <= t.timestamp() / 60 < closed:
                continue
            if logged and e.get("kind", "shower") != "bath":
                showers += float(e.get("minutes") or 0.0)
            else:                               # a bath counts by its heat, like the tap and buckets (since_reheat)
                other += float(e.get("heat_kwh") or 0.0)
        first, last = self._local_day(start), self._local_day(end)
        days, d = [], self.clock.as_local(_at(start)).date()
        while d.isoformat() <= last:
            days.append(d.isoformat())
            d += timedelta(days=1)
        skip = set(self.h.routine.habits.get("skip", []))
        hours = (end - start) / 60
        why = None
        if not ledger.covered_from or first < ledger.covered_from:
            why = "before_log"                  # showers may be missing from the log
        elif any(x in skip for x in days):
            why = "log_incomplete"              # Home Assistant or the tank sensors were away
        elif hours > CYCLE_MAX_HOURS:
            why = "too_long"
        ran_out = any(start <= float(r.get("minute") or 0) <= closed for r in self.h.usage.run_outs)
        return {"start": start, "end": end, "day": last, "hours": round(hours, 2), "showers": round(showers, 1),
                "other_kwh": round(other, 3), "ran_out": ran_out, "valid": why is None, "why": why}

    def _prune(self) -> None:
        now = self.clock.utcnow().timestamp() / 60
        self.cycles = [c for c in self.cycles if c["end"] >= now - CYCLES_KEPT_DAYS * 1440]
        keep = [s for s in self.spans[:-1] if s[1] >= now - SPANS_KEPT_DAYS * 1440]
        self.spans = keep + self.spans[-1:]

    # ------------------------------------------------------------------ the advice
    def refresh(self) -> None:
        try:
            self.result = self._advise()
        except Exception:  # noqa: BLE001 - the advice must never break the integration
            _LOGGER.exception("Could not compute the tank temperature advice")

    def current_target(self) -> float | None:
        """What the tank is heated to now: the median top after the last few daily reheats, so a weekly legionella
        heat-up does not move it. None with fewer than three: one reheat may be that legionella heat-up."""
        tops = [float(x["state"][0]) for x in self.h.fill.fulls[-FULLS_MEDIAN:]
                if isinstance(x, dict) and isinstance(x.get("state"), list) and x["state"]
                and isinstance(x["state"][0], (int, float))]
        return round(median(tops), 1) if len(tops) >= 3 else None

    def _schedule(self) -> str:
        starts: dict[str, list[float]] = {}
        for s, _e in self.spans:
            t = self.clock.as_local(_at(s))
            starts.setdefault(t.date().isoformat(), []).append(t.hour + t.minute / 60)
        return schedule_kind(starts)

    def _advise(self) -> dict:
        h, p = self.h, self.h.params
        geo = p.get("geo")
        current = self.current_target()
        valid = [c for c in self.cycles if c.get("valid")]
        days = len({c["day"] for c in valid})
        provisional = days < DAYS_NEEDED
        base = {"advised": None, "current": current, "lower_by": None, "days": days,
                "days_needed": DAYS_FIRST if days < DAYS_FIRST else DAYS_NEEDED, "provisional": provisional,
                "schedule": self._schedule(), "tank_set": geo is not None,
                "sensor_heights_learned": None if not geo or not geo.get("learn") else min(geo.get("n", 0), model.GEO_MIN_DRAWS),
                "sensor_heights_needed": model.GEO_MIN_DRAWS, "legionella_overdue": h.legionella.overdue(),
                "cycles": len(valid)}
        if not h.bottom:
            return {**base, "status": NO_BOTTOM}            # without a bottom sensor showers are not seen
        # what is still being learned first (the card says so), then what the tank is heated to
        if geo and geo.get("learn") and geo.get("n", 0) < model.GEO_MIN_DRAWS:
            return {**base, "status": LEARNING_HEIGHTS}     # an advice on a misjudged tank is worse than none
        if days < DAYS_FIRST:
            return {**base, "status": LEARNING}
        if current is None:
            return {**base, "status": NO_FULL}

        now = self.clock.now()
        month, doy, ema = now.month, now.timetuple().tm_yday, h.ema_now
        shower = h.shower_temp
        typical = float(p["duration"]["v"])
        cold = model.cold_for(p, month, doy, ema)
        per_minute = model.shower_minute(p, cold, shower, h.volume)
        kwh_per_minute = per_minute * h.volume * model.CP
        ua = h.heat.loss.get("ua_recent")
        ua_source = "measured" if ua else "model"
        if not ua and current > ROOM_TEMP + 5:          # the learned standing loss at today's target, as W/K
            ua = p["loss"]["v"] * h.volume * model.CP * 1000 / (current - ROOM_TEMP)

        def loss_per_h(t: float) -> float:              # shower minutes lost per hour by a tank at t
            k_h = ua * (t - ROOM_TEMP) / (h.volume * model.CP * 1000) if ua else p["loss"]["v"]
            return max(0.0, k_h) / per_minute

        def capacity(t: float, m: int = month, d: int = doy, e: float | None = ema) -> float:
            return model.estimate(p, t, t, volume=h.volume, shower_temp=shower, month=m, doy=d, ema=e, hot=t,
                                  draw_flow=h.draw_flow()).minutes

        def need(t: float) -> tuple[float, float]:
            peak = percentile(list(daily_peaks(valid, lambda c: cycle_demand(c, kwh_per_minute, loss_per_h(t))).values()),
                              1.0 if provisional else PERCENTILE)   # too few days for a 95 %: the busiest
            return peak, margin(peak, typical)

        sensed = h.estimate.shower_temp if h.estimate is not None else shower
        floor = max(shower, sensed) + FLOOR_ABOVE_SHOWER
        top = math.floor(current + 0.5)             # 52.5 is 53 (round() would make it 52)
        best = lowest(floor, top, lambda t: capacity(t) >= sum(need(t)))
        # the coldest month's mains water: what the advice would be in winter
        wm = min(range(1, 13), key=lambda m: model.cold_for(p, m, m * 30 - 15, None))
        winter = lowest(floor, top, lambda t: capacity(t, wm, wm * 30 - 15, None) >= sum(need(t)))

        ran_out_days = len({c["day"] for c in valid if c.get("ran_out")})
        status = OK
        if ran_out_days > RAN_OUT_SHARE * days:
            status = RAN_OUT                            # those days needed more than was there: not known how much
        elif base["legionella_overdue"]:
            status = LEGIONELLA
        elif best is None:
            status = KEEP
        advised = best if status == OK else top
        lower_by = top - advised
        peak, room = need(advised)
        out = {**base, "status": status, "advised": advised, "lower_by": lower_by,
               "advised_winter": winter if status == OK else top,
               "needed_minutes": round(peak, 1), "margin_minutes": round(room, 1),
               "full_minutes_now": round(capacity(top), 1), "full_minutes_advised": round(capacity(advised), 1),
               "typical_full_minutes": _round(h.fill.typical_full()),
               "floor": round(floor, 1), "ran_out_days": ran_out_days, "cold_water": round(cold, 1),
               "heat_loss_w_per_k": round(ua, 2) if ua else None, "heat_loss_source": ua_source,
               "saving": None}
        if lower_by >= 1:
            out["saving"] = self._saving(lower_by, ua)
        return out

    def _saving(self, lower_by: float, ua: float | None) -> dict:
        h, ledger = self.h, self.h.ledger
        cop = ledger.cop(h)
        cop_known = ledger.cop_heat_pump(h)[1] in ("learned", "manual")
        # the hot water electricity in a year: what the log holds (up to two weeks, complete days) and standing loss
        elec_year = None
        if ledger.covered_from:
            start = max(self.clock.now().date() - timedelta(days=14), date.fromisoformat(ledger.covered_from))
            days = (self.clock.now().date() - start).days
            if days >= 7:
                key = start.isoformat()
                today = self.clock.now().date().isoformat()
                used = sum(float(e.get("electricity_kwh") or 0.0) for e in ledger.log + ledger.other
                           if key <= (e.get("start") or "")[:10] < today)
                standing = h.fill.standing_loss_per_day()["kwh_electricity"]
                elec_year = (used / days + standing) * 365
        price = None
        if ledger.tank_price is not None:
            price = ledger.tank_price * cop                 # per kWh of heat in the tank -> per kWh electricity
        else:
            p, _ = ledger.price_now(h)
            price = p
        out = savings(lower_by, ua, cop, elec_year, price, cop_known)
        out["electricity_kwh_year"] = round(elec_year) if elec_year else None
        out["cop_source"] = ledger.cop_heat_pump(h)[1]
        return out

    # ------------------------------------------------------------------ for the entities and the diagnostics
    def card(self) -> dict:
        """The few values the card shows."""
        r = self.result
        s = r.get("saving") or {}
        return {"status": r.get("status"), "advised": r.get("advised"), "current": r.get("current"),
                "lower_by": r.get("lower_by"), "days": r.get("days"), "days_needed": r.get("days_needed"),
                "provisional": r.get("provisional"),
                "sensor_heights_learned": r.get("sensor_heights_learned"),
                "sensor_heights_needed": r.get("sensor_heights_needed"),
                "tank_set": r.get("tank_set"), "saving_kwh": s.get("kwh"), "saving_cost": s.get("cost")}

    def diagnostics(self) -> dict:
        return {"result": self.result, "cycles": self.cycles, "spans": self.spans[-30:],
                "booked_until": self.booked_until, "backfilled": self.backfilled}


def _cycle_ok(c) -> bool:
    """A stored cycle with what the advice reads from it."""
    if not isinstance(c, dict) or not isinstance(c.get("day"), str):
        return False
    return all(isinstance(c.get(k), (int, float)) and not isinstance(c.get(k), bool)
               for k in ("start", "end", "hours", "showers", "other_kwh"))


def _round(v: float | None, d: int = 1) -> float | None:
    return round(v, d) if v is not None else None
