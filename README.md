<p align="center"><img src="assets/icon.png" alt="Hot Water Shower Time" width="128"></p>

<h1 align="center">Hot Water Shower Time</h1>

<p align="center">
<a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=Akashironld&repository=ha-shower-time&category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open in Home Assistant" height="36"></a>
<a href="https://ko-fi.com/akashironl/?hidefeed=true&widget=true&embed=true"><img src="https://storage.ko-fi.com/cdn/kofi2.png?v=3" alt="Buy me a coffee on Ko-fi" height="36"></a>
</p>

**How long can I still shower?** A self-learning Home Assistant integration that turns the temperature
sensors of your hot water tank into minutes of showering — and gets better every night by learning from
your own showers.

<table align="center">
<tr>
<td align="center" valign="top"><img src="assets/card-en.png" alt="The default look: an instrument panel" width="270"><br><b>Default</b></td>
<td align="center" valign="top"><img src="assets/card-copper-en.png" alt="The copper look: the tank itself" width="270"><br><b>Copper</b></td>
<td align="center" valign="top"><img src="assets/card-classic-en.png" alt="The classic look, in the colours of your theme" width="270"><br><b>Classic</b></td>
</tr>
</table>

- 🚿 **Shower time**, **showers left**, **hot water in litres** and **tank charge (%)**
- ⏱️ **Live while you shower** — counts down between sensor readings and corrects itself on every reading
- 🧠 **Learns by itself**: your shower flow, how your tank layers, when it really runs cold, standing
  losses, how fast it reheats, and the cold water temperature from the outdoor temperature
- 📒 **Shower log**: showers today, shower time today / this week, last shower
- 💶 **Cost per shower** — also with **dynamic tariffs**: the price of the electricity at the moment the
  tank was *reheated* is used, not the price when you shower
- 🔔 **Almost empty**, **hot water in use** and **full again at** for automations
- 🍽️ **Shower or washing up?** Tells a shower from the kitchen tap by how much heat it takes (or right away with
  a bathroom humidity sensor or a smart plug on the bathroom fan) — only showers count as showers
- 🔮 **Enough for today?** It learns when you usually shower and warns when the hot water will run out before
  the last shower of the day
- 🛁 **The shower going on now** (minutes and cost so far) and a **Shower** event after every shower — ready-made
  **blueprints** for a shower timer, a light that flashes when the water runs low, and a summary on your phone
- 💧 **Leak and insulation watch**: measures how much heat the tank loses while nothing happens, and notices a
  dripping hot tap or insulation that got worse
- 🦠 **Legionella watch**: when was the whole tank last at 60 °C?
- 🌡️ **Tank temperature advice**: how low the reheat temperature can go while you still have enough, and roughly what
  that saves
- 📈 **Totals for the long run** (showers, minutes, electricity, cost), also in the energy dashboard
- 🩺 **Health checks** in *Settings → Repairs*: a tank sensor that stopped reporting, top and bottom swapped,
  learning that keeps failing
- 🎨 **Dashboard card included** (no separate download), in three styles you pick in the card editor: the default
  instrument panel with a ring and a 24-hour graph (your showers, baths and reheats shaded in), **Copper** with the tank
  itself, its hot and cold water and a glowing coil, and **Classic** in the colours of your theme
- ⚙️ **Easy setup**: pick the tank sensors; the rest is suggested from the same device
  (works out of the box with the Weheat integration)

## How it works

A hot water tank is layered: hot water floats on cold water. While you shower, cold water enters at the
bottom and pushes the hot layer out at the top. The water at the tap stays hot until that boundary reaches
the outlet — then it goes cold quickly.

From the top and bottom sensor the integration estimates the heat in the tank, works out when the outlet
can no longer reach shower temperature, and divides the usable heat by what one minute of showering costs.
Every night at 03:45 it looks back at the reheat cycles and showers since the last run and nudges its
parameters towards what it saw. The starting knowledge only gives way slowly, so one odd day does not throw
it off.

It was developed and validated on 13 months of minute data of a Weheat heat pump with the Weheat 200 L
tank (449 reheat cycles, 471 showers). That data is available as the *Weheat 200 L* starting profile;
other tanks start from a generic profile and learn their own behaviour.

### Where the sensors sit

Many tanks do not have their sensors at the very top and bottom. The Weheat WBL-200, for example, has its top sensor
about halfway up, with some 80 L of hot water above it that the sensors cannot see. When you choose your **tank type**
(Weheat WBL-200 or WBL-300) or fill in the **sensor heights** from your tank's spec sheet, the integration models the
tank as a hot layer on cold water with a boundary layer between them, placed with both readings, and counts the
hot water above the top sensor too. Without that information it uses the simple model, as before.

With **Learn where the sensors sit** on (the default), it refines the top sensor's height from showers that reached
the boundary layer: the height that best predicts the top reading after each shower. A sensor pocket often measures
higher than the drawing says. On two WBL-200 tanks the top sensor behaved as if it sat at 0.65 and 0.77 of the water
column instead of the 0.59 the drawing gives. The learned heights are shown on the *Learned model* sensor
(`sensor_heights`).

