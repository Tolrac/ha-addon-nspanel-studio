"""Routes `api/haui/*` : ce que l'éditeur de NSPanel HAUI (copié dans static/haui/) attend d'un serveur.

Port des vues `api/*.py` de l'amont (intégration Home Assistant) vers aiohttp, avec le stockage de Studio (`config.json`). L'« entrée » unique s'appelle `studio`.
Les routes de lecture d'abord (étape 2 de la feuille de route) ; écriture, aperçu et mises à jour viennent ensuite.
"""
from __future__ import annotations

import copy
import logging
from typing import Any

from aiohttp import web

from haui.mapping.color import BUILTIN_THEMES, COLORS, THEME_VERSION
from haui.mapping.icon_names import ICON_NAMES
from haui.mapping.panel import get_system_panel_entries, get_user_panel_type_descriptors
from haui.utils.text import get_translations

from .config_build import empty_store
from .hv.config import (
    DeviceConfigView, DeviceCopyView, DeviceOrderView, DevicePanelMoveView, DevicePanelsView, DeviceSettingsView, DeviceYamlView, PanelConfigView,
)
from .hv.themes import ThemesView
from .hv.updates import VIEWS as UPDATE_VIEWS
from .styles import STUDIO_THEMES

log = logging.getLogger("nspanel_studio.haui_api")


def _json(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status)


def _error(message: str, status: int = 400, **extra: Any) -> web.Response:
    return web.json_response({"message": message, **extra}, status=status)


class HauiApi:
    """Gestionnaires des routes ; le `Manager` de Studio est lu à la demande (il est créé au démarrage de l'application web)."""

    def __init__(self, app: web.Application) -> None:
        self.app = app

    @property
    def m(self) -> Any:
        return self.app["manager"]

    # ---------------------------------------------------------------- données statiques
    async def translations(self, request: web.Request) -> web.Response:
        try:
            translations = get_translations(request.match_info["language"])
        except ValueError as exc:
            return _error(str(exc), 400)
        if request.query.get("section") == "component":
            return _json(translations.get("component", {}))
        if request.query.get("flat", "1") == "1":
            return _json(translations.get("text", {}))
        return _json(translations)

    async def panel_types(self, request: web.Request) -> web.Response:
        return _json(get_user_panel_type_descriptors(request.query.get("language", "en")))

    async def color_defaults(self, request: web.Request) -> web.Response:
        return _json(COLORS)

    async def icons(self, request: web.Request) -> web.Response:
        q = (request.query.get("q") or "").strip().lower()
        return _json(ICON_NAMES if not q else [n for n in ICON_NAMES if q in n])

    # ---------------------------------------------------------------- panneaux et appareils
    def _device_friendly_name(self, name: str) -> str:
        wanted = name.lower().replace("_", " ").replace("-", " ")
        for dev in self.m.hass.device_registry:
            for n in (dev.get("name_by_user"), dev.get("name")):
                if n and n.lower().replace("_", " ").replace("-", " ") == wanted:
                    return n
        return name

    async def panels(self, request: web.Request) -> web.Response:
        """Le contenu complet du stockage, avec les panneaux système traduits et le nom d'affichage de chaque appareil."""
        lang = request.query.get("language", "en")
        data = copy.deepcopy(self.m.storage.data)
        base = empty_store()
        for key, value in base.items():
            data.setdefault(key, value)
        data["device_order"] = self.m.storage.names()
        data["system_panels"] = get_system_panel_entries(lang)
        for name, dev in data.get("devices", {}).items():
            dev["friendly_name"] = self._device_friendly_name(name)
        return _json(data)

    async def themes(self, request: web.Request) -> web.Response:
        return _json({"version": THEME_VERSION, "builtins": {**BUILTIN_THEMES, **STUDIO_THEMES}, "themes": self.m.storage.data.get("themes", {})})

    # ---------------------------------------------------------------- état en direct
    async def status(self, request: web.Request) -> web.Response:
        device = request.query.get("device")
        names = self.m.storage.names()
        if device:
            if device not in names:
                return _json({"error": f"device {device!r} not found"}, 404)
            return _json(await self.m.full_status(device))
        return _json({"devices": {n: await self.m.full_status(n) for n in names}, "rollout": {"id": 0, "state": "idle", "started_at": None, "devices": []}})

    async def notifications(self, request: web.Request) -> web.Response:
        return _json({"notifications": []})

    async def websocket(self, request: web.Request) -> web.StreamResponse:
        return await self.app["studio"].ws.handle(request)

    # ---------------------------------------------------------------- Home Assistant (instantané pour l'éditeur)
    async def snapshot(self, request: web.Request) -> web.Response:
        hass = self.m.hass
        return _json({
            "states": [{"entity_id": s.entity_id, "state": s.state, "attributes": s.attributes} for s in hass.states.all()],
            "entities": [{k: e.get(k) for k in ("entity_id", "device_id", "area_id", "platform", "name", "original_name", "translation_key")} for e in hass.entity_registry],
            "devices": [{k: d.get(k) for k in ("id", "name", "name_by_user", "area_id", "manufacturer", "model")} for d in hass.device_registry],
            "areas": [{"area_id": a.get("area_id"), "name": a.get("name")} for a in getattr(hass, "area_registry", [])],
        })


def _view_routes(app: web.Application, pre: str, view: Any) -> None:
    """Publie un `HomeAssistantView` de l'amont : une route par méthode HTTP définie, `/api/nspanel_haui/…` devient `api/haui/…`."""
    path = pre + view.url.replace("/api/nspanel_haui/", "api/haui/", 1).lstrip("/")
    for method in ("get", "post", "put", "delete"):
        fn = getattr(view, method, None)
        if fn is None:
            continue

        async def handler(request: web.Request, _fn=fn) -> web.Response:
            kwargs = {k: v for k, v in request.match_info.items() if k != "_pre"}
            return await _fn(request, **kwargs)

        app.router.add_route(method.upper(), path, handler)


def register(app: web.Application, pre: str, api: HauiApi) -> None:
    for view in (PanelConfigView(), DeviceConfigView(), DeviceSettingsView(), DevicePanelsView(), DevicePanelMoveView(), DeviceOrderView(), DeviceYamlView(), DeviceCopyView(), ThemesView(), *(v() for v in UPDATE_VIEWS)):
        _view_routes(app, pre, view)
    r = app.router
    r.add_get(pre + "api/haui/translations/{language}", api.translations)
    r.add_get(pre + "api/haui/panel_types", api.panel_types)
    r.add_get(pre + "api/haui/color_defaults", api.color_defaults)
    r.add_get(pre + "api/haui/icons", api.icons)
    r.add_get(pre + "api/haui/status/{entry_id}", api.status)
    r.add_get(pre + "api/haui/notifications/{entry_id}", api.notifications)
    r.add_get(pre + "api/ha/snapshot", api.snapshot)
    r.add_get(pre + "api/haui/ws", api.websocket)
