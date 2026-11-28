"""Fonctions de stockage de NSPanel HAUI (hub/storage.py, MIT), sans la partie Home Assistant."""
from __future__ import annotations

from typing import Any

from haui.device_config import DEVICE_CONFIG
from haui.mapping.const import GESTURES


REMOVED_DEVICE_CONFIG_KEYS = ("theme_variant",)


DEVICE_CONFIG_KEY_RENAMES: dict[str, str] = {
    "sleep_panel": "idle_panel",
    "sleep_panel_extra": "idle_panel_extra",
    "show_sleep_button": "show_idle_button",
    "use_auto_sleeping": "use_auto_display_off",
    "timeout_sleep": "timeout_display_off",
}


def migrate_device_config_keys(device_config: dict[str, Any]) -> bool:
    """Rename legacy device-config keys in place and convert the old gesture settings."""
    modified = False
    for old_key, new_key in DEVICE_CONFIG_KEY_RENAMES.items():
        if old_key not in device_config:
            continue
        old_value = device_config.pop(old_key)
        if new_key not in device_config:
            device_config[new_key] = old_value
        modified = True
    for removed_key in REMOVED_DEVICE_CONFIG_KEYS:
        if removed_key in device_config:
            del device_config[removed_key]
            modified = True
    return migrate_gesture_settings(device_config) or modified


def migrate_gesture_settings(device_config: dict[str, Any]) -> bool:
    """Merge ``swipe_actions`` and ``gesture_sequences`` into ``gestures`` in place.

    0.4.7 stored ``gesture_sequences`` and had fixed single swipes (the
    ``gestures`` defaults); 0.5 development builds added ``swipe_actions``.
    Each swipe with an action becomes a one-swipe gesture ahead of the
    sequences; a swipe without one gets no gesture, so it still does nothing.
    An existing ``gestures`` value wins and the old keys are only dropped.
    """
    if "swipe_actions" not in device_config and "gesture_sequences" not in device_config:
        return False
    swipe_actions = device_config.pop("swipe_actions", None)
    sequences = device_config.pop("gesture_sequences", None) or []
    if "gestures" in device_config:
        return True
    if swipe_actions is None:
        gestures = [dict(gesture) for gesture in DEVICE_CONFIG["gestures"]]
    else:
        gestures = [
            {"swipes": [swipe], "action": swipe_actions[swipe], "timeframe": 3}
            for swipe in GESTURES
            if swipe_actions.get(swipe)
        ]
    gestures += [
        {
            "swipes": list(sequence["sequence"]),
            "action": sequence["open"],
            "timeframe": sequence["timeframe"],
        }
        for sequence in sequences
    ]
    device_config["gestures"] = gestures
    return True


def empty_store() -> dict[str, Any]:
    """Return a fresh panel store payload for an entry with no saved panels."""
    return {"version": 1, "device_order": [], "devices": {}, "themes": {}}


def normalize_device_order(store_data: dict[str, Any]) -> bool:
    """Keep the stored device order unique and synchronized with the device map.

    Existing valid order is preserved; devices missing from the order are
    appended in the store mapping's insertion order.
    """
    devices = store_data.get("devices", {})
    if not isinstance(devices, dict):
        devices = {}
    current = store_data.get("device_order", [])
    if not isinstance(current, list):
        current = []
    order: list[str] = []
    for name in current:
        if isinstance(name, str) and name in devices and name not in order:
            order.append(name)
    order.extend(name for name in devices if name not in order)
    if store_data.get("device_order") == order:
        return False
    store_data["device_order"] = order
    return True


def empty_device() -> dict[str, Any]:
    """Return a fresh store entry for a device: default settings, no panels."""
    return {"config": {}, "panels": []}
