"""Mises à jour, rafraîchissement de l'écran et déploiement : version allégée de `api/updates.py` de l'amont (MIT).

Studio exécute le cœur HAUI dans le même processus : pas de fichiers intermédiaires ni de « déploiement » en série, les installations se lancent appareil par appareil.
"""
from __future__ import annotations

from typing import Any

from aiohttp import web

from ..compat import HomeAssistantView, require_admin
from ..styles import ROUNDED_TFT_NAME
from .common import (
    ALL_DEVICES, ApiError, api_errors, body_device, device_app, for_each_app, json_object, query_device, running_apps, running_device_app, text_field,
)


def _tft_error(result: Any) -> str | None:
    if isinstance(result, dict) and result.get("state") == "error":
        return result.get("last_error") or "TFT update failed"
    return None


def _firmware_error(result: Any) -> str | None:
    return result.get("firmware_install_error") if isinstance(result, dict) else None


def _install_args(body: dict[str, Any], what: str) -> tuple[str, str | None, str | None]:
    device = body_device(body)
    version = text_field(body.get("version"), "version") or None
    url = text_field(body.get("url"), "url") or None
    if url is not None:
        if version is not None:
            raise ApiError("Pass either a version or a URL, not both", 400)
        if device == ALL_DEVICES:
            raise ApiError("A URL install needs a single device", 400)
        if not url.startswith(("http://", "https://")):
            raise ApiError(f"The {what} URL must start with http:// or https://", 400)
    return device, version, url


async def _install(view: HomeAssistantView, apps: dict[str, Any], args: tuple[str, str | None, str | None], action: str, start: Any, error_of: Any) -> web.Response:
    device, version, url = args
    if device != ALL_DEVICES:
        result = await start(device_app(apps, device), version, url)
        message = error_of(result)
        if message:
            raise ApiError(message, 502)
        return view.json({"status": "ok", "devices_updated": [device], "update": result})

    async def run(_name: str, app: Any) -> str | None:
        return error_of(await start(app, version, None))

    updated, failed = await for_each_app(apps, action, run)
    return view.json({"status": "ok", "devices_updated": updated, "failed": failed})


class DeviceUpdateTftView(HomeAssistantView):
    url = "/api/nspanel_haui/update_tft/{entry_id}"

    @require_admin
    @api_errors
    async def post(self, request: web.Request, entry_id: str) -> web.Response:
        args = _install_args(await json_object(request), "TFT")
        apps = running_apps(request.app["studio"], entry_id)
        response = await _install(self, apps, args, "install the TFT", lambda app, v, u: app.async_install_tft(v, u), _tft_error)
        # Le TFT « tuiles arrondies » installé par adresse active le dessin arrondi ; tout autre TFT le désactive.
        device, _version, url = args
        rounded = bool(url) and url.split("?")[0].rsplit("/", 1)[-1] == ROUNDED_TFT_NAME
        for name in (apps if device == ALL_DEVICES else [device]):
            request.app["studio"].manager.set_rounded(name, rounded)
        return response


class DeviceUpdateFirmwareView(HomeAssistantView):
    url = "/api/nspanel_haui/update_firmware/{entry_id}"

    @require_admin
    @api_errors
    async def post(self, request: web.Request, entry_id: str) -> web.Response:
        args = _install_args(await json_object(request), "firmware")
        apps = running_apps(request.app["studio"], entry_id)
        return await _install(self, apps, args, "install firmware", lambda app, v, u: app.async_install_firmware(v, u), _firmware_error)


class DeviceUpdateUploadView(HomeAssistantView):
    url = "/api/nspanel_haui/update_upload/{entry_id}/{kind}"

    @require_admin
    @api_errors
    async def post(self, request: web.Request, entry_id: str, kind: str) -> web.Response:
        raise ApiError("L'envoi d'un fichier local n'est pas disponible dans Studio NSPanel : utilise une version publiée ou une adresse (URL).", 501)


class DeviceRepairDisplayView(HomeAssistantView):
    url = "/api/nspanel_haui/repair_display/{entry_id}"

    @require_admin
    @api_errors
    async def post(self, request: web.Request, entry_id: str) -> web.Response:
        device = text_field((await json_object(request)).get("device"), "device")
        if not device:
            raise ApiError("The repair needs a single device", 400)
        app = device_app(running_apps(request.app["studio"], entry_id), device)
        result = await app.async_repair_display()
        message = _tft_error(result)
        if message:
            raise ApiError(message, 502)
        request.app["studio"].manager.set_rounded(device, False)  # l'écran repart sur le TFT de base
        return self.json({"status": "ok", "devices_updated": [device], "update": result})


