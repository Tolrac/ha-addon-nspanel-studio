"""HA adapter layer.

Bridges Home Assistant's async API to the synchronous interface used by haui/ core components.
"""

from __future__ import annotations

import asyncio
import datetime
import logging
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

from haui.mapping.const import ESPAction

_LOGGER = logging.getLogger(__name__)


def _run_on_loop(loop: asyncio.AbstractEventLoop, coro: Any, timeout: float = 10) -> Any:
    """Run *coro* on the HA loop from a worker thread and block for its result."""
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=timeout)


# HA target keys required for entity service calls.
_TARGET_KEYS = frozenset({"entity_id", "device_id", "area_id", "floor_id", "label_id"})


class ItemProxy:
    """Wraps a HA state entry to provide a simple synchronous entity interface."""

    def __init__(
        self,
        hass: Any,
        loop: asyncio.AbstractEventLoop,
        entity_id: str,
        proxy: Any,
    ) -> None:
        self._hass = hass
        self._loop = loop
        self.entity_id = entity_id
        self._proxy = proxy

    @property
    def state(self) -> Any:
        s = self._hass.states.get(self.entity_id)
        return s.state if s else None

    @property
    def last_updated(self) -> Any:
        """Wall-clock timestamp of when the HA state last changed, if known.

        Used by the stale-data indicator: an entity whose value has not been
        updated for longer than the configured threshold can be shown as
        stale on the display instead of silently pretending it is fresh.
        """
        s = self._hass.states.get(self.entity_id)
        return getattr(s, "last_updated", None)

    @property
    def attributes(self) -> dict[str, Any]:
        s = self._hass.states.get(self.entity_id)
        return dict(s.attributes) if s else {}

    def get_state(self) -> Any:
        return self.state

    def call_service(self, service: str, **kwargs: Any) -> None:
        domain = self.entity_id.split(".")[0]

        async def _call() -> None:
            try:
                await self._hass.services.async_call(
                    domain,
                    service,
                    service_data=kwargs or {},
                    target={"entity_id": self.entity_id},
                    blocking=True,
                )
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning(
                    "ItemProxy.call_service %s.%s for %s failed: %s",
                    domain,
                    service,
                    self.entity_id,
                    exc,
                )

        asyncio.run_coroutine_threadsafe(_call(), self._loop)

    def turn_on(self, **kwargs: Any) -> None:
        self.call_service("turn_on", **kwargs)

    def turn_off(self, **kwargs: Any) -> None:
        self.call_service("turn_off", **kwargs)

    # Domains whose value is changed via a ``set_value`` service.
    _SET_VALUE_DOMAINS = frozenset({"number", "input_number"})

    def set_state(self, state: Any = None, **kwargs: Any) -> None:
        """Set the entity's value through its domain's ``set_value`` service.

        Writing to the state machine instead would only change what HA shows
        (and drop the entity's attributes) without changing the real value.

        Raises:
            ValueError: If the entity's domain has no ``set_value`` service.
        """
        if state is None:
            return
        domain = self.entity_id.split(".")[0]
        if domain not in self._SET_VALUE_DOMAINS:
            raise ValueError(f"set_state is not supported for {self.entity_id}")
        self.call_service("set_value", value=state)

    def listen_state(
        self, cb: Callable[..., None], attribute: str | None = None, **kwargs: Any
    ) -> str:
        return self._proxy.listen_state(cb, self.entity_id, attribute=attribute, **kwargs)


