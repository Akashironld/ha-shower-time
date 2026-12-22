"""Tests for insights.py: shower habits, today's forecast and heat-loss / leak watching."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "shower_time"))

import insights  # noqa: E402
import model  # noqa: E402

UTC = timezone.utc


def local_of(minute: int) -> datetime:
    return datetime.fromtimestamp(minute * 60, UTC)          # tests run in UTC "local" time


# --------------------------------------------------------------------------- habits

def test_minutes_by_hour_spreads_a_shower_over_the_hours_it_covers():
    out = insights.minutes_by_hour([(21.5, 10), (21.9, 12)])     # 21:30-21:40 and 21:54-22:06
    assert round(out[21], 2) == round(10 + 6, 2)
    assert round(out[22], 2) == 6
    assert sum(out) == 22


def evening_habits(days: int, start_hour: float = 21.5, minutes: float = 15) -> dict:
    h = insights.new_habits()
    day = datetime(2026, 9, 1)
    for i in range(days):
        d = day + timedelta(days=i)
        insights.add_day(h, d.weekday(), d.date().isoformat(), insights.minutes_by_hour([(start_hour, minutes)]))
    return h


def test_habits_need_a_week():
    assert not insights.habits_ready(evening_habits(6))
    assert insights.habits_ready(evening_habits(7))


def test_expected_follows_the_habit_and_weekdays_take_over():
    h = evening_habits(28)
    exp = insights.expected_by_hour(h, 2)
    assert abs(exp[21] - 15) < 0.01 and sum(exp) - exp[21] < 0.01
    # Saturdays (weekday 5) change to a morning shower: the Saturday profile follows within a few weeks,
    # other days stay in the evening
    sat = datetime(2026, 9, 26)
    for i in range(4):
        d = sat + timedelta(days=7 * i)
        insights.add_day(h, 5, d.date().isoformat(), insights.minutes_by_hour([(9.0, 15)]))
    sat_now = insights.expected_by_hour(h, 5)
    assert sat_now[9] > 5                                          # about half way after four Saturdays
    assert insights.expected_by_hour(h, 2)[21] > 13               # the other days hardly change


# --------------------------------------------------------------------------- forecast

def test_forecast_enough_and_not_enough():
    h = evening_habits(14)
    wd = datetime(2026, 9, 15).weekday()
    ok = insights.forecast(h, weekday=wd, hour=18.0, minutes_now=40, per_minute=0.15, loss_k_h=0.27, typical=10)
    assert ok.enough and ok.runs_out_at is None and abs(ok.expected_minutes - 15) < 0.1
    assert abs(ok.next_shower_at - 3.0) < 0.01                   # 21:00 hour starts in 3 h
    short = insights.forecast(h, weekday=wd, hour=18.0, minutes_now=12, per_minute=0.15, loss_k_h=0.27, typical=10)
    assert not short.enough
    assert 21.0 <= short.runs_out_at < 22.0                       # during the usual evening shower
    after = insights.forecast(h, weekday=wd, hour=22.5, minutes_now=3, per_minute=0.15, loss_k_h=0.27, typical=10)
    assert after.enough and after.expected_minutes == 0           # the showers of today are done


def test_forecast_counts_standing_loss():
    h = evening_habits(14)
    wd = datetime(2026, 9, 15).weekday()
    # 16 minutes now covers 15 minutes at 21:00 only without loss; 0.27 K/h at 0.15 K/min = 1.8 min/h lost
    with_loss = insights.forecast(h, weekday=wd, hour=8.0, minutes_now=16, per_minute=0.15, loss_k_h=0.27, typical=10)
    no_loss = insights.forecast(h, weekday=wd, hour=8.0, minutes_now=16, per_minute=0.15, loss_k_h=0.0, typical=10)
    assert no_loss.enough and not with_loss.enough


# --------------------------------------------------------------------------- heat loss and leaks

def cooling_rows(start_minute: int, hours: float, top0: float, bottom0: float, ua: float, volume: float = 200,
                 leak_l_h: float = 0.0, room: float = 20.0) -> list[model.Row]:
    """An evenly hot tank cooling through its insulation (UA W/K), optionally with a hot tap dripping
    (cold water of 12 °C entering at the bottom, cooling the bottom layer)."""
    rows, top, bot = [], top0, bottom0
    for i in range(int(hours * 60)):
        rows.append(model.Row(minute=start_minute + i, top=round(top, 1), bottom=round(bot, 1), heating=False))
        mean = (top + bot) / 2
        k = ua / (volume * model.CP * 1000) / 60                  # 1/min
        top -= k * (top - room)
        bot -= k * (bot - room)
        if leak_l_h:
            bot -= leak_l_h / 60 * (bot - 12) / (volume * 0.15)   # the cold water mixes into the bottom 15 %
        _ = mean
    return rows


def test_loss_coefficient_is_recovered_and_independent_of_tank_temperature():
    m0 = int(datetime(2026, 10, 1, 1, 0, tzinfo=UTC).timestamp() // 60)
    hot = insights.loss_samples(cooling_rows(m0, 6, 64, 63.5, ua=2.0), volume=200, local_of=local_of)
    m1 = int(datetime(2026, 10, 2, 1, 0, tzinfo=UTC).timestamp() // 60)
    warm = insights.loss_samples(cooling_rows(m1, 6, 50, 49, ua=2.0), volume=200, local_of=local_of)
    assert len(hot) == 1 and len(warm) == 1
    assert abs(hot[0].ua - 2.0) < 0.15 and abs(warm[0].ua - 2.0) < 0.2
    assert hot[0].rate > warm[0].rate                             # hotter tank loses faster, same coefficient


def test_taps_reheats_and_uneven_tanks_are_not_measured():
    m0 = int(datetime(2026, 10, 1, 0, 0, tzinfo=UTC).timestamp() // 60)
    rows = cooling_rows(m0, 8, 60, 59.5, ua=2.0)
    for r in rows[150:153]:                                        # a hand wash at 02:30
        r.bottom -= 1.0
    for r in rows[153:]:
        r.bottom -= 1.0
    s = insights.quiet_stretches(rows)
    assert all(not (seg[0].minute <= m0 + 150 + 60 <= seg[-1].minute) for seg in s)   # settles for an hour after
    uneven = cooling_rows(m0, 8, 60, 30, ua=2.0)
    assert insights.loss_samples(uneven, volume=200, local_of=local_of) == []
    heating = cooling_rows(m0, 8, 60, 59.5, ua=2.0)
    for r in heating:
        r.heating = True
    assert insights.loss_samples(heating, volume=200, local_of=local_of) == []


def sample(day: int, ua: float, top_rate: float = 0.30, bottom_rate: float = 0.29) -> dict:
    return {"day": "2026-10-%02d" % day, "hours": 6.0, "average": 58.0, "rate": 0.3, "top_rate": top_rate,
            "bottom_rate": bottom_rate, "ua": ua}


def test_loss_status_normal_noise_is_not_an_alarm():
    noisy = [1.78, 1.90, 1.94, 2.07, 1.99, 2.07, 1.85, 2.01, 1.92, 2.05, 1.97, 2.10, 1.88, 2.06]   # ±7 % like a real tank
    st = insights.loss_status([sample(i + 1, u) for i, u in enumerate(noisy)])
    assert st["ready"] and not st["raised"] and not st["leak_like"]


def test_loss_status_raised_insulation_and_leak():
    base = [sample(i + 1, 2.0) for i in range(10)]
    worse = base + [sample(11 + i, 2.9) for i in range(4)]
    st = insights.loss_status(worse)
    assert st["raised"] and not st["leak_like"] and st["ratio"] > 1.4
    leak = base + [sample(11 + i, 2.9, top_rate=0.30, bottom_rate=0.75) for i in range(4)]
    st = insights.loss_status(leak)
    assert st["raised"] and st["leak_like"]
    one_bad_night = base + [sample(11, 2.0), sample(12, 3.0), sample(13, 2.0), sample(14, 2.0)]
    assert not insights.loss_status(one_bad_night)["raised"]


def test_slow_drip_shows_in_the_cooling_pattern():
    m = int(datetime(2026, 10, 1, 1, 0, tzinfo=UTC).timestamp() // 60)
    samples = []
    for d in range(14):
        leak = 0.5 if d >= 10 else 0.0                             # a hot tap starts dripping 0.5 L/h on day 11
        rows = cooling_rows(m + d * 1440, 6, 62, 61.6, ua=1.9, leak_l_h=leak)
        samples += insights.loss_samples(rows, volume=200, local_of=local_of)
    st = insights.loss_status(insights.merge_samples([], samples))
    assert st["ready"] and st["leak_like"]
    assert st["bottom_share_recent"] > 2 * st["bottom_share_baseline"]


def test_drip_at_night_is_seen_from_the_first_nights():
    m = int(datetime(2026, 10, 1, 0, 0, tzinfo=UTC).timestamp() // 60)
    healthy, dripping = [], []
    for d in range(4):
        healthy += insights.night_drips(cooling_rows(m + d * 1440, 6, 62, 61.6, ua=1.9), local_of=local_of)
        dripping += insights.night_drips(cooling_rows(m + d * 1440, 6, 62, 61.6, ua=1.9, leak_l_h=5.0), local_of=local_of)
    assert not insights.drip_status(insights.merge_drips([], healthy))
    assert insights.drip_status(insights.merge_drips([], dripping))


def test_a_tap_at_night_is_not_a_drip():
    m = int(datetime(2026, 10, 1, 0, 0, tzinfo=UTC).timestamp() // 60)
    nights = []
    for d in range(4):
        rows = cooling_rows(m + d * 1440, 6, 62, 61.6, ua=1.9)
        for r in rows[150:]:                                        # 02:30: someone washes their hands, -2 K at once
            r.bottom -= 2.0
        nights += insights.night_drips(rows, local_of=local_of)
    assert not insights.drip_status(insights.merge_drips([], nights))


def test_real_tank_measurements():
    """Six days of a real Weheat 200 L tank (Oct 2026): consistent coefficient, top and bottom cool together."""
    real = [(1.783, 0.29, 0.251), (1.903, 0.299, 0.268), (1.936, 0.316, 0.273), (2.067, 0.385, 0.382),
            (1.991, 0.256, 0.272), (2.072, 0.371, 0.371)]
    samples = [sample(i + 1, ua, t, b) for i, (ua, t, b) in enumerate(real)]
    st = insights.loss_status(samples)
    assert not st["ready"] and abs(st["ua_recent"] - 2.0) < 0.1
    assert insights.heat_loss_watts(st["ua_recent"], 55) == round(st["ua_recent"] * 35, 1)


def test_merge_keeps_the_longest_stretch_per_day():
    a = insights.LossSample(day="2026-10-01", hours=8.0, average=60, rate=0.3, top_rate=0.3, bottom_rate=0.3, ua=2.0)
    b = insights.LossSample(day="2026-10-01", hours=3.5, average=60, rate=0.4, top_rate=0.4, bottom_rate=0.4, ua=2.6)
    merged = insights.merge_samples(insights.merge_samples([], [a]), [b])
    assert len(merged) == 1 and merged[0]["ua"] == 2.0


# --------------------------------------------------------------------------- what kind of hot water use

def run_use(steps, bath=lambda t: False, start=(55.0, 50.0), cold=15.0, confirm_k=insights.SHOWER_CONFIRM_K):
    """steps: [(minute, top, bottom)] after the start. Returns the session and the minute it became a shower."""
    p = model.new_params("weheat_200")
    s = insights.UseSession(start=0.0, start_avg=model.tank_average(p, *start), start_top=start[0], start_bottom=start[1])
    confirmed = None
    for t, top, bottom in steps:
        if s.update(t, model.tank_average(p, top, bottom), bath(t), confirm_k, top=top, bottom=bottom, cold=cold):
            confirmed = t
    return s, confirmed


def test_shower_is_confirmed_by_its_heat():
    # a shower: cold water comes in at the bottom, the top stays hot
    steps = [(2 * i, 55.0, 50.0 - 2.5 * i) for i in range(1, 8)]
    s, at = run_use(steps)
    assert s.kind == "shower" and at is not None and at <= 6
    assert s.final(14, 40) == "shower"


def test_washing_up_stays_a_tap():
    s, at = run_use([(1, 55.0, 49.6), (2, 55.0, 49.5), (3, 55.0, 49.5)])
    assert at is None and s.kind == "unknown" and s.final(3, 40) == "tap"


def test_bathroom_signal_confirms_quickly():
    steps = [(2 * i, 55.0, 50.0 - 1.0 * i) for i in range(1, 6)]
    without, at1 = run_use(steps)
    with_bath, at2 = run_use(steps, bath=lambda t: True)
    assert at2 is not None and (at1 is None or at2 < at1)
    assert with_bath.bath_seen


def test_hot_fill_is_not_a_shower():
    s, _ = run_use([(1, 55.0, 44.0), (2, 55.0, 38.0), (3, 55.0, 32.0)])     # bottom falls far faster than a shower
    assert s.kind == "fill" and s.final(3, 40) == "fill"


def test_heat_leaving_without_water_is_not_a_use():
    # a heat pump starting a reheat: the top dips, the bottom hardly moves
    s, _ = run_use([(2, 41.0, 21.5), (4, 37.0, 20.5), (6, 33.0, 19.5)], start=(43.5, 21.7), cold=17.0)
    assert s.kind == "coil" and s.final(6, 40) == "coil"
    # heat taken out through the coil: top and bottom fall while the bottom is still far above cold water
    s, _ = run_use([(2 * i, 55.8 - 0.35 * i, 49.4 - 1.5 * i) for i in range(1, 8)], start=(55.8, 49.4), cold=17.0)
    assert s.kind == "coil"


def test_end_of_a_long_shower_is_still_a_shower():
    # near the end of a long shower the top falls too, but the bottom is down at cold water by then
    steps = [(2 * i, 55.0, 50.0 - 4 * i) for i in range(1, 8)] + [(16, 52.0, 20.0), (18, 50.0, 19.0)]
    s, _ = run_use(steps, cold=17.0)
    assert s.kind == "shower"


# a real 20-minute shower (#10, 5-minute readings): the hot layer runs out, the top starts to fall while the
# bottom is still above cold water + 15 K on its way down
LONG_SHOWER = [(0, 55.9, 54.1), (5, 55.8, 52.4), (10, 55.7, 47.4), (15, 55.5, 37.1), (20, 54.0, 23.6),
               (25, 53.5, 21.8), (30, 53.1, 21.1)]


def long_shower_steps():
    """LONG_SHOWER read every minute, as a heat pump that reports often would show it."""
    steps = []
    for (t0, a0, b0), (t1, a1, b1) in zip(LONG_SHOWER, LONG_SHOWER[1:]):
        for k in range(1, t1 - t0 + 1):
            x = k / (t1 - t0)
            steps.append((t0 + k, a0 + (a1 - a0) * x, b0 + (b1 - b0) * x))
    return steps


def test_a_long_shower_that_uses_up_the_hot_layer_is_no_coil():
    s, at = run_use(long_shower_steps(), start=LONG_SHOWER[0][1:], cold=15.4)
    assert at is not None and s.kind == "shower" and s.final(20, 40) == "shower"
    p = model.new_params("weheat_200")
    rows = [model.Row(minute=1000 + t, top=a, bottom=b, heating=False) for t, a, b in [(0, 55.9, 54.1)] + long_shower_steps()]
    assert insights.draw_kind(p, rows, 1000, 20, cold=15.4) == "shower"
    # the same shower hidden by a gap, with the readings back while the bottom is still warm
    assert insights.gap_use(p, (55.9, 54.1), (54.9, 31.7), 15.4, 0.67)[0] == "shower"


def test_water_running_is_never_a_coil():
    p = model.new_params("weheat_200")
    s = insights.UseSession(start=0.0, start_avg=model.tank_average(p, 43.5, 21.7), start_top=43.5, start_bottom=21.7)
    for t, top, bottom in [(2, 41.0, 21.5), (4, 37.0, 20.5)]:
        s.update(t, model.tank_average(p, top, bottom), False, top=top, bottom=bottom, cold=17.0, water_active=True)
    assert s.kind != "coil"


# washing up in a nearly empty tank (#10, 4 Nov, read every 2 minutes): the bottom is down near cold water, so the
# top falls faster than the bottom, as when heat leaves through the coil
LOW_TANK_START = (59.3, 23.6)
LOW_TANK_TAP = [(2, 58.0, 22.6), (4, 56.8, 21.0), (6, 55.3, 20.1), (8, 53.9, 19.8), (10, 52.5, 19.5)]


def low_tank_use(water_ran=lambda s, top: False, heat_confirms=True, bath=False):
    p = model.new_params("weheat_200")
    s = insights.UseSession(start=0.0, start_avg=model.tank_average(p, *LOW_TANK_START),
                            start_top=LOW_TANK_START[0], start_bottom=LOW_TANK_START[1])
    for t, top, bottom in LOW_TANK_TAP:
        s.update(t, model.tank_average(p, top, bottom), bath, top=top, bottom=bottom, cold=14.9,
                 water_ran=water_ran(s, top), heat_confirms=heat_confirms)
    return s


def test_water_on_the_meter_makes_a_low_tank_use_no_coil():
    assert low_tank_use().kind == "coil"                          # the tank sensors alone: heat leaving without water
    s = low_tank_use(lambda s, top: insights.water_explains(12.0 + 4 * s.drawn, s.drawn, 200, top, 14.9))
    assert s.kind != "coil" and s.drawn > 4


def test_water_explains_the_heat_only_with_enough_water():
    assert insights.water_explains(39.0, 6.45, 200, 49.7, 14.9)   # the washing up: 39 L for 37 L of hot water
    assert not insights.water_explains(0.5, 0.3, 200, 55.0, 15.0)  # a drip is no water
    assert not insights.water_explains(8.0, 1.0, 200, 55.0, 15.0)  # a toilet's flush while the heat pump starts
    assert not insights.water_explains(12.0, 6.0, 200, 40.0, 17.0)  # ... or the coil took 52 L worth of heat
    assert insights.water_explains(12.0, 0.0, 200, 55.0, 15.0)     # the first reading of a use: nothing left yet


def test_a_coil_verdict_gives_way_once_the_meter_saw_the_water():
    # the meter reports per minute: at the first readings it has seen too little water yet
    s = low_tank_use(lambda s, top: s.drawn > 2.5)
    assert s.kind != "coil"
    assert low_tank_use(lambda s, top: insights.water_explains(8.0, s.drawn, 200, top, 14.9)).kind == "coil"  # a flush


def test_without_the_heat_confirming_it_is_no_shower_yet():
    s = low_tank_use(lambda s, top: True, heat_confirms=False, bath=True)
    assert s.kind == "unknown" and s.final(10, 40) == "tap"       # a shower's heat, but nothing else says shower
    assert low_tank_use(lambda s, top: True, bath=True).kind == "shower"


def test_confirm_threshold_is_learned_between_taps_and_showers():
    assert insights.learn_confirm_k([7, 6, 12], [0.3]) == insights.SHOWER_CONFIRM_K       # too few yet
    k = insights.learn_confirm_k([3.3, 6.5, 12.4, 6.5, 12.8, 3.2, 6.6, 5.5], [0.25, 0.76, 0.3, 0.24, 0.34, 0.3])
    assert 1.0 <= k < 1.8                                                                 # faster than default
    assert insights.learn_confirm_k([1.0] * 6, [1.2] * 6) == insights.SHOWER_CONFIRM_K   # overlap: keep default


def test_bath_signal_humidity_power_and_switch():
    h = insights.BathSignal("humidity")
    h.feed(0, 60.0)
    h.feed(30, 60.5)
    assert not h.active(30)
    h.feed(32, 64.0)                                    # +4 %RH within 15 minutes (60.5 was in effect)
    assert h.active(33) and not h.active(50)
    fan = insights.BathSignal("power")
    for i in range(30):
        fan.feed(i * 40, 3.0 if i % 2 else 4.0)        # idles at 3-4 W
    assert not fan.active(1200)
    fan.feed(1201, 6.0)                                 # runs harder: someone is in the bathroom
    assert fan.active(1205)
    sw = insights.BathSignal("on_off")
    sw.feed(10, False)
    assert not sw.active(10)
    sw.feed(11, True)
    assert sw.active(15) and not sw.active(30)


def test_history_draws_are_judged_the_same_way():
    p = model.new_params("weheat_200")
    m0 = 1000
    shower = [model.Row(minute=m0 + i, top=55.0, bottom=50.0 - min(i, 12) * 2.0, heating=False) for i in range(25)]
    assert insights.draw_kind(p, shower, m0, 12, cold=15.0) == "shower"
    tap = [model.Row(minute=m0 + i, top=55.0, bottom=50.0 - (0.5 if i > 2 else 0), heating=False) for i in range(20)]
    assert insights.draw_kind(p, tap, m0, 4, cold=15.0) == "tap"
    coil = [model.Row(minute=m0 + i, top=55.8 - 0.2 * i, bottom=49.4 - 0.9 * i, heating=False) for i in range(20)]
    assert insights.draw_kind(p, coil, m0, 15, cold=17.0) == "coil"


def test_reheat_starting_during_a_shower_does_not_make_it_coil():
    """A real case: the heat pump started reheating 7 minutes into a shower; its start-up dips the top."""
    p = model.new_params("weheat_200")
    m0 = 2000
    vals = [(50.0, 47.3, 0), (50.0, 46.3, 0), (50.0, 46.3, 0), (49.9, 44.4, 0), (49.9, 44.4, 0), (49.9, 41.1, 0),
            (49.9, 41.1, 0), (49.7, 37.0, 1), (49.7, 37.0, 1), (49.3, 36.4, 1), (49.3, 36.4, 1), (49.1, 37.3, 1),
            (48.9, 38.4, 1), (48.8, 39.3, 1)]
    rows = [model.Row(minute=m0 + i, top=t, bottom=b, heating=bool(h)) for i, (t, b, h) in enumerate(vals)]
    assert insights.draw_kind(p, rows, m0, 5, cold=17.0) == "shower"


def test_learning_uses_only_showers_when_told_the_kind():
    """Heat that left without water (or washing up) must not teach the shower length."""
    p = model.new_params("generic")
    m0 = 5000
    rows = [model.Row(minute=m0 + i, top=55.0, bottom=50.0, heating=False) for i in range(60)]
    rows += [model.Row(minute=m0 + 60 + i, top=55.0, bottom=50.0 - 2.0 * min(i, 10), heating=False) for i in range(40)]
    rows += [model.Row(minute=m0 + 100 + i, top=55.0, bottom=30.0, heating=False) for i in range(60)]
    month_of = lambda m: 10
    plain, _ = model.learn(p, [model.Row(**vars(r)) for r in rows], volume=200, shower_temp=38, since=0,
                           energy_by_hour=None, previous_cycle=None, month_of=month_of)
    told, _ = model.learn(p, [model.Row(**vars(r)) for r in rows], volume=200, shower_temp=38, since=0,
                          energy_by_hour=None, previous_cycle=None, month_of=month_of, draw_kind=lambda d: "coil")
    assert plain.samples["duration"] == 1 and told.samples["duration"] == 0


# --------------------------------------------------------------------------- water meter, incomplete days, measured loss

def test_water_meter_total_sees_a_steady_shower_flow():
    w = insights.WaterSignal("total")
    w.feed(0.0, 1000.0)                           # meter at rest
    w.feed(30.0, 1001.0)                          # someone flushed: 1 L in 30 min, not a shower
    assert not w.flowing(30.0)
    for i in range(1, 6):                         # 8 L/min from minute 30
        w.feed(30.0 + i, 1001.0 + 8 * i)
    assert w.flowing(35.0) and w.active(35.0)
    assert w.rose_at == 30.0                      # began at the reading before the first flow
    assert not w.active(38.5)                     # meter stopped moving: water off
    assert w.last_flow_at == 35.0


def test_water_meter_short_sink_fill_is_not_steady():
    w = insights.WaterSignal("total")
    w.feed(0.0, 500.0)
    w.feed(1.0, 508.0)                            # one minute at 8 L/min
    assert w.flowing(1.0) and not w.active(1.0)


def test_water_flow_sensor_rate():
    w = insights.WaterSignal("rate")
    w.feed(0.0, 0.0)
    w.feed(1.0, 7.5)
    assert w.flowing(1.5) and not w.active(1.5)
    w.feed(3.5, 7.4)
    assert w.active(3.5)
    w.feed(4.0, 0.0)                              # tap closed
    assert not w.flowing(4.0) and not w.active(4.0)
    w.feed(5.0, 30.0)                             # garden hose: far more than a shower
    assert not w.flowing(5.0)


def test_incomplete_days_are_remembered():
    h = insights.new_habits()
    insights.mark_incomplete(h, ["2026-10-01", "2026-10-02"])
    insights.mark_incomplete(h, ["2026-10-02"])
    assert h["skip"] == ["2026-10-01", "2026-10-02"]
    assert insights.is_incomplete(h, "2026-10-02") and not insights.is_incomplete(h, "2026-10-03")


def test_loss_from_the_measured_coefficient():
    # 2 W/K, tank at 55 °C in a 20 °C room: 70 W out of 200 L = 0.30 K/h
    assert abs(insights.loss_k_per_h(2.0, 55.0, 200) - 70 / (200 * 1.163)) < 1e-9
    assert insights.loss_k_per_h(None, 55.0, 200) is None


# --------------------------------------------------------------------------- reheat habits

def test_reheat_starts_count_once_per_reheat():
    m0 = int(datetime(2026, 10, 1, 13, 0, tzinfo=UTC).timestamp() // 60)
    rows = [model.Row(minute=m0 + i, top=50, bottom=40, heating=(10 <= i < 40) or (50 <= i < 55) or (200 <= i < 230))
            for i in range(300)]
    starts = insights.reheat_starts(rows, local_of=local_of)
    assert starts == {"2026-10-01": [13, 16]}             # 13:10 and a restart at 13:50 are one reheat; 16:20 another


def daily_reheats(days: int, hour: int) -> dict:
    h = insights.new_habits()
    for _ in range(days):
        insights.add_reheat_day(h, [hour])
    return h


def test_shortage_is_no_shortage_when_a_reheat_usually_comes_first():
    h = evening_habits(14)
    h["reheat"] = daily_reheats(14, 13)["reheat"]         # the heat pump reheats every day around 13:00
    wd = datetime(2026, 9, 15).weekday()
    morning = insights.forecast(h, weekday=wd, hour=8.0, minutes_now=12, per_minute=0.15, loss_k_h=0.27, typical=10)
    assert morning.runs_out_at is not None                # without a reheat it would run out ...
    assert morning.enough and morning.reheat_chance > 0.9  # ... but the usual 13:00 reheat comes first
    afternoon = insights.forecast(h, weekday=wd, hour=15.0, minutes_now=12, per_minute=0.15, loss_k_h=0.27, typical=10)
    assert not afternoon.enough and afternoon.reheat_chance < 0.1   # past the usual reheat and still low: warn


def test_tight_when_one_shower_more_would_not_fit():
    h = evening_habits(14)
    wd = datetime(2026, 9, 15).weekday()
    ask = lambda now, hour=15.0: insights.forecast(h, weekday=wd, hour=hour, minutes_now=now, per_minute=0.6,
                                                   loss_k_h=0.1, typical=10, margin=10)
    need = ask(60).expected_minutes
    assert ask(need + 14).enough and not ask(need + 14).tight       # room for one more
    assert ask(need + 5).enough and ask(need + 5).tight             # enough for the average day only
    assert not ask(need - 5).enough and not ask(need - 5).tight     # a shortage says more than tight
    assert not ask(3, 23.5).tight                                   # today's showers are done
    h["reheat"] = daily_reheats(14, 16)["reheat"]
    assert not ask(need + 5).tight                                  # the usual reheat still comes


def test_weak_shower_needs_a_signal_that_usually_sees_showers():
    seen, drawn = [True] * 9 + [False], [8.0, 6.0, 9.0, 4.0, 10.0, 3.0, 7.0, 8.0, 6.5]
    assert insights.weak_shower(1.6, False, seen, drawn)
    assert not insights.weak_shower(1.6, True, seen, drawn)         # the hour this household showers
    assert not insights.weak_shower(5.0, False, seen, drawn)        # a shower's heat
    assert not insights.weak_shower(1.6, False, [True] * 5 + [False] * 5, drawn[:5])   # it misses half of them
    assert not insights.weak_shower(1.6, False, [True] * 4, drawn[:4])                 # too few to tell


def test_reheat_habits_need_a_week():
    h = evening_habits(14)
    h["reheat"] = daily_reheats(5, 13)["reheat"]
    f = insights.forecast(h, weekday=1, hour=8.0, minutes_now=12, per_minute=0.15, loss_k_h=0.27, typical=10)
    assert f.reheat_chance is None and not f.enough       # too little known: warn as before


def test_a_bath_that_first_looked_like_a_shower_becomes_a_fill():
    # the bathroom signal makes it a shower within a minute, then the tank empties at twice a shower's pace
    steps = [(i, 55.0, 50.0 - 3.2 * i) for i in range(1, 9)]
    s, at = run_use(steps, bath=lambda t: True)
    assert at is not None                                    # it was taken for a shower at first ...
    p = model.new_params("weheat_200")
    s2 = insights.UseSession(start=0.0, start_avg=model.tank_average(p, 55.0, 50.0), start_top=55.0, start_bottom=50.0)
    for t, top, bottom in steps:
        s2.update(t, model.tank_average(p, top, bottom), True, top=top, bottom=bottom, cold=15.0,
                  fill_rate=insights.fill_rate(0.625, [0.625] * 5))
    assert s2.kind == "fill" and s2.final(8, 40) == "fill"  # ... and a bath once its pace shows


def test_a_shower_in_a_small_tank_is_not_a_fill():
    # an 80 L tank empties fast during a normal shower: the pace is judged against this tank's shower pace
    p = model.new_params("generic")
    s = insights.UseSession(start=0.0, start_avg=model.tank_average(p, 60.0, 55.0), start_top=60.0, start_bottom=55.0)
    for i in range(1, 9):
        top, bottom = 60.0, 55.0 - 3.0 * i
        s.update(i, model.tank_average(p, top, bottom), False, top=top, bottom=bottom, cold=12.0,
                 fill_rate=insights.fill_rate(1.6))
    assert s.kind == "shower"


def test_a_fast_water_meter_flow_is_a_bath_tap():
    p = model.new_params("weheat_200")
    s = insights.UseSession(start=0.0, start_avg=model.tank_average(p, 55.0, 50.0), start_top=55.0, start_bottom=50.0)
    for t, top, bottom in [(1, 55.0, 48.5), (2, 55.0, 47.0), (3, 55.0, 45.5)]:
        assert not s.update(t, model.tank_average(p, top, bottom), False, top=top, bottom=bottom, cold=15.0,
                            fast_flow=True)
    assert s.kind == "fill"


def test_fill_rate_follows_the_tank_and_the_household():
    assert insights.fill_rate(None) == insights.FILL_RATE
    assert insights.fill_rate(0.6) == 1.5 and insights.fill_rate(1.6) == 4.0      # the model's minute, with margin
    assert insights.fill_rate(0.44, [0.4, 0.5, 0.6, 0.65, 0.88]) == 1.2            # twice the measured showers
    assert insights.fill_rate(0.44, [0.6, 0.6]) == 1.1                             # too few measured yet


def test_a_shower_that_falls_fast_at_first_stays_a_shower():
    """The first minutes of a shower can fall fast; a confirmed shower only becomes a fill after 4 K."""
    p = model.new_params("weheat_200")
    s = insights.UseSession(start=0.0, start_avg=model.tank_average(p, 55.0, 50.0), start_top=55.0, start_bottom=50.0)
    s.kind, s.confirmed_after = "shower", 1.0
    for t, bottom in ((1, 47.0), (2, 44.5)):                 # quick at first ...
        s.update(t, model.tank_average(p, 55.0, bottom), True, top=55.0, bottom=bottom, cold=17.0, fill_rate=1.1)
    assert s.kind == "shower" and s.drawn < insights.FILL_RECLASSIFY_K
    for t in range(3, 12):                                   # ... then a shower's pace
        bottom -= 0.9
        s.update(t, model.tank_average(p, 55.0, bottom), True, top=55.0, bottom=bottom, cold=17.0, fill_rate=1.1)
    assert s.kind == "shower"


# --------------------------------------------------------------------------- uses hidden by a gap in the readings

def test_pace_unknown_after_a_gap_only():
    # a normal reading in a shower: the previous one two minutes ago, the device sent data a minute ago
    assert not insights.pace_unknown(100.0, 98.0, [99.0], 0.0, None, 1.2, 1.2, 0.44)
    # the device was silent for 40 minutes and the tank fell far: a gap
    assert insights.pace_unknown(100.0, 58.0, [60.0, 99.9], 0.0, None, 10.0, 1.2, 0.44)
    # ... but a quiet night followed by the first reading of a shower is not
    assert not insights.pace_unknown(100.0, 58.0, [60.0], 0.0, None, 1.0, 1.2, 0.44)
    # just after a restart: no data since the start
    assert insights.pace_unknown(100.0, 59.0, [], 59.0, None, 10.0, 1.2, 0.44)
    # a tank sensor was unavailable since the previous reading
    assert insights.pace_unknown(100.0, 90.0, [99.0], 0.0, 95.0, 0.5, 1.2, 0.44)
    # a fall no bath can make: the previous reading was stale
    assert insights.pace_unknown(100.0, 99.9, [99.0], 0.0, None, 10.0, 1.2, 0.44)
    # a bath reading: fast, but possible
    assert not insights.pace_unknown(100.0, 98.0, [99.0], 0.0, None, 3.0, 1.2, 0.44)
    assert not insights.pace_unknown(100.0, 58.0, [60.0], 0.0, None, 0.1, 1.2, 0.44)   # nothing used


def test_gap_use_judges_by_heat():
    p = model.new_params("weheat_200")
    kind, drop, minutes = insights.gap_use(p, (54.1, 54.0), (53.6, 28.8), 20.0, 0.44)
    assert kind == "shower" and drop > 8 and abs(minutes - drop / 0.44) < 0.2
    kind, drop, _ = insights.gap_use(p, (54.1, 54.0), (54.0, 52.5), 20.0, 0.44)
    assert kind == "tap"
    assert insights.gap_use(p, (54.1, 54.0), (54.0, 53.9), 20.0, 0.44) is None                    # nothing
    assert insights.gap_use(p, (54.1, 54.0), (54.0, 53.6), 20.0, 0.44, cooling=0.5) is None       # only cooling
    assert insights.gap_use(p, (43.5, 21.7), (33.0, 19.5), 17.0, 0.44)[0] == "coil"              # no water


def test_a_hidden_shower_leans_a_little_on_the_usual_length():
    assert insights.gap_minutes(20.0, [8, 9, 10]) == 20.0                         # too few showers known
    usual = [8, 9, 10, 10, 14]
    m = insights.gap_minutes(20.0, usual)
    assert 16 < m < 20                                                            # mostly the heat
    assert insights.gap_minutes(10.0, usual) == 10.0                              # usual already


# --------------------------------------------------------------------------- short showers at the usual hour

def test_the_time_this_household_showers():
    evening = [21 * 60 + 24, 21 * 60 + 36, 21 * 60 + 55]                   # showers at 21:24, 21:36, 21:55
    assert insights.shower_time_of_day(22 * 60, evening, [20 * 60 + 45])     # 22:00: their shower time
    assert not insights.shower_time_of_day(18 * 60 + 30, evening, [])        # dinner time: no showers then
    assert not insights.shower_time_of_day(22 * 60, evening[:1], [])         # one shower is no habit
    assert not insights.shower_time_of_day(22 * 60, evening, [21 * 60 + 50] * 4)   # more taps than showers there
    assert insights.shower_time_of_day(10, [23 * 60 + 50, 23 * 60 + 40], [])        # across midnight
    assert insights.shower_time_of_day(23 * 60 + 57, [23 * 60 + 30], [], since_last_shower=20)   # one after the other
    assert not insights.shower_time_of_day(23 * 60 + 57, [23 * 60 + 30], [], since_last_shower=90)


def test_a_short_shower_needs_minutes_heat_and_the_usual_time():
    assert insights.short_shower(1.7, 4.0, True)
    assert not insights.short_shower(1.7, 4.0, False)          # not at a shower time: a tap
    assert not insights.short_shower(0.8, 2.0, True)           # washing up: short and little heat
    assert not insights.short_shower(1.7, 2.0, True)           # a tap at full blast for two minutes


def test_a_short_shower_needs_the_signal_when_there_is_one():
    """#10: hand washing at the hour this household showers became a shower. With a bathroom signal or water
    meter set up, a short use counts only when that saw the bathroom in use or a shower-like flow."""
    assert insights.short_shower(1.7, 4.0, True, None)          # no signal set up: habit alone
    assert insights.short_shower(1.7, 4.0, True, True)
    assert not insights.short_shower(1.7, 4.0, True, False)     # the bathroom stayed quiet: a tap


def test_washing_up_with_a_shower_s_heat_is_too_slow_for_a_shower():
    """#10: washing up took 1.85 K in ten minutes from a hot tank (bottom 53 °C): over the shower threshold, but a
    third of a shower's pace there (0.585 K/min). Real showers with a warm bottom: 0.6 of the pace and up."""
    assert insights.too_slow_for_a_shower(1.85, 10.0, 0.585, 53.2, 18.3, 5)
    assert not insights.too_slow_for_a_shower(5.56, 10.0, 0.585, 53.2, 18.3, 5)     # a real shower in that tank
    assert not insights.too_slow_for_a_shower(1.74, 6.0, 0.47, 37.9, 22.4, 3)       # the slowest real one seen
    assert not insights.too_slow_for_a_shower(1.85, 10.0, 0.585, 30.0, 18.3, 5)     # bottom cool: says little
    assert not insights.too_slow_for_a_shower(1.2, 4.0, 0.585, 53.2, 18.3, 2)       # too short to tell
    assert not insights.too_slow_for_a_shower(1.85, 10.0, 0.585, 53.2, 18.3, 2)     # read every 5 minutes: unsure
    assert not insights.too_slow_for_a_shower(1.85, 10.0, None, 53.2, 18.3, 5)
    assert not insights.too_slow_for_a_shower(1.85, 10.0, 0.585, None, 18.3, 5)     # no bottom sensor
    # The values above came from a cold water estimate learned too warm (18.3 and 22.4 °C). With the profile's
    # cold water (16.0 and 16.5 °C) a shower minute takes more heat; the washing up and the slowest real shower
    # stay on their side of the line.
    assert insights.too_slow_for_a_shower(1.85, 10.0, 0.655, 53.2, 16.0, 5)
    assert not insights.too_slow_for_a_shower(1.74, 6.0, 0.648, 37.9, 16.5, 3)


