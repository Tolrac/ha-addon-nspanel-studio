"""Couche de compatibilité : ce que les vues REST de NSPanel HAUI (`studio/hv/`) importaient de Home Assistant et de `hub/`.

`StudioHass` joue le rôle de l'objet `hass` des vues : il donne accès au stockage de Studio, au gestionnaire d'appareils et au client Home Assistant.
Les vues ne voient qu'une seule « entrée » (`studio`).
"""
from __future__ import annotations

import asyncio
import copy
from types import SimpleNamespace
from typing import Any

from aiohttp import web

from .config_build import empty_device as _studio_empty_device
from .config_build import empty_store
from .hv.storage_funcs import migrate_device_config_keys, normalize_device_order

ENTRY_ID = "studio"
DOMAIN = "nspanel_haui"

__all__ = [
    "ENTRY_ID", "DOMAIN", "HomeAssistantView", "require_admin", "StudioHass", "empty_store", "empty_device", "migrate_device_config_keys",
    "normalize_device_order", "panel_store", "async_remove_device", "lookup_device_registry_name", "discover_esphome_devices", "hub_device_entry",
]


class HomeAssistantView:
    """Même interface que `homeassistant.helpers.http.HomeAssistantView` pour ce que les vues utilisent."""

    url = ""
    name = ""
    requires_auth = True

    def json(self, data: Any, status_code: int = 200, headers: dict[str, str] | None = None) -> web.Response:
        return web.json_response(data, status=status_code, headers=headers)


def require_admin(func):
    """Studio n'a qu'un utilisateur : l'accès est déjà limité à l'ingress."""
    return func


def empty_device() -> dict[str, Any]:
    return _studio_empty_device()


class _Store:
    """Équivalent de `homeassistant.helpers.storage.Store` pour le fichier config.json de Studio."""

    def __init__(self, hass: StudioHass) -> None:
        self._hass = hass

    async def async_load(self) -> dict[str, Any]:
        return copy.deepcopy(self._hass.storage.data)

    async def async_save(self, data: dict[str, Any]) -> None:
        self._hass.storage.data = {**empty_store(), **data}
        self._hass.storage.save()


def panel_store(hass: StudioHass, entry_id: str) -> _Store:
    return _Store(hass)


class _Entry:
    """L'« entrée » unique : la liste d'appareils se déduit du stockage."""

    domain = DOMAIN
    entry_id = ENTRY_ID
    title = "Studio NSPanel"
    options: dict[str, Any] = {}

    def __init__(self, hass: StudioHass) -> None:
        self._hass = hass
        self.setup_lock = asyncio.Lock()

    @property
    def data(self) -> dict[str, Any]:
        return {"name": self.title, "devices": [{"name": n} for n in self._hass.storage.names()], "removed_devices": []}


class StudioHass:
    def __init__(self, manager: Any) -> None:
        self.manager = manager
        self.storage = manager.storage
        self.client = manager.hass
        self.data: dict[str, Any] = {DOMAIN: {ENTRY_ID: manager.apps}}
        self.edit_lock = asyncio.Lock()
        from .hv.ws import StudioWS

        self.ws = StudioWS(self)
        entry = _Entry(self)
        self.config_entries = SimpleNamespace(async_get_entry=lambda entry_id: entry if entry_id == ENTRY_ID else None)

    async def async_add_executor_job(self, func, *args):
        return await asyncio.get_running_loop().run_in_executor(None, func, *args)


def _norm(name: str) -> str:
    return (name or "").lower().strip().replace("_", " ").replace("-", " ")


def lookup_device_registry_name(hass: StudioHass, node_name: str) -> str:
    """Nom affiché d'un panneau : celui du registre des appareils de Home Assistant (nom choisi par l'utilisateur, puis nom), sinon le nom du nœud."""
    wanted = _norm(node_name)
    for dev in hass.client.device_registry:
        for n in (dev.get("name_by_user"), dev.get("name")):
            if n and _norm(n) == wanted:
                return dev.get("name_by_user") or dev.get("name") or node_name
    return node_name


async def discover_esphome_devices(hass: StudioHass, *, _is_retry: bool = False) -> list[dict]:
    """Panneaux HAUI connectés à Home Assistant (services `esphome.<noeud>_send_commands`) qui ne sont pas encore ajoutés."""
    configured = {_norm(n) for n in hass.storage.names()}
    out = []
    for slug in hass.client.esphome_nodes():
        node = slug.replace("_", "-")
        if _norm(node) in configured:
            continue
        out.append({"name": node, "friendly_name": lookup_device_registry_name(hass, node), "esphome_device_id": hass.client.esphome_device_id(node) or node})
    return out


def hub_device_entry(dev: dict[str, Any]) -> dict[str, Any]:
    record = {"name": dev["name"]}
    if dev.get("esphome_device_id"):
        record["esphome_device_id"] = dev["esphome_device_id"]
    return record


async def async_remove_device(hass: StudioHass, entry: Any, name: str) -> bool:
    if name not in hass.storage.names():
        return False
    await hass.manager.remove_device(name)
    return True
