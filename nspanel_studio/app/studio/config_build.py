"""Construction de la configuration d'exécution d'un appareil (port de `_build_config_dict` de NSPanel HAUI).

Le stockage de Studio est un simple fichier JSON (voir `storage.py`) :

    {"version": 1, "device_order": [...], "themes": {...}, "hub": {...options d'affichage...},
     "devices": {"<nom>": {"config": {...réglages...}, "panels": [...]}}}

`build_config_dict` en fait le dictionnaire que `HAUIConfig` attend (couches : valeurs par défaut du cœur, options du hub,
réglages et panneaux de l'appareil, thèmes).
"""
from __future__ import annotations

import copy
import logging
from collections.abc import Mapping
from typing import Any

from haui.device_config import (
    DEVICE_CONFIG,
    DEVICE_CONFIG_FIELDS,
    apply_hub_options,
    apply_panel_store,
    deep_merge,
    find_store_device,
    populate_devices_from_store,
    validate_config,
)
from haui.mapping.color import BUILTIN_THEMES
from haui.mapping.const import DEFAULT_CONFIG

from .styles import STUDIO_THEMES, apply_tile_style, set_rounded_tiles

log = logging.getLogger("nspanel_studio.config")


def empty_store() -> dict[str, Any]:
    return {"version": 1, "device_order": [], "devices": {}, "themes": {}, "hub": {}}


DEFAULT_TILE_STYLE = "aqua_pro"


def empty_device() -> dict[str, Any]:
    """Un nouvel appareil : thème et style de tuiles « Aqua Pro » par défaut."""
    return {"config": {"theme_id": "aqua_pro"}, "panels": [], "style": {"tile_style": DEFAULT_TILE_STYLE}}


def build_config_dict(store: Mapping[str, Any], device_name: str) -> dict[str, Any]:
    """Configuration complète pour l'appareil `device_name` (un seul appareil par application)."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    apply_hub_options(cfg, store.get("hub") or {})
    cfg["device"]["name"] = device_name
    cfg["devices"] = [{"name": device_name}]

    store_devices = copy.deepcopy(dict(store.get("devices") or {}))
    if store_devices:
        apply_panel_store(cfg, store_devices, DEVICE_CONFIG_FIELDS)
        store_dev = find_store_device(store_devices, device_name)
        if store_dev and isinstance(store_dev.get("config", {}).get("update"), dict):
            cfg["update"] = deep_merge(cfg["update"], store_dev["config"]["update"])
    populate_devices_from_store(cfg, store_devices, DEVICE_CONFIG_FIELDS)

    devices = cfg.get("devices", [])
    if devices and devices[0].get("panels"):
        cfg["panels"] = list(devices[0]["panels"])
    for dev in devices:
        for key, val in DEVICE_CONFIG.items():
            dev.setdefault(key, copy.deepcopy(val))

    themes = {**(store.get("themes") or {}), **BUILTIN_THEMES, **STUDIO_THEMES}
    cfg["themes"] = themes
    for dev in devices:
        if dev["theme_id"] not in themes:
            log.warning("Thème inconnu %r pour l'appareil %s : thème sombre", dev["theme_id"], dev.get("name", ""))
            dev["theme_id"] = "dark"
    if devices:
        cfg["device"]["theme_id"] = devices[0]["theme_id"]
    for panel in cfg.get("panels", []):
        theme_id = panel.get("theme_id", "")
        if theme_id and theme_id not in themes:
            log.warning("Thème inconnu %r pour le panneau %s", theme_id, panel.get("key", panel.get("title", "")))
            panel["theme_id"] = "dark"

    # style des tuiles de l'appareil (copie : le stockage n'est jamais modifié)
    tile_style = ((store.get("devices") or {}).get(device_name) or {}).get("style", {}).get("tile_style", "")
    apply_tile_style(cfg.get("panels", []), tile_style)
    set_rounded_tiles(device_name, bool(((store.get("devices") or {}).get(device_name) or {}).get("style", {}).get("rounded_tiles", False)))
    for dev in devices:
        apply_tile_style(dev.get("panels", []), tile_style)

    cfg["devices"] = [d for d in devices if d.get("enabled", True)]
    validate_config(cfg)
    return cfg
