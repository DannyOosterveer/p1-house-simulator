"""Outputs: where the calculated grid power is sent to.

The house model only produces watts per phase. An output turns that into
whatever a device needs. Today there is one output, the Benefactus simulator;
other outputs can implement the same small interface later.
"""

from __future__ import annotations

from typing import Protocol

from .client import SimulatorClient, SimulatorError
from .model import PhasePower


class GridOutput(Protocol):
    """Something that can present a grid power to a P1 reader."""

    async def async_write(
        self, grid_power: PhasePower, voltage: float, *, full: bool = True
    ) -> None:
        """Present the net grid power per phase (W, positive = import).

        With `full` everything is written again, which also serves as a
        keepalive. Without it an output may limit itself to what changed.
        """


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
        # What the simulator is known to have; None after a failure.
        self._voltage: float | None = None
        self._currents: tuple[float, float, float] | None = None

    async def async_write(
        self, grid_power: PhasePower, voltage: float, *, full: bool = True
    ) -> None:
        """Send voltage and currents.

        A full write sends everything and restarts the simulator's time-out.
        Otherwise only the values that changed are sent, to keep the number
        of requests low while the power changes every few seconds.
        """
        currents = (
            power_to_current(grid_power[0], voltage),
            power_to_current(grid_power[1], voltage),
            power_to_current(grid_power[2], voltage),
        )
        previous = self._currents
        try:
            if full or voltage != self._voltage:
                await self._client.async_set_voltage(voltage)
                self._voltage = voltage
            if full or previous is None:
                await self._client.async_set_currents(*currents)
            else:
                for phase in range(3):
                    if currents[phase] != previous[phase]:
                        await self._client.async_set_value(
                            f"electricity.current_L{phase + 1}", currents[phase]
                        )
        except SimulatorError:
            self._voltage = None
            self._currents = None
            raise
        self._currents = currents