def test_history_draws_judge_the_pace_too():
    p = model.new_params("weheat_200")
    m0 = 1000
    slow = [model.Row(minute=m0 + i, top=55.0, bottom=53.0 - min(i, 16) * 0.25, heating=False) for i in range(30)]
    assert insights.draw_heat(p, slow, m0, 16) >= insights.SHOWER_CONFIRM_K
    assert insights.draw_kind(p, slow, m0, 16, cold=18.0) == "shower"                # by its heat alone
    assert insights.draw_kind(p, slow, m0, 16, cold=18.0, per_minute=0.585) == "tap"
    shower = [model.Row(minute=m0 + i, top=55.0, bottom=50.0 - min(i, 12) * 2.0, heating=False) for i in range(25)]
    assert insights.draw_kind(p, shower, m0, 12, cold=15.0, per_minute=0.585) == "shower"


def test_since_reheat_without_a_reheat_never_shows_reheated():
    """#10: two logged 8-minute uses while the tank lost only ~9 minutes and no reheat ran: 'reheated' stayed
    at 7 minutes. Without a seen reheat the uses are cut back to what the tank lost."""
    s = insights.split_since_reheat(37.7, 25.5, 16.0, 0.0, 3.4, reheat_seen=False)
    assert s["reheated"] == 0.0 and s["cooling"] == 3.4
    assert round(s["showered"], 1) == 8.8 and round(s["overcounted"], 1) == 7.2
    assert round(25.5 + s["showered"] + s["other"] + s["cooling"], 6) == 37.7      # the books still close
    shared = insights.split_since_reheat(30.0, 10.0, 15.0, 5.0, 2.0, reheat_seen=False)
    assert round(shared["showered"], 2) == 13.5 and round(shared["other"], 2) == 4.5   # cut back in proportion


