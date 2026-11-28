"""Faux Home Assistant (WebSocket + REST) avec un faux panneau ESPHome, pour tester `studio/hass.py` et le serveur.

Port 18124. Variables à donner au serveur : HA_WS_URL=ws://127.0.0.1:18124/ws  HA_REST_URL=http://127.0.0.1:18124/api
Contrôle (HTTP) : GET /_mock/commands, POST /_mock/state {entity_id,state,attributes}, POST /_mock/event {event_type,data},
POST /_mock/reset.
"""
import asyncio
import json
import sys

from aiohttp import WSMsgType, web

sys.stdout.reconfigure(encoding="utf-8")

NODE = "nspanel-haui"
DEVICE_ID = "dev123"
ACTIONS = ["hub_heartbeat", "hub_connection_response", "hub_connection_initialized", "hub_connection_closed", "req_device_state",
           "send_command", "send_commands", "goto_page", "set_brightness", "req_val", "req_txt", "play_rtttl", "play_sound",
           "reset_last_interaction", "upload_tft_url", "install_firmware_url"]

STATES = {}
SUBS = {}  # ws -> {event_type: id}
COMMANDS = []
CALLS = []
PANEL = {"connected": False}


def set_state(entity_id, state, attrs=None):
    STATES[entity_id] = {"entity_id": entity_id, "state": state, "attributes": attrs or {}, "last_changed": "2026-11-27T10:00:00+00:00",
                         "last_updated": "2026-11-27T10:00:00+00:00"}


def reset():
    STATES.clear()
    COMMANDS.clear()
    CALLS.clear()
    PANEL["connected"] = False
    set_state("light.salon", "on", {"friendly_name": "Salon", "brightness": 180})
    set_state("light.cuisine", "off", {"friendly_name": "Cuisine"})
    set_state("climate.living", "heat", {"friendly_name": "Living", "temperature": 21, "current_temperature": 19.5})
    set_state("sun.sun", "above_horizon", {"next_rising": "2026-11-28T06:40:00+00:00", "next_setting": "2026-11-27T16:10:00+00:00"})


async def broadcast(event_type, data):
    for ws, subs in list(SUBS.items()):
        if event_type in subs:
            await ws.send_json({"id": subs[event_type], "type": "event", "event": {"event_type": event_type, "data": data}})


def panel_event(name, value=""):
    value = value if isinstance(value, str) else json.dumps(value)
    asyncio.get_running_loop().create_task(broadcast("esphome.nspanel_event", {"name": name, "value": value, "device_id": DEVICE_ID}))


def panel_reacts(action, data):
    """Le faux panneau : poignée de main, confirmation des changements de page, enregistrement des commandes."""
    loop = asyncio.get_running_loop()
    if action == "hub_connection_response":
        loop.call_soon(panel_event, "esphome.res_connection", {"heartbeat_interval": 5})
    elif action == "req_device_state":
        loop.call_soon(panel_event, "esphome.res_device_state", {"page": 0, "brightness": 100, "display_state": "on", "yaml_version": "0.5.8",
                       "hub_api_version": "1.0", "tft_required_version": "1", "tft_version": "1", "firmware_variant": "universal"})
    elif action == "hub_connection_initialized":
        PANEL["connected"] = True
    elif action == "hub_connection_closed":
        PANEL["connected"] = False
    elif action == "send_commands":
        COMMANDS.extend(data.get("commands") or [])
    elif action == "send_command":
        COMMANDS.append(data.get("cmd"))
    elif action == "goto_page":
        COMMANDS.append(f"page {data.get('page')}")
        loop.call_soon(panel_event, "esphome.page", str(data.get("page")))


async def ws_handler(request):
    ws = web.WebSocketResponse(max_msg_size=0)
    await ws.prepare(request)
    await ws.send_json({"type": "auth_required"})
    SUBS[ws] = {}
    async for m in ws:
        if m.type != WSMsgType.TEXT:
            continue
        d = json.loads(m.data)
        t = d.get("type")
        if t == "auth":
            await ws.send_json({"type": "auth_ok"})
            continue
        result = None
        if t == "get_config":
            result = {"time_zone": "Europe/Brussels", "unit_system": {"temperature": "°C"}, "location_name": "Maison", "version": "2026.11.3"}
        elif t == "get_states":
            result = list(STATES.values())
        elif t == "subscribe_events":
            SUBS[ws][d["event_type"]] = d["id"]
        elif t == "config/entity_registry/list":
            result = []
        elif t == "config/area_registry/list":
            result = [{"area_id": "salon", "name": "Salon"}]
        elif t == "config/device_registry/list":
            result = [{"id": DEVICE_ID, "name": NODE, "identifiers": [["esphome", "aa:bb"]]}]
        elif t == "get_services":
            result = {"esphome": {f"nspanel_haui_{a}": {} for a in ACTIONS}, "light": {"turn_on": {}, "turn_off": {}, "toggle": {}}}
        elif t == "call_service":
            CALLS.append({"domain": d["domain"], "service": d["service"], "data": d.get("service_data"), "target": d.get("target")})
            if d["domain"] == "esphome":
                panel_reacts(d["service"].removeprefix("nspanel_haui_"), d.get("service_data") or {})
        elif t == "fire_event":
            await broadcast(d["event_type"], d.get("event_data") or {})
        await ws.send_json({"id": d["id"], "type": "result", "success": True, "result": result})
    SUBS.pop(ws, None)
    return ws


async def panel_loop(app):
    """Le firmware : tant que le hub ne répond pas il redemande une connexion ; une fois connecté il envoie des battements."""
    async def run():
        while True:
            await asyncio.sleep(1.5)
            if not any("esphome.nspanel_event" in subs for subs in SUBS.values()):
                PANEL["connected"] = False
                continue
            if PANEL["connected"]:
                panel_event("esphome.heartbeat", "")
            else:
                panel_event("esphome.req_connection", {"name": NODE, "hub_api_version": "1.0", "yaml_version": "0.5.8", "firmware_variant": "universal"})

    app["panel_task"] = asyncio.create_task(run())
    yield
    app["panel_task"].cancel()


async def template(request):
    data = await request.json()
    return web.Response(text=data["template"])


async def mock_commands(request):
    return web.json_response({"commands": COMMANDS, "calls": CALLS})


async def mock_state(request):
    d = await request.json()
    old = STATES.get(d["entity_id"])
    set_state(d["entity_id"], d["state"], d.get("attributes") or (old or {}).get("attributes"))
    await broadcast("state_changed", {"entity_id": d["entity_id"], "old_state": old, "new_state": STATES[d["entity_id"]]})
    return web.json_response({"ok": True})


async def mock_event(request):
    d = await request.json()
    await broadcast(d["event_type"], d.get("data") or {})
    return web.json_response({"ok": True})


async def mock_panel_event(request):
    d = await request.json()
    panel_event(d["name"], d.get("value", ""))
    return web.json_response({"ok": True})


async def mock_reset(request):
    reset()
    return web.json_response({"ok": True})


def make_app():
    reset()
    app = web.Application()
    app.cleanup_ctx.append(panel_loop)
    app.router.add_get("/ws", ws_handler)
    app.router.add_post("/api/template", template)
    app.router.add_get("/_mock/commands", mock_commands)
    app.router.add_post("/_mock/state", mock_state)
    app.router.add_post("/_mock/event", mock_event)
    app.router.add_post("/_mock/panel_event", mock_panel_event)
    app.router.add_post("/_mock/reset", mock_reset)
    return app


if __name__ == "__main__":
    web.run_app(make_app(), host="127.0.0.1", port=18124, print=None)