| What it learns | From |
| --- | --- |
| Heat per minute of showering (≈ shower flow) | heat drawn between two full reheats vs. the minutes cold water was coming in |
| Tank layering | reheats from a layered tank (needs a heat/energy sensor) |
| When the tank is really empty | reheats that start from an almost empty tank |
| Cold water temperature | starting values, lowered where the bottom of the tank got colder than expected |
| Standing loss | quiet hours without showers or reheating |
| Reheat speed | every reheat |
| Typical shower length | the showers it sees |
| COP for hot water | heat and electricity meters over 30 days (optional) |

### Smart heat pump controllers

Controllers that heat the tank to different temperatures or top it up during the day (e.g. Weheat
Intelligence) are handled: a **complete** reheat (top and bottom within 2.5 °C) sets the new 100 %, also
when it heats to a lower temperature than last time; a **partial** top-up only raises the level. The
learning skips periods with a top-up in between, so it does not learn a too-low flow.

### Cold water temperature

Mains water follows the ground, which follows the weather weeks later: a few warm days hardly matter, a
cold month does. With an outdoor temperature sensor the model uses **cold water ≈ a + b × 3-week outdoor
average**. Without one it uses a monthly table that changes smoothly between months.

Both start from values for the Netherlands/Belgium/Germany. The bottom sensor never reads colder than the
mains water, but after most showers it stays far above it: the water let in mixes with the warm water that
was there. So the coldest bottom reading of a day only *lowers* the cold water, where it was colder than
expected (the outdoor line once that happened on two days), at most 4 °C below the starting values; it
never raises it.

## Shower temperature: automatic, sensed or set

The tank only feels **heat per minute** = flow × (shower temperature − cold water). A 6 L/min shower at
40 °C and a 7 L/min shower at 37 °C cost the tank exactly the same, so no calculation on tank data alone
can tell them apart. That is fine for the minutes — they only depend on the heat per minute, which is
learned — so by default you do not have to know your shower temperature at all.

| Setting | Shower temperature | Litres |
| --- | --- | --- |
| **Automatic** (default) | not needed — litres are shown at a 38 °C reference | estimated |
| + **water meter / flow sensor** | **sensed**: cold water + learned heat ÷ measured flow while you shower | measured |
| + **shower-head type** (water-saving 6 / normal 8 / rain 12 L/min) | calculated | from the type |
| + **flow filled in yourself** | calculated | from your value |
| **Set it myself** | your fixed value | estimated |

With a known flow you get an extra `sensor.<name>_shower_temperature` ("you shower at ≈ 39.4 °C"). Expect
about ±1–2 °C at first.

### Measuring your shower-head flow (one minute, one bucket)

1. Turn the shower on the way you normally shower — same temperature, same tap position.
2. Hold a bucket under the shower head and time how many seconds it takes to collect **10 litres**.
3. Flow in L/min = **600 ÷ seconds** (50 s = 12, 75 s = 8, 100 s = 6 L/min).

No bucket with litre marks? Catch the water for 10 seconds, measure it with a jug and multiply by 6.

## Cost per shower

Choose any electricity price sensor in the options (€/kWh, ct/kWh or €/MWh; from your supplier, Nord Pool,
Tibber, evcc, …). **Use an all-in price** (including taxes) — a bare spot price gives far too low costs.

With dynamic tariffs you pay when the tank is **reheated**. The integration keeps a price for the hot water
in the tank: heat a reheat adds is booked at the price of that moment ÷ COP, blended with the heat already
in the tank. A shower costs the heat it takes out × that price. The COP is learned from the heat and
electricity meters for hot water when available (both suggested automatically for Weheat), otherwise the
value you set (heat pump ≈ 2–3.5, electric boiler 1.0).

## Smart extras

### Shower or washing up?

The tank only sees heat leaving, so at first a shower and the kitchen tap look the same. They differ in how much
heat they take: washing up a few tenths of a degree of the tank average, a shower several degrees at a steady pace;
a bath or bucket filled with hot water only goes about three times faster than a shower. So a use shows as
**HOT WATER** on the card first, and becomes **SHOWERING** once enough heat has left at a shower's pace — a few
minutes, depending on how often your sensors report. With a **bathroom signal** (a humidity sensor, a smart plug on
the bathroom fan, or a fan or light that switches on) it is recognised within a minute; with a **water meter** a
steady, shower-like flow confirms it after two minutes and the meter's start and stop make the length exact (cold
water alone, like a toilet, never counts). With both, only the bathroom signal confirms early: a kitchen tap can
run as steadily as a shower. The threshold between your taps and your showers is learned per household. A short
use below that threshold (3+ minutes, 1.2+ K) still counts as a shower at the time of day your household showers —
and when you have a bathroom signal or water meter, only when it saw the bathroom in use or a shower-like flow, so
washing your hands at that hour stays a tap. Washing up with the tap on and off can take as much heat as a shower,
but slowly: a use of 6 minutes or more that takes heat at less than 0.35 times a shower's pace stays a tap, unless
the bathroom signal rose with it (judged while the bottom of the tank is still warm and the tank sensors report at
least every 3 minutes; real showers run at 0.6 times and up). With a water meter that was reading during the use, a
shower needs at least 3 minutes of steady, shower-like flow: washing up in bursts stays a tap, even with the bathroom
still humid from a shower before. With both a bathroom signal and a water meter, a use the bathroom signal did not see
is a shower only once the meter saw 6 minutes of steady, shower-like flow: a kitchen tap can run that steadily for a
few minutes, and in a nearly empty tank washing up takes heat at a shower's pace. A metered shower lasts as long as the water ran: from its first to its last steady
flow. Water used after that (the sink, while the tank still falls) is logged as a separate tap with its share of the
heat, and the card switches from *Showering* to *Hot water* once the meter saw the shower stop.