class DeviceTftReleasesView(HomeAssistantView):
    url = "/api/nspanel_haui/tft_releases/{entry_id}"

    @require_admin
    @api_errors
    async def get(self, request: web.Request, entry_id: str) -> web.Response:
        app = running_device_app(request.app["studio"], entry_id, query_device(request))
        return self.json(await app.async_list_tft_releases())


class DeviceFirmwareReleasesView(HomeAssistantView):
    url = "/api/nspanel_haui/firmware_releases/{entry_id}"

    @require_admin
    @api_errors
    async def get(self, request: web.Request, entry_id: str) -> web.Response:
        app = running_device_app(request.app["studio"], entry_id, query_device(request))
        return self.json(await app.async_list_firmware_releases())


class DeviceUpdateCheckView(HomeAssistantView):
    url = "/api/nspanel_haui/check_update/{entry_id}"

    @require_admin
    @api_errors
    async def post(self, request: web.Request, entry_id: str) -> web.Response:
        device = body_device(await json_object(request))
        apps = running_apps(request.app["studio"], entry_id)
        if device != ALL_DEVICES:
            result = await device_app(apps, device).async_check_for_update()
            return self.json({"status": "ok", "devices_checked": [device], "results": {device: result}})
        results: dict[str, Any] = {}

        async def check(name: str, app: Any) -> None:
            results[name] = await app.async_check_for_update()

        checked, failed = await for_each_app(apps, "check for updates", check)
        return self.json({"status": "ok", "devices_checked": checked, "failed": failed, "results": results})


class UpdateControlView(HomeAssistantView):
    url = "/api/nspanel_haui/update_control/{entry_id}"

    @require_admin
    @api_errors
    async def post(self, request: web.Request, entry_id: str) -> web.Response:
        hass = request.app["studio"]
        body = await json_object(request)
        device = text_field(body.get("device"), "device")
        if not device:
            raise ApiError("Body must name a device", 400)
        action = body.get("action")
        app = running_device_app(hass, entry_id, device)
        if action in ("install_now", "defer"):
            try:
                return self.json({"status": "ok", "update": await app.async_update_control(action, body.get("seconds"))})
            except ValueError as exc:
                raise ApiError(str(exc), 400) from exc
        if action != "skip":
            raise ApiError(f"Unknown update control action {action!r}", 400)
        state = await app.async_update_state()
        version = state.get("firmware_update_version") if state.get("firmware_update_available") else None
        if not version:
            raise ApiError("No firmware update is offered to skip", 400)
        await hass.manager.set_update_settings(device, {"skipped_firmware_version": version})
        return self.json({"status": "ok", "skipped_version": version})


class DeviceRefreshDisplayView(HomeAssistantView):
    url = "/api/nspanel_haui/refresh_display/{entry_id}"

    @require_admin
    @api_errors
    async def post(self, request: web.Request, entry_id: str) -> web.Response:
        device = body_device(await json_object(request))
        apps = running_apps(request.app["studio"], entry_id)
        if device != ALL_DEVICES:
            app = device_app(apps, device)
            await app.async_run_on_worker(app.refresh_display)
            return self.json({"status": "ok", "devices_updated": [device]})

        async def refresh(_name: str, app: Any) -> None:
            await app.async_run_on_worker(app.refresh_display)

        updated, _failed = await for_each_app(apps, "refresh the display", refresh)
        return self.json({"status": "ok", "devices_updated": updated})


def _idle_rollout() -> dict[str, Any]:
    return {"id": 0, "state": "idle", "started_at": None, "devices": []}


class RolloutView(HomeAssistantView):
    """Pas de déploiement en série dans Studio : toujours « inactif »."""

    url = "/api/nspanel_haui/rollout/{entry_id}"

    @require_admin
    @api_errors
    async def get(self, request: web.Request, entry_id: str) -> web.Response:
        return self.json({"rollout": _idle_rollout()})

    @require_admin
    @api_errors
    async def post(self, request: web.Request, entry_id: str) -> web.Response:
        raise ApiError("Le déploiement groupé n'existe pas dans Studio : installe les mises à jour appareil par appareil.", 501)

    @require_admin
    @api_errors
    async def delete(self, request: web.Request, entry_id: str) -> web.Response:
        return self.json({"status": "ok", "rollout": _idle_rollout()})


class RolloutDeviceView(HomeAssistantView):
    url = "/api/nspanel_haui/rollout/{entry_id}/{device}"

    @require_admin
    @api_errors
    async def delete(self, request: web.Request, entry_id: str, device: str) -> web.Response:
        return self.json({"status": "ok", "rollout": _idle_rollout()})


VIEWS = (
    DeviceUpdateTftView, DeviceUpdateFirmwareView, DeviceUpdateUploadView, DeviceRepairDisplayView, DeviceTftReleasesView, DeviceFirmwareReleasesView,
    DeviceUpdateCheckView, UpdateControlView, DeviceRefreshDisplayView, RolloutView, RolloutDeviceView,
)
