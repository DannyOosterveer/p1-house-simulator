"""Outputs: where the calculated grid power is sent to.

The house model only produces watts per phase. An output turns that into
whatever a device needs. Today there is one output, the Benefactus simulator;
other outputs can implement the same small interface later.
"""

from __future__ import annotations

from typing import Protocol

from .client import SimulatorClient
from .model import PhasePower


class GridOutput(Protocol):
    """Something that can present a grid power to a P1 reader."""

    async def async_write(self, grid_power: PhasePower, voltage: float) -> None:
        """Present the net grid power per phase (W, positive = import)."""


def power_to_current(power: float, voltage: float) -> float:
    """Convert watt to ampere, rounded to milliampere."""
    if voltage <= 0:
        return 0.0
    return round(power / voltage, 3)


class BenefactusOutput:
    """Send the grid power to a Benefactus smart meter simulator.

    The simulator works with a current and a voltage per phase and calculates
    the power itself, so the power is converted to a current here.
    """

    def __init__(self, client: SimulatorClient) -> None:
        """Initialize the output."""
        self._client = client

    async def async_write(self, grid_power: PhasePower, voltage: float) -> None:
        """Send voltage and currents; this also restarts the simulator's time-out."""
        await self._client.async_set_voltage(voltage)
        await self._client.async_set_currents(
            power_to_current(grid_power[0], voltage),
            power_to_current(grid_power[1], voltage),
            power_to_current(grid_power[2], voltage),
        )