Water drawn from the tank is replaced by cold water at the bottom, so the top stays hot while you shower. When the
top falls while the bottom is still warm — a heat pump starting a reheat, or heat taken out through the coil — no
water was drawn and it is not counted at all. That is only judged while little heat has left the tank, and never when
the water meter saw the water for the heat that left: a long shower that uses up the hot layer cools the top too, and
in a nearly empty tank the bottom is already down at cold water, so only the top can fall while you wash up.

A **bath** is a session of its own: hot water that leaves at about twice the pace of your showers (learned from
them), or a water meter running far faster than the shower head, shows as **FILLING** while it runs. Once it took
the heat of six shower minutes or more it is logged as a bath, in shower minutes of heat (≈), with its cost. It is
no shower: it counts with *Other hot water today* and, in the *Since reheat* bar, stays under *bath / tap* as it was
while it ran — not in the shower counts, the last shower or the totals; the card's *Today* tile shows it as
*+ bath* with its cost. A bucket or a filled sink stays other hot
water. Baths never teach the shower length or flow. No bath on this tank? Turn off *There is a bath on this tank*
(setup and options): a fast fill then always stays other hot water.

Showers go in the shower counts and totals; showers and baths in the habits. Everything else is counted as *Other
hot water today* (heat, how often, cost) and fires `hot_water_used` on the Shower event (a bath fires
`shower_ended`, with kind `bath`). *Showering* is on only for a recognised shower; *Hot water in use* for any use.

**Gaps in the readings.** A heat pump's cloud can stop for a while, a sensor can be unavailable, and right after a
restart the first readings can be old. When the tank's device sent no temperature for 15 minutes (or a sensor was
unavailable, or the tank falls faster than any bath could) and the tank is much lower when the readings come back,
the hot water used meanwhile is logged once from the heat it took: as a shower (≈) when that was enough for one,
starting when the bathroom signal came on in the meantime, else as other hot water. It is not taken for a bath that
filled in seconds.

### Enough for today?

Every day the integration adds the minutes you showered per hour to a profile of your household — per weekday,
so a Saturday morning shower is expected on Saturdays only. After a week it compares the shower minutes still
expected today with what the tank holds now, minus the standing loss until then:
**Enough for today** turns off and the card shows **EMPTY BY 21:30** when the hot water will not last — in time
to reheat. It also learns **when your tank is usually reheated** (most heat pumps and boilers reheat on a schedule
or when the tank runs low): when a reheat is likely before the shortage, there is no warning (attribute
`reheat_chance`). *Shower time expected today* gives the minutes and the next likely shower.

### The shower going on now

*Current shower* counts the minutes of the shower going on (0 otherwise) and what that hot water costs so far.
The **Shower** event entity fires `shower_started` and, for a real shower (4–40 minutes), `shower_ended` with
`minutes`, `heat_kwh`, `electricity_kwh`, `cost` and `currency` — see the blueprints below. A use first taken for a
shower that turns out to be something else (washing up at a slow pace, a use longer than 40 minutes) ends with
`hot_water_used` instead.

### Totals and the energy dashboard

*Showers total*, *Shower time total*, *Shower electricity total* and *Shower cost total* only ever go up, so Home
Assistant keeps their history forever: showers and costs per week, month or year in the statistics graph card.
*Shower electricity total* can be added to the **energy dashboard** as an individual device.

### Leak and insulation watch

Every day the integration looks for a quiet stretch of at least three hours (no reheat, no hot water use, the
layers settled) while the tank is evenly hot, and measures how fast it cools. Divided by how much warmer the tank
is than the room, that gives the tank's **heat-loss coefficient** in W/K — independent of how hot the tank happens
to be, so it can be compared over months. *Tank heat loss* shows what that costs right now in watts
(for example about 70 W for a 200 L tank at 55 °C).

- **Raised heat loss** turns on when the coefficient is clearly higher (×1.4) than your tank's own baseline in 3 of
  the last 4 measurements: insulation that came loose or got wet, a pipe that now loses heat, a colder spot.
- A **dripping hot tap** or a leak lets cold water trickle in at the bottom: night after night the bottom cools
  faster than the top, without the quick drop a tap gives. That is checked every night between 01:00 and 05:00 and
  works from the first nights; it also turns on *Raised heat loss* with the attribute `leak_like`.

