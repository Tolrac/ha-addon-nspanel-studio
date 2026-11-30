"""Gestion des appareils : stockage JSON, une application `NSPanelHAUI` par appareil, découverte des panneaux ESPHome.

Tout se passe sur la boucle asyncio ; le cœur de HAUI tourne sur le thread de travail de chaque application.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from haui.device_config import DEVICE_CONFIG
from haui.mapping.const import DEFAULT_CONFIG
from haui.mapping.color import BUILTIN_THEMES
from haui.mapping.panel import get_user_panel_type_descriptors

from .app import NSPanelHAUI
from .config_build import build_config_dict, empty_device, empty_store
from .styles import STUDIO_THEMES, TILE_STYLES, set_rounded_tiles
from .validate import validate_device_config
from .hass import HassClient

log = logging.getLogger("nspanel_studio.manager")

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STORE_FILE = DATA_DIR / "config.json"


class Storage:
    """Fichier `config.json` (écriture atomique)."""

    def __init__(self, path: Path = STORE_FILE) -> None:
        self.path = path
        self.data: dict[str, Any] = empty_store()
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as err:
            log.error("Configuration illisible (%s) : on repart d'une configuration vide, l'ancienne est gardée en .bak", err)
            try:
                self.path.replace(self.path.with_suffix(".bak"))
            except OSError:
                pass
            return
        base = empty_store()
        base.update({k: raw[k] for k in base if k in raw})
        self.data = base

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # ---- appareils
    def names(self) -> list[str]:
        order = [n for n in self.data["device_order"] if n in self.data["devices"]]
        return order + [n for n in self.data["devices"] if n not in order]

    def add_device(self, name: str) -> None:
        if name in self.data["devices"]:
            raise ValueError(f"L'appareil « {name} » existe déjà.")
        self.data["devices"][name] = empty_device()
        self.data["device_order"] = self.names()
        self.save()

    def remove_device(self, name: str) -> None:
        self.data["devices"].pop(name, None)
        self.data["device_order"] = [n for n in self.data["device_order"] if n != name]
        self.save()

    def device(self, name: str) -> dict[str, Any]:
        if name not in self.data["devices"]:
            raise KeyError(name)
        return self.data["devices"][name]


class Manager:
    def __init__(self, hass: HassClient, storage: Storage) -> None:
        self.hass = hass
        self.storage = storage
        self.apps: dict[str, NSPanelHAUI] = {}
        self.errors: dict[str, str] = {}
        self._lock = asyncio.Lock()
        hass.on_connect(self.on_connect)

    # ---- cycle de vie
    async def on_connect(self) -> None:
        async with self._lock:
            for name in self.storage.names():
                if name not in self.apps and self.storage.device(name)["config"].get("enabled", True):
                    await self._start(name)

    async def _start(self, name: str) -> None:
        try:
            cfg = build_config_dict(self.storage.data, name)
            app = NSPanelHAUI(self.hass, name, cfg, runtime_device_name=name, ha_device_id=self.hass.esphome_device_id(name))
            await app.async_run_on_worker(app.initialize)
            self.apps[name] = app
            self.errors.pop(name, None)
            log.info("Appareil « %s » démarré", name)
        except Exception as err:  # noqa: BLE001
            self.errors[name] = str(err)
            log.exception("Démarrage impossible pour « %s »", name)

    async def _stop(self, name: str) -> None:
        app = self.apps.pop(name, None)
        if app is not None:
            try:
                await app.async_run_on_worker(app.stop)
            except Exception:  # noqa: BLE001
                log.exception("Arrêt en erreur pour « %s »", name)

    async def stop_all(self) -> None:
        for name in list(self.apps):
            await self._stop(name)

    async def reload(self, name: str) -> None:
        """Applique la configuration enregistrée : rechargement à chaud, ou démarrage / arrêt selon `enabled`."""
        async with self._lock:
            enabled = self.storage.device(name)["config"].get("enabled", True)
            app = self.apps.get(name)
            if not enabled:
                await self._stop(name)
            elif app is None:
                await self._start(name)
            else:
                try:
                    cfg = build_config_dict(self.storage.data, name)
                    await app.async_run_on_worker(app.reload_config, cfg)
                    self.errors.pop(name, None)
                except Exception as err:  # noqa: BLE001
                    self.errors[name] = str(err)
                    log.exception("Rechargement impossible pour « %s »", name)

    # ---- opérations de l'API
    async def add_device(self, name: str) -> str:
        name = name.strip()
        if not name:
            raise ValueError("Le nom de l'appareil est obligatoire.")
        self.storage.add_device(name)
        await self.reload(name)
        return self.offline_hint(name)

    async def remove_device(self, name: str) -> None:
        async with self._lock:
            await self._stop(name)
        self.storage.remove_device(name)
        self.errors.pop(name, None)

    async def reload_removed(self, name: str) -> None:
        """Arrête un appareil qui n'est plus dans le stockage (retiré par l'éditeur)."""
        async with self._lock:
            await self._stop(name)
            self.errors.pop(name, None)

    async def set_config(self, name: str, config: dict[str, Any]) -> None:
        unknown = [k for k in config if k not in DEVICE_CONFIG or k in ("panels", "name")]
        if unknown:
            raise ValueError("Réglage inconnu ou non modifiable : " + ", ".join(sorted(unknown)))
        dev = self.storage.device(name)
        merged = {**dev["config"], **config}
        validate_device_config(config, {p.get("key") for p in dev["panels"] if p.get("key")}, merged)
        build_config_dict({**self.storage.data, "devices": {**self.storage.data["devices"], name: {**dev, "config": merged}}}, name)  # valide
        dev["config"] = merged
        self.storage.save()
        await self.reload(name)

    async def set_style(self, name: str, style: dict[str, Any]) -> None:
        tile = str(style.get("tile_style", ""))
        if tile not in TILE_STYLES:
            raise ValueError("Style de tuiles inconnu : " + tile)
        dev = self.storage.device(name)
        dev["style"] = {**(dev.get("style") or {}), "tile_style": tile}
        if "rounded_tiles" in style:
            dev["style"]["rounded_tiles"] = bool(style["rounded_tiles"])
        self.storage.save()
        await self.reload(name)

    def set_rounded(self, name: str, enabled: bool) -> None:
        """Note que le panneau a (ou n'a plus) le TFT « tuiles arrondies » ; la page grille s'en sert au prochain dessin, sans redémarrage."""
        if name not in self.storage.names():
            return
        dev = self.storage.device(name)
        if bool((dev.get("style") or {}).get("rounded_tiles", False)) != enabled:
            dev["style"] = {**(dev.get("style") or {}), "rounded_tiles": enabled}
            self.storage.save()
        set_rounded_tiles(name, enabled)

    async def set_panels(self, name: str, panels: list[dict[str, Any]]) -> None:
        if not isinstance(panels, list):
            raise ValueError("La liste de panneaux est invalide.")
        dev = self.storage.device(name)
        candidate = {**dev, "panels": copy.deepcopy(panels)}
        build_config_dict({**self.storage.data, "devices": {**self.storage.data["devices"], name: candidate}}, name)  # valide
        dev["panels"] = candidate["panels"]
        self.storage.save()
        await self.reload(name)

    # ---- mises à jour du firmware et de l'écran (contrôleur de mises à jour du cœur)
    def _app(self, name: str) -> NSPanelHAUI:
        self.storage.device(name)  # KeyError -> 404 si l'appareil n'existe pas
        app = self.apps.get(name)
        if app is None:
            raise ValueError("L'appareil n'est pas démarré (désactivé ou en erreur).")
        return app

    async def updates(self, name: str) -> dict[str, Any]:
        """Instantané des mises à jour : versions installées, versions proposées, état d'une installation."""
        app = self._app(name)
        return {"snapshot": await app.async_update_snapshot(), "state": await app.async_update_state(),
                "settings": {**DEFAULT_CONFIG["update"], **(self.storage.device(name)["config"].get("update") or {})}}

    async def update_op(self, name: str, op: str, **kw: Any) -> dict[str, Any]:
        app = self._app(name)
        if op == "check":
            return await app.async_check_for_update()
        if op == "releases":
            kind = kw.get("kind")
            if kind not in ("firmware", "tft"):
                raise ValueError("Type inconnu (firmware ou tft attendu).")
            return await (app.async_list_firmware_releases() if kind == "firmware" else app.async_list_tft_releases())
        if op == "install":
            kind, version, url = kw.get("kind"), kw.get("version") or None, kw.get("url") or None
            if version and url:
                raise ValueError("Donne une version ou une adresse, pas les deux.")
            if kind == "firmware":
                return await app.async_install_firmware(version, url)
            if kind == "tft":
                return await app.async_install_tft(version, url)
            raise ValueError("Type inconnu (firmware ou tft attendu).")
        if op == "repair":
            return await app.async_repair_display()
        if op == "control":
            try:
                return await app.async_update_control(str(kw.get("action", "")), kw.get("seconds"))
            except ValueError as err:
                raise ValueError(str(err)) from err
        raise ValueError("Opération inconnue : " + op)

    async def set_update_settings(self, name: str, settings: dict[str, Any]) -> None:
        unknown = [k for k in settings if k not in DEFAULT_CONFIG["update"]]
        if unknown:
            raise ValueError("Réglage de mise à jour inconnu : " + ", ".join(sorted(unknown)))
        for key in ("on_connect_delay", "update_interval", "install_delay", "retry_interval"):
            if key in settings and (isinstance(settings[key], bool) or not isinstance(settings[key], (int, float)) or settings[key] < 0):
                raise ValueError(f"« {key} » : un nombre de secondes positif est attendu.")
        if "max_attempts" in settings and (isinstance(settings["max_attempts"], bool) or not isinstance(settings["max_attempts"], int) or not 1 <= settings["max_attempts"] <= 20):
            raise ValueError("« max_attempts » : un entier entre 1 et 20 est attendu.")
        if "firmware_update_channel" in settings and settings["firmware_update_channel"] not in ("stable", "dev"):
            raise ValueError("Canal inconnu (stable ou dev).")
        dev = self.storage.device(name)
        dev["config"]["update"] = {**(dev["config"].get("update") or {}), **settings}
        self.storage.save()
        await self.reload(name)

    # ---- vues pour l'interface
    async def full_status(self, name: str) -> dict[str, Any]:
        """Statut complet pour l'éditeur (celui du cœur) ; un appareil sans application reçoit un statut minimal."""
        app = self.apps.get(name)
        if app is not None:
            try:
                status = await asyncio.wait_for(app.async_run_on_worker(app.get_device_status), 8)
                status["device_info"].update(self.hass.panel_entities(name))
                return status
            except Exception as err:  # noqa: BLE001
                log.warning("Statut de %s indisponible : %s", name, err)
        return {"connected": False, "connection_state": "disabled" if app is None else "unknown", "current_page": "", "current_panel": "",
                "logs": [], "device_info": {"name": name, "tft_version": "", "tft_required_version": "", "display_baud": None, "yaml_version": "", "ip": "",
                                             "ssid": "", "rssi": None, "temperature_entity_id": None, "last_panel_update": None, "last_connection": None, **self.hass.panel_entities(name)}}

    def offline_hint(self, name: str) -> str:
        """Pourquoi un appareil ne peut pas se connecter : le nom ne correspond à aucun panneau ESPHome connecté à Home Assistant."""
        if not self.hass.connected:
            return "Home Assistant n'est pas joignable."
        if self.hass.esphome_service(name, "send_commands"):
            return ""
        nodes = self.hass.esphome_nodes()
        if nodes:
            return (f"Aucun panneau ESPHome HAUI connecté ne s'appelle « {name} ». Panneaux trouvés : " + ", ".join(n.replace("_", "-") for n in nodes)
                    + ". Utilise ce nom (retire l'appareil et ajoute-le depuis « Panneaux détectés »).")
        return (f"Aucun panneau HAUI n'est connecté à Home Assistant sous le nom « {name} ». Vérifie qu'il est ajouté à l'intégration ESPHome "
                "(Paramètres → Appareils et services), qu'il est en ligne et qu'il n'est pas rattaché à une ancienne entrée (ancien nom).")

    async def device_status(self, name: str) -> dict[str, Any]:
        app = self.apps.get(name)
        status: dict[str, Any] = {"name": name, "running": app is not None, "error": self.errors.get(name, "")}
        if app is not None:
            try:
                s = await asyncio.wait_for(app.async_run_on_worker(app.get_device_status), 5)
                status.update({
                    "connected": s["connected"],
                    "connection_state": s["connection_state"],
                    "current_page": s["current_page"],
                    "device_info": s["device_info"],
                })
            except Exception as err:  # noqa: BLE001
                status["error"] = status["error"] or str(err)
            if not status.get("connected"):
                status["hint"] = self.offline_hint(name)
        return status

    async def state(self) -> dict[str, Any]:
        names = self.storage.names()
        configured = {n.lower().replace("_", "-") for n in names}
        discovered = [n for n in self.hass.esphome_nodes() if n.lower().replace("_", "-") not in configured]
        return {
            "ha_connected": self.hass.connected,
            "devices": [await self.device_status(n) for n in names],
            "discovered": discovered,
            "time": time.time(),
        }

    def device_view(self, name: str) -> dict[str, Any]:
        dev = self.storage.device(name)
        return {"name": name, "config": {**{k: v for k, v in DEVICE_CONFIG.items() if k not in ("panels", "name")}, **dev["config"]}, "panels": dev["panels"],
                "style": {"tile_style": dev.get("style", {}).get("tile_style", ""), "rounded_tiles": bool(dev.get("style", {}).get("rounded_tiles", False))}}

    @staticmethod
    def panel_types(language: str = "fr") -> list[dict]:
        return get_user_panel_type_descriptors(language)

    def themes(self) -> dict[str, Any]:
        return {"builtin": sorted({**BUILTIN_THEMES, **STUDIO_THEMES}), "custom": self.storage.data.get("themes", {}), "tile_styles": TILE_STYLES}
