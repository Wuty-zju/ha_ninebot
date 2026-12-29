"""Volatile, account-bound Assistant handles shared across optional HA adapters."""

from homeassistant.core import HomeAssistant, callback

STATISTIC_MENUS = "ninebot.assistant_statistics_menus"
VIEWS = "ninebot_assistant_ride_views"
SELECTIONS = "ninebot_assistant_ride_selections"
DEPARTURES = "ninebot_assistant_departures"
BUCKETS = (STATISTIC_MENUS, VIEWS, SELECTIONS, DEPARTURES)


@callback
def discard_references(
    hass: HomeAssistant, entry_id: str | None = None, *, keep_menus: bool = False
) -> None:
    """Forget compound choices as a unit. Leave other accounts' conversations intact."""
    for bucket in BUCKETS:
        if keep_menus and bucket == STATISTIC_MENUS:
            # An ordinal only identifies a candidate. Every selection is authorized anew.
            continue
        if entry_id is None:
            hass.data.pop(bucket, None)
        elif items := hass.data.get(bucket):
            for key, item in tuple(items.items()):
                if entry_id in item.entry_ids:
                    del items[key]
