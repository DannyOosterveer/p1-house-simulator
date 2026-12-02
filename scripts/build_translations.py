"""Generate translations/en.json and translations/nl.json.

Both languages are kept side by side here so they cannot drift apart.
Run: python scripts/build_translations.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

TARGET = (
    Path(__file__).parent.parent / "custom_components/p1_house_simulator/translations"
)

# Every leaf is a pair: (English, Dutch).
T = tuple[str, str]

OPTION_FIELDS: dict[str, Any] = {
    "data": {
        "phases": ("Connection", "Aansluiting"),
        "voltage": ("Mains voltage", "Netspanning"),
        "send_interval": ("Send interval", "Verstuurinterval"),
        "zero_default_current": (
            "Set the simulator's default current to 0 A",
            "Zet de standaardstroom van de simulator op 0 A",
        ),
    },
    "data_description": {
        "phases": (
            "With one phase everything is on L1 and L2 and L3 stay at 0.",
            "Bij één fase staat alles op L1 en blijven L2 en L3 op 0.",
        ),
        "voltage": (
            "Used to convert power to current and sent to the simulator.",
            "Hiermee wordt vermogen omgerekend naar stroom; de simulator krijgt deze spanning ook mee.",
        ),
        "send_interval": (
            "The current is sent again this often, even when nothing changed. Keep it well below the simulator's POWERCHANGE_TIMEOUT (300 s by default).",
            "Zo vaak wordt de stroom opnieuw verstuurd, ook als er niets verandert. Houd dit ruim onder POWERCHANGE_TIMEOUT van de simulator (standaard 300 s).",
        ),
        "zero_default_current": (
            "Recommended when a battery is connected. If the simulator hears nothing for POWERCHANGE_TIMEOUT seconds, for example because Home Assistant is down, it falls back to its DEFAULT_CURRENT. Out of the box that is 30 A per phase (about 7 kW per phase of consumption), so a battery would start discharging at full power. This option changes the DEFAULT_CURRENT setting stored on the simulator to 0; it is not changed back when you remove the integration.",
            "Aanbevolen als er een batterij aan hangt. Hoort de simulator POWERCHANGE_TIMEOUT seconden niets, bijvoorbeeld omdat Home Assistant uit staat, dan valt hij terug op DEFAULT_CURRENT. Standaard is dat 30 A per fase (ongeveer 7 kW verbruik per fase), waardoor een batterij op vol vermogen gaat ontladen. Deze optie zet de instelling DEFAULT_CURRENT op de simulator zelf op 0; bij het verwijderen van de integratie wordt dat niet teruggezet.",
        ),
    },
}

HOST = {
    "data": {"host": ("Address", "Adres")},
    "data_description": {
        "host": (
            "IP address or host name of the simulator, for example 192.168.1.50.",
            "IP-adres of hostnaam van de simulator, bijvoorbeeld 192.168.1.50.",
        )
    },
}

ERRORS = {
    "cannot_connect": (
        "Cannot reach the simulator at this address.",
        "De simulator is op dit adres niet bereikbaar.",
    ),
    "invalid_response": (
        "This device does not answer like a Benefactus smart meter simulator.",
        "Dit apparaat antwoordt niet als een Slimme Meter Simulator van Benefactus.",
    ),
}

NAME = {"name": ("Name", "Naam")}
PHASE = {"phase": ("Phase", "Fase")}
PHASE_DESC = {
    "phase": (
        "Only asked for a three-phase house.",
        "Wordt alleen gevraagd bij een huis met drie fasen.",
    )
}


def subentry(
    entry_type: T,
    add: T,
    change: T,
    data: dict[str, T],
    data_description: dict[str, T],
    duplicate: T | None = None,
) -> dict[str, Any]:
    step = {
        "data": {**NAME, **data, **PHASE},
        "data_description": {**data_description, **PHASE_DESC},
    }
    result: dict[str, Any] = {
        "entry_type": entry_type,
        "initiate_flow": {"user": add, "reconfigure": change},
        "step": {
            "user": {"title": add, **step},
            "reconfigure": {"title": change, **step},
        },
        "abort": {
            "reconfigure_successful": ("Saved.", "Opgeslagen."),
        },
    }
    if duplicate:
        result["error"] = {"already_configured": duplicate}
    return result


def meter(en: str, nl: str) -> dict[str, T]:
    return {"name": (f"Meter {en}", f"Meter {nl}")}


STRINGS: dict[str, Any] = {
    "config": {
        "step": {
            "user": {
                "title": ("Smart meter simulator", "Slimme meter simulator"),
                "description": (
                    "Connect a Benefactus smart meter simulator with WiFi ([manual]({docs_url})). Home Assistant simulates a house and sends its grid power to the simulator. Appliances, solar panels and battery feedback are added afterwards.",
                    "Koppel een Slimme Meter Simulator met WiFi van Benefactus ([handleiding]({docs_url})). Home Assistant simuleert een huis en stuurt het netvermogen naar de simulator. Apparaten, zonnepanelen en batterij-terugkoppeling voeg je daarna toe.",
                ),
                "data": {**HOST["data"], **OPTION_FIELDS["data"]},
                "data_description": {
                    **HOST["data_description"],
                    **OPTION_FIELDS["data_description"],
                },
            },
            "reconfigure": {
                "title": ("Change address", "Adres wijzigen"),
                **HOST,
            },
        },
        "error": ERRORS,
        "abort": {
            "already_configured": (
                "This simulator is already set up.",
                "Deze simulator is al ingesteld.",
            ),
            "reconfigure_successful": ("Address saved.", "Adres opgeslagen."),
            "wrong_device": (
                "A different simulator answers at this address.",
                "Op dit adres antwoordt een andere simulator.",
            ),
        },
    },
    "options": {
        "step": {"init": {"title": ("Settings", "Instellingen"), **OPTION_FIELDS}}
    },
    "config_subentries": {
        "appliance": subentry(
            ("Appliance", "Apparaat"),
            ("Add appliance", "Apparaat toevoegen"),
            ("Change appliance", "Apparaat wijzigen"),
            {"power": ("Power", "Vermogen"), "profile": ("Behaviour", "Gedrag")},
            {
                "power": (
                    "What the appliance uses while it is switched on.",
                    "Wat het apparaat verbruikt als het aan staat.",
                ),
                "profile": (
                    "Constant: draws its power as long as it is on, like a kettle. Cycling: heats up for one to three minutes and then switches on and off by itself to hold its temperature, like a hob or an oven.",
                    "Constant: verbruikt zijn vermogen zolang het aan staat, zoals een waterkoker. Pendelend: warmt één tot drie minuten op en schakelt daarna vanzelf aan en uit om op temperatuur te blijven, zoals een kookplaat of oven.",
                ),
            },
        ),
        "solar": subentry(
            ("Solar panels", "Zonnepanelen"),
            ("Add solar panels", "Zonnepanelen toevoegen"),
            ("Change solar panels", "Zonnepanelen wijzigen"),
            {
                "peak_power": ("Peak power", "Piekvermogen"),
                "mode": ("Production", "Opbrengst"),
                "tilt": ("Tilt", "Hellingshoek"),
                "orientation": ("Orientation", "Oriëntatie"),
            },
            {
                "mode": (
                    "Follow the sun: a smooth curve from the position of the sun at your home location and a cloud cover you set. Variable clouds: the same, with random clouds that make the production drop for a while. Manual: you set the power yourself.",
                    "Volgt de zon: een gladde kromme uit de zonnestand op je thuislocatie en een bewolking die je instelt. Wisselend bewolkt: hetzelfde, met willekeurige wolken waardoor de opbrengst tijdelijk inzakt. Handmatig: je stelt het vermogen zelf in.",
                ),
                "tilt": (
                    "0 = flat, 90 = upright. Not used in manual mode.",
                    "0 = plat, 90 = rechtop. Speelt geen rol bij handmatig.",
                ),
                "orientation": (
                    "Compass direction the panels face: 90 = east, 180 = south, 270 = west. Not used in manual mode.",
                    "Kompasrichting waar de panelen naartoe wijzen: 90 = oost, 180 = zuid, 270 = west. Speelt geen rol bij handmatig.",
                ),
            },
        ),
        "battery": subentry(
            ("Battery feedback", "Batterij-terugkoppeling"),
            ("Add battery feedback", "Batterij-terugkoppeling toevoegen"),
            ("Change battery feedback", "Batterij-terugkoppeling wijzigen"),
            {
                "entity_id": ("Power sensor", "Vermogenssensor"),
                "sign": ("Sign of the sensor", "Teken van de sensor"),
            },
            {
                "entity_id": (
                    "Sensor with the actual power of the battery. It is added to the grid power, so the meter shows what the battery does.",
                    "Sensor met het werkelijke vermogen van de batterij. Dit telt mee in het netvermogen, zodat de meter laat zien wat de batterij doet.",
                ),
                "sign": (
                    "What a positive value of this sensor means.",
                    "Wat een positieve waarde van deze sensor betekent.",
                ),
            },
            (
                "This sensor is already used for battery feedback.",
                "Deze sensor wordt al gebruikt voor batterij-terugkoppeling.",
            ),
        ),
    },
    "selector": {
        "phases": {
            "options": {
                "1": ("1 phase", "1 fase"),
                "3": ("3 phases", "3 fasen"),
            }
        },
        "phase": {
            "options": {
                "l1": ("L1", "L1"),
                "l2": ("L2", "L2"),
                "l3": ("L3", "L3"),
                "all": ("Spread over all phases", "Verdeeld over alle fasen"),
            }
        },
        "appliance_profile": {
            "options": {
                "steady": ("Constant", "Constant"),
                "cycling": (
                    "Cycling on and off (hob, oven)",
                    "Pendelend aan en uit (kookplaat, oven)",
                ),
            }
        },
        "solar_mode": {
            "options": {
                "sun": ("Follow the sun", "Volgt de zon"),
                "variable": ("Variable clouds", "Wisselend bewolkt"),
                "manual": ("Manual", "Handmatig"),
            }
        },
        "battery_sign": {
            "options": {
                "charging": ("Positive = charging", "Positief = laden"),
                "discharging": ("Positive = discharging", "Positief = ontladen"),
            }
        },
    },
    "entity": {
        "number": {
            "standby_min": {
                "name": ("Standby consumption minimum", "Stand-byverbruik minimum")
            },
            "standby_max": {
                "name": ("Standby consumption maximum", "Stand-byverbruik maximum")
            },
            "solar_manual_power": {"name": ("{name} power", "{name} vermogen")},
            "solar_cloud_cover": {"name": ("{name} cloud cover", "{name} bewolking")},
            "solar_cloud_activity": {
                "name": ("{name} passing clouds", "{name} overtrekkende wolken")
            },
        },
        "switch": {"appliance": {"name": ("{name}", "{name}")}},
        "sensor": {
            "consumption": {"name": ("Simulated consumption", "Gesimuleerd verbruik")},
            "solar": {
                "name": ("Simulated solar production", "Gesimuleerde zonne-opbrengst")
            },
            "battery": {"name": ("Battery power", "Batterijvermogen")},
            "grid": {"name": ("Simulated grid power", "Gesimuleerd netvermogen")},
            **{
                f"grid_l{n}": {
                    "name": (
                        f"Simulated grid power L{n}",
                        f"Gesimuleerd netvermogen L{n}",
                    )
                }
                for n in (1, 2, 3)
            },
            "solar_array": {"name": ("{name} production", "{name} opbrengst")},
            "meter_power": meter("power", "vermogen"),
            "meter_power_delivered": meter("power import", "vermogen afname"),
            "meter_power_generated": meter("power export", "vermogen teruglevering"),
            **{
                f"meter_power_l{n}": meter(f"power L{n}", f"vermogen L{n}")
                for n in (1, 2, 3)
            },
            "meter_energy_delivered_t1": meter("import tariff 1", "afname tarief 1"),
            "meter_energy_delivered_t2": meter("import tariff 2", "afname tarief 2"),
            "meter_energy_generated_t1": meter(
                "export tariff 1", "teruglevering tarief 1"
            ),
            "meter_energy_generated_t2": meter(
                "export tariff 2", "teruglevering tarief 2"
            ),
            "meter_gas": meter("gas", "gas"),
            "meter_tariff": meter("tariff", "tarief"),
            **{
                f"meter_voltage_l{n}": meter(f"voltage L{n}", f"spanning L{n}")
                for n in (1, 2, 3)
            },
            **{
                f"meter_current_l{n}": meter(f"current L{n}", f"stroom L{n}")
                for n in (1, 2, 3)
            },
        },
    },
}


def pick(node: Any, index: int) -> Any:
    """Select one language from the tree."""
    if isinstance(node, tuple):
        return node[index]
    return {key: pick(value, index) for key, value in node.items()}


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    for index, language in enumerate(("en", "nl")):
        text = json.dumps(pick(STRINGS, index), indent=2, ensure_ascii=False)
        (TARGET / f"{language}.json").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
