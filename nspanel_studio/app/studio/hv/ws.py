"""WebSocket de l'éditeur : aperçus virtuel (bac à sable) et en direct, port de `web/websocket.py` et `web/preview/live_panel.py` de HAUI (MIT).

Protocole minimal, calqué sur celui de Home Assistant que l'éditeur attend (`connection.sendMessagePromise` / `subscribeMessage`) :
  → {"id": n, "type": "nspanel_haui/…", …}
  ← {"id": n, "type": "result", "success": true, "result": …}  ou  {"success": false, "error": {"code", "message"}}
  ← {"id": n, "type": "event", "event": …}   (abonnements)
  → {"id": m, "type": "unsubscribe_events", "subscription": n}
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from aiohttp import WSMsgType, web

from ..adapter import AppStoppedError
from ..config_build import build_config_dict
from .preview.live_panel import LivePanel
from .preview.virtual_panel import VirtualPanelHost

log = logging.getLogger("nspanel_studio.ws")

IDLE_STOP_SECONDS = 600  # un appareil virtuel garde un thread : on l'arrête après ce délai sans usage


class Connection:
    """Une connexion navigateur ; `send_*` est appelé depuis la boucle d'événements."""

    def __init__(self, ws: web.WebSocketResponse) -> None:
        self.ws = ws
        self.subscriptions: dict[int, Any] = {}

    def _send(self, payload: dict[str, Any]) -> None:
        if not self.ws.closed:
            asyncio.ensure_future(self.ws.send_json(payload))

    def send_result(self, msg_id: int, result: Any = None) -> None:
        self._send({"id": msg_id, "type": "result", "success": True, "result": result})

    def send_error(self, msg_id: int, code: str, message: str) -> None:
        self._send({"id": msg_id, "type": "result", "success": False, "error": {"code": code, "message": message}})

    def send_event(self, msg_id: int, event: Any) -> None:
        self._send({"id": msg_id, "type": "event", "event": event})


class _Hosts:
    """Les appareils virtuels : un par appareil, démarré à la première utilisation."""

    def __init__(self, studio: Any) -> None:
        self._s = studio
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._idle: dict[str, asyncio.TimerHandle] = {}
        self.viewers: dict[str, tuple[str, Any, Connection]] = {}

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        return self._s.client.loop

    async def async_get(self, device: str) -> Any:
        task = self._tasks.get(device)
        if task is None:
            task = self.loop.create_task(self._create(device))
            self._tasks[device] = task
        try:
            host = await asyncio.shield(task)
        except Exception:
            if self._tasks.get(device) is task:
                self._tasks.pop(device)
            raise
        self.touch(device)
        return host

    async def _create(self, device: str) -> VirtualPanelHost:
        if device not in self._s.storage.names():
            raise ValueError("Device was removed")
        cfg = build_config_dict(self._s.storage.data, device)
        running = self._s.manager.apps.get(device)
        device_info = await running.async_run_on_worker(lambda: dict(running.device.device_info)) if running is not None else {}
        host = VirtualPanelHost(self._s.client, device, cfg, ha_device_id=self._s.client.esphome_device_id(device), device_info=device_info)
        await host.async_start()
        return host

    def touch(self, device: str) -> None:
        handle = self._idle.pop(device, None)
        if handle is not None:
            handle.cancel()
        self._idle[device] = self.loop.call_later(IDLE_STOP_SECONDS, self._idle_check, device)

    def _idle_check(self, device: str) -> None:
        self._idle.pop(device, None)
        task = self._tasks.get(device)
        if task is None or not task.done() or task.exception() is not None:
            return
        host = task.result()
        if host.viewer_count or host.home.viewer_count:
            self.touch(device)
            return
        host = self._forget(device)
        if host is not None:
            self.loop.create_task(host.async_stop())

    def running(self) -> list[tuple[str, Any]]:
        return [(d, t.result()) for d, t in self._tasks.items() if t.done() and t.exception() is None]

    def _forget(self, device: str) -> Any | None:
        handle = self._idle.pop(device, None)
        if handle is not None:
            handle.cancel()
        task = self._tasks.pop(device, None)
        self.viewers = {vid: v for vid, v in self.viewers.items() if v[0] != device}
        if task is None or not task.done() or task.exception() is not None:
            return None
        return task.result()

    async def async_stop(self, device: str) -> None:
        host = self._forget(device)
        if host is not None:
            await host.async_stop()


