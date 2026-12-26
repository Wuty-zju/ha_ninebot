"""Native Home Assistant triggers driven by committed vehicle status updates."""

from dataclasses import dataclass
from typing import override

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.trigger import Trigger, TriggerActionRunner, TriggerConfig
from homeassistant.helpers.typing import ConfigType

from .battery import charge_gap_points, meets_trip_plan, trip_range_margin
from .compat import validation as vol
from .demand import ConsumerContext, Need
from .services import registered_vehicle, target_percent, trip_range_km
from .vehicle_events import StatusObservation

_CHARGE_READY = vol.Schema(
    {
        vol.Required("options"): {
            vol.Required("device_id"): cv.string,
            vol.Required("distance_km"): vol.All(trip_range_km, vol.Range(min=0.001)),
            vol.Optional("reserve_km", default=0): trip_range_km,
            vol.Optional("target_percent", default=80): vol.All(target_percent, vol.Range(min=1)),
        }
    }
)


@dataclass(slots=True)
class ChargeReadyCursor:
    """Detect a real crossing once per observed charge, even when range fluctuates."""

    previous: StatusObservation | None = None
    below: bool = False
    notified: bool = False

    def observe(
        self, sample: StatusObservation | None, ready: bool | None, max_gap_s: float
    ) -> bool:
        if sample is None:
            self.below = False
            return False
        previous = self.previous
        if previous is not None and sample.identity <= previous.identity:
            return False
        self.previous = sample
        if previous is None or previous.identity[:2] != sample.identity[:2]:
            self.below = self.notified = False
        elif not 0 <= (sample.received_at - previous.received_at).total_seconds() <= max_gap_s:
            self.below = False
        charging = sample.values[1]
        if charging is False:
            self.notified = False
        if charging is not True or ready is None or self.notified:
            self.below = False
            return False
        crossed = self.below and ready
        self.below = not ready
        # Starting or reconnecting above the threshold also consumes this session.
        if ready:
            self.notified = True
        return crossed


class ChargeReadyTrigger(Trigger):
    """Fire when a charging vehicle first meets the route and battery requirements."""

    @classmethod
    @override
    async def async_validate_config(cls, hass: HomeAssistant, config: ConfigType) -> ConfigType:
        config = _CHARGE_READY(config)
        try:
            registered_vehicle(hass, config["options"]["device_id"])
        except ServiceValidationError as err:
            raise vol.Invalid("Select one Ninebot vehicle") from err
        return config

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        super().__init__(hass, config)
        assert config.options is not None
        self._device_id: str = config.options["device_id"]
        self._distance: float = config.options["distance_km"]
        self._reserve: float = config.options["reserve_km"]
        self._target: int = config.options["target_percent"]

    @override
    async def async_attach_runner(
        self,
        run_action: TriggerActionRunner,
        did_not_trigger: object | None = None,
    ) -> CALLBACK_TYPE:
        """Bind to the selected entry across reloads. Do not start a poll or a timer."""
        entry, sn = registered_vehicle(self._hass, self._device_id)
        remove_listener: CALLBACK_TYPE | None = None

        @callback
        def attach() -> None:
            nonlocal remove_listener
            if remove_listener is not None:
                remove_listener()
                remove_listener = None
            if entry.state is not ConfigEntryState.LOADED:
                return
            coordinator = entry.runtime_data.coordinator
            cursor = ChargeReadyCursor()

            @callback
            def updated() -> None:
                if (
                    entry.state is not ConfigEntryState.LOADED
                    or entry.runtime_data.coordinator is not coordinator
                ):
                    return
                sample = coordinator.status_observation(sn)
                max_gap = coordinator.polling.max_age("status")
                if sample is None:
                    cursor.observe(None, None, max_gap)
                    return
                if cursor.previous is not None and sample.identity <= cursor.previous.identity:
                    return
                try:
                    owner, current_sn = registered_vehicle(self._hass, self._device_id)
                except ServiceValidationError:
                    cursor.observe(None, None, max_gap)
                    return
                if owner is not entry or current_sn != sn:
                    cursor.observe(None, None, max_gap)
                    return
                precise = coordinator.data[sn].status.range_precise
                margin = (
                    trip_range_margin(precise, self._distance, self._reserve)
                    if precise is not None
                    else None
                )
                gap = charge_gap_points(self._target, sample.battery_percent, True)
                if cursor.observe(sample, meets_trip_plan(margin, gap), max_gap):
                    run_action(
                        {
                            "device_id": self._device_id,
                            "distance_km": self._distance,
                            "reserve_km": self._reserve,
                            "target_percent": self._target,
                            "precise_range_km": precise,
                            "margin_km": margin,
                            "battery_soc_percent": sample.battery_percent,
                            "received_at": sample.received_at.isoformat(),
                        },
                        "Ninebot charge and range targets reached",
                    )

            remove_listener = coordinator.async_add_listener(
                updated, context=ConsumerContext(sn, Need.STATUS)
            )
            updated()

        attach()
        remove_state = entry.async_on_state_change(attach)

        @callback
        def remove() -> None:
            remove_state()
            if remove_listener is not None:
                remove_listener()

        return remove


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Expose the trigger in the automation editor."""
    return {"charge_ready": ChargeReadyTrigger}
