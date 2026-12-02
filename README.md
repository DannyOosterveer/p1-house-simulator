# P1 House Simulator

A Home Assistant custom integration that simulates a household and sends its
net grid power to a [Benefactus "Slimme Meter Simulator met WiFi"](https://www.benefactus.nl/downloads/slimmemetersimulator_esp/index.htm).
The simulator puts DSMR 5 telegrams on its P1 port, so anything that reads a
P1 port, such as the meter dongle of a home battery, sees a "house" that you
control from Home Assistant.

It is made for testing home batteries on a bench: switch a kettle on, let the
sun come out, and watch how the battery reacts.

```
base load + appliances - solar + battery (charging positive) = grid power
                                                                   |
                                             current = power / voltage, per phase
                                                                   |
                                              Benefactus simulator -> P1 port
```

## What you get

- **Base load**: a number in watt. With three phases it is spread evenly.
- **Appliances**: add as many as you like, each with a name, a power and a
  phase. Each one becomes a switch.
- **Solar panels**: one or more arrays with a peak power (Wp), tilt,
  orientation and a phase. An array *follows the sun* (a smooth curve from
  the position of the sun at your home location, with a cloud cover slider
  from 0 to 100 %), has *variable clouds* (the same
  curve, with random clouds that make the production drop for a while), or
  is set by hand with a slider in watt.
- **Battery feedback**: pick the power sensor of the real battery, so the
  meter shows what the battery actually does. You choose whether a positive
  value means charging or discharging.
- **Sensors** for simulated consumption, solar production, battery power and
  grid power (total and, with three phases, per phase), plus what the
  simulator itself reports: power, meter readings, tariff, gas.

Everything sits on one device in Home Assistant.

## Requirements

- Home Assistant 2026.10 or newer.
- A Benefactus Slimme Meter Simulator with WiFi (tested with firmware r.120)
  that Home Assistant can reach over HTTP on your local network.

## Installation

1. In Home Assistant open the **Marketplace** (called HACS before 2026.11).
2. Open the menu, choose **Custom repositories**, add
   `https://github.com/DannyOosterveer/p1-house-simulator` with type
   **Integration**.
3. Install **P1 House Simulator** and restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration** and pick
   **P1 House Simulator**.

Manual installation: copy `custom_components/p1_house_simulator` into the
`custom_components` folder of your Home Assistant configuration and restart.

## Set-up

The first screen asks for:

| Field | Meaning |
|---|---|
| Address | IP address or host name of the simulator. Use a fixed address; the mDNS name answers slowly. |
| Connection | 1 phase (everything on L1, L2 and L3 at zero) or 3 phases. |
| Mains voltage | Used to convert power to current, and sent to the simulator. Default 230 V. |
| Send interval | How often the values are sent again when nothing changes. Default 30 s. |
| Set the simulator's default current to 0 A | See the warning below. |

Then add appliances, solar panels and battery feedback from the integration's
page with the **Add appliance**, **Add solar panels** and **Add battery
feedback** buttons. Phases, voltage and interval can be changed later with
**Configure**; the address with **Reconfigure**.

### Warning: the simulator's default current

If the simulator receives no new current for `POWERCHANGE_TIMEOUT` seconds
(300 s by default), it falls back to `DEFAULT_CURRENT`. Out of the box that is
30 A per phase, more than 20 kW of consumption. A battery that regulates on
this meter then starts discharging at full power. This happens when Home
Assistant is down, restarting for a long time, or the WiFi drops.

The integration sends the current values again every send interval, which
keeps the time-out from expiring during normal operation. For the cases where
Home Assistant is not there, tick **Set the simulator's default current to
0 A**. That changes the `DEFAULT_CURRENT` setting stored on the simulator. It
is not changed back when you remove the integration; you can set it again on
the simulator's own web page.

## How it works

- Grid power per phase = consumption − solar + battery (charging positive).
  Positive is import, negative is export.
- The simulator works with current and voltage, so the integration sends
  `current = power / voltage` per phase, rounded to 1 mA. A negative current
  means export.
- Changes are collected for half a second and sent together; only the
  values that changed are sent. Everything is sent again every send
  interval.
- Solar production in *follow the sun* mode is calculated from the position
  of the sun at the home location set in Home Assistant, every 30 seconds.
  The direct beam weakens the more atmosphere it crosses and counts for the
  angle at which it hits the panel, so tilt and orientation matter: a roof
  facing south at 35° reaches about half its peak power at noon in late
  November in the Netherlands and nearly all of it in June. The cloud cover
  slider scales the whole curve with `1 − 0.75 × cloud cover^3.4` (Kasten &
  Czeplak); fully overcast leaves 25 %. Temperature, shading and inverter
  limits are ignored; it is meant to look plausible, not to forecast.
- In *variable clouds* mode random clouds pass on top of that curve. A cloud
  makes the production drop within 3 to 8 seconds, hold, and recover just as
  fast. Six in seven are small clouds (20 seconds to 3 minutes, 20 to 40 % of
  the production left); the rest are big ones (5 to 20 minutes, 15 to 30 %
  left). The *passing clouds* slider sets how often they come: on average
  one every 10 minutes at 10 %, every 2 minutes at 50 %, every minute at
  100 %, and never at 0 %. Big clouds arrive and leave more slowly (10 to
  40 seconds). The production is never perfectly steady: a clear sky moves
  between 97 and 100 %, and what is left under a cloud varies by up to 30 %
  as the cloud gets thicker and thinner. The values are recalculated every
  2 seconds.
- The simulator's clock starts at a built-in date after every restart. The
  integration sets it at start-up, when it notices the clock is off, and once
  an hour.
- When the simulator is unreachable, the sensors that come from the simulator
  become unavailable. The house itself keeps working and the values are sent
  as soon as the simulator is back.
- When the integration is unloaded or reloaded it sends 0 A once, so the
  simulator is not left on the last values.
- Numbers and switches keep their value across restarts.

## Limitations

- Only the Benefactus simulator is supported as output. The house model is
  separate from the output (`model.py` and `output.py`), so other outputs can
  be added.
- The simulator has no authentication and uses plain HTTP. Keep it on a
  trusted network.
- Tariff and gas are shown but not controlled.
- The meter readings (kWh) of the simulator start at zero after it restarts.

## Development

```bash
uv sync --group dev
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Translations are generated: edit `scripts/build_translations.py` and run it.

The tests mock the simulator. Nothing in the test suite talks to real
hardware.

---

## Nederlands

Deze integratie simuleert een huishouden in Home Assistant en stuurt het
netvermogen naar een [Slimme Meter Simulator met WiFi van Benefactus](https://www.benefactus.nl/downloads/slimmemetersimulator_esp/index.htm).
De P1-meter van bijvoorbeeld een thuisbatterij ziet daardoor een "huis" dat je
zelf bedient: basisverbruik, apparaten als schakelaars, zonnepanelen die de zon
volgen (desgewenst met willekeurig overtrekkende wolken) of handmatig
instelbaar zijn, en terugkoppeling van het echte batterijvermogen.

**Installeren:** open de Marketplace (voorheen HACS), kies in het menu
*Aangepaste repository's*, voeg
`https://github.com/DannyOosterveer/p1-house-simulator` toe als *Integratie*,
installeer *P1 House Simulator* en herstart Home Assistant. Voeg de integratie
daarna toe via *Instellingen → Apparaten & diensten*.

**Let op:** hoort de simulator 300 seconden niets, dan valt hij terug op zijn
standaardstroom. Standaard is dat 30 A per fase, ruim 20 kW afname, en een
batterij gaat dan vol ontladen. Vink bij het instellen *Zet de standaardstroom
van de simulator op 0 A* aan als er een batterij aan hangt. Die instelling
wordt op de simulator zelf opgeslagen.

Netvermogen = verbruik − zon + batterij (laden positief). Positief is afname,
negatief is teruglevering.

## License

MIT
