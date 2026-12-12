<p align="center">
  <img alt="Ladbrador, a golden Labrador fetching a charging plug" src="brand/png/badge.png" width="200">
</p>

# Ladbrador: smart EV charging for Norwegian homes

Ladbrador is a Home Assistant integration that charges your electric car in the
cheapest hours before you leave, without pushing the house over its hourly
energy limit. It is built for the Norwegian grid tariff: the capacity step
(*effekttrinn*), day and night grid fees, and the three ways Norwegians pay
for electricity: spot price, Norgespris and fixed price.

You set a departure time, and the charge limit in the car. Ladbrador plans the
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
- A **live power sensor for the full house**, in W or kW. For example, a
  Tibber Pulse or a different HAN reader.
- For spot price or fixed price: the **Nord Pool** or **Tibber**
  integration.
- Optional: a **battery level sensor** for the car, for example from the
  [Škoda integration](https://www.home-assistant.io/integrations/skoda/).
  Without this sensor, Ladbrador plans for a fixed quantity of energy.
- Optional: the **charge limit entity** of the car, from the same
  integration. Without it, Ladbrador plans for a full battery.

## Installation

### HACS

1. In HACS, open the menu and select *Custom repositories*. Add
   `https://github.com/haavardj/ladbrador` as an *Integration*.
2. Install **Ladbrador**. Start Home Assistant again.

### Manual

1. Copy `custom_components/ladbrador` into `<config>/custom_components/`.
2. Start Home Assistant again.

## Setup

1. Stop the smart charging in the app of your electricity supplier.
2. Stop all automations that set the charger current.

   **Caution:** Two controllers on one charger do not operate correctly
   together.

3. Go to *Settings → Devices & services → Add integration → Ladbrador*.
4. Enter the data in the five steps:
   1. **Charger:** the Easee charger that Ladbrador controls.
   2. **Meter and prices:**
      - the power sensor for the house
      - your electricity contract: spot price, Norgespris or fixed price
      - for spot price and fixed price: the source of the spot prices
   3. **Prices:** enter all prices without VAT.
      - the Nord Pool area
      - for fixed price: your price and the strømstøtte threshold
      - the grid energy fee for day (06–22) and night (22–06)
      - the price band for charging in one block (default 0.05 per kWh)
      - the time that Ladbrador keeps free before departure (default 60
        minutes)

      Refer to *How it works* for the price band and the free time.
   4. **Car:** the battery level sensor, the charge limit entity, the
      usable battery capacity and the charging efficiency.

      Enter the capacity that the battery has now, not the capacity of a
      new battery. Batteries lose capacity when they become older. The car
      can show this value as battery health. An OBD reader can also read
      it. Ladbrador also learns this value during charging. Refer to *How
      it works*.
   5. **Electrical:** the phases, the voltage, the lowest and highest
      current, the metering period (60 minutes in Norway) and the safety
      margin (default 0.95).

You can change all these settings later in *Configure*.

## Use

Ladbrador makes one device with these entities. `<name>` is the name that
you gave to the device.

| Entity | Function |
|---|---|
| `select.<name>_mode` | *Smart*, *Charge now*, *Pause* or *Off*. *Charge now* and *Pause* stay until you disconnect the car. Only *Smart* uses a plan. The attribute `mode_before_pause` contains the mode before *Pause*. Use it for a resume button. |
| `time.<name>_departure` | The time when the car must be charged. |
| `number.<name>_energy_limit_per_hour` | The kWh that the house can use in one hour. Set it a little below your capacity step. For example, set 10 for the 5–10 kW step. |
| `sensor.<name>_status` | The work that Ladbrador does now. The attribute `plan` contains the plan: blocks with start, end, kWh and mean price. The attribute `prices` contains the prices that Ladbrador compares: one for each hour, energy price plus grid fee. |
| `sensor.<name>_energy_needed` | An estimate of the kWh that the car still needs. |
| `sensor.<name>_next_charging_start`, `_planned_end`, `_planned_cost` | The plan. |
| `sensor.<name>_charger_current_limit` | The current that Ladbrador set. |
| `sensor.<name>_energy_used_this_hour` | The energy that the house used in this hour, as Ladbrador counts it. |
| `binary_sensor.<name>_charging_planned_now` | On during the planned periods. |

When Ladbrador controls the charger, it sets the Easee *smart charging*
switch to on. Thus the lights on the charger are blue.

### Dashboard

```yaml
type: entities
title: Charging
entities:
  - sensor.elbil_status
  - select.elbil_mode
  - time.elbil_departure
  - number.elbil_energy_limit_per_hour
  - sensor.elbil_next_charging_start
  - sensor.elbil_planned_end
  - sensor.elbil_energy_used_this_hour
```

### Plan chart

This chart uses [apexcharts-card](https://github.com/RomRider/apexcharts-card).
It shows the price of each hour as a step. The hours with planned charging
are amber. An hour is amber if a part of it has planned charging.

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

Each price is a flat step from the start of its hour to the end. Do not use
columns. Apexcharts-card puts the two series next to each other, and each
column is then only half an hour wide.

## How it works

### Energy needed

Ladbrador uses this formula:

    energy needed = (charge limit − battery level) × grid energy per battery percent

Ladbrador reads the charge limit from the car. It has no target of its own.
If the settings contain no charge limit entity, Ladbrador plans for a full
battery. If the car does not answer, Ladbrador uses the last value.

At the start, the grid energy per battery percent is:

    battery capacity ÷ efficiency ÷ 100

Then Ladbrador learns this value during charging:

- In each charging session, Ladbrador compares the energy from the charger
  with the change of the battery level. It uses only battery levels between
  10 and 90 %.
- A session is valid if the battery level increases by 10 % or more. The
  value must also be 0.6 to 1.5 times the value from the settings.
- After two valid sessions, Ladbrador uses the median of the last ten.
- The value includes charging losses, battery heating and battery wear.
- Ladbrador uses only the battery sensor in the settings. Thus a different
  car on the same charger does not change the value.
- The status sensor shows the value in the attribute `kwh_per_percent`.
- To use only the values from the settings, set learning to off in *Car*.

### The car stops the charging

The energy needed is an estimate for the plan. Ladbrador does not use it to
stop the charging. Only the car knows when it is full. For example, a cold
battery needs more energy for each percent than the estimate.

- Ladbrador decides when the car can charge: in the cheapest periods, and
  below the limit for each hour.
- The car decides how much it charges. Set the charge limit in the car.
- Until the car stops by itself, Ladbrador keeps the energy needed at the
  energy for one battery percent or more. Thus the plan always has a period
  that remains, and the car continues to charge.
- This also applies when the battery level is at the charge limit or above
  it, and when there is no battery sensor.

### Plan

Ladbrador fills the cheapest periods first. In each period, the car can get
the maximum power of the charger. But the car gets less if the hourly
limit and the usual house load make this necessary.

Households pay one price for each hour. Thus all quarters in one hour have
the same cost. Sometimes Ladbrador needs only a part of an hour:

- If the block continues after the hour, Ladbrador charges at the end of
  the hour.
- If the block stops in the hour, Ladbrador charges at the start of the
  hour.

Thus the hours make one block, and the cost does not increase. With a
15-minute metering period, the quarters can have different prices. Then
Ladbrador puts each quarter where its price puts it.

On some nights, the prices are almost equal. Then the cheapest periods can
be at many different times in the night. Ladbrador charges in one block if
these two conditions are true:

- The cheapest periods make more than one block, or they go into the last
  hour before departure.
- One block costs a maximum of 5 øre per kWh more.

Ladbrador selects a block that keeps the last hour before departure free.
You can change the two values in *Configure*: the price band (default 0.05
per kWh) and the free time (default 60 minutes). To compare by price only,
set the price band to 0. The price band also applies during charging.
Ladbrador does not pause to start again in an hour that is only a little
cheaper.

The reasons:

- A battery becomes cold during a long pause. When the car starts again,
  it can use more energy to make the battery warm.
- Some cars do not start again after a pause.
- On a night with almost equal prices, more blocks save almost no money.

A test used all nights of October 2026 and February 2026, at 10, 20 and 40
kWh. With the price band, only one night had more than one block. The cost
for the month was 0.05 to 0.37 % higher. Ladbrador does not decrease the
current to make the charging longer. A car that charges at low current
stays on longer and loses more energy.

### Prices for tomorrow

The spot prices for tomorrow come at approximately 13:00. Before that time,
Ladbrador uses the price of the same hour on the day before. Thus a car that
you connect in the morning waits for the night. It does not charge in the
more expensive hours of today. Ladbrador uses hours with no price and no
estimate last.

Ladbrador gets the prices for today one time. It asks for the prices for
tomorrow from 13:05. Then it asks again every 15 minutes until the prices
come.

### Energy count for the hour

Each value from the power sensor counts until the next value. At the start
of a new hour, Ladbrador divides the value between the two hours. After a
restart, Ladbrador counts the hour again from the recorder. On the
installation of the author, the count agrees with the meter register to
±0.01 kWh.

### Current control

Every 10 seconds, Ladbrador calculates the power that the car can use for
the remaining part of the hour:

    allowed W = (limit × margin − kWh used this hour) ÷ time left − house W

Ladbrador then sets the charger to this current in amperes. The current is
never more than the maximum of the charger.

- Below 6 A, Ladbrador pauses the car.
- Ladbrador decreases the current immediately if a delay would cause the
  house to go above the limit.
- After such a pause, Ladbrador starts the car again only when it can give
  8 A or more. It starts at half of the allowed current. Thus a large load
  in the house, for example an oven, does not stop and start the car every
  few minutes.
- Ladbrador increases the current in steps of half the difference. There
  are a minimum of 200 seconds between the steps. For the last 4 A or less,
  Ladbrador waits 5 minutes.

The house load is the power of the meter minus the power of the charger.
After a change of current, the two can show the change up to 30 seconds
apart. After each change, and when the power of the charger changes
quickly, Ladbrador keeps the last house load for 20 to 40 seconds (a
maximum of 60). Thus Ladbrador does not think that a late value is a new
load.

### Full car

When the car is full, Ladbrador keeps current available for cabin heating.
The current stays below the limit. Ladbrador decreases this current when
necessary. It increases it a maximum of one time in 15 minutes.

After the car stops charging by itself, this continues until you disconnect
the car or change the charge limit in the car. It also continues when cabin heating causes
the charger to show charging again. The car can then charge again the one
or two percent that the heating used, at the price of that hour.

### Battery level delay

The battery level from the car can come late. During charging, and for 15
minutes after, a new battery level never increases the energy needed.

### Settings

When you change the settings, Ladbrador starts again but keeps control of
the charger. The current limit and the mode do not change.

## Limitations

- Ladbrador supports only Easee chargers.
- Ladbrador does not protect your main fuse. Use a load balancer, for
  example the Easee Equalizer.
- Ladbrador does not use the monthly limit of 5,000 kWh for Norgespris and
  strømstøtte.
- The strømstøtte threshold changes each year. Change it in *Configure*.

## Roadmap

- More chargers and cars.
- Default day and night fees for each grid company.
- A record of the capacity step for the full month.

## Development

The planner, the regulator and the meter do not use Home Assistant. Test
them with pytest:

    python -m pytest tests

The tests for the controller and the setup flow use the Home Assistant test
harness and a simulated Easee charger. Without the harness, pytest skips
these tests. The harness operates on Linux and macOS, not on Windows:

    pip install -r requirements_test.txt
    python -m pytest tests

## Licence

Copyright © 2026 Håvard Dagenborg.

Ladbrador is free software under the
[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0). You can use,
change and share it, also for commercial use. But all persons who receive a
changed version, or use it over a network, must be able to get its source
code under the same licence.
