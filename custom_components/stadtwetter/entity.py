"""Base class for Stadtwetter entities."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import ATTRIBUTION, DOMAIN
from .coordinator import Source

if TYPE_CHECKING:
    from . import StadtwetterConfigEntry


class StadtwetterEntity(Entity):
    """Listens to several sources and recomputes its state when any of them changes."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_attribution = ATTRIBUTION

    def __init__(self, entry: StadtwetterConfigEntry, key: str) -> None:
        """Initialize the entity."""
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Stadtwetter",
            model="Open-Meteo · DWD · Netatmo",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _sources(self) -> tuple[Source, ...]:
        return self._entry.runtime_data.sources

    async def async_added_to_hass(self) -> None:
        """Subscribe to the sources."""
        for source in self._sources:
            self.async_on_remove(source.async_add_listener(self._handle_update))
        self._compute()

    @callback
    def _handle_update(self) -> None:
        self._compute()
        self.async_write_ha_state()

    @callback
    def _compute(self) -> None:
        raise NotImplementedError