Both also show up in **Settings → Repairs** with what to check. The baseline needs about 11 measured days.

### Legionella watch

*Last legionella heat-up* is the last time the whole tank — top **and** bottom — was at 60 °C or more (found in
the statistics of the past 45 days on the first start). *Legionella heat-up overdue* turns on after 8 days without
one. Both numbers can be changed under **Configure**.

### Tank temperature advice

How low can the tank's target temperature go while the hot water still lasts until the next reheat? Shower Time adds up
what you use between two reheats (showers, other hot water, standing loss) and works out the lowest temperature at which
a full tank covers it, with a margin of 20 % or one usual shower, whichever is more.

- After **14 measured days** there is a *provisional* advice, based on your busiest day; after **28 days** it covers 95 %
  of the days.
- It waits for a few complete reheats and, when a tank type is set and the sensor heights are being learned, for those
  heights. Without a tank type the advice is less precise. It gives no lower temperature when the tank ran out too
  often, or while a legionella heat-up is overdue.
- It never goes below your shower temperature + 7 °C, nor above what the tank is heated to now.

The card shows it on one line, and *Advised tank temperature* (off by default) has the details in its attributes. It is
**only advice**: Shower Time never sets your heat pump. Keep heating the whole tank to the legionella temperature
once a week.

### Health checks

In **Settings → Repairs** you get a notice when a tank sensor has not reported for two hours, when the bottom has
been warmer than the top for six hours (sensors swapped), or when learning failed three nights in a row.

## Requirements

- Home Assistant 2025.1 or newer with the recorder (default). The logo shows from Home Assistant 2026.
- A temperature sensor at the **top** of the tank. A **bottom** sensor is strongly recommended: without it
  the model cannot see showers, so the live countdown, the shower log and most of the learning do not work.
- Optional, each makes it smarter: an entity that shows the tank is being reheated, a heat (energy) sensor
  for hot water, an electricity sensor for hot water, an outdoor temperature sensor, a water meter, a price
  sensor.
- °C and °F sensors both work.

## Installation

