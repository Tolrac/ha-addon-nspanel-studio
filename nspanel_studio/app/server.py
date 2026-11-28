"""Studio NSPanel : serveur (API de l'éditeur + application de chaque panneau).

Routes (toutes acceptent un préfixe de « / » en trop, à cause de l'ingress) :
  GET  api/state                       état général : connexion HA, appareils, panneaux ESPHome découverts
  GET  api/panel_types?language=fr     types de panneaux (descripteurs du cœur HAUI)
  GET  api/themes                      thèmes intégrés et personnalisés
  GET  api/entities?q=                 entités de HA (aide à la saisie)
  POST api/devices {name}              ajoute un appareil
  GET/DELETE api/devices/{name}        configuration complète / suppression
  PUT  api/devices/{name}/config       réglages de l'appareil (fusionnés)
  PUT  api/devices/{name}/panels       liste complète des panneaux
  PUT  api/devices/{name}/style        style des tuiles {tile_style: "" | "aqua_pro"}
  GET  api/devices/{name}/updates      versions, offres de mise à jour, état d'une installation, réglages
  POST api/devices/{name}/updates/check|install|repair|control   vérifier, installer {kind, version?, url?}, réparer l'écran, reporter
  GET  api/devices/{name}/updates/releases?kind=firmware|tft     versions disponibles
  PUT  api/devices/{name}/updates/settings                      réglages de mise à jour
"""
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from aiohttp import ClientSession, web

sys.path.insert(0, str(Path(__file__).parent))

from studio.hass import HAError, HassClient  # noqa: E402
from studio.compat import StudioHass  # noqa: E402
from studio.haui_api import HauiApi, register as register_haui  # noqa: E402
from studio.manager import Manager, Storage  # noqa: E402

BASE = Path(__file__).parent
OPTIONS_FILE = Path(os.environ.get("OPTIONS_FILE", "/data/options.json"))
OPTIONS = json.loads(OPTIONS_FILE.read_text()) if OPTIONS_FILE.exists() else {}
VERSION = "0.8.1"
ALLOWED_PEERS = {"172.30.32.2", "127.0.0.1", "::1"}

logging.basicConfig(level=getattr(logging, str(OPTIONS.get("log_level", "info")).upper(), logging.INFO), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("nspanel_studio")


@web.middleware
async def only_ingress(request, handler):
    peer = request.transport.get_extra_info("peername")
    if peer and peer[0] not in ALLOWED_PEERS:
        return web.Response(status=403, text="Accès refusé")
    return await handler(request)


@web.middleware
async def errors(request, handler):
    try:
        return await handler(request)
    except KeyError as err:
        return web.json_response({"error": f"Introuvable : {err}"}, status=404)
    except (ValueError, json.JSONDecodeError) as err:
        return web.json_response({"error": f"Requête invalide : {err}"}, status=400)
    except HAError as err:
        return web.json_response({"error": str(err)}, status=502)
    except web.HTTPException:
        raise
    except Exception as err:  # noqa: BLE001
        log.exception("Erreur non gérée")
        return web.json_response({"error": f"Erreur interne : {err}"}, status=500)


async def no_cache(request, response):
    response.headers["Cache-Control"] = "no-store"


async def index(request):
    """L'éditeur HAUI ; `<base>` le fait résoudre ses fichiers dans `static/` (le chemin ingress est relatif)."""
    html = (BASE / "static" / "editor.html").read_text(encoding="utf-8").replace("<head>", '<head><base href="static/">', 1)
    return web.Response(text=html, content_type="text/html")


async def legacy(request):
    return web.FileResponse(BASE / "static" / "index.html")


async def static_file(request):
    root = (BASE / "static").resolve()
    path = (root / request.match_info["name"]).resolve()
    if root not in path.parents or not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path)


async def api_state(request):
    data = await request.app["manager"].state()
    data["version"] = VERSION
    return web.json_response(data)


async def api_panel_types(request):
    return web.json_response(request.app["manager"].panel_types(request.query.get("language", "fr")))


async def api_themes(request):
    return web.json_response(request.app["manager"].themes())


