<p align="center">
  <img alt="Ladbrador, a golden Labrador fetching a charging plug" src="brand/png/badge.png" width="200">
</p>

# Ladbrador: smart EV charging for Norwegian homes

Ladbrador is a Home Assistant integration that charges your electric car in the
cheapest hours before you leave, without pushing the house over its hourly
energy limit. It is built for the Norwegian grid tariff: the capacity step
(*effekttrinn*), day and night grid fees, and the three ways Norwegians pay
for electricity: spot price, Norgespris and fixed price.

You set a departure time and a target battery level. Ladbrador plans the
charging, then steers the charger's current every few seconds so that the
house, car included, stays under the energy limit you set for each hour.

> **Status:** early. Ladbrador runs on one home: an Easee charger on one phase,
> a Škoda Enyaq, a Tibber Pulse and the Arva grid area (NO4). It supports
> Easee chargers only for now. Other chargers, cars and grid companies are
> planned. Bug reports and test results from other setups are welcome.

**About the name.** *Lad bra* is Norwegian for "charge well", and *-dor* is
the one who does it, as in *matador*. And like a Labrador, Ladbrador waits
patiently, fetches what you need and stays loyal to your capacity step.

## Why

Norwegian households pay a monthly capacity charge based on their highest
hourly energy use. One hour of car charging on top of cooking and heating
can lift you to a higher step for the whole month. Ladbrador keeps every hour
under your limit and moves the charging to the hours that cost least.

## Features

- **Plans by price.** Picks the cheapest slots between plug-in and
  departure, and plans again every 15 minutes, when new prices arrive, and
  when the battery level or your settings change. When prices are nearly
  equal, it charges in one block instead of scattered slots.
- **Keeps the hourly limit.** Counts the house's energy this hour from a
  live power meter and gives the car only what is left, with a safety
  margin. Stays well under the limit rather than risk going over.
- **Norwegian prices.**
  - *Spot price* from the Nord Pool or Tibber integration. Spot prices come
    per 15 minutes, but households are billed per hour at the mean of the
    hour's four quarters, so Ladbrador ranks whole hours.
  - *Norgespris*: the same price every hour, so only the grid fee matters.
  - *Fixed price* with *strømstøtte* (needs the Nord Pool integration for
    the spot price): the state pays 90 % of the spot price
    above a threshold (77 øre/kWh excl. VAT in 2026) whatever your contract,
    so an hour with a very high spot price can cost you less than a normal
    one. Ladbrador charges then.
  - Day and night grid fees (*energiledd*) are added before ranking.
- **Charger-friendly.** Changes the current at most once a minute when
  lowering and every few minutes when raising, pauses below 6 A, and
  resumes an Easee charger that gets stuck.
- **Safe fallbacks.**
  - Hands the charger back at full current when you unplug or turn
    Ladbrador off.
  - If the charger stops reporting (a cloud dropout, a restart), Ladbrador
    assumes nothing has changed and keeps regulating. It never takes
    silence for "unplugged".
  - If the meter stops reporting, it charges at the minimum current at
    most, and pauses when its running count says the hour is used up.
  - If the charger refuses a command, it tries again after 30 seconds,
    then at growing intervals up to 5 minutes.
  - With no prices at all, it charges at once.

## Requirements