[![Open in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Akashironld&repository=ha-shower-time&category=integration)

1. Click the button above. It opens the repository in the **Marketplace** (Home Assistant 2026.11 and newer) or in
   **HACS** on older versions. Or add it by hand: ⋮ → **Custom repositories** →
   `https://github.com/Akashironld/ha-shower-time`, category *Integration*
2. **Download** Hot Water Shower Time. From Home Assistant 2026.11 no restart is needed; with HACS on an older
   version, restart Home Assistant first. An **update** still needs a restart; Home Assistant asks for it in
   *Settings → System → Repairs*.
3. Add the integration — click the button below, or **Settings → Devices & services → Add integration → Hot Water
   Shower Time**

[![Add the integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=shower_time)

### Updating from v0.10.0 or older

Home Assistant may show **"The entity no longer has a state class"** (Settings → System → Repairs, or Developer tools →
Statistics) for *Showers left*, *Showers today*, *Shower time today* and *Shower time this week*. That is expected:
since v0.10.1 these four no longer keep long-term statistics (they are derived from the minutes or restart every day
or week, so the statistics only filled the database). Click **Delete** on each notice: it removes only the old
long-term statistics, the sensors keep working and their normal history stays. The totals (*Showers total*,
*Shower time total*, cost and electricity) keep their statistics.

## Configuration

The setup has two screens. Only the first one needs input; the second is filled in for you where possible
(for Weheat everything is suggested) and can be left as it is.

### Screen 1 — the tank

| Setting | | What it is for | Weheat example |
| --- | --- | --- | --- |
| **Name** | required | Name of the device and the start of the entity ids | `Hot water` |
| **Top temperature sensor** | **required** | Temperature at the top of the tank (the outlet side) | `sensor.…_dhw_top_temperature` |
| **Bottom temperature sensor** | strongly recommended | Sees cold water coming in while you shower. Without it: no live countdown, no shower log and hardly any learning | `sensor.…_dhw_bottom_temperature` |
| **Tank volume** | **required** | Litres, from the type plate | `200` |
| **Shower temperature** | required, default *Automatic* | *Automatic* needs nothing; *Set it myself* uses the fixed value below it | Automatic |
| **There is a bath on this tank** | on by default | Off when you only have showers and taps: a fast fill is then never counted as a bath | on |

### Screen 2 — make it smarter (all optional)

| Setting | What it adds | Without it | Weheat example |
| --- | --- | --- | --- |
| **Starting knowledge** | Where the model starts before it has learned from your showers | *Generic tank* | *Weheat 200 L* (suggested automatically) |
| **Tank type** | Knows how much hot water sits above the top sensor (see *Where the sensors sit*) | The simple model | *Weheat WBL-200* or *WBL-300* (suggested automatically) |
| **Learn where the sensors sit** | Refines the top sensor's height from deep showers | The heights stay as set | on |
| **Sensor heights** (outlet, top, bottom, cold inlet; mm from the floor) | For a tank that is not listed, from its spec sheet; they replace the tank type's heights | — | WBL-300: 1572, 1220, 560, 230 |
| **Entity that shows reheating** + **states** | Exact reheat moments, "Reheating" sensor, "Full again at" | Reheats are recognised from the temperature rising | `sensor.blackbird_p80_heat_pump` with `dhw, legionella_prevention` |
| **Heat delivered to hot water** (energy) | Learns how your tank layers; more precise flow | Fixed layering from the starting knowledge | `sensor.…_energy_output_dhw` |
| **Outdoor temperature sensor** | Cold water temperature from the 3-week outdoor average | Learned monthly table | `sensor.…_outside_temperature` |
| **Electricity used for hot water** (energy) | Learns the COP for the cost per shower | The COP you fill in | `sensor.…_electricity_used_dhw` |
| **COP for hot water** | Used when the COP cannot be learned | 2.5 | heat pump ≈ 2–3.5, electric boiler 1.0 |
| **Electricity price sensor** | Cost per shower and per day (use an all-in price) | Only kWh, no money | your supplier, Nord Pool, Tibber, evcc… |
| **Shower-head flow** | *Water meter*, *type* or *fill in myself*: litres and the temperature you shower at | Litres at a 38 °C reference | *I don't know* |
| **Flow, filled in yourself** | Only with *Fill in myself* (bucket method above) | — | `7.2` |
| **Water meter or flow sensor** | A shower is recognised quickly by a steady flow of water and its length is exact; with *Water meter* above it also measures the shower-head flow | — | a meter total in L or m³ |
| **Bathroom signal** | A shower is recognised within a minute: bathroom humidity, the power of the bathroom fan, or a fan, light or motion sensor (suggested when one has *bathroom* in its name) | Recognised by its heat after a few minutes | a smart plug on the bathroom fan: `sensor.…_power` |

### Change it later

**Settings → Devices & services → Hot Water Shower Time → Configure** lets you change everything except the name,
the top sensor and the starting knowledge, plus the **"Almost empty" threshold** (default 10 minutes) and the
**legionella temperature and days** (default 60 °C and 8 days). Empty a field to stop using it — an emptied COP is
learned again. The model keeps what it learned.
To start learning from scratch, remove the integration and add it again.

### Good to know

- The first estimate is there right away; the first learning run follows two minutes after setup and then every
  night at 03:45 (or press **Learn now**).
- The shower log is filled with the past week from your history on the first start.
- The card is added from the dashboard editor: search for **Shower time**.

## Entities

A few niche sensors start switched off (*Showers left*, *Hot water*, *Shower temperature*, *Shower time this week*,
*Shower time expected today*, *Showers total*, *Shower time total*); switch them on under Settings → Entities.

| Entity | |
| --- | --- |
| `sensor.<name>_shower_time` | minutes of showering left; the card reads all details from its attributes |
| `sensor.<name>_showers_left` | showers of your typical length |
| `sensor.<name>_hot_water` | litres at shower temperature |
| `sensor.<name>_tank_charge` | % — 100 % right after the last complete reheat |
| `sensor.<name>_showers_today`, `_shower_time_today`, `_shower_time_this_week`, `_last_shower` | shower log |
| `sensor.<name>_shower_cost_today` | cost of today's showers (with a price sensor) |
| `sensor.<name>_full_again_at` | while reheating: when the tank is full again (attribute: enough for one shower) |
| `sensor.<name>_shower_temperature` | with a known shower-head flow or a fixed temperature |
| `binary_sensor.<name>_almost_empty` | below the threshold (default 10 min) |
| `binary_sensor.<name>_hot_water_in_use` | hot water is being drawn now (a shower, washing up, a tap) |
| `binary_sensor.<name>_reheating` | the tank is being reheated (with a reheat entity) |
| `binary_sensor.<name>_showering` | someone showers now (recognised as a shower, not washing up) |
| `sensor.<name>_current_shower` | minutes of the shower going on now (0 otherwise); attributes: cost so far |
| `event.<name>_shower` | `shower_started` (once recognised) / `shower_ended` (with minutes, kWh and cost) / `hot_water_used` (other use) |
| `sensor.<name>_other_hot_water_today` | heat of today's hot water that was not a shower; attributes: how often, cost |
| `binary_sensor.<name>_enough_for_today` | on when the hot water lasts for today's usual showers (after a week) |
| `sensor.<name>_shower_time_expected_today` | shower minutes still expected today; attributes: runs out at, next shower |
| `sensor.<name>_showers_total`, `_shower_time_total`, `_shower_electricity_total`, `_shower_cost_total` | totals for long-term statistics and the energy dashboard |
| `sensor.<name>_tank_heat_loss` | watts the tank loses now; attributes: coefficient (W/K) and baseline |
| `binary_sensor.<name>_raised_heat_loss` | the tank loses clearly more heat than it used to, or a drip pattern (`leak_like`) |
| `sensor.<name>_last_legionella_heat_up` | the last time the whole tank was at the legionella temperature |
| `binary_sensor.<name>_legionella_heat_up_overdue` | longer ago than the set number of days |
| `sensor.<name>_advised_tank_temperature` | the lowest tank temperature that still covers your use (off by default); attributes: status, saving |
| `sensor.<name>_learned_model` | diagnostic: everything learned so far |
| `button.<name>_learn_now` | learn from the history right away |

## Dashboard card

Add a card and search for **Shower time**, or use YAML:

```yaml
type: custom:shower-time-card
entity: sensor.hot_water_shower_time
```

Every part can be switched off, in the visual editor or in YAML. The editor also has a **Style** dropdown:

| Option | Part | Default |
|---|---|---|
| `title` | your own title | *Shower time* |
| `style` | `hud`: the instrument-panel look (always dark); `copper`: the tank itself, with the water in the colours of its temperatures (always dark); `classic`: the previous card, which follows your dashboard theme | `hud` |
| `compact` | hide everything except the tank, the ring and the readouts — handy on a wall tablet | `false` |
| `show_tank` | tank graphic (cells, or the liquid tank in *Classic*) filled to the charge level | `true` |
| `show_temps` | top and bottom temperature (at the height of the sensors on the tank drawing) | `true` |
| `show_split` | *Since reheat* bar: left / showered / cooled | `true` (`false` with `copper`) |
| `show_tiles` | tiles *Today*, *Last shower*, *Standing loss* | `true` |
| `show_advice` | the tank temperature advice on one line (hidden in compact) | `true` |
| `show_history` | last 24 hours (hover or touch to read values) | `true` (`false` with `copper`) |
| `show_footer` | bottom line: flow, cold water, COP | `true` (`false` with `copper`) |
| `language` | `en` or `nl`: the card's language, e.g. a Dutch wall tablet on an English account | your Home Assistant language |
| `time_format` | `24` or `12`: the clock in the card | your profile's time format |
| `show_problems` | warnings: possible leak, raised heat loss, late legionella heat-up, silent sensor (also in compact) | `true` |

A `show_…` option you set yourself always wins, so you can start from `compact` and add a part back:

```yaml
type: custom:shower-time-card
entity: sensor.hot_water_shower_time
compact: true
show_tiles: true
```

To pick another look (`copper` or `classic`):

```yaml
type: custom:shower-time-card
entity: sensor.hot_water_shower_time
style: classic
```

The default look:

<p align="center"><img src="assets/card-en.png" alt="The default look (style: hud)" width="460"></p>

The graph is filled from the tank sensors' history, so it is complete from the first day. Hover or touch it to read
the value at any moment. The classic look (`style: classic`) looks like this:

<p align="center"><img src="assets/card-classic-en.png" alt="The classic look (style: classic)" width="460"></p>

The copper look (`style: copper`) shows the tank itself:

<p align="center"><img src="assets/card-copper-en.png" alt="The copper look (style: copper)" width="400"></p>

- **Water**: orange where it is hot, blue where it is cold, from the two sensors. The height of the boundary between
  them is an estimate; without a bottom sensor it follows the charge.
- **Coil and pipes**: while the tank is heated the copper coil glows and warmth rises from it; while hot water runs it
  flows out at the top and cold water comes in at the bottom.
- **Status**: *Heating*, *Showering*, *Almost gone*, *Empty by 21:30*, *Tight* (enough for an average day, but not for one
  shower more) or *Enough*.
- **Tiles**: the last shower with its cost, and when the tank was last heated (while it heats: when it is full).

*Since reheat*, the graph and the footer are off in this look; switch them on with `show_split`, `show_history` and
`show_footer`.

What you see in the default look, from top to bottom:

- **Header** with a status tag: *Reheating* (with when it is full again), *Almost gone*, *Showering* (with the minutes
  so far), *Hot water* or *Filling*, *Empty by 21:30*, or *Enough for today*.
- **Tank** of twelve cells: the lit cells are what is left to shower with (the same charge as the ring), the dim
  ones are spent. The sensor temperatures sit next to it at the height of the sensors.
- **Ring** with the minutes of showering left in the middle, the charge in 40 segments, and while you shower the
  minutes so far against your typical shower.
- **Readouts** next to the ring: litres of hot water, showers left (as small bars), the temperatures and the next
  expected shower. On a narrow card they wrap under the tank and the ring.
- **Since reheat**: where the hot water went since the last reheat (left / showered / bath or tap / cooled).
- **Tiles**: today's showers and their cost, the last shower, and what standing loss costs per day.
- **Last 24 hours**: the minutes left, with your showers, baths and taps, and reheats shaded behind the line, and
  the next expected shower above it. Hover or touch it to read a moment and what happened then.
- **Footer**: flow, shower temperature, cold water and COP.

The shaded showers, baths and reheats come from the integration itself, so they need the version of the integration that ships this card; without them the graph just has no shading.

The default and the copper look are dark by design, whatever your dashboard theme. **Classic** is the previous card: a liquid tank with
the percentage, an icon tile, status pills, the minutes and "about N showers" next to it, and it follows the theme
colours of your dashboard.

**Styling:** the card is a standard `ha-card`. The default look sets its own dark colours, so a theme's card colours
do not apply to it (use `style: classic` for that); `card-mod` can still override it. In *Classic* your theme
(`ha-card-background`, `ha-card-border-radius`, `ha-card-box-shadow`, …) applies, and [card-mod](https://github.com/thomasloven/lovelace-card-mod) works as on any
other card:

```yaml
type: custom:shower-time-card
entity: sensor.hot_water_shower_time
card_mod:
  style: |
    ha-card {
      background-color: rgba(36, 37, 41, 0.3);
      box-shadow: none;
      border: none;
    }
```

## Blueprints

Ready-made automations — click a button to import one into Home Assistant, then fill in the blanks:

| Blueprint | |
| --- | --- |
| **Hot water almost gone** — flash lights in a colour (and/or your own actions) when the hot water runs low | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FAkashironld%2Fha-shower-time%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fshower_time%2Fhot_water_low.yaml) |
| **Shower timer** — flash lights or announce something after a number of minutes in the shower | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FAkashironld%2Fha-shower-time%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fshower_time%2Fshower_timer.yaml) |
| **Shower summary** — a notification after every shower with its minutes and cost | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FAkashironld%2Fha-shower-time%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fshower_time%2Fshower_summary.yaml) |
| **Hot water will not last today** — a warning (and/or start a reheat) when today's showers will not fit | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FAkashironld%2Fha-shower-time%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fshower_time%2Fnot_enough_today.yaml) |

