"""The tank temperature advice (advice.py, #15) without Home Assistant: reheat spans from the history, cycles booked
from them with the shower log, and the advice from those cycles and the learned tank model. A household with a fixed
reheat schedule (the first target: a heat pump on a daily schedule) is played over five weeks with a stand-in host."""
from __future__ import annotations

import importlib
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(__file__)
PKG_DIR = os.path.join(HERE, "..", "custom_components", "shower_time")


def _load(name: str):
    if "st_pure" not in sys.modules:
        pkg = types.ModuleType("st_pure")
        pkg.__path__ = [PKG_DIR]
        sys.modules["st_pure"] = pkg
    return importlib.import_module(f"st_pure.{name}")


advice = _load("advice")
model = _load("model")
clock = _load("clock")

TZ = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=TZ)


def _min(t: datetime) -> int:
    return int(t.timestamp() // 60)


class _Row:
    def __init__(self, minute: int, heating: bool) -> None:
        self.minute, self.heating = minute, heating


class _Ledger:
    def __init__(self) -> None:
        self.log: list[dict] = []
        self.other: list[dict] = []
        self.covered_from: str | None = None
        self.tank_price: float | None = 0.10           # per kWh of heat in the tank
        self.cop_source = "learned"

    def cop(self, h) -> float:
        return 2.5

    def cop_heat_pump(self, h) -> tuple[float, str]:
        return 2.8, self.cop_source

    def price_now(self, h):
        return 0.25, "EUR"


class _Fill:
    def __init__(self, top: float) -> None:
        self.fulls = [{"at": "x", "state": [top, top - 1.0], "avg": top} for _ in range(5)]
        self.full_ref_state = [top, top - 1.0]

    def typical_full(self):
        return 30.0

    def standing_loss_per_day(self) -> dict:
        return {"kwh_electricity": 0.4}


class _Host:
    def __init__(self, top: float = 60.0, learn_heights: bool = False) -> None:
        self.bottom = "sensor.tank_bottom"
        self.params = model.new_params("generic")
        self.params["geo"] = model.new_geometry("weheat_wbl200", None, learn_heights)
        self.volume = 200.0
        self.shower_temp = 38.0
        self.ema_now = None
        self.estimate = None
        self.ledger = _Ledger()
        self.fill = _Fill(top)
        self.legionella = types.SimpleNamespace(overdue=lambda: False)
        self.heat = types.SimpleNamespace(loss={"ua_recent": 1.5})
        self.routine = types.SimpleNamespace(habits={"skip": []})
        self.usage = types.SimpleNamespace(run_outs=[])
        self.saves = 0

    def draw_flow(self):
        return None

    def request_save(self) -> None:
        self.saves += 1


def _household(host: _Host, days: int, showers=((7, 8.0), (21, 8.0)), reheat_hour: int = 13) -> list[list[int]]:
    """``days`` days up to yesterday with a reheat every day from ``reheat_hour`` for an hour and these showers
    (hour, minutes) in the log; returns the reheat spans."""
    spans = []
    first = (NOW - timedelta(days=days)).replace(hour=0, minute=0)
    host.ledger.covered_from = first.date().isoformat()
    for i in range(days + 1):
        day = first + timedelta(days=i)
        r = day.replace(hour=reheat_hour)
        if r < NOW:
            spans.append([_min(r), _min(r) + 60])
        for hour, minutes in showers:
            t = day.replace(hour=hour)
            if t < NOW - timedelta(hours=1):
                host.ledger.log.append({"start": t.isoformat(timespec="minutes"), "kind": "shower",
                                        "minutes": minutes, "heat_kwh": 1.0, "electricity_kwh": 0.4})
    return spans


def _advice(host: _Host, spans: list, now: datetime = NOW):
    a = advice.TankAdvice(host, clock.FixedZoneClock(TZ, lambda: now.astimezone(timezone.utc)))
    a.note_reheats(spans, _min(now), backfill=True)
    return a


# --------------------------------------------------------------------------- pure helpers

def test_reheat_spans_from_rows_join_pieces_close_together() -> None:
    flags = [0] * 10 + [1] * 30 + [0] * 10 + [1] * 5 + [0] * 100 + [1] * 20
    rows = [_Row(1000 + i, bool(f)) for i, f in enumerate(flags)]
    assert advice.reheat_spans(rows) == [[1010, 1055], [1155, 1175]]   # 10 minutes apart: one reheat
    assert advice.merge_spans([[0, 10]], [[5, 20], [100, 110], [130, 140]]) == [[0, 20], [100, 140]]


def test_percentile_margin_and_lowest() -> None:
    vals = list(range(1, 29))                              # 28 days: the 95th percentile is the 27th
    assert advice.percentile(vals, 0.95) == 27
    assert advice.margin(20.0, 8.0) == 8.0                 # one shower is more than a fifth
    assert advice.margin(50.0, 8.0) == 10.0
    assert advice.lowest(45.0, 60.4, lambda t: t >= 52) == 52
    assert advice.lowest(45.0, 60.4, lambda t: False) is None
    assert advice.lowest(45.2, 46.0, lambda t: True) == 46  # never below the floor


def test_schedule_kind() -> None:
    fixed = {f"2026-12-{d:02d}": [13.0 + (d % 2) * 0.5] for d in range(1, 15)}
    assert advice.schedule_kind(fixed) == "fixed"
    smart = {f"2026-12-{d:02d}": [float((d * 5) % 24)] for d in range(1, 15)}
    assert advice.schedule_kind(smart) == "irregular"
    assert advice.schedule_kind({"2026-12-01": [13.0]}) == "unknown"
    near_midnight = {f"2026-12-{d:02d}": [23.5 if d % 2 else 0.2] for d in range(1, 15)}
    assert advice.schedule_kind(near_midnight) == "fixed"   # 23:30 and 00:12 are an hour apart, not 23


def test_savings() -> None:
    s = advice.savings(10, ua=1.5, cop=2.5, elec_year=500.0, price=0.25, cop_known=True)
    assert s["standing_heat_kwh"] == 131                   # 1.5 W/K x 10 K x 8760 h
    assert s["cop_kwh"] == [75, 150]
    assert s["kwh"] == [round(52.56 + 75), round(52.56 + 150)]
    assert s["cost"] == [round(s["kwh"][0] * 0.25), round(s["kwh"][1] * 0.25)]
    unknown = advice.savings(10, ua=1.5, cop=2.5, elec_year=500.0, price=None, cop_known=False)
    assert unknown["cop_kwh"] is None and unknown["cost"] is None and unknown["kwh"] == [53, 53]


# --------------------------------------------------------------------------- a household on a fixed schedule

def test_fixed_schedule_household_gets_a_lower_target_with_savings() -> None:
    host = _Host(top=60.0)
    a = _advice(host, _household(host, 35))
    r = a.result
    assert r["status"] == "ok", r
    assert r["schedule"] == "fixed"
    assert r["days"] >= 28
    assert 45 <= r["advised"] < 60
    assert r["lower_by"] == 60 - r["advised"]
    # it fits: a full tank at the advice gives what the worst days needed plus the margin, one degree less does not
    assert r["full_minutes_advised"] >= r["needed_minutes"] + r["margin_minutes"]
    if r["advised"] > r["floor"] + 1:
        below = model.estimate(host.params, r["advised"] - 1, r["advised"] - 1, volume=200, shower_temp=38,
                               month=NOW.month, doy=NOW.timetuple().tm_yday, hot=r["advised"] - 1).minutes
        assert below < r["needed_minutes"] + r["margin_minutes"] + 1.0
    assert r["margin_minutes"] >= 8.0                        # at least one usual shower
    s = r["saving"]
    assert s["kwh"][0] > 0 and s["kwh"][1] > s["kwh"][0] and s["cost"] is not None
    assert r["advised_winter"] >= r["advised"]               # colder mains water: never a lower advice in winter
    card = a.card()
    assert card["advised"] == r["advised"] and card["saving_cost"] == s["cost"]


def test_more_showers_need_a_higher_target() -> None:
    light, heavy = _Host(), _Host()
    a = _advice(light, _household(light, 35, showers=((7, 6.0),)))
    b = _advice(heavy, _household(heavy, 35, showers=((7, 9.0), (7, 9.0), (21, 9.0))))
    assert a.result["status"] == "ok" and b.result["status"] in ("ok", "keep")
    assert b.result["advised"] > a.result["advised"]


def test_too_much_demand_keeps_the_current_target() -> None:
    host = _Host(top=55.0)
    a = _advice(host, _household(host, 35, showers=((7, 15.0), (8, 15.0), (21, 15.0))))
    assert a.result["status"] == "keep"
    assert a.result["advised"] == 55 and a.result["lower_by"] == 0 and a.result["saving"] is None


def test_too_few_days_is_still_learning() -> None:
    host = _Host()
    a = _advice(host, _household(host, 12))
    assert a.result["status"] == "learning"
    assert a.result["advised"] is None and 8 <= a.result["days"] < 14
    assert a.result["days_needed"] == 14 and a.card()["days_needed"] == 14


def _busy_day(host: _Host, days_ago: int) -> None:
    """One day with an extra short shower (a visitor)."""
    t = (NOW - timedelta(days=days_ago)).replace(hour=18, minute=0)
    host.ledger.log.append({"start": t.isoformat(timespec="minutes"), "kind": "shower",
                            "minutes": 4.0, "heat_kwh": 0.5, "electricity_kwh": 0.2})


def test_from_two_weeks_a_provisional_advice_on_the_busiest_day() -> None:
    host = _Host()
    spans = _household(host, 20)
    _busy_day(host, 5)
    a = _advice(host, spans)
    r = a.result
    assert r["status"] == "ok" and r["provisional"] is True, r
    assert 14 <= r["days"] < 28 and r["days_needed"] == 28
    assert a.card()["provisional"] is True
    # the busiest day sets it: the same household without that day needs less
    calm = _Host()
    c = _advice(calm, _household(calm, 20)).result
    assert r["needed_minutes"] > c["needed_minutes"] and r["advised"] >= c["advised"]


def test_in_the_first_weeks_one_day_that_ran_out_stops_a_lower_target() -> None:
    # under 20 days one day is more than 5 %: how much that day needed is not known, so no lower advice yet
    host = _Host()
    spans = _household(host, 16)
    host.usage.run_outs = [{"minute": _min(NOW - timedelta(days=4, hours=3))}]
    r = _advice(host, spans).result
    assert r["provisional"] is True and r["ran_out_days"] == 1
    assert r["status"] == "ran_out" and r["advised"] == 60


def test_after_four_weeks_one_busy_day_no_longer_sets_the_advice() -> None:
    host = _Host()
    spans = _household(host, 35)
    _busy_day(host, 5)
    r = _advice(host, spans).result
    calm = _Host()
    c = _advice(calm, _household(calm, 35)).result
    assert r["status"] == "ok" and r["provisional"] is False and r["days_needed"] == 28
    assert r["needed_minutes"] == c["needed_minutes"]          # the 95 %: one day in a month may need more


def test_no_advice_while_the_sensor_heights_are_learned() -> None:
    host = _Host(learn_heights=True)
    host.params["geo"]["n"] = 2
    a = _advice(host, _household(host, 35))
    assert a.result["status"] == "learning_sensor_heights"
    assert a.result["advised"] is None and a.result["sensor_heights_learned"] == 2
    host.params["geo"]["n"] = model.GEO_MIN_DRAWS            # learned: the advice is there
    a.refresh()
    assert a.result["status"] == "ok"


def test_without_tank_heights_there_is_advice_with_the_simple_model() -> None:
    host = _Host()
    host.params.pop("geo")
    a = _advice(host, _household(host, 35))
    assert a.result["status"] in ("ok", "keep") and a.result["tank_set"] is False


def test_legionella_overdue_gives_no_lower_target() -> None:
    host = _Host()
    host.legionella = types.SimpleNamespace(overdue=lambda: True)
    a = _advice(host, _household(host, 35))
    assert a.result["status"] == "legionella_overdue"
    assert a.result["advised"] == 60 and a.result["saving"] is None


def test_days_that_ran_out_stop_a_lower_target() -> None:
    host = _Host()
    spans = _household(host, 35)
    host.usage.run_outs = [{"minute": _min(NOW - timedelta(days=d, hours=3))} for d in (3, 6, 9)]
    a = _advice(host, spans)
    assert a.result["status"] == "ran_out" and a.result["ran_out_days"] == 3 and a.result["advised"] == 60


def test_cycles_outside_the_log_or_too_long_do_not_count() -> None:
    host = _Host()
    spans = _household(host, 35)
    host.ledger.covered_from = (NOW - timedelta(days=30)).date().isoformat()
    skipped = (NOW - timedelta(days=10)).date().isoformat()
    host.routine.habits["skip"] = [skipped]
    spans = [s for s in spans if not (_min(NOW - timedelta(days=5)) - 1440 < s[0] < _min(NOW - timedelta(days=2)))]
    a = _advice(host, spans)
    why = {c["why"] for c in a.cycles if not c["valid"]}
    assert why == {"before_log", "log_incomplete", "too_long"}
    assert all(c["day"] != skipped for c in a.cycles if c["valid"])


def test_cycles_are_booked_once_and_a_running_cycle_waits() -> None:
    host = _Host()
    spans = _household(host, 35)
    a = _advice(host, spans)
    n = len(a.cycles)
    a.note_reheats(spans[-3:], _min(NOW))                   # the same reheats again (the nightly overlap)
    assert len(a.cycles) == n
    assert a.cycles[-1]["end"] == spans[-1][0]              # since the last reheat: not over yet
    restored = advice.TankAdvice(host, a.clock)
    restored.load(a.to_dict())
    assert restored.cycles == a.cycles and restored.booked_until == a.booked_until and restored.backfilled


def test_demand_counts_baths_and_taps_by_heat() -> None:
    host = _Host()
    spans = _household(host, 35, showers=())
    day = (NOW - timedelta(days=4)).replace(hour=19, minute=0)
    host.ledger.log.append({"start": day.isoformat(timespec="minutes"), "kind": "bath", "minutes": 12.0,
                            "heat_kwh": 4.0, "electricity_kwh": 1.6})
    host.ledger.other.append({"start": day.replace(hour=20).isoformat(timespec="minutes"), "kind": "tap",
                              "minutes": 2.0, "heat_kwh": 0.5, "electricity_kwh": 0.2})
    a = _advice(host, spans)
    c = next(c for c in a.cycles if c["start"] <= _min(day) < c["end"])
    assert c["showers"] == 0.0 and c["other_kwh"] == 4.5


def test_a_broken_input_never_raises() -> None:
    host = _Host()
    a = _advice(host, _household(host, 35))
    good = a.result
    host.params = {}                                        # anything going wrong inside keeps the last advice
    a.refresh()
    assert a.result is good


# --------------------------------------------------------------------------- what the review asked for

def test_unreadable_stored_data_starts_again() -> None:
    host = _Host()
    a = advice.TankAdvice(host, clock.FixedZoneClock(TZ, lambda: NOW.astimezone(timezone.utc)))
    a.load({"spans": [["x", 1]], "cycles": [{"day": "2026-12-01"}], "booked_until": "y", "backfilled": True})
    assert a.spans == [] and a.cycles == [] and a.booked_until == 0 and not a.backfilled
    a.load({"spans": [[10, 20]], "booked_until": 5,
            "cycles": [{"day": "2026-12-01"}, {"day": "2026-12-02", "start": 1, "end": 2, "hours": 1.0,
                                                "showers": 8.0, "other_kwh": 0.0}]})
    assert a.spans == [[10, 20]] and len(a.cycles) == 1   # the cycle without its numbers is left out


def test_bad_log_entries_never_break_the_learning_it_is_fed_from() -> None:
    host = _Host()
    spans = _household(host, 35)
    host.ledger.log.append({"start": (NOW - timedelta(days=3)).isoformat(), "kind": "shower", "minutes": "x"})
    a = advice.TankAdvice(host, clock.FixedZoneClock(TZ, lambda: NOW.astimezone(timezone.utc)))
    a.note_reheats(spans, _min(NOW), backfill=True)        # does not raise
    assert host.saves == 1


def test_a_backfill_after_the_nightly_run_still_books_the_older_cycles() -> None:
    host = _Host()
    spans = _household(host, 35)
    a = advice.TankAdvice(host, clock.FixedZoneClock(TZ, lambda: NOW.astimezone(timezone.utc)))
    a.note_reheats(spans[-3:], _min(NOW))                   # the nightly run came first
    assert len(a.cycles) == 2
    a.note_reheats(spans, _min(NOW), backfill=True)
    assert len(a.cycles) == len(spans) - 1
    starts = [c["start"] for c in a.cycles]
    assert starts == sorted(set(starts))                    # each cycle once, in order
    a.note_reheats([], _min(NOW), backfill=True)            # an empty backfill does not count as done
    b = advice.TankAdvice(host, a.clock)
    b.note_reheats([], _min(NOW), backfill=True)
    assert not b.backfilled


def test_a_reheat_still_going_on_closes_no_cycle() -> None:
    host = _Host()
    spans = _household(host, 35)
    last = spans[-1]
    a = advice.TankAdvice(host, clock.FixedZoneClock(TZ, lambda: NOW.astimezone(timezone.utc)))
    a.note_reheats(spans, last[1])                          # the history ends while the last reheat runs
    assert a.cycles[-1]["end"] == spans[-2][0]


def test_hot_water_drawn_during_the_closing_reheat_counts_once() -> None:
    host = _Host()
    spans = _household(host, 35, showers=())
    during = datetime.fromtimestamp(spans[-5][0] * 60 + 600, timezone.utc).astimezone(TZ)   # 10 min into a reheat
    host.ledger.log.append({"start": during.isoformat(timespec="minutes"), "kind": "shower", "minutes": 9.0,
                            "heat_kwh": 1.0, "electricity_kwh": 0.4})
    a = _advice(host, spans)
    assert sum(c["showers"] for c in a.cycles) == 9.0
    c = next(c for c in a.cycles if c["end"] == spans[-5][0])
    assert c["showers"] == 9.0


def test_no_target_known_from_fewer_than_three_full_reheats() -> None:
    host = _Host()
    host.fill.fulls = host.fill.fulls[:2]                   # e.g. one of them the legionella heat-up
    a = _advice(host, _household(host, 35))
    assert a.result["status"] == "no_full_reheat" and a.result["advised"] is None


def test_the_current_target_rounds_half_up() -> None:
    host = _Host(top=52.5)
    a = _advice(host, _household(host, 35, showers=((7, 15.0), (8, 15.0), (21, 15.0))))
    assert a.result["status"] == "keep" and a.result["advised"] == 53