- Home Assistant 2025.1 or newer.
- An **Easee** charger with the [Easee integration](https://github.com/nordicopen/easee_hass).
- A **live power sensor for the whole house**, in W or kW, for example a
  Tibber Pulse or another HAN reader.
- For spot or fixed price: the **Nord Pool** or **Tibber** integration.
- Optional: a **battery level sensor** for the car, for example from the
  [MySkoda integration](https://github.com/skodaconnect/homeassistant-myskoda).
  Without it, Ladbrador plans for a fixed amount of energy.

## Installation

### HACS

1. In HACS, open the menu → *Custom repositories*, add
   `https://github.com/haavardj/ladbrador` as an *Integration*.
2. Install **Ladbrador** and restart Home Assistant.

### Manual

Copy `custom_components/ladbrador` into `<config>/custom_components/` and
restart Home Assistant.

## Setup

First turn off smart charging in your electricity supplier's app, and any
automation that sets the charger's current. Two controllers on one charger
will fight.

Then go to *Settings → Devices & services → Add integration → Ladbrador*:

1. **Charger:** the Easee charger to control.
2. **Meter and prices:** the house power sensor, your electricity contract
   (spot price, Norgespris or fixed price) and, for spot and fixed price,
   where to get spot prices.
3. **Prices:** the Nord Pool area, your fixed price and strømstøtte
   threshold if you have a fixed price, and the grid energy fee for day
   (06–22) and night (22–06). Enter prices without VAT. Also the price
   band for charging in one block (default 0.05 per kWh) and the time
   kept free before departure (default 60 minutes); see *How it works*.
4. **Car:** battery level sensor, usable battery capacity and charging
   efficiency. Enter the battery's present capacity, not the capacity when
   new: batteries lose capacity as they wear. The car may show it as
   battery health, or an OBD reader can read it. Ladbrador also learns this
   from charging; see *How it works*.
5. **Electrical:** phases, voltage, lowest and highest current, metering
   period (60 minutes in Norway) and the safety margin (default 0.95).

You can change all of these later under *Configure*.

## Using it

Ladbrador creates one device with these entities (`<name>` is the name you
gave it):

| Entity | What it does |
|---|---|
| `select.<name>_mode` | *Smart*, *Charge now*, *Pause* or *Off*. *Charge now* and *Pause* last until you unplug. Only *Smart* follows a plan. The attribute `mode_before_pause` holds the mode that *Pause* interrupted, for a resume button. |
| `time.<name>_departure` | When the car must be charged. |
| `number.<name>_target_battery_level` | Battery level to charge to. |
| `number.<name>_energy_limit_per_hour` | kWh the house may use per hour. Set it just under your capacity step, e.g. 10 for the 5–10 kW step. |
| `sensor.<name>_status` | What Ladbrador is doing. Its attributes hold the plan (`plan`: blocks with start, end, kWh and average price) and the prices it ranks by (`prices`: one per hour, energy price plus grid fee). |
| `sensor.<name>_energy_needed` | kWh still needed. |
| `sensor.<name>_next_charging_start`, `_planned_end`, `_planned_cost` | The plan. |
| `sensor.<name>_charger_current_limit` | The current Ladbrador has set. |
| `sensor.<name>_energy_used_this_hour` | The house's energy this hour, as Ladbrador counts it. |
| `binary_sensor.<name>_charging_planned_now` | On during planned slots. |

While Ladbrador controls the charger it turns on the Easee *smart charging*
switch, so the charger's LEDs turn blue.

### Dashboard

```yaml
type: entities
title: Charging
entities:
  - sensor.elbil_status
  - select.elbil_mode
  - time.elbil_departure
  - number.elbil_target_battery_level
  - number.elbil_energy_limit_per_hour
  - sensor.elbil_next_charging_start
  - sensor.elbil_planned_end
  - sensor.elbil_energy_used_this_hour
```

### Showing the plan

With [apexcharts-card](https://github.com/RomRider/apexcharts-card), this
chart shows the price of each hour as a step, with the hours Ladbrador
plans to charge in amber. An hour is amber if any planned charging falls
inside it.

```yaml
type: custom:apexcharts-card
header: {show: true, title: Charging plan}
graph_span: 24h
span: {start: hour, offset: -1h}
now: {show: true}
apex_config:
  dataLabels: {enabled: false}
series:
  - entity: sensor.elbil_status
    name: Charging
    type: area
    curve: stepline
    color: "#FFB627"
    opacity: 0.9
    stroke_width: 1
    extend_to: false
    data_generator: |
      const plan = entity.attributes.plan || [];
      const on = (t) => plan.some(b => Date.parse(b.start) < t + 3600000 && Date.parse(b.end) > t);
      const out = [];
      for (const p of entity.attributes.prices || []) {
        const t = Date.parse(p.start);
        const v = on(t) ? p.price : null;
        out.push([t, v], [t + 3599000, v]);
      }
      return out;
  - entity: sensor.elbil_status
    name: Price
    type: area
    curve: stepline
    color: "#5C6B80"
    opacity: 0.55
    stroke_width: 1
    extend_to: false
    data_generator: |
      const plan = entity.attributes.plan || [];
      const on = (t) => plan.some(b => Date.parse(b.start) < t + 3600000 && Date.parse(b.end) > t);
      const out = [];
      for (const p of entity.attributes.prices || []) {
        const t = Date.parse(p.start);
        const v = on(t) ? null : p.price;
        out.push([t, v], [t + 3599000, v]);
      }
      return out;
```

Each price is drawn as a flat step from the start of its hour to the end.
Columns do not work well here: apexcharts-card draws the two series side by
side, each half an hour wide.

## How it works

**Planning.** Energy needed = (target − battery level) × grid energy per
battery percent. At first that is battery capacity ÷ efficiency ÷ 100.
Ladbrador then learns it from charging: in each session it compares the
energy the charger delivered with the battery percent it moved, counting
readings between 10 and 90 %. A session counts if it moves the battery at
least 10 %, and its figure is within 0.6–1.5 times the configured one.
From the second such session, Ladbrador plans with the median of the last
ten. The figure covers charging losses, battery heating and wear. Only the
configured battery sensor counts, so another car on the charger does not
change it. The status sensor shows it as `kwh_per_percent`; turn learning
off under *Car* to use the configured values. Ladbrador fills the cheapest
slots first. Each slot can deliver the
charger's maximum power, less what the hourly limit leaves after the
house's usual load.

Within an hour all quarters cost the same, since households are billed per
hour. When only part of an hour is needed, Ladbrador charges at the end of
that hour if the block continues after it, or at the start if the block
ends there, so the hours join into one block at no extra cost. With a
15-minute metering period the quarters can differ in price, and then
Ladbrador leaves them where the prices put them.

On nights when prices are nearly equal, the cheapest slots can be scattered
across the night. If they are split into several blocks, or run into the
last hour before departure, Ladbrador charges in one block instead when that
costs at most 5 øre per kWh more. It prefers a block that leaves the last
hour before departure free. Both values are set in *Configure*: the price
band (0.05 per kWh by default) and the time kept free (60 minutes). Set the
price band to 0 to rank by price alone. The same band applies while the car
charges: Ladbrador keeps charging rather than pausing to start again in a
slightly cheaper hour later.

Why: a car that starts charging on a battery that has cooled during a long
pause can spend extra energy heating it, and some cars fail to resume after
a pause, while on a flat-price night a split saves next to nothing.
Replaying every night of October 2026 and February 2026 at 10, 20 and 40
kWh, the price band removed all but one split night and cost 0.05-0.37 %
more over the month. Ladbrador never lowers the current to spread the
charging, since a car awake at low current loses more.

Tomorrow's spot prices arrive around 13:00. Until then, Ladbrador ranks an
unpublished hour by the price at the same time the day before, so a car
plugged in during the morning waits for the night instead of charging in
today's dearer hours. Hours with no price and no estimate are used last.
Today's prices are fetched once. Tomorrow's are asked for from 13:05, then
every 15 minutes until they arrive.

**Counting the hour.** Every reading of the power sensor counts until the
next one, split at the hour boundary. After a restart Ladbrador recounts the
hour from the recorder. On the author's setup the count matches the meter
register within ±0.01 kWh.

**Regulating.** Every 10 seconds Ladbrador computes what the car may draw for
the rest of the hour:

    allowed W = (limit × margin − kWh used this hour) ÷ time left − house W

and sets the charger to that many amps, never more than the charger's own
maximum. Below 6 A it pauses the car. It lowers the current at once if
waiting would break the limit itself. After such a pause it restarts only
when there is room for at least 8 A, and at half the allowed current, so a
busy house (an oven, say) does not stop and start the car every few
minutes. Raises go in halves, at least 200 seconds apart; the last few amps
(less than 4) wait 5 minutes.

House load is the meter's power minus the charger's, and the two report a
change of current up to half a minute apart. After each change, and when
the charger's power jumps, Ladbrador keeps the last house load for 20-40
seconds (60 at most) so that a late reading is not taken for a new load.

When the car is full, Ladbrador keeps current available for heating the
cabin, within the limit. It lowers that current when needed, but raises it
at most every 15 minutes. Once the car has stopped charging by itself, this
holds until you unplug or change the target, also when heating the cabin
makes the charger report charging again. The car may then top up the
percent or two the heating used, at the price of the hour.

The car's battery level can lag behind the charging. While the car
charges, and for 15 minutes after, a new reading never raises the energy
still needed.

Changing the settings reloads Ladbrador without letting go of the charger:
the current limit and the mode stay as they were.

## Limitations

- Easee chargers only.
- Ladbrador does not protect your main fuse. Use a load balancer such as the
  Easee Equalizer.
- The 5,000 kWh monthly cap on Norgespris and strømstøtte is ignored.
- The strømstøtte threshold changes each year. Update it in *Configure*.

## Roadmap

- More chargers and cars.
- Grid company presets for day/night fees.
- Capacity step tracking across the month.

## Development

The planner, regulator and meter have no Home Assistant imports and are
tested with plain pytest:

    python -m pytest tests

The controller and the setup flow are tested inside Home Assistant's test
harness, with a fake Easee charger. Those tests are skipped unless the
harness is installed (it runs on Linux and macOS, not Windows):

    pip install -r requirements_test.txt
    python -m pytest tests

## Licence

Copyright © 2026 Håvard Dagenborg.

Ladbrador is free software under the
[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0). You may use,
change and share it, also commercially, as long as anyone who receives a
changed version, or uses one over a network, can get its source code under
the same licence.