def test_since_reheat_with_a_reheat_keeps_what_it_added():
    s = insights.split_since_reheat(37.7, 25.5, 16.0, 0.0, 3.4, reheat_seen=True)
    assert round(s["reheated"], 1) == 7.2 and s["showered"] == 16.0 and s["overcounted"] == 0.0


def test_since_reheat_unexplained_drop_is_cooling():
    s = insights.split_since_reheat(40.0, 20.0, 8.0, 0.0, 3.0, reheat_seen=False)
    assert s["cooling"] == 12.0 and s["reheated"] == 0.0 and s["showered"] == 8.0
    full = insights.split_since_reheat(40.0, 40.2, 0.0, 0.0, 0.5, reheat_seen=False)   # settling just after
    assert full["cooling"] == 0.0 and round(full["reheated"], 1) == 0.2


def test_since_reheat_float_crumb_is_no_surplus():
    """#10, 6 Nov: 27.9 left + 17.6 showered + 5.0 other of 61.2 left 10.7 unexplained, but the sum came out a
    float crumb above 61.2, so cooling fell back to the 3.7 standing loss and 7 minutes of the bar stayed empty."""
    s = insights.split_since_reheat(61.2, 27.9, 17.6, 5.0, 3.7, reheat_seen=False)
    assert round(s["cooling"], 6) == 10.7 and s["reheated"] == 0.0 and s["overcounted"] == 0.0
    assert round(27.9 + s["showered"] + s["other"] + s["cooling"], 6) == 61.2
    import random
    rnd = random.Random(10)
    for _ in range(20000):
        ref = rnd.uniform(30, 70)
        left, sh, ot = rnd.uniform(0, ref * 0.5), rnd.uniform(0, ref * 0.3), rnd.uniform(0, ref * 0.1)
        s = insights.split_since_reheat(ref, left, sh, ot, 1.0, reheat_seen=False)
        assert abs(left + s["showered"] + s["other"] + s["cooling"] - ref - s["reheated"]) < 1e-6