Lights that flash return to how they were afterwards. Or build your own with the **Shower** event:

```yaml
triggers:
  - trigger: state
    entity_id: event.hot_water_shower
conditions:
  - "{{ trigger.to_state.attributes.event_type == 'shower_ended' }}"
actions:
  - action: notify.notify
    data:
      message: "Showered {{ trigger.to_state.attributes.minutes | round }} min"
```

## Reporting a problem

Open an [issue](https://github.com/Akashironld/ha-shower-time/issues/new/choose) and attach the **diagnostics
file**: *Settings → Devices & services → Hot Water Shower Time → ⋮ → Download diagnostics*. It contains the
settings, what has been learned, why each use counted as a shower or a tap, and the tank readings, bathroom signal
and water meter of the last 24 hours (no passwords or personal data), so your situation can be replayed exactly.

## Development

Two sets of tests run on every push:

- `tests/` — the tank model, the forecast, heat loss and the shower/washing-up judgement, in plain Python
  (`pip install pytest && pytest tests --ignore=tests/ha`)
- `tests/ha/` — the integration inside a real test Home Assistant: setup, a shower followed live, washing up,
  the water meter, repairs, the setup and options screens (`pip install -r requirements_test.txt && pytest`,
  Python 3.14)

Dependabot proposes updates of the test Home Assistant and the CI actions every week. To release, add a section
`## vX.Y.Z — title` to CHANGELOG.md, set the same version in `manifest.json` and push the tag `vX.Y.Z`: the release
is published from the changelog.

## Limitations

- Without a bottom sensor showers are hard to see: no live countdown or log, little learning.
- Costs are in electricity; a gas-heated tank is not supported for cost.
- The cold water starting values are for the Netherlands/Belgium/Germany. Colder mains water elsewhere is
  learned from the bottom of the tank; warmer mains water is not, and the shower time then stays a little
  on the low, safe side.
- Live updates follow your sensors: with readings every few minutes the countdown runs on its own for up to
  4 minutes between readings.
- *Enough for today* learns when the tank is usually reheated, but cannot know about a reheat that is out of the
  ordinary; treat it as advice.
- The heat-loss watts assume the tank stands in a room of about 20 °C; the trend (and the alarm) does not depend
  on that. A tank that is never evenly hot (no full reheats) gives no heat-loss measurements.
- The legionella watch only sees the two sensors; it cannot tell whether the pipes were flushed hot.

## Nederlands

Hoe lang kan ik nog douchen? Deze integratie rekent de temperatuursensoren van je boiler om naar minuten
douchen en leert elke nacht van jullie eigen douches: het debiet, hoe de boiler gelaagd is, de
koudwatertemperatuur (uit de buitentemperatuur), wanneer de boiler echt leeg is en hoe snel hij opwarmt.
Met live aftellen tijdens het douchen, een douchelogboek, kosten per douche (ook bij een dynamisch tarief:
de prijs op het moment van opwarmen telt), vulgraad, "weer vol om" en een dashboardkaart. Volledig
Nederlandstalig in Home Assistant.

<table align="center">
<tr>
<td align="center" valign="top"><img src="assets/card-nl.png" alt="De standaardkaart" width="340"><br><b>Standaard</b></td>
<td align="center" valign="top"><img src="assets/card-copper-nl.png" alt="De kaart in de stijl Koper" width="340"><br><b>Koper</b></td>
</tr>
</table>

De kaart heeft drie stijlen, te kiezen bij **Stijl** in de kaarteditor: het instrumentenpaneel (standaard), **Koper** met
het vat zelf, het warme en koude water en een gloeiende spiraal, en **Klassiek** in de kleuren van je thema.

**Installeren:** klik op de knop bovenaan. Die opent de repository in de **Marketplace** (Home Assistant 2026.11 en
nieuwer) of in **HACS** op oudere versies (of zelf: ⋮ → **Aangepaste repositories** →
`https://github.com/Akashironld/ha-shower-time`, categorie *Integratie*). Download en voeg de integratie toe via
**Instellingen → Apparaten en diensten → Integratie toevoegen → Hot Water Shower Time**. Vanaf 2026.11 hoef je na
het installeren niet te herstarten; met HACS op een oudere versie wel. Na een **update** vraagt Home Assistant om een
herstart via *Instellingen → Systeem → Reparaties*.

**Instellen:** alleen de **temperatuursensor bovenin** en de **inhoud van de boiler** zijn verplicht. Een **sensor
onderin** is sterk aanbevolen (zonder ziet het model geen douches). Al het andere is optioneel en wordt bij Weheat
automatisch voorgesteld: opwarmstand, warmte- en stroommeter voor warm water, buitentemperatuur, prijssensor en het
debiet van de douchekop. Achteraf wijzigen kan via **Instellingen → Apparaten en diensten → Hot Water Shower Time →
Configureren**.

**Bijwerken vanaf v0.10.0 of ouder:** de melding **"De entiteit heeft geen statusklasse meer"** voor *Douchebeurten*,
*Douches vandaag*, *Douchetijd vandaag* en *Douchetijd deze week* is verwacht. Klik bij elke melding op
**Verwijderen**: alleen de oude langetermijnstatistieken verdwijnen, de sensoren blijven gewoon werken.

Debiet van je douchekop meten: zet de douche aan zoals je normaal doucht, houd een emmer eronder en kijk
hoeveel seconden het duurt tot er 10 liter in zit. Debiet = 600 ÷ seconden (75 s = 8 L/min).

**Slimme extra's:**
- **Douche of afwas?** Warm water verschijnt eerst als **WARM WATER** op de kaart en wordt **DOUCHT NU** zodra er
  genoeg warmte in douchetempo uit het vat is gegaan (een paar minuten). Met een **badkamersignaal** (vochtigheid,
  een slimme stekker op de badkamerventilatie, of een ventilator of lamp) binnen een minuut. Een **bad** telt als
  beurt (in douche-minuten warmte, ≈). Afwas, kranen en een emmer tellen apart als *Overig warm water vandaag*; een
  warmtepomp die opstart telt helemaal niet. Viel de warmtepomp even weg (geen gegevens), dan telt het warme water
  van die tijd één keer, uit de warmte, als douche (≈) vanaf het moment dat het badkamersignaal aansloeg.
- **Genoeg voor vandaag?** Hij leert wanneer jullie douchen (per weekdag) en waarschuwt als het warme water op
  raakt vóór de laatste douche van de dag; de kaart toont dan bijvoorbeeld **OP OM 21:30**.
- **Huidige douche** (minuten en kosten tot nu toe) en een **Douche**-gebeurtenis na elke douche.
- **Lek- en isolatiewacht**: meet hoeveel warmte het vat verliest als er niets gebeurt (in W/K, onafhankelijk van hoe
  heet het vat is) en ziet een druppelende warmwaterkraan aan het patroon: 's nachts koelt de onderkant gestaag
  sneller af dan de bovenkant. Melding onder *Instellingen → Reparaties*.
- **Legionellawacht**: wanneer was het hele vat (boven én onder) voor het laatst 60 °C?
- **Temperatuuradvies**: hoe laag de temperatuur van het vat kan terwijl jullie genoeg houden, en wat dat ongeveer
  scheelt. Voorlopig na 14 gemeten dagen, volledig na 28. Alleen advies: de integratie stelt niets in, en het vat moet
  wekelijks naar de legionellatemperatuur blijven gaan.
- **Totalen** voor de lange termijn (douches, minuten, stroom, kosten), ook in het energiedashboard.
- **Gezondheidscontroles** onder *Reparaties*: een sensor die niets meer geeft, boven en onder verwisseld, leren dat
  steeds mislukt.
- **Blueprints** (zie boven) voor een douchetimer, een lamp die knippert als het warme water bijna op is, een
  samenvatting na het douchen en een waarschuwing als het vandaag niet genoeg is.

## Support

Hot Water Shower Time is free and open source. If it saves you a cold shower (or some money) and you'd like to
say thanks, you can buy me a coffee ☕ — the button opens the Ko-fi tip panel straight away, no account needed:

<a href="https://ko-fi.com/akashironl/?hidefeed=true&widget=true&embed=true"><img src="https://storage.ko-fi.com/cdn/kofi2.png?v=3" alt="Buy me a coffee on Ko-fi" height="36"></a>

Vind je het handig? Een koffie via [Ko-fi](https://ko-fi.com/akashironl/?hidefeed=true&widget=true&embed=true) wordt zeer gewaardeerd. ☕

## License

MIT
