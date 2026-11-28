"""Une modification du stockage = lecture, changement, enregistrement, puis application sur les appareils (à la place de `api/panel_edits.py` de l'amont)."""
from __future__ import annotations

import copy
import logging
from collections.abc import AsyncGenerator, Collection, Mapping
from contextlib import asynccontextmanager
from typing import Any

from ..compat import ENTRY_ID, empty_store
from .common import ApiError

log = logging.getLogger("nspanel_studio.edits")


class PanelEdit:
    def __init__(self, hass: Any, entry: Any) -> None:
        self._hass = hass
        self.entry = entry
        self.reload_idle = False

    async def load(self) -> dict[str, Any]:
        data = copy.deepcopy(self._hass.storage.data)
        for key, value in empty_store().items():
            data.setdefault(key, value)
        return data

    async def save(
        self,
        data: dict[str, Any],
        *,
        apply: bool = True,
        devices: Collection[str] | None = None,
        entry_data: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        before = set(self._hass.storage.names())
        self._hass.storage.data = {**empty_store(), **data}
        self._hass.storage.save()
        after = set(self._hass.storage.names())
        manager = self._hass.manager
        for name in before - after:
            await manager.reload_removed(name)
        if not apply and entry_data is None:
            return {"status": "ok"}
        targets = set(after) if devices is None else set(devices) & after
        targets |= after - before  # un appareil nouveau démarre toujours
        for name in sorted(targets):
            await manager.reload(name)
        await self._hass.ws.reload_hosts()
        return {"status": "ok"}


@asynccontextmanager
async def edit_panels(hass: Any, entry_id: str) -> AsyncGenerator[PanelEdit]:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None:
        raise ApiError("Config entry not found", 404)
    async with hass.edit_lock:
        yield PanelEdit(hass, entry)
