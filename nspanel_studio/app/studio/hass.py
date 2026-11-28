"""Client Home Assistant de Studio NSPanel (WebSocket + REST), qui imite la petite partie de l'objet `hass` dont l'adaptateur du
cœur NSPanel HAUI a besoin : états, événements, services, modèles, registres et configuration.

Règle d'or (comme dans le Centre de notifications) : la boucle de lecture ne doit jamais attendre un résultat ; les
événements sont distribués par `call_soon`, et les commandes sont de simples futures.
"""
from __future__ import annotations

import asyncio
import datetime
import logging
import os
import uuid
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from aiohttp import ClientSession, ClientTimeout, WSMsgType

log = logging.getLogger("nspanel_studio.hass")

TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
WS_URL = os.environ.get("HA_WS_URL", "ws://supervisor/core/websocket")
REST_URL = os.environ.get("HA_REST_URL", "http://supervisor/core/api")


class HAError(Exception):
    pass


class State:
    """Un état Home Assistant (même interface que `homeassistant.core.State`, pour ce que le cœur lit)."""

    def __init__(self, raw: dict[str, Any]) -> None:
        self.entity_id: str = raw["entity_id"]
        self.state: str = raw.get("state", "unknown")
        self.attributes: dict[str, Any] = dict(raw.get("attributes") or {})
        self.last_updated = _parse_time(raw.get("last_updated") or raw.get("last_changed"))


def _parse_time(value: Any) -> datetime.datetime | None:
    if not value:
        return None
    try:
        return datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


class _States:
    def __init__(self) -> None:
        self._data: dict[str, State] = {}

    def get(self, entity_id: str) -> State | None:
        return self._data.get(entity_id)

    def all(self) -> list[State]:
        return list(self._data.values())

    def async_entity_ids(self, domain: str | None = None) -> list[str]:
        return [e for e in self._data if domain is None or e.startswith(domain + ".")]


class _Services:
    def __init__(self, client: HassClient) -> None:
        self._c = client

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        target: dict[str, Any] | None = None,
        blocking: bool = True,
        return_response: bool = False,
    ) -> Any:
        payload: dict[str, Any] = {"domain": domain, "service": service, "service_data": service_data or {}}
        if target:
            payload["target"] = target
        if return_response:
            payload["return_response"] = True
        result = await self._c.call("call_service", timeout=30, **payload)
        if return_response:
            return (result or {}).get("response")
        return None


class _Bus:
    def __init__(self, client: HassClient) -> None:
        self._c = client

    def async_listen(self, event_type: str, cb: Callable[[Any], None]) -> Callable[[], None]:
        return self._c.listen(event_type, cb)

    def async_fire(self, event_type: str, data: dict[str, Any] | None = None) -> None:
        self._c.spawn(self._c.call("fire_event", event_type=event_type, event_data=data or {}))


