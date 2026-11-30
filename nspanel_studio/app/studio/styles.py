"""Thème « Aqua Pro » et style de tuiles (voir docs/DESIGN.md).

Deux niveaux, sans toucher au cœur de HAUI :

1. **Thème** `aqua_pro` : palette complète (fond sombre bleu-vert, en-tête, textes, accents), ajoutée aux thèmes intégrés.
2. **Style de tuiles** `aqua_pro` : sur une grille, une tuile *active* est claire avec un texte foncé, une tuile *éteinte* est sombre et douce.
   Le cœur sait donner à chaque tuile des couleurs « par état » (`{"on": "#…", "off": "#…"}`) ; le style les ajoute aux tuiles qui n'en
   ont pas, au moment de construire la configuration. Les réglages explicites d'une tuile restent prioritaires.
"""
from __future__ import annotations

from typing import Any

from haui.mapping.color import _ICON_COLOR_PALETTES, BUILTIN_THEMES, COLORS

TILE_STYLES = {"": "Standard (HAUI)", "aqua_pro": "Aqua Pro"}


def rgb565(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


_AQUA_HEX = {
    "header_background": "#16231f",
    "header_text": "#ffffff",
    "header_accent": "#f5c452",
    "background": "#1c2b2d",
    "text": "#dfeeee",
    "text_inactive": "#7a9496",
    "text_disabled": "#35494b",
    "component_text": "#dfeeee",
    "component_pressed": "#3a5658",
    "component_active": "#6fd0d4",
    "component_active_dark": "#4aa3a8",
    "component_accent": "#f08a3c",
    "component_background": "#2b4345",
    "entity_on": "#f5c452",
    "entity_off": "#6f8f93",
    "entity_unavailable": "#5b6f71",
}

STUDIO_THEMES: dict[str, dict[str, Any]] = {
    "aqua_pro": {
        "name": "Aqua Pro",
        "colors": {**COLORS, **{k: rgb565(v) for k, v in _AQUA_HEX.items()}},
        "icons": _ICON_COLOR_PALETTES,
    },
}

# États qui comptent comme « allumé » pour la couleur d'une tuile (le cœur n'allume le bouton marche/arrêt que pour on / playing).
_ON_STATES = ("on", "playing", "heat", "cool", "heat_cool", "auto", "dry", "fan_only", "open", "opening", "unlocked", "home", "active", "cleaning")
_OFF_STATES = ("off", "paused", "idle", "standby", "closed", "closing", "locked", "not_home", "docked", "unknown", "unavailable")

_TILE = {
    # champ de tuile -> (couleur si allumée, couleur sinon)
    "back_color": ("#c4ecec", "#2b4345"),
    "text_color": ("#1f3d42", "#dfeeee"),
    "color_pressed": ("#1f3d42", "#ffffff"),
    "back_color_pressed": ("#a9dede", "#3a5658"),
    "power_color": ("#2b6f73", "#3a5658"),
}


def _by_state(on: str, off: str) -> dict[str, str]:
    return {**{s: on for s in _ON_STATES}, **{s: off for s in _OFF_STATES}}


def apply_tile_style(panels: list[dict[str, Any]], tile_style: str) -> None:
    """Ajoute les couleurs du style aux tuiles des panneaux « grille » (sur place) ; ne remplace jamais un réglage explicite."""
    if tile_style != "aqua_pro":
        return
    for panel in panels:
        if panel.get("type") != "grid":
            continue
        for item in panel.get("items") or []:
            if not isinstance(item, dict) or not item.get("item"):
                continue
            for field, (on, off) in _TILE.items():
                item.setdefault(field, _by_state(on, off))


ROUNDED_TFT_NAME = "nspanel_haui_rounded.tft"  # le TFT « tuiles arrondies » (display/ du dépôt)


def set_rounded_tiles(device_name: str, enabled: bool) -> None:
    """Dit à la page grille si le panneau a le TFT « tuiles arrondies » (sinon elle dessine les tuiles unies, comme HAUI)."""
    from haui.page import grid

    (grid.ROUNDED_DEVICES.add if enabled else grid.ROUNDED_DEVICES.discard)(device_name)


ALL_THEMES: dict[str, dict[str, Any]] = {**BUILTIN_THEMES, **STUDIO_THEMES}