class ESPHomeProxy:
    """Pont vers un appareil ESPHome par les services Home Assistant `esphome.<noeud>_<action>`.

    L'amont utilise le client natif d'ESPHome (impossible hors du cœur de HA). Les commandes passent ici par la commande
    WebSocket `call_service`, une à une et dans l'ordre (le firmware accepte des lots : `send_commands` avec une liste).
    Les événements de l'appareil arrivent par le bus d'événements de HA (`esphome.nspanel_event`).
    """

    def __init__(
        self,
        hass: Any,
        loop: asyncio.AbstractEventLoop,
        device_name: str = "",
        device_id: str | None = None,
        *,
        dispatch: Callable[..., None],
    ) -> None:
        self._hass = hass
        self._loop = loop
        self._dispatch = dispatch  # met un rappel dans la file du thread de travail de l'application
        self._device_name = device_name
        self._device_id: str | None = device_id
        self._event_listeners: list[Callable[..., None]] = []

    def _resolve_device_id(self) -> str | None:
        if self._device_id is None:
            self._device_id = self._hass.esphome_device_id(self._device_name)
        return self._device_id

    def listen_event(
        self,
        cb: Callable[..., None],
        event_type: str,
        topic: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Écoute les événements de l'appareil sur le bus de HA (type `esphome.nspanel_event`, nom dans `data.name`)."""

        def _event_cb(event: Any) -> None:
            data = event.data or {}
            # Chaque application ne reçoit que les événements de son appareil.
            device_id = self._resolve_device_id()
            if device_id is None or data.get("device_id") != device_id:
                return
            wrapped_data = {"name": data.get("name", ""), "value": data.get("value", "")}
            self._dispatch(cb, event.event_type, wrapped_data, {})

        async def _subscribe() -> None:
            self._event_listeners.append(self._hass.bus.async_listen(event_type, _event_cb))

        _run_on_loop(self._loop, _subscribe())

    def cancel_listen_events(self) -> None:
        for remove in self._event_listeners:
            self._loop.call_soon_threadsafe(remove)
        self._event_listeners.clear()

    _PARAMETERLESS_ACTIONS: set[str] = {
        "hub_heartbeat",
        "hub_connection_initialized",
        "hub_connection_closed",
        "req_device_state",
    }

    @staticmethod
    def _find_service(services: dict[int, Any], name: str) -> Any | None:  # compatibilité avec l'amont
        return None

    def _build_service_data(self, name: str, value: Any) -> dict[str, Any]:
        """Données du service selon l'action (mêmes noms de variables que `api.yaml` du firmware)."""
        if isinstance(value, dict):
            return dict(value)
        if name in self._PARAMETERLESS_ACTIONS:
            return {}
        service_data: dict[str, Any] = {}
        if name == ESPAction.SEND_COMMAND:
            service_data["cmd"] = value
        elif name == ESPAction.SEND_COMMANDS:
            service_data["commands"] = value if isinstance(value, list) else [value]
        elif name == ESPAction.GOTO_PAGE:
            service_data["page"] = value
        elif name == ESPAction.SET_BRIGHTNESS:
            service_data["intensity"] = int(value) if value else 0
        elif name in ("req_val", "req_txt"):
            service_data["name"] = value
        elif name == ESPAction.UPLOAD_TFT_URL:
            service_data["url"] = value
        elif name == ESPAction.PLAY_RTTTL:
            service_data["song_str"] = value
        elif name == ESPAction.PLAY_SOUND:
            service_data["name"] = value
        elif name == ESPAction.RESET_LAST_INTERACTION:
            service_data["offset"] = int(value) if value else 0
        else:
            service_data["value"] = value
        return service_data

    def publish(self, name: str, value: str | dict[str, Any] | list[Any] = "") -> bool:
        """Exécute une action sur l'appareil et attend la fin (ordre garanti entre les lots d'un même rendu)."""
        try:
            return _run_on_loop(self._loop, self._call_service(name, value))
        except TimeoutError:
            _LOGGER.warning("ESPHome publish('%s') : délai de 10 s dépassé", name)
            return False
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("publish('%s') en erreur : %s", name, exc)
            return False

    async def _call_service(self, name: str, value: Any) -> bool:
        try:
            service = self._hass.esphome_service(self._device_name, name)
            if service is None:
                _LOGGER.warning(
                    "ESPHome publish('%s') : service esphome.%s_%s introuvable (appareil hors ligne ou non reconnu)",
                    name, self._device_name, name,
                )
                return False
            await self._hass.services.async_call("esphome", service, service_data=self._build_service_data(name, value))
            return True
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error("ESPHome publish('%s') en erreur : %s", name, exc)
            return False

    def publish_detached(self, name: str, value: Any = "") -> None:
        """Exécute une action sans attendre (battement hub → appareil : jamais derrière le thread de travail)."""
        future = asyncio.run_coroutine_threadsafe(self._call_service(name, value), self._loop)
        future.add_done_callback(self._log_detached_publish)

    @staticmethod
    def _log_detached_publish(future: Any) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None:
            _LOGGER.error("ESPHome publish détaché en erreur : %s", exc)


class AppStoppedError(RuntimeError):
    """An app was asked to do something after it stopped.

    A stopped app has shut its worker down (config entry unload, Home Assistant
    stopping), so nothing more runs on it: a caller awaiting a result fails with
    this instead of the executor's "cannot schedule new futures after shutdown".
    """

    def __init__(self, name: str) -> None:
        super().__init__(f"{name}: the app has stopped")


class HAAdapter:
    """Adapter that bridges HA's async API to the synchronous interface expected by haui/ core.

    NSPanelHAUI inherits from this to provide the full API surface to all haui sub-components
    via self.app. All HA calls are bridged from synchronous executor threads back to the
    asyncio event loop via asyncio.run_coroutine_threadsafe.
    """

    def __init__(self, hass: Any, name: str) -> None:
        self.hass = hass
        self.name = name
        self._loop: asyncio.AbstractEventLoop = hass.loop
        self._state_handles: dict[str, Callable[[], None]] = {}
        self._timer_handles: dict[str, Callable[[], None]] = {}
        self._timer_meta: dict[
            str, dict[str, Any]
        ] = {}  # handle_id -> {callback_name, type, interval}
        # Guards _timer_handles/_timer_meta: the loop starts intervals and the
        # worker fires and cancels timers.
        self._timer_lock = threading.Lock()
        self._status_logs: list[str] = []  # last 100 lines for status view
        # Entities warned about as missing; one leaves when it exists again.
        self._missing_entities: set[str] = set()
        self._plugin_proxies: dict[str, Any] = {}  # plugin_name -> proxy instance
        # Every call from Home Assistant into this app (device events, state
        # changes, timers, reloads, services) runs on this one thread, in order
        # and never two at once. On HA's shared executor they ran concurrently:
        # a late render could overwrite the next page and touches raced.
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"nspanel_haui_{name}")
        self._worker_stopped = False
        # Blocking I/O (HTTP, disk) never runs on the worker: it runs display
        # output in order, and a stalled worker once starved the hub→device
        # heartbeat long enough for the device to disconnect and wake the
        # screen. Callers hand such work over with run_off_worker() /
        # submit_off_worker(); the pool is deliberately small, because these
        # are occasional requests, not a job queue.
        self._io = ThreadPoolExecutor(max_workers=2, thread_name_prefix=f"nspanel_haui_{name}_io")

    # logging

    def log(self, msg: str, **kwargs: Any) -> None:
        level_name = kwargs.get("level", "INFO").upper()
        level = getattr(logging, level_name, logging.INFO)
        # Per-device threshold: only emit messages at or above the device's
        # configured log_level.  Before the device config exists (startup,
        # teardown) the INFO threshold applies so lifecycle messages are safe.
        threshold = logging.INFO
        device = getattr(self, "device", None)
        if device is not None:
            threshold_name = str(device.get("log_level", "INFO") or "INFO").upper()
            threshold = getattr(logging, threshold_name, logging.INFO)
        if level < threshold:
            return
        exc_info = kwargs.get("exc_info")
        _LOGGER.log(level, msg, exc_info=exc_info)
        # Capture last 100 log lines for the status view. The editor sorts the
        # lines of every device and shows their age, so each one carries a
        # complete timestamp and the level's full name.
        ts = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        self._status_logs.append(f"[{ts}] {level_name} {msg}")
        if len(self._status_logs) > 100:
            self._status_logs = self._status_logs[-100:]

    # events

    def fire_event(self, event_type: str, data: dict[str, Any] | None = None) -> None:
        """Fire an event on the HA event bus (fire-and-forget, from the worker).

        Runs ``hass.bus.async_fire`` on the asyncio loop without waiting, so
        haui/ core code can publish structured events (page changes, touched
        items, notifications) for automations while staying synchronous.

        Args:
            event_type: Event type, e.g. "nspanel_haui.page_changed".
            data: Event payload dict.
        """

        async def _fire() -> None:
            self.hass.bus.async_fire(event_type, data or {})

        # Fire-and-forget: never block the worker on the event loop.
        asyncio.run_coroutine_threadsafe(_fire(), self._loop)

    def get_status_logs(self) -> list[str]:
        """Return a copy of the captured status log lines."""
        return list(self._status_logs)

    # worker

    def dispatch(self, fn: Callable[..., Any], *args: Any) -> None:
        """Queue ``fn(*args)`` on this app's worker. Call from the event loop.

        Fire-and-forget: an exception is logged at error level. Once the app
        has stopped, callbacks are dropped.
        """
        if self._worker_stopped:
            return
        try:
            future = self._loop.run_in_executor(self._worker, fn, *args)
        except RuntimeError:
            # The worker shut down between the check above and here (app stopping).
            return
        future.add_done_callback(partial(self._log_worker_error, fn))

    @property
    def stopped(self) -> bool:
        """Whether the app has stopped for good: its worker runs nothing more."""
        return self._worker_stopped

    async def async_run_on_worker(self, fn: Callable[..., Any], *args: Any) -> Any:
        """Run ``fn(*args)`` on this app's worker and return its result.

        Raises:
            AppStoppedError: When the app has stopped. A caller awaiting a
                result cannot have it dropped as ``dispatch`` drops a queued
                callback, so it gets an error of its own instead of the
                executor's "cannot schedule new futures after shutdown".
        """
        if self._worker_stopped:
            raise AppStoppedError(self.name)
        try:
            future = self._loop.run_in_executor(self._worker, fn, *args)
        except RuntimeError as exc:
            # The worker shut down between the check above and here (app stopping).
            raise AppStoppedError(self.name) from exc
        return await future

    def run_off_worker(self, fn: Callable[..., Any], *args: Any, timeout: float = 60.0) -> Any:
        """Run blocking work (HTTP, disk) off the worker and return its result.

        The worker runs the display pipeline in order, so one slow request
        there stalls every command queued behind it — and, before the
        heartbeat was moved to the event loop, it disconnected the device.
        Any call that may block on the network or the filesystem belongs
        here.

        The caller (normally the worker) waits for the result, which keeps
        app state single-threaded: the callable runs on the I/O pool and
        must not call back into the app while it waits, or the two threads
        wait on each other.

        Args:
            fn: Blocking callable (no app access).
            args: Arguments for ``fn``.
            timeout: Seconds to wait before giving up.  The thread is not
                killed (Python cannot), so keep it above the callable's own
                socket/IO timeout.

        Raises:
            TimeoutError: When ``fn`` did not finish within ``timeout``.
        """
        future = self._io.submit(fn, *args)
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            self.log(
                f"Off-worker task {getattr(fn, '__name__', fn)} timed out after {timeout}s",
                level="WARNING",
            )
            raise

    def submit_off_worker(
        self,
        fn: Callable[..., Any],
        *args: Any,
        on_done: Callable[[Any, BaseException | None], None] | None = None,
    ) -> None:
        """Run blocking work off the worker without waiting for it.

        ``on_done(result, error)`` is dispatched onto the app's worker, so
        the result is applied in order with everything else the app does —
        this is how a caller keeps blocking I/O off the worker *and* keeps
        state single-threaded.
        """
        future = self._io.submit(fn, *args)
        if on_done is None:
            future.add_done_callback(partial(self._log_off_worker_error, fn))
            return

        def _deliver(f: Any) -> None:
            if f.cancelled():
                return
            error = f.exception()
            self.dispatch(on_done, None if error is not None else f.result(), error)

        future.add_done_callback(_deliver)

    @staticmethod
    def _log_off_worker_error(fn: Callable[..., Any], future: asyncio.Future[Any]) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None:
            _LOGGER.error(
                "Error in off-worker task %s", getattr(fn, "__qualname__", fn), exc_info=exc
            )

    @staticmethod
    def _log_worker_error(fn: Callable[..., Any], future: asyncio.Future[Any]) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None:
            _LOGGER.error("Error in %s", getattr(fn, "__qualname__", fn), exc_info=exc)

    def stop(self) -> None:
        """Centralized cleanup: cancel all remaining listeners and timers.

        Called during config entry reload/unload as a belt-and-suspenders
        measure after individual controllers have had their stop_part()
        called.  Logs a warning for any handles still present, which
        indicates a controller is missing cleanup in its stop_part.
        """
        # Cancel any remaining state listeners
        if self._state_handles:
            self.log(
                f"Cleaning up {len(self._state_handles)} orphaned state listener(s)",
                level="DEBUG",
            )
            for remove in list(self._state_handles.values()):
                self._loop.call_soon_threadsafe(remove)
            self._state_handles.clear()

        # Cancel any remaining timers
        with self._timer_lock:
            removes = list(self._timer_handles.values())
            self._timer_handles.clear()
            self._timer_meta.clear()
        if removes:
            self.log(f"Cleaning up {len(removes)} orphaned timer(s)", level="DEBUG")
            for remove in removes:
                self._loop.call_soon_threadsafe(remove)

        # Cancel ESPHome event bus listeners on any cached proxies
        for _plugin_name, proxy in list(self._plugin_proxies.items()):
            if hasattr(proxy, "cancel_listen_events"):
                proxy.cancel_listen_events()
        self._plugin_proxies.clear()

        # Drop callbacks still queued; the one running now (normally this stop) finishes.
        self._worker_stopped = True
        self._worker.shutdown(wait=False, cancel_futures=True)
        # Off-worker I/O: queued requests are dropped. A request already in
        # flight finishes on its own thread; nobody applies its result (the
        # worker is gone), which is what stopping means.
        self._io.shutdown(wait=False, cancel_futures=True)

    # entities

    def item_exists(self, entity_id: str) -> bool:
        exists = self.hass.states.get(entity_id) is not None
        if exists:
            # Back again: a later disappearance is news and gets its warning.
            self._missing_entities.discard(entity_id)
        return exists

    def warn_missing_entity(self, entity_id: str, purpose: str) -> None:
        """Warn that a configured entity does not exist, once until it exists again.

        Pages read their entities on every render, so a missing one wrote the
        same warning each time and filled the status log (and Home Assistant's)
        with it, pushing every other message out.

        Args:
            entity_id: The entity that does not exist.
            purpose: What the caller wanted from it, e.g. ``"state"``.
        """
        if entity_id in self._missing_entities:
            return
        self._missing_entities.add(entity_id)
        self.log(f"Entity '{entity_id}' not available for {purpose}", level="WARNING")

    def get_item(self, entity_id: str) -> ItemProxy:
        return ItemProxy(self.hass, self._loop, entity_id, proxy=self)

    def find_entity_id(self, domain: str, original_name: str) -> str | None:
        """Resolve an enabled ESPHome entity on this app's linked device.

        Home Assistant assigns entity IDs from its current device/area naming,
        so resolve by the original name authored in the ESPHome YAML rather
        than constructing an ID from the hub's device slug. Registry access and
        iteration stay on HA's event loop; haui/ calls this synchronously from
        the app worker thread.

        Args:
            domain: Entity domain (e.g. ``"number"``).
            original_name: The name the ESPHome YAML authored (e.g. ``"Display Model"``).

        Returns:
            Entity id, or None when no unique candidate resolves.
        """

        wanted = (original_name or "").casefold()
        candidates = [
            e for e in self.hass.entity_registry
            if e.get("entity_id", "").split(".")[0] == domain
            and e.get("platform") == "esphome"
            and (e.get("original_name") or "").casefold() == wanted
            and not e.get("disabled_by")
        ]
        linked_device_id = getattr(self, "_ha_device_id", None) or self.hass.esphome_device_id(getattr(self, "_runtime_device_name", ""))
        if linked_device_id is not None:
            candidates = [e for e in candidates if e.get("device_id") == linked_device_id]
        if len(candidates) != 1:
            return None
        return candidates[0]["entity_id"]

    def get_temperature_unit(self) -> str:
        """Return HA's temperature unit ("°C" or "°F").

        Climate entity temperatures are converted to this unit; entities
        don't carry it as an attribute.
        """
        return str(self.hass.config.units.temperature_unit)

    def get_timezone(self) -> str:
        """Return HA's IANA timezone identifier (e.g. "Europe/Berlin")."""
        return str(self.hass.config.time_zone)

    # services

    @staticmethod
    def _split_service_call(
        service: str, kwargs: dict[str, Any]
    ) -> tuple[str, str, Any, dict[str, Any] | None]:
        """Parse a ``call_service`` request into ``(domain, service, data, target)``.

        Raises:
            ValueError: If ``service`` is not ``domain.service`` (or ``domain/service``).
        """
        if not isinstance(service, str) or "." not in service.replace("/", "."):
            raise ValueError(f"Invalid service: {service!r}")
        domain, svc = service.replace("/", ".").split(".", 1)
        target = kwargs.pop("target", None)
        if "service_data" in kwargs:
            service_data = kwargs.pop("service_data")
        else:
            service_data = kwargs

        # If target wasn't provided but service_data contains HA targeting keys,
        # promote them so HA's async_call validation passes.
        if target is None and isinstance(service_data, dict):
            target_keys = _TARGET_KEYS & set(service_data)
            if target_keys:
                target = {k: service_data.pop(k) for k in target_keys}

        # If service_data contains a nested "target" dict (e.g.
        # {"target": {"entity_id": "..."}}), promote it to the top-level
        # target parameter.
        if target is None and isinstance(service_data, dict):
            nested_target = service_data.get("target")
            if isinstance(nested_target, dict) and _TARGET_KEYS & set(nested_target):
                target = nested_target
                del service_data["target"]

        # A call without a target goes through as well: services like
        # script.<name> or notify.<name> take none, and HA reports the error for
        # an entity service that needs one.
        return domain, svc, service_data, target

    def call_service(
        self,
        service: str,
        return_response: bool = False,
        raise_on_error: bool = False,
        **kwargs: Any,
    ) -> Any:
        domain, svc, service_data, target = self._split_service_call(service, kwargs)

        async def _call() -> Any:
            try:
                response = await self.hass.services.async_call(
                    domain,
                    svc,
                    service_data=service_data or {},
                    target=target,
                    blocking=True,
                    return_response=return_response,
                )
                if return_response and response:
                    return {"result": {"response": response}}
                return True if raise_on_error else None
            except Exception as exc:  # noqa: BLE001
                if raise_on_error:
                    raise
                _LOGGER.warning("call_service %s/%s error: %s", domain, svc, exc)
                return None

        try:
            return _run_on_loop(self._loop, _call(), timeout=30)
        except Exception as exc:  # noqa: BLE001
            if raise_on_error:
                raise
            _LOGGER.warning("call_service %s/%s timed out or failed: %s", domain, svc, exc)
            return None

    # templates

    def render_template(self, template_str: str) -> str:
        async def _render() -> str:
            try:
                return await self.hass.async_render_template(template_str)
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug("render_template en erreur : %s", exc)
                return template_str

        try:
            return _run_on_loop(self._loop, _render())
        except Exception:  # noqa: BLE001
            return template_str

    # state listeners

    def now(self) -> Any:
        """Return Home Assistant's configured local time from the worker thread."""
        return self.hass.now()

    def get_sun_time(self, event: str, day: Any) -> Any:
        """Heure locale du lever (`sunrise`) ou du coucher (`sunset`) du soleil le jour `day`.

        Calculée d'après l'état `sun.sun` (prochain lever / coucher) : l'heure du jour est reportée sur `day`
        (écart de quelques minutes d'un jour à l'autre). Renvoie None si l'information manque.
        """
        state = self.hass.states.get("sun.sun")
        if state is None:
            return None
        raw = state.attributes.get("next_rising" if event == "sunrise" else "next_setting")
        if not raw:
            return None
        try:
            point = datetime.datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(self.hass.now().tzinfo)
        except ValueError:
            return None
        base = datetime.datetime.combine(day, point.timetz()) if isinstance(day, datetime.date) and not isinstance(day, datetime.datetime) else day.replace(hour=point.hour, minute=point.minute, second=0, microsecond=0)
        return base

    def listen_state(
        self,
        cb: Callable[..., None],
        entity_id: str,
        attribute: str | None = None,
        **kwargs: Any,
    ) -> str:
        handle_id = str(uuid.uuid4())

        def _ha_cb(event: Any) -> None:
            old_state = event.data.get("old_state")
            new_state = event.data.get("new_state")
            if attribute and attribute not in ("state", "all", None):
                old = old_state.attributes.get(attribute) if old_state else None
                new = new_state.attributes.get(attribute) if new_state else None
            else:
                old = old_state.state if old_state else None
                new = new_state.state if new_state else None
            self.dispatch(self._fire_state, handle_id, cb, entity_id, attribute or "state", old, new)

        async def _register() -> None:
            self._state_handles[handle_id] = self.hass.track_state(entity_id, _ha_cb)

        _run_on_loop(self._loop, _register())
        return handle_id

    def _fire_state(
        self,
        handle_id: str,
        cb: Callable[..., None],
        entity_id: str,
        attribute: str,
        old: Any,
        new: Any,
    ) -> None:
        # A change queued before the listener was cancelled (e.g. its page
        # closed meanwhile) must not reach the old page.
        if handle_id not in self._state_handles:
            return
        cb(entity_id, attribute, old, new, {})

    def cancel_listen_state(self, handle: str) -> None:
        remove = self._state_handles.pop(handle, None)
        if remove:
            self._loop.call_soon_threadsafe(remove)

    # timers

    def run_every(
        self,
        cb: Callable[..., None],
        start: Any,
        interval: int | float,
        on_loop: bool = False,
        **kwargs: Any,
    ) -> str:
        """Register a recurring timer callback.

        Args:
            cb: Callback, invoked with an empty kwargs dict.
            start: "now+N" fires the first callback after N seconds; every
                other value starts the interval right away.
            interval: Seconds between fires.
            on_loop: Run ``cb`` directly on the event loop instead of
                dispatching it to the app's worker thread. Only for fast,
                non-blocking callbacks (they must never stall Home
                Assistant's loop); use it for work that must not queue
                behind the worker, like the hub→device heartbeat.
        """
        import re
        from datetime import timedelta  # noqa: PLC0415

        handle_id = str(uuid.uuid4())

        with self._timer_lock:
            self._timer_meta[handle_id] = {
                "callback_name": getattr(cb, "__name__", str(cb)),
                "type": "interval",
                "interval": interval,
            }

        def _ha_cb(now: Any) -> None:
            self.dispatch(self._fire_timer, handle_id, cb, False)

        def _ha_cb_on_loop(now: Any) -> None:
            # A fire queued before the timer was cancelled must not run.
            with self._timer_lock:
                if handle_id not in self._timer_handles:
                    return
            try:
                cb({})
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Error in loop-side timer %s", getattr(cb, "__name__", cb))

        fire = _ha_cb_on_loop if on_loop else _ha_cb

        # Parse "now+N" pattern - if matched, fire the first callback after
        # N seconds via async_call_later, then switch to recurring
        # async_track_time_interval.  All other start values (None,
        # timedelta, datetime, utcnow) use the existing
        # async_track_time_interval path for backward compatibility.
        _now_plus: int | None = None
        if isinstance(start, str):
            m = re.match(r"^now\+(\d+)$", start)
            if m:
                _now_plus = int(m.group(1))

        async def _register() -> None:
            if _now_plus is not None:

                def _first_cb(now: Any) -> None:
                    with self._timer_lock:
                        # Cancelled before the first fire: don't start the interval.
                        if handle_id not in self._timer_handles:
                            return
                        self._timer_handles[handle_id] = self.hass.track_interval(fire, timedelta(seconds=interval))
                    fire(now)

                remove = self.hass.call_later(_now_plus, _first_cb)
            else:
                remove = self.hass.track_interval(fire, timedelta(seconds=interval))

            with self._timer_lock:
                self._timer_handles[handle_id] = remove

        _run_on_loop(self._loop, _register())
        return handle_id

    def run_in(self, cb: Callable[..., None], delay: int | float, **kwargs: Any) -> str:
        handle_id = str(uuid.uuid4())

        with self._timer_lock:
            self._timer_meta[handle_id] = {
                "callback_name": getattr(cb, "__name__", str(cb)),
                "type": "one_shot",
                "interval": delay,
            }

        def _ha_cb(now: Any) -> None:
            self.dispatch(self._fire_timer, handle_id, cb, True)

        async def _register() -> None:
            remove = self.hass.call_later(delay, _ha_cb)
            with self._timer_lock:
                self._timer_handles[handle_id] = remove

        _run_on_loop(self._loop, _register())
        return handle_id

    def _fire_timer(self, handle_id: str, cb: Callable[..., None], one_shot: bool) -> None:
        with self._timer_lock:
            # A fire queued before the timer was cancelled must not run.
            if handle_id not in self._timer_handles:
                return
            if one_shot:
                del self._timer_handles[handle_id]
                self._timer_meta.pop(handle_id, None)
        cb({})

    def cancel_timer(self, handle: str) -> None:
        with self._timer_lock:
            remove = self._timer_handles.pop(handle, None)
            self._timer_meta.pop(handle, None)
        if remove:
            self._loop.call_soon_threadsafe(remove)

    def run_minutely(self, cb: Callable[..., None], start: Any = None, **kwargs: Any) -> str:
        return self.run_every(cb, start, 60, **kwargs)

    def run_hourly(self, cb: Callable[..., None], start: Any = None, **kwargs: Any) -> str:
        return self.run_every(cb, start, 3600, **kwargs)

    # ESPHome

    def get_plugin_api(
        self, plugin_name: str, device_name: str = "", device_id: str | None = None
    ) -> Any:
        if plugin_name == "ESPHome":
            proxy = ESPHomeProxy(
                self.hass,
                self._loop,
                device_name=device_name,
                device_id=device_id,
                dispatch=self.dispatch,
            )
            self._plugin_proxies[plugin_name] = proxy
            return proxy
        raise ValueError(f"Unsupported plugin: {plugin_name}")
