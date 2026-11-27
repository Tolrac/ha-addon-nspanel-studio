"""Test de démarrage : le cœur de NSPanel HAUI tourne sur l'adaptateur de Studio, avec un faux Home Assistant et un faux panneau.

Aucun réseau ni matériel : `FakeHass` remplace la connexion WebSocket ; `FakePanel` joue la poignée de main du firmware
(req_connection, res_connection, res_device_state) puis enregistre les commandes d'affichage que le cœur envoie.

Lancer : python dev/boot_test.py   (dépendances : aiohttp pyyaml packaging python-dateutil requests pydantic)
"""
import asyncio
import json
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "nspanel_studio" / "app"))
sys.stdout.reconfigure(encoding="utf-8")

from studio.app import NSPanelHAUI  # noqa: E402
from studio.config_build import build_config_dict, empty_store  # noqa: E402
from studio.hass import HassClient, State  # noqa: E402

NODE = "nspanel-haui"
DEVICE_ID = "dev123"
ACTIONS = ["hub_heartbeat", "hub_connection_response", "hub_connection_initialized", "hub_connection_closed", "req_device_state",
           "send_command", "send_commands", "goto_page", "set_brightness", "req_val", "req_txt", "play_rtttl", "play_sound",
           "reset_last_interaction", "upload_tft_url", "install_firmware_url"]

FAILS = []


def check(name, cond, detail=""):
    print(("  OK    " if cond else "  ECHEC ") + name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


class FakeHass(HassClient):
    """HassClient sans réseau : les services `esphome.*` sont servis par un faux panneau."""

    def __init__(self, loop):
        super().__init__(None, loop)
        self.connected = True
        self.service_registry = {"esphome": {f"nspanel_haui_{a}": {} for a in ACTIONS}}
        self.device_registry = [{"id": DEVICE_ID, "name": NODE, "identifiers": [["esphome", "aa:bb"]]}]
        for eid, st, attrs in (
            ("light.salon", "on", {"friendly_name": "Salon", "brightness": 180}),
            ("light.cuisine", "off", {"friendly_name": "Cuisine"}),
            ("climate.living", "heat", {"friendly_name": "Living", "temperature": 21, "current_temperature": 19.5}),
        ):
            self.states._data[eid] = State({"entity_id": eid, "state": st, "attributes": attrs})
        self.panel_calls = []
        self.commands = []

    async def call(self, type_, timeout=30, **payload):
        if type_ == "call_service" and payload.get("domain") == "esphome":
            action = payload["service"].removeprefix("nspanel_haui_")
            data = payload.get("service_data") or {}
            self.panel_calls.append((action, data))
            self.panel_reacts(action, data)
            return None
        if type_ == "call_service":
            self.panel_calls.append((payload["domain"] + "." + payload["service"], payload.get("service_data")))
        return None

    # ---- le faux panneau
    def panel_event(self, name, value=""):
        self._dispatch({"event_type": "esphome.nspanel_event",
                        "data": {"name": name, "value": value if isinstance(value, str) else json.dumps(value), "device_id": DEVICE_ID}})

    def panel_reacts(self, action, data):
        if action == "hub_connection_response":
            self.loop.call_soon(self.panel_event, "esphome.res_connection", {"heartbeat_interval": 5})
        elif action == "req_device_state":
            self.loop.call_soon(self.panel_event, "esphome.res_device_state",
                                {"page": 0, "brightness": 100, "display_state": "on", "yaml_version": "0.5.8", "hub_api_version": "1.0",
                                 "tft_required_version": "1", "tft_version": "1", "firmware_variant": "universal"})
        elif action == "send_commands":
            self.commands.extend(data.get("commands") or [])
        elif action == "send_command":
            self.commands.append(data.get("cmd"))
        elif action == "goto_page":
            self.commands.append(f"page {data.get('page')}")
            # le Nextion confirme le changement de page (octet 0x66) ; le firmware le publie en événement
            self.loop.call_soon(self.panel_event, "esphome.page", str(data.get("page")))


async def main():
    logging.basicConfig(level=logging.WARNING)
    loop = asyncio.get_running_loop()
    hass = FakeHass(loop)
    store = empty_store()
    store["devices"][NODE] = {"config": {"locale": "fr_FR", "home_panel": "salon"}, "panels": [
        {"type": "grid", "key": "salon", "title": "Salon", "items": [
            {"item": "light.salon", "name": "Spots"}, {"item": "light.cuisine", "name": "Cuisine"},
            {"item": "climate.living", "name": "Thermostat"}]},
        {"type": "clock", "key": "horloge"}]}
    cfg = build_config_dict(store, NODE)
    app = NSPanelHAUI(hass, NODE, cfg, runtime_device_name=NODE, ha_device_id=DEVICE_ID)
    print("1. Démarrage de l'application sur le thread de travail")
    await app.async_run_on_worker(app.initialize)
    check("application initialisée (6 contrôleurs)", len(app.controller) == 6, list(app.controller))

    print("2. Poignée de main avec le faux panneau")
    hass.panel_event("esphome.req_connection", {"name": NODE, "hub_api_version": "1.0", "yaml_version": "0.5.8", "firmware_variant": "universal"})
    for _ in range(80):
        await asyncio.sleep(0.1)
        if app.controller["connection"].is_connected:
            break
    check("panneau connecté", app.controller["connection"].is_connected, app.controller["connection"].connection_state)
    actions = [a for a, _ in hass.panel_calls]
    check("réponses du hub dans l'ordre", [a for a in actions if a in ("hub_connection_response", "req_device_state", "hub_connection_initialized")][:3]
          == ["hub_connection_response", "req_device_state", "hub_connection_initialized"], actions[:8])

    print("3. Rendu de la page d'accueil (grille)")
    for _ in range(100):
        await asyncio.sleep(0.1)
        if any("Spots" in str(c) for c in hass.commands):
            break
    text = " ".join(str(c) for c in hass.commands)
    check("commandes d'affichage envoyées", len(hass.commands) > 20, len(hass.commands))
    check("le nom des tuiles est affiché", "Spots" in text and "Cuisine" in text and "Thermostat" in text, text[:300])

    print("4. Changement d'état suivi")
    before = len(hass.commands)
    hass._dispatch({"event_type": "state_changed", "data": {"entity_id": "light.cuisine",
                    "old_state": {"entity_id": "light.cuisine", "state": "off", "attributes": {"friendly_name": "Cuisine"}},
                    "new_state": {"entity_id": "light.cuisine", "state": "on", "attributes": {"friendly_name": "Cuisine"}}}})
    hass.states._data["light.cuisine"] = State({"entity_id": "light.cuisine", "state": "on", "attributes": {"friendly_name": "Cuisine"}})
    await asyncio.sleep(1.5)
    check("l'affichage est mis à jour", len(hass.commands) > before, (before, len(hass.commands)))

    if FAILS and "--logs" in sys.argv:
        print("\n".join(app.get_status_logs()[-40:]))
        print([c for c in hass.commands if str(c).startswith("page")])
        print([str(c)[:90] for c in hass.commands[-25:]])
        print("appels :", [a for a, _ in hass.panel_calls][-15:])
    app.stop()
    print("\nRésultat :", "tout est OK" if not FAILS else f"{len(FAILS)} échec(s) : {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
