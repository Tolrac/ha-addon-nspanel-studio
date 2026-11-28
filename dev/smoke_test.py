"""Test de bout en bout : serveur de Studio + faux Home Assistant (WebSocket) + faux panneau.

Lancer : python dev/smoke_test.py   (dépendances : aiohttp pyyaml packaging python-dateutil requests pydantic)
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HUB = "http://127.0.0.1:8099"
MOCK = "http://127.0.0.1:18124"
sys.stdout.reconfigure(encoding="utf-8")
FAILS = []


def http(url, data=None, method=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


def check(name, cond, detail=""):
    print(("  OK    " if cond else "  ECHEC ") + name, "" if cond else detail)
    if not cond:
        FAILS.append(name)


def wait(cond, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if cond():
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.2)
    return False


def commands():
    return http(MOCK + "/_mock/commands")[1]["commands"]


def main():
    data_dir = tempfile.mkdtemp()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "DATA_DIR": data_dir, "OPTIONS_FILE": os.path.join(data_dir, "none.json"),
           "HA_WS_URL": "ws://127.0.0.1:18124/ws", "HA_REST_URL": "http://127.0.0.1:18124/api", "SUPERVISOR_TOKEN": "test"}
    procs = [subprocess.Popen([sys.executable, str(ROOT / "dev" / "mock_ha.py")], env=env),
             subprocess.Popen([sys.executable, str(ROOT / "nspanel_studio" / "app" / "server.py")], env=env)]
    try:
        print("1. Démarrage : connexion à Home Assistant et découverte")
        check("serveur joignable et connecté à HA", wait(lambda: http(HUB + "/api/state")[1]["ha_connected"]))
        st = http(HUB + "/api/state")[1]
        check("panneau ESPHome découvert", st["discovered"] == ["nspanel_haui"] or st["discovered"] == ["nspanel-haui"], st["discovered"])
        code, types = http(HUB + "/api/panel_types?language=fr")
        keys = [t["type_key"] for t in types] if code == 200 else []
        check("13 types de panneaux, dont grid et clock", code == 200 and "grid" in keys and "clock" in keys and len(keys) >= 12, keys)
        check("thèmes intégrés listés", len(http(HUB + "/api/themes")[1]["builtin"]) >= 5)

        print("2. Ajout d'un appareil et de ses panneaux")
        check("ajout de l'appareil", http(HUB + "/api/devices", {"name": "nspanel-haui"})[0] == 200)
        check("doublon refusé (400)", http(HUB + "/api/devices", {"name": "nspanel-haui"})[0] == 400)
        panels = [{"type": "grid", "key": "salon", "title": "Salon", "items": [
            {"item": "light.salon", "name": "Spots"}, {"item": "light.cuisine", "name": "Cuisine"}, {"item": "climate.living", "name": "Thermostat"}]},
            {"type": "clock", "key": "horloge"}]
        check("panneaux enregistrés", http(HUB + "/api/devices/nspanel-haui/panels", panels, "PUT")[0] == 200)
        check("réglage invalide refusé (400)", http(HUB + "/api/devices/nspanel-haui/config", {"inconnu": 1}, "PUT")[0] == 400)
        check("réglages enregistrés", http(HUB + "/api/devices/nspanel-haui/config", {"locale": "fr_FR", "home_panel": "salon"}, "PUT")[0] == 200)

        print("3. Le panneau se connecte et affiche la grille")
        check("panneau connecté", wait(lambda: http(HUB + "/api/state")[1]["devices"][0].get("connected") is True, 25), http(HUB + "/api/state")[1]["devices"])
        check("noms des tuiles envoyés au panneau", wait(lambda: "Spots" in " ".join(map(str, commands())), 25))

        print("3 bis. Thème et style de tuiles « Aqua Pro » (par défaut)")
        dev = http(HUB + "/api/devices/nspanel-haui")[1]
        check("style des tuiles par défaut : aqua_pro", dev["style"]["tile_style"] == "aqua_pro", dev.get("style"))
        check("thème par défaut : aqua_pro", dev["config"]["theme_id"] == "aqua_pro", dev["config"].get("theme_id"))
        text = " ".join(map(str, commands()))
        check("tuile allumée claire (#c4ecec = 51069)", "51069" in text)
        check("tuile éteinte sombre (#2b4345 = 10760)", "10760" in text)
        check("style inconnu refusé (400)", http(HUB + "/api/devices/nspanel-haui/style", {"tile_style": "x"}, "PUT")[0] == 400)
        check("« aqua_pro » proposé dans les thèmes", "aqua_pro" in http(HUB + "/api/themes")[1]["builtin"])

        print("3 ter. Réglages avancés : validation et enregistrement")
        cfg_url = HUB + "/api/devices/nspanel-haui/config"
        check("luminosité hors limites refusée", http(cfg_url, {"brightness": 150}, "PUT")[0] == 400)
        check("délai négatif refusé", http(cfg_url, {"timeout_dimming": -5}, "PUT")[0] == 400)
        check("geste inconnu refusé", http(cfg_url, {"gestures": [{"swipes": ["swipe_x"], "action": "next_panel", "timeframe": 3}]}, "PUT")[0] == 400)
        check("action de geste vers un panneau absent refusée", http(cfg_url, {"gestures": [{"swipes": ["swipe_left"], "action": "absent", "timeframe": 3}]}, "PUT")[0] == 400)
        check("plage horaire invalide refusée", http(cfg_url, {"schedule": [{"start": "25:99", "end": "07:00", "sound": False, "display_off": True}]}, "PUT")[0] == 400)
        check("plage sans « display_off » refusée", http(cfg_url, {"schedule": [{"start": "22:00", "end": "sunrise", "sound": False}]}, "PUT")[0] == 400)
        check("panneau d'accueil inconnu refusé", http(cfg_url, {"home_panel": "nexiste-pas"}, "PUT")[0] == 400)
        good = {"brightness": 80, "brightness_dim": 20, "timeout_dimming": 15, "duration_dimming": 1.5, "use_auto_dimming": True, "sound_on_notification": True,
                "gestures": [{"swipes": ["swipe_left", "swipe_left"], "action": "horloge", "timeframe": 4}, {"swipes": ["swipe_down"], "action": "sys_settings", "timeframe": 3}],
                "schedule": [{"start": "22:00", "end": "sunrise", "end_offset": -30, "sound": False, "display_off": True, "brightness": 10}]}
        check("réglages avancés valides enregistrés", http(cfg_url, good, "PUT")[0] == 200)
        got = http(HUB + "/api/devices/nspanel-haui")[1]["config"]
        check("relus tels quels", got["brightness"] == 80 and got["gestures"][0]["action"] == "horloge" and got["schedule"][0]["end"] == "sunrise" and got["sound_on_notification"] is True)
        check("planning sans luminosité par défaut refusé", http(cfg_url, {"brightness": None}, "PUT")[0] == 400)
        check("luminosité remise à « celle du panneau » avec le planning retiré", http(cfg_url, {"brightness": None, "schedule": []}, "PUT")[0] == 200)
        check("panneau toujours connecté après rechargement", wait(lambda: http(HUB + "/api/state")[1]["devices"][0].get("connected") is True, 25))

        print("3 quater. Mises à jour du firmware et de l'écran (sans réseau : pas de vérification GitHub dans ce test)")
        u_url = HUB + "/api/devices/nspanel-haui/updates"
        code, upd = http(u_url)
        check("instantané des mises à jour lisible", code == 200 and upd["snapshot"]["firmware"]["installed_version"] == "0.5.8", upd if code != 200 else upd["snapshot"]["firmware"])
        check("versions de l'écran remontées", upd["snapshot"]["display"]["installed_version"] == "1")
        check("réglages de mise à jour par défaut (stable)", upd["settings"]["firmware_update_channel"] == "stable" and upd["settings"]["enabled"] is True)
        check("tentatives hors limites refusées", http(u_url + "/settings", {"max_attempts": 99}, "PUT")[0] == 400)
        check("canal inconnu refusé", http(u_url + "/settings", {"firmware_update_channel": "x"}, "PUT")[0] == 400)
        check("réglage inconnu refusé", http(u_url + "/settings", {"nexiste_pas": 1}, "PUT")[0] == 400)
        check("réglages de mise à jour enregistrés", http(u_url + "/settings", {"firmware_update_channel": "dev", "update_interval": 21600}, "PUT")[0] == 200)
        check("relus (canal dev, toutes les 6 h)", http(u_url)[1]["settings"]["firmware_update_channel"] == "dev" and http(u_url)[1]["settings"]["update_interval"] == 21600)
        check("type d'installation inconnu refusé", http(u_url + "/install", {"kind": "x"}, "POST")[0] == 400)
        check("version et adresse ensemble refusées", http(u_url + "/install", {"kind": "firmware", "version": "0.5.8", "url": "http://x/y.bin"}, "POST")[0] == 400)
        check("appareil absent : 404", http(HUB + "/api/devices/absent/updates")[0] == 404)
        check("panneau toujours connecté", wait(lambda: http(HUB + "/api/state")[1]["devices"][0].get("connected") is True, 25))

        print("4. Changement d'état de Home Assistant")
        before = len(commands())
        http(MOCK + "/_mock/state", {"entity_id": "light.cuisine", "state": "on"})
        check("l'affichage est mis à jour", wait(lambda: len(commands()) > before, 8), (before, len(commands())))

        print("5. Persistance et suppression")
        stored = json.loads((Path(data_dir) / "config.json").read_text(encoding="utf-8"))
        check("configuration écrite dans config.json", stored["devices"]["nspanel-haui"]["config"].get("locale") == "fr_FR" and len(stored["devices"]["nspanel-haui"]["panels"]) == 2)
        check("lecture de l'appareil", http(HUB + "/api/devices/nspanel-haui")[1]["config"]["locale"] == "fr_FR")
        check("appareil inconnu : 404", http(HUB + "/api/devices/absent")[0] == 404)
        check("suppression", http(HUB + "/api/devices/nspanel-haui", method="DELETE")[0] == 200)
        check("plus d'appareil", http(HUB + "/api/state")[1]["devices"] == [])

        print("6. Appareil dont le nom ne correspond à aucun panneau : piste affichée")
        code, add = http(HUB + "/api/devices", {"name": "autre-nom"})
        check("ajout accepté avec un avertissement", code == 200 and "nspanel-haui" in add.get("warning", ""), add)
        check("« hors ligne » avec la liste des panneaux trouvés", wait(lambda: "nspanel-haui" in (http(HUB + "/api/state")[1]["devices"][0].get("hint") or ""), 15), http(HUB + "/api/state")[1]["devices"])
        check("nettoyage", http(HUB + "/api/devices/autre-nom", method="DELETE")[0] == 200)
    finally:
        for p in procs:
            p.terminate()
    print("\nRésultat :", "tout est OK" if not FAILS else f"{len(FAILS)} échec(s) : {FAILS}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
