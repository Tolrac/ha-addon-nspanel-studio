/**
 * Studio NSPanel - l'objet `hass` que l'éditeur de NSPanel HAUI attend, branché sur le serveur de Studio.
 *
 *  - `fetchWithAuth('/api/nspanel_haui/…')` devient `api/haui/…` (relatif à l'ingress) ;
 *  - `callWS` : `config_entries/get` répond ici (une seule « entrée » fixe), le reste passe par `api/ws` ;
 *  - états, entités, appareils et pièces de Home Assistant : instantané relu toutes les 15 s (`api/ha/snapshot`).
 */
export const ENTRY_ID = "studio";

const base = new URL("../", import.meta.url); // …/static/
const apiBase = new URL("../api/", base);

function rewrite(url) {
  const m = String(url).match(/^\/api\/nspanel_haui\/(.*)$/);
  return m ? new URL(`haui/${m[1]}`, apiBase).toString() : url;
}

function parentHass() {
  try { return window.parent.document.querySelector("home-assistant").hass || null; } catch (_) { return null; }
}


/** Connexion WebSocket unique vers le serveur de Studio, avec le même contrat que `hass.connection` de Home Assistant. */
function createConnection() {
  let ws = null;
  let opening = null;
  let nextId = 1;
  const pending = new Map(); // id -> {resolve, reject}
  const subs = new Map(); // id -> callback

  function open() {
    if (ws && ws.readyState === WebSocket.OPEN) return Promise.resolve(ws);
    if (opening) return opening;
    opening = new Promise((resolve, reject) => {
      const url = new URL("haui/ws", apiBase);
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
      const sock = new WebSocket(url);
      sock.onopen = () => { ws = sock; opening = null; resolve(sock); };
      sock.onerror = () => { opening = null; reject(new Error("WebSocket indisponible")); };
      sock.onclose = () => {
        ws = null;
        opening = null;
        for (const { reject: rej } of pending.values()) rej(new Error("Connexion fermée"));
        pending.clear();
        subs.clear();
      };
      sock.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.type === "event") { subs.get(msg.id)?.(msg.event); return; }
        const p = pending.get(msg.id);
        if (!p) return;
        pending.delete(msg.id);
        if (msg.success) p.resolve(msg.result);
        else p.reject(Object.assign(new Error(msg.error?.message || "Erreur"), { code: msg.error?.code }));
      };
    });
    return opening;
  }

  async function send(msg) {
    const sock = await open();
    const id = nextId++;
    const result = new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
    sock.send(JSON.stringify({ ...msg, id }));
    return { id, result };
  }

  return {
    async sendMessagePromise(msg) { return (await send(msg)).result; },
    async subscribeMessage(callback, msg, _options) {
      const sock = await open();
      const id = nextId++;
      subs.set(id, callback);
      const result = new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
      sock.send(JSON.stringify({ ...msg, id }));
      await result;
      return () => {
        subs.delete(id);
        if (ws && ws.readyState === WebSocket.OPEN) {
          const uid = nextId++;
          ws.send(JSON.stringify({ id: uid, type: "unsubscribe_events", subscription: id }));
        }
      };
    },
    async subscribeEvents(_cb, _type) { return () => {}; },
    addEventListener() {},
    removeEventListener() {},
  };
}

export async function createHass() {
  const parent = parentHass();
  const connection = createConnection();
  const hass = {
    language: (parent && parent.language) || "fr",
    locale: (parent && parent.locale) || { language: "fr", number_format: "language", time_format: "language", time_zone: "local", date_format: "language", first_weekday: "language" },
    user: { is_admin: true, name: "Studio" },
    themes: (parent && parent.themes) || { darkMode: false },
    selectedTheme: null,
    config: { unit_system: { temperature: "°C" }, language: "fr" },
    states: {},
    entities: {},
    devices: {},
    areas: {},
    services: {},
    connection,
    formatEntityState: (st) => (st ? st.state : ""),
    formatEntityAttributeValue: (_st, _a, v) => String(v ?? ""),
    async fetchWithAuth(url, options = {}) {
      return fetch(rewrite(url), { ...options, headers: { "Content-Type": "application/json", ...(options.headers || {}) } });
    },
    async callApi(method, path, body) {
      const r = await fetch(rewrite(`/api/${path}`), { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    },
    async callWS(msg) {
      if (msg.type === "config_entries/get") return [{ entry_id: ENTRY_ID, domain: "nspanel_haui", title: "Studio NSPanel", state: "loaded" }];
      return connection.sendMessagePromise(msg);
    },
    async callService() { /* non utilisé par l'éditeur */ },
  };

  async function refresh() {
    try {
      const snap = await (await fetch(new URL("ha/snapshot", apiBase))).json();
      const states = {};
      for (const s of snap.states || []) states[s.entity_id] = s;
      const entities = {};
      for (const e of snap.entities || []) entities[e.entity_id] = { entity_id: e.entity_id, device_id: e.device_id, area_id: e.area_id, platform: e.platform, name: e.name || e.original_name, translation_key: e.translation_key };
      const devices = {};
      for (const d of snap.devices || []) devices[d.id] = { id: d.id, name: d.name_by_user || d.name, area_id: d.area_id, manufacturer: d.manufacturer, model: d.model };
      const areas = {};
      for (const a of snap.areas || []) areas[a.area_id] = { area_id: a.area_id, name: a.name };
      Object.assign(hass, { states, entities, devices, areas });
      hass.__listeners?.forEach((fn) => fn(hass));
    } catch (_) { /* instantané suivant */ }
  }
  hass.__listeners = new Set();
  await refresh();
  setInterval(refresh, 15000);
  return hass;
}