async def api_entities(request):
    q = request.query.get("q", "").strip().lower()
    out = []
    for st in request.app["hass"].states.all():
        name = st.attributes.get("friendly_name") or ""
        if not q or q in st.entity_id.lower() or q in name.lower():
            out.append({"id": st.entity_id, "name": name, "state": st.state})
    out.sort(key=lambda e: e["id"])
    return web.json_response(out[:60])


async def api_device_add(request):
    data = await request.json()
    hint = await request.app["manager"].add_device(str(data.get("name", "")))
    return web.json_response({"ok": True, "warning": hint})


async def api_device_get(request):
    return web.json_response(request.app["manager"].device_view(request.match_info["name"]))


async def api_device_delete(request):
    await request.app["manager"].remove_device(request.match_info["name"])
    return web.json_response({"ok": True})


async def api_device_config(request):
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("objet attendu")
    await request.app["manager"].set_config(request.match_info["name"], data)
    return web.json_response({"ok": True})


async def api_device_style(request):
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("objet attendu")
    await request.app["manager"].set_style(request.match_info["name"], data)
    return web.json_response({"ok": True})


async def api_updates(request):
    return web.json_response(await request.app["manager"].updates(request.match_info["name"]))


async def api_update_op(request):
    op = request.match_info["op"]
    body = await request.json() if request.can_read_body else {}
    if op == "releases":
        body = {**(body if isinstance(body, dict) else {}), "kind": request.query.get("kind", "")}
    return web.json_response(await request.app["manager"].update_op(request.match_info["name"], op, **(body if isinstance(body, dict) else {})))


async def api_update_settings(request):
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("objet attendu")
    await request.app["manager"].set_update_settings(request.match_info["name"], data)
    return web.json_response({"ok": True})


async def api_device_panels(request):
    await request.app["manager"].set_panels(request.match_info["name"], await request.json())
    return web.json_response({"ok": True})


async def on_start(app):
    app["session"] = ClientSession()
    app["hass"] = HassClient(app["session"], asyncio.get_running_loop())
    app["manager"] = Manager(app["hass"], Storage())
    app["studio"] = StudioHass(app["manager"])
    app["task"] = asyncio.create_task(app["hass"].run())


async def on_stop(app):
    app["task"].cancel()
    await app["studio"].ws.stop()
    await app["manager"].stop_all()
    await app["session"].close()


def make_app():
    app = web.Application(middlewares=[only_ingress, errors], client_max_size=2 * 1024 * 1024)
    app.on_response_prepare.append(no_cache)
    app.on_startup.append(on_start)
    app.on_cleanup.append(on_stop)
    pre = "/{_pre:/*}"
    app.router.add_get(pre, index)
    app.router.add_get(pre + "app", index)
    app.router.add_get(pre + "legacy", legacy)
    app.router.add_get(pre + "api/state", api_state)
    app.router.add_get(pre + "api/panel_types", api_panel_types)
    app.router.add_get(pre + "api/themes", api_themes)
    app.router.add_get(pre + "api/entities", api_entities)
    app.router.add_post(pre + "api/devices", api_device_add)
    app.router.add_get(pre + "api/devices/{name}", api_device_get)
    app.router.add_delete(pre + "api/devices/{name}", api_device_delete)
    app.router.add_put(pre + "api/devices/{name}/config", api_device_config)
    app.router.add_put(pre + "api/devices/{name}/panels", api_device_panels)
    app.router.add_put(pre + "api/devices/{name}/style", api_device_style)
    app.router.add_get(pre + "api/devices/{name}/updates", api_updates)
    app.router.add_put(pre + "api/devices/{name}/updates/settings", api_update_settings)
    app.router.add_get(pre + "api/devices/{name}/updates/{op:releases}", api_update_op)
    app.router.add_post(pre + "api/devices/{name}/updates/{op:check|install|repair|control}", api_update_op)
    register_haui(app, pre, HauiApi(app))
    app.router.add_get(pre + "static/{name:.+}", static_file)
    return app


if __name__ == "__main__":
    log.info("Démarrage de Studio NSPanel %s", VERSION)
    web.run_app(make_app(), host="0.0.0.0", port=8099, print=None)