class HassClient:
    """Connexion unique et permanente à Home Assistant, avec reconnexion automatique."""

    def __init__(self, session: ClientSession, loop: asyncio.AbstractEventLoop) -> None:
        self.session = session
        self.loop = loop
        self.states = _States()
        self.services = _Services(self)
        self.bus = _Bus(self)
        self.config = SimpleNamespace(time_zone="UTC", units=SimpleNamespace(temperature_unit="°C"), location_name="")
        self.entity_registry: list[dict[str, Any]] = []
        self.device_registry: list[dict[str, Any]] = []
        self.service_registry: dict[str, dict[str, Any]] = {}
        self.area_registry: list[dict[str, Any]] = []
        self.connected = False
        self._ws = None
        self._id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._tasks: set[asyncio.Task] = set()
        self._listeners: dict[str, dict[str, Callable[[Any], None]]] = {}
        self._subscribed: set[str] = set()
        self._on_connect: list[Callable[[], Any]] = []
        self._refresh_handle: asyncio.TimerHandle | None = None

    # ---- cycle de vie
    def on_connect(self, coro_fn: Callable[[], Any]) -> None:
        """Enregistre une coroutine lancée après chaque (re)connexion."""
        self._on_connect.append(coro_fn)

    def spawn(self, coro: Any) -> asyncio.Task:
        task = self.loop.create_task(self._guard(coro))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    @staticmethod
    async def _guard(coro: Any) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            log.warning("Tâche en erreur : %s", err)

    async def run(self) -> None:
        while True:
            try:
                await self._connect()
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                log.warning("Connexion à Home Assistant perdue : %s", err)
            self.connected = False
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(HAError("connexion perdue"))
            self._pending.clear()
            self._subscribed.clear()
            await asyncio.sleep(5)

    async def _connect(self) -> None:
        async with self.session.ws_connect(WS_URL, max_msg_size=0, heartbeat=30) as ws:
            self._ws = ws
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": TOKEN})
            if (await ws.receive_json()).get("type") != "auth_ok":
                raise HAError("authentification refusée")
            reader = self.loop.create_task(self._read(ws))
            try:
                await self._bootstrap()
                self.connected = True
                log.info("Connecté à Home Assistant (%d entités)", len(self.states._data))
                for fn in list(self._on_connect):
                    self.spawn(fn())
                await reader
            finally:
                reader.cancel()
                self._ws = None

    async def _bootstrap(self) -> None:
        cfg = await self.call("get_config")
        self.config.time_zone = cfg.get("time_zone", "UTC")
        self.config.location_name = cfg.get("location_name", "")
        self.config.units.temperature_unit = (cfg.get("unit_system") or {}).get("temperature", "°C")
        self.states._data = {s["entity_id"]: State(s) for s in await self.call("get_states")}
        await self._subscribe("state_changed")
        # services ESPHome, appareils et entités changent quand un panneau se (re)connecte : on relit les registres
        for event_type in ("service_registered", "service_removed", "device_registry_updated", "entity_registry_updated"):
            await self._subscribe(event_type)
        for event_type in list(self._listeners):
            await self._subscribe(event_type)
        await self.refresh_registries()

    async def refresh_registries(self) -> None:
        for key, cmd in (("entity_registry", "config/entity_registry/list"), ("device_registry", "config/device_registry/list"), ("area_registry", "config/area_registry/list")):
            try:
                setattr(self, key, (await self.call(cmd)) or [])
            except HAError as err:
                log.debug("%s indisponible : %s", cmd, err)
        try:
            self.service_registry = await self.call("get_services")
        except HAError:
            pass

    async def _subscribe(self, event_type: str) -> None:
        if event_type in self._subscribed:
            return
        self._subscribed.add(event_type)
        await self.call("subscribe_events", event_type=event_type)

    # ---- lecture (jamais d'attente ici)
    async def _read(self, ws) -> None:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            d = msg.json()
            if d.get("type") == "result":
                fut = self._pending.pop(d["id"], None)
                if fut and not fut.done():
                    if d.get("success"):
                        fut.set_result(d.get("result"))
                    else:
                        fut.set_exception(HAError((d.get("error") or {}).get("message", "erreur")))
            elif d.get("type") == "event":
                self._dispatch(d["event"])

    def _dispatch(self, event: dict[str, Any]) -> None:
        etype = event.get("event_type", "")
        data = event.get("data") or {}
        if etype == "state_changed":
            old = State(data["old_state"]) if data.get("old_state") else None
            new = State(data["new_state"]) if data.get("new_state") else None
            if new:
                self.states._data[new.entity_id] = new
            else:
                self.states._data.pop(data.get("entity_id", ""), None)
            data = {"entity_id": data.get("entity_id"), "old_state": old, "new_state": new}
        if etype in ("service_registered", "service_removed", "device_registry_updated", "entity_registry_updated"):
            self._schedule_refresh()
            return
        ev = SimpleNamespace(event_type=etype, data=data)
        for cb in list(self._listeners.get(etype, {}).values()):
            try:
                cb(ev)
            except Exception:  # noqa: BLE001
                log.exception("Erreur dans un écouteur d'événement %s", etype)

    def _schedule_refresh(self) -> None:
        """Relit les registres 2 s après le dernier changement (rafale d'événements à la connexion d'un panneau)."""
        if self._refresh_handle is not None:
            self._refresh_handle.cancel()
        self._refresh_handle = self.loop.call_later(2, lambda: self.spawn(self.refresh_registries()))

    # ---- commandes
    async def call(self, type_: str, timeout: float = 30, **payload: Any) -> Any:
        if self._ws is None:
            raise HAError("non connecté")
        self._id += 1
        mid = self._id
        fut: asyncio.Future = self.loop.create_future()
        self._pending[mid] = fut
        await self._ws.send_json({"id": mid, "type": type_, **payload})
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError as err:
            self._pending.pop(mid, None)
            raise HAError(f"{type_} : délai dépassé") from err

    # ---- écouteurs, minuteries (équivalents des aides de Home Assistant)
    def listen(self, event_type: str, cb: Callable[[Any], None]) -> Callable[[], None]:
        key = uuid.uuid4().hex
        self._listeners.setdefault(event_type, {})[key] = cb
        if self.connected:
            self.spawn(self._subscribe(event_type))

        def remove() -> None:
            self._listeners.get(event_type, {}).pop(key, None)

        return remove

    def track_state(self, entity_id: str, cb: Callable[[Any], None]) -> Callable[[], None]:
        def _filtered(ev: Any) -> None:
            if ev.data.get("entity_id") == entity_id:
                cb(ev)

        return self.listen("state_changed", _filtered)

    def call_later(self, delay: float, cb: Callable[[Any], None]) -> Callable[[], None]:
        handle = self.loop.call_later(delay, lambda: cb(self.now()))
        return handle.cancel

    def track_interval(self, cb: Callable[[Any], None], interval: datetime.timedelta) -> Callable[[], None]:
        state = {"handle": None, "stopped": False}

        def _tick() -> None:
            if state["stopped"]:
                return
            state["handle"] = self.loop.call_later(interval.total_seconds(), _tick)
            cb(self.now())

        state["handle"] = self.loop.call_later(interval.total_seconds(), _tick)

        def cancel() -> None:
            state["stopped"] = True
            if state["handle"]:
                state["handle"].cancel()

        return cancel

    def now(self) -> datetime.datetime:
        from zoneinfo import ZoneInfo

        try:
            return datetime.datetime.now(ZoneInfo(self.config.time_zone))
        except Exception:  # noqa: BLE001
            return datetime.datetime.now().astimezone()

    # ---- modèles et aides
    async def async_render_template(self, template: str) -> str:
        async with self.session.post(
            f"{REST_URL}/template",
            json={"template": template},
            headers={"Authorization": f"Bearer {TOKEN}"},
            timeout=ClientTimeout(total=10),
        ) as r:
            r.raise_for_status()
            return await r.text()

    def esphome_device_id(self, node_name: str) -> str | None:
        """Identifiant (registre des appareils) de l'appareil ESPHome nommé `node_name` (comparaison souple `_`/`-`)."""
        wanted = _norm(node_name)
        if not wanted:
            return None
        for dev in self.device_registry:
            if any(i and i[0] == "esphome" for i in dev.get("identifiers") or []) or "esphome" in str(dev.get("config_entries_subentries", "")):
                names = (dev.get("name_by_user"), dev.get("name"))
                if any(_norm(n or "") == wanted for n in names):
                    return dev["id"]
        for dev in self.device_registry:
            if any(_norm(n or "") == wanted for n in (dev.get("name_by_user"), dev.get("name"))):
                return dev["id"]
        return None

    def esphome_entity_id(self, device_id: str | None, original_name: str, domain: str = "sensor") -> str | None:
        """Entité ESPHome d'un appareil retrouvée par son nom d'origine (ex. « IP », « SSID », « RSSI »)."""
        if not device_id:
            return None
        wanted = original_name.casefold()
        found = [
            e["entity_id"] for e in self.entity_registry
            if e.get("platform") == "esphome" and e.get("device_id") == device_id and str(e.get("entity_id", "")).startswith(domain + ".")
            and (e.get("original_name") or "").casefold() == wanted and not e.get("disabled_by")
        ]
        return found[0] if len(found) == 1 else None

    def panel_entities(self, node_name: str) -> dict[str, Any]:
        """Ce que l'éditeur lit dans les entités du panneau : Wi-Fi, capteur de température, luminosités."""
        device_id = self.esphome_device_id(node_name)

        def value(name: str) -> str | None:
            eid = self.esphome_entity_id(device_id, name)
            st = self.states.get(eid) if eid else None
            return None if st is None or st.state in ("unknown", "unavailable", "") else st.state

        try:
            rssi = float(value("RSSI")) if value("RSSI") is not None else None
        except ValueError:
            rssi = None
        return {
            "ip": value("IP") or "", "ssid": value("SSID") or "", "rssi": rssi,
            "temperature_entity_id": self.esphome_entity_id(device_id, "Temperature"),
            "brightness_entity_id": self.esphome_entity_id(device_id, "Brightness Full", "number"),
            "brightness_dim_entity_id": self.esphome_entity_id(device_id, "Brightness Dimmed", "number"),
        }

    def esphome_service(self, node_name: str, action: str) -> str | None:
        """Nom du service HA `esphome.<noeud>_<action>` (le noeud est cherché parmi les services existants)."""
        services = (self.service_registry.get("esphome") or {}) if isinstance(self.service_registry, dict) else {}
        wanted = _slug(node_name)
        direct = f"{wanted}_{action}"
        if direct in services:
            return direct
        for name in services:
            if name.endswith("_" + action) and _slug(name[: -len(action) - 1]) == wanted:
                return name
        return None

    def esphome_nodes(self) -> list[str]:
        """Noms des noeuds ESPHome (déduits des services `esphome.<noeud>_send_commands`)."""
        services = (self.service_registry.get("esphome") or {}) if isinstance(self.service_registry, dict) else {}
        return sorted(n[: -len("_send_commands")] for n in services if n.endswith("_send_commands"))


def _norm(name: str) -> str:
    return name.lower().strip().replace("_", " ").replace("-", " ")


def _slug(name: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")