class StudioWS:
    def __init__(self, studio: Any) -> None:
        self.s = studio
        self.hosts = _Hosts(studio)
        self.live: dict[str, tuple[LivePanel, Connection, int]] = {}

    # ---- après un enregistrement : les appareils virtuels suivent la nouvelle configuration
    async def reload_hosts(self) -> None:
        names = set(self.s.storage.names())
        for device, host in self.hosts.running():
            if device not in names:
                await self.hosts.async_stop(device)
                continue
            try:
                await host.async_reload(build_config_dict(self.s.storage.data, device))
            except Exception:  # noqa: BLE001
                log.exception("Aperçu de %s : rechargement impossible", device)
        for viewer, _conn, _mid in list(self.live.values()):
            try:
                await viewer.async_reload_buttons()
            except Exception:  # noqa: BLE001
                log.exception("Aperçu en direct : suivi de l'enregistrement impossible")

    # ---- transport
    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        conn = Connection(ws)
        tasks: set[asyncio.Task] = set()
        try:
            async for raw in ws:
                if raw.type != WSMsgType.TEXT:
                    continue
                try:
                    msg = raw.json()
                except ValueError:
                    continue
                task = asyncio.ensure_future(self.dispatch(conn, msg))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
        finally:
            for unsub in list(conn.subscriptions.values()):
                try:
                    unsub()
                except Exception:  # noqa: BLE001
                    log.exception("Désabonnement en erreur")
            conn.subscriptions.clear()
            for task in tasks:
                task.cancel()
        return ws

    async def dispatch(self, conn: Connection, msg: dict[str, Any]) -> None:
        msg_id = msg.get("id")
        kind = str(msg.get("type", ""))
        try:
            if kind == "unsubscribe_events":
                unsub = conn.subscriptions.pop(msg.get("subscription"), None)
                if unsub:
                    unsub()
                conn.send_result(msg_id)
                return
            handler = self.COMMANDS.get(kind)
            if handler is None:
                conn.send_error(msg_id, "unknown_command", f"Commande inconnue : {kind}")
                return
            await handler(self, conn, msg)
        except Exception as exc:  # noqa: BLE001
            log.exception("Commande %s en erreur", kind)
            conn.send_error(msg_id, "unknown_error", str(exc))

    # ---- aperçu virtuel
    def _check_device(self, conn: Connection, msg: dict[str, Any]) -> bool:
        if msg.get("device") not in self.s.storage.names():
            conn.send_error(msg["id"], "not_found", "Unknown hub or device")
            return False
        return True

    async def virtual_subscribe(self, conn: Connection, msg: dict[str, Any]) -> None:
        if not self._check_device(conn, msg):
            return
        msg_id, device = msg["id"], msg["device"]
        viewer_id = uuid.uuid4().hex
        loop = self.hosts.loop

        def sink(message: dict[str, Any]) -> None:
            loop.call_soon_threadsafe(conn.send_event, msg_id, message)

        closed = False

        def unsubscribe() -> None:
            nonlocal closed
            closed = True
            viewer = self.hosts.viewers.pop(viewer_id, None)
            if viewer is not None:
                viewer[1].detach(viewer_id)
                self.hosts.touch(device)

        conn.subscriptions[msg_id] = unsubscribe
        conn.send_result(msg_id)
        try:
            host = await self.hosts.async_get(device)
        except Exception:  # noqa: BLE001
            log.exception("Appareil virtuel « %s » : démarrage impossible", device)
            conn.send_event(msg_id, {"type": "error", "message": "start_failed"})
            return
        running = self.s.manager.apps.get(device)
        if running is not None:
            await host.async_follow_device(running)
            await host.async_follow_panel(running)
        if closed:
            return
        conn.send_event(msg_id, {"type": "started", "session_id": viewer_id, "portrait": host.app.device.is_portrait})
        self.hosts.viewers[viewer_id] = (device, host, conn)
        host.attach(viewer_id, sink)

    def _virtual_host(self, conn: Connection, msg: dict[str, Any]) -> Any | None:
        viewer = self.hosts.viewers.get(msg.get("session_id"))
        if viewer is None or viewer[2] is not conn:
            conn.send_error(msg["id"], "not_found", "Unknown live preview session")
            return None
        return viewer[1]

    async def virtual_event(self, conn: Connection, msg: dict[str, Any]) -> None:
        host = self._virtual_host(conn, msg)
        if host is None:
            return
        try:
            host.send_event(str(msg["name"]), str(msg.get("value", "")))
        except ValueError as exc:
            conn.send_error(msg["id"], "invalid_event", str(exc))
            return
        conn.send_result(msg["id"])

    async def virtual_home(self, conn: Connection, msg: dict[str, Any]) -> None:
        host = self._virtual_host(conn, msg)
        if host is not None:
            host.show_home()
            conn.send_result(msg["id"])

    async def virtual_open(self, conn: Connection, msg: dict[str, Any]) -> None:
        host = self._virtual_host(conn, msg)
        if host is None:
            return
        try:
            await host.async_show_panel(str(msg["key"]), idle=bool(msg.get("idle", False)))
        except ValueError as exc:
            conn.send_error(msg["id"], "invalid_panel", str(exc))
            return
        conn.send_result(msg["id"])

    async def virtual_idle(self, conn: Connection, msg: dict[str, Any]) -> None:
        host = self._virtual_host(conn, msg)
        if host is not None:
            host.show_idle()
            conn.send_result(msg["id"])

    async def virtual_reset(self, conn: Connection, msg: dict[str, Any]) -> None:
        host = self._virtual_host(conn, msg)
        if host is not None:
            host.reset_sandbox()
            conn.send_result(msg["id"])

    async def virtual_render(self, conn: Connection, msg: dict[str, Any]) -> None:
        if not self._check_device(conn, msg):
            return
        if ("panel" in msg) == ("key" in msg):
            conn.send_error(msg["id"], "invalid_format", "Pass either a panel or a key")
            return
        device = msg["device"]
        host = await self.hosts.async_get(device)
        running = self.s.manager.apps.get(device)
        try:
            if running is not None:
                await host.async_follow_device(running)
            panel = msg["panel"] if "panel" in msg else await host.async_configured_panel(msg["key"])
            result = await host.async_render(panel, msg.get("kwargs"))
        except ValueError as exc:
            conn.send_error(msg["id"], "invalid_panel", str(exc))
            return
        except AppStoppedError:
            conn.send_error(msg["id"], "app_stopped", "The device's preview stopped before the panel was drawn")
            return
        conn.send_result(msg["id"], result)

    # ---- aperçu en direct (l'appareil réel)
    async def live_subscribe(self, conn: Connection, msg: dict[str, Any]) -> None:
        device = msg.get("device")
        running = self.s.manager.apps.get(device)
        if running is None:
            conn.send_error(msg["id"], "not_found", "The device's hub app is not running")
            return
        msg_id = msg["id"]
        session_id = uuid.uuid4().hex
        loop = self.hosts.loop

        def sink(message: dict[str, Any]) -> None:
            loop.call_soon_threadsafe(conn.send_event, msg_id, message)

        viewer = LivePanel(self.s.client, running, sink)
        self.live[session_id] = (viewer, conn, msg_id)

        def unsubscribe() -> None:
            if self.live.pop(session_id, None) is not None:
                viewer.stop()

        conn.subscriptions[msg_id] = unsubscribe
        conn.send_result(msg_id)
        try:
            await viewer.async_start(session_id)
        except Exception:  # noqa: BLE001
            log.exception("Aperçu en direct de « %s » : démarrage impossible", device)
            sink({"type": "error", "message": "start_failed"})

    async def _live_answer(self, conn: Connection, msg: dict[str, Any], call: Any, what: str) -> None:
        try:
            await call
        except ValueError as exc:
            conn.send_error(msg["id"], f"invalid_{what}", str(exc))
            return
        except Exception:  # noqa: BLE001
            log.exception("Aperçu en direct, %s : échec (%s)", what, msg)
            conn.send_error(msg["id"], f"live_{what}_failed", f"L'action « {what} » a échoué ; voir le journal du module.")
            return
        conn.send_result(msg["id"])

    def _live_viewer(self, conn: Connection, msg: dict[str, Any]) -> LivePanel | None:
        entry = self.live.get(msg.get("session_id"))
        if entry is None or entry[1] is not conn:
            conn.send_error(msg["id"], "not_found", "Unknown live preview session")
            return None
        return entry[0]

    async def live_event(self, conn: Connection, msg: dict[str, Any]) -> None:
        viewer = self._live_viewer(conn, msg)
        if viewer is not None:
            await self._live_answer(conn, msg, viewer.async_event(str(msg["name"])[:64], str(msg.get("value", ""))[:64]), "event")

    async def live_slider(self, conn: Connection, msg: dict[str, Any]) -> None:
        viewer = self._live_viewer(conn, msg)
        if viewer is not None:
            value = int(msg["value"])
            if not 0 <= value <= 100:
                conn.send_error(msg["id"], "invalid_format", "Slider value out of range")
                return
            await self._live_answer(conn, msg, viewer.async_slider(int(msg["page_id"]), int(msg["component_id"]), value), "slider")

    async def live_action(self, conn: Connection, msg: dict[str, Any]) -> None:
        viewer = self._live_viewer(conn, msg)
        if viewer is not None:
            await self._live_answer(conn, msg, viewer.async_action(str(msg["action"])), "action")

    async def unsupported(self, conn: Connection, msg: dict[str, Any]) -> None:
        conn.send_error(msg["id"], "not_supported", "Les cartes de tableau de bord n'existent pas dans Studio NSPanel.")

    COMMANDS = {
        "nspanel_haui/virtual_panel/subscribe": virtual_subscribe,
        "nspanel_haui/virtual_panel/event": virtual_event,
        "nspanel_haui/virtual_panel/home": virtual_home,
        "nspanel_haui/virtual_panel/open": virtual_open,
        "nspanel_haui/virtual_panel/idle": virtual_idle,
        "nspanel_haui/virtual_panel/reset_sandbox": virtual_reset,
        "nspanel_haui/virtual_panel/render": virtual_render,
        "nspanel_haui/live_panel/subscribe": live_subscribe,
        "nspanel_haui/live_panel/event": live_event,
        "nspanel_haui/live_panel/slider": live_slider,
        "nspanel_haui/live_panel/action": live_action,
        "nspanel_haui/card/devices": unsupported,
        "nspanel_haui/card/live": unsupported,
        "nspanel_haui/card/home": unsupported,
    }

    async def stop(self) -> None:
        for viewer, _c, _m in list(self.live.values()):
            viewer.stop()
        self.live.clear()
        for device, _host in self.hosts.running():
            await self.hosts.async_stop(device)
