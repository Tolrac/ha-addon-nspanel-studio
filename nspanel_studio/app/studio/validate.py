"""Validation des réglages d'appareil avant enregistrement (le cœur de HAUI ne contrôle que la présence des clés)."""
from __future__ import annotations

from typing import Any

from haui.device_config import LOCALE_OPTIONS
from haui.mapping.const import GESTURES
from haui.schedule import parse_boundary

LOCALES = {k for k, _ in LOCALE_OPTIONS}


def _num(cfg: dict[str, Any], key: str, lo: float, hi: float, label: str, *, optional: bool = False, integer: bool = False) -> None:
    if key not in cfg:
        return
    value = cfg[key]
    if value is None and optional:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi or (integer and int(value) != value):
        raise ValueError(f"{label} : une valeur entre {lo:g} et {hi:g} est attendue.")


def _check_boundary(value: Any, label: str) -> None:
    try:
        parse_boundary(str(value))
    except (ValueError, TypeError):
        raise ValueError(f"{label} : « {value} » n'est ni une heure HH:MM, ni « sunrise », ni « sunset ».") from None


def validate_device_config(cfg: dict[str, Any], panel_keys: set[str], merged: dict[str, Any] | None = None) -> None:
    """Lève `ValueError` (message en français) si un réglage est invalide.

    `cfg` ne contient que les clés modifiées ; `merged` est la configuration complète après modification (règles croisées).
    """
    if merged is not None and merged.get("schedule") and merged.get("brightness") is None:
        raise ValueError("Un planning demande une luminosité par défaut : renseigne « Luminosité » (c'est la luminosité hors des plages).")
    if "locale" in cfg and cfg["locale"] not in LOCALES:
        raise ValueError("Langue inconnue : " + str(cfg["locale"]))
    if "display_model" in cfg and cfg["display_model"] not in ("eu", "us"):
        raise ValueError("Modèle d'écran inconnu (eu ou us attendu).")
    _num(cfg, "brightness", 0, 100, "Luminosité", optional=True)
    _num(cfg, "brightness_dim", 0, 100, "Luminosité atténuée", optional=True)
    _num(cfg, "timeout_dimming", 0, 3600, "Délai avant atténuation")
    _num(cfg, "timeout_page", 0, 3600, "Délai avant la page de veille")
    _num(cfg, "timeout_display_off", 0, 3600, "Délai avant extinction")
    _num(cfg, "duration_dimming", 0, 5, "Durée du fondu")
    _num(cfg, "persistent_sound_interval", 1, 3600, "Intervalle du son des notifications persistantes")
    _num(cfg, "auto_navigate_home_timeout", 0, 86400, "Retour à l'accueil")
    _num(cfg, "stale_data_seconds", 0, 86400, "Seuil de données périmées")
    for key in ("home_panel", "idle_panel"):
        if cfg.get(key) and cfg[key] not in panel_keys:
            raise ValueError(f"Le panneau « {cfg[key]} » n'existe pas.")
    if cfg.get("idle_panel_extra"):
        unknown = [k.strip() for k in str(cfg["idle_panel_extra"]).split(",") if k.strip() and k.strip() not in panel_keys]
        if unknown:
            raise ValueError("Panneaux de veille inconnus : " + ", ".join(unknown))

    if "gestures" in cfg:
        if not isinstance(cfg["gestures"], list):
            raise ValueError("Gestes : une liste est attendue.")
        valid_actions = {"", "next_panel", "prev_panel", "sys_about", "sys_settings"} | panel_keys
        for n, g in enumerate(cfg["gestures"], 1):
            if not isinstance(g, dict):
                raise ValueError(f"Geste {n} invalide.")
            swipes = g.get("swipes")
            if not isinstance(swipes, list) or not 1 <= len(swipes) <= 4 or any(s not in GESTURES for s in swipes):
                raise ValueError(f"Geste {n} : 1 à 4 glissements parmi {', '.join(GESTURES)}.")
            if g.get("action", "") not in valid_actions:
                raise ValueError(f"Geste {n} : action « {g.get('action')} » inconnue (panneau, panneau suivant ou précédent, À propos, Réglages).")
            _num(g, "timeframe", 1, 60, f"Geste {n} : durée")

    if "schedule" in cfg:
        if not isinstance(cfg["schedule"], list):
            raise ValueError("Planning : une liste est attendue.")
        for n, e in enumerate(cfg["schedule"], 1):
            if not isinstance(e, dict):
                raise ValueError(f"Plage {n} invalide.")
            _check_boundary(e.get("start"), f"Plage {n} : début")
            _check_boundary(e.get("end"), f"Plage {n} : fin")
            for key in ("sound", "display_off"):
                if not isinstance(e.get(key), bool):
                    raise ValueError(f"Plage {n} : « {key} » (vrai ou faux) est obligatoire.")
            for key in ("start_offset", "end_offset"):
                _num(e, key, -720, 720, f"Plage {n} : décalage", integer=True)
            _num(e, "brightness", 0, 100, f"Plage {n} : luminosité", optional=True)
            _num(e, "brightness_dim", 0, 100, f"Plage {n} : luminosité atténuée", optional=True)
            _num(e, "timeout_dimming", 0, 3600, f"Plage {n} : délai d'atténuation", optional=True)
            _num(e, "timeout_display_off", 0, 3600, f"Plage {n} : délai d'extinction", optional=True)
            _num(e, "duration_dimming", 0, 5, f"Plage {n} : fondu", optional=True)