def _meter(readings: list[tuple[float, float]]) -> insights.WaterSignal:
    ws = insights.WaterSignal("rate")
    for t, v in readings:
        ws.feed(t, v)
    return ws


# #10, 8 Nov 11:29-11:45, L/min per minute: shower, 2 min off (soaping up), rinsing off, the sink, a burst, off
NOV8 = [(0, 6.23), (1, 5.06), (2, 5.03), (3, 6.02), (4, 6.06), (5, 6.23), (6, 0.0), (8, 6.19), (9, 6.14),
        (10, 2.46), (11, 2.46), (12, 2.49), (13, 2.61), (14, 5.94), (15, 3.47), (16, 0.0), (28, 0.0)]


def test_shower_span_takes_in_rinsing_off_after_a_pause():
    """#10, 8 Nov: the shower stopped for 2 minutes and ran on; only its first 6 minutes counted as shower and
    the rinsing off went to the tap with the sink after it."""
    ws = _meter(NOV8)
    runs = ws.runs_between(-3, 28)
    dry = lambda a, b: ws.litres_between(a, b) < insights.WATER_TAIL_LITRES
    assert insights.shower_span(runs, dry) == (0, 10)              # 11:29-11:39; the sink from 11:39 is a tap
    assert insights.shower_span(runs[:1], dry) == (0, 6)


def test_shower_span_does_not_take_in_flow_after_a_tap_or_a_long_pause():
    def span(ws, resume_run=insights.WATER_RESUME_RUN):
        dry = lambda a, b: ws.litres_between(a, b) < insights.WATER_TAIL_LITRES
        return insights.shower_span(ws.runs_between(-3, 30), dry, resume_run)

    ws = _meter(NOV8)
    assert insights.shower_span(ws.runs_between(-3, 28), lambda a, b: False) == (0, 6)   # water ran in between
    assert span(_meter([(0, 6.0), (5, 0.0), (12, 6.0), (14, 0.0)])) == (0, 5)   # back after 7 min: a tap
    quick = _meter([(0, 6.0), (5, 0.0), (7, 6.0), (8, 0.0)])                    # a minute at full: washing hands
    assert span(quick) == (0, 5) and span(quick, resume_run=0.0) == (0, 8)
    assert insights.shower_span([(0, 2.0)], lambda a, b: True) is None         # no shower's flow at all


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
