"use strict";
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const S = { state: null, types: [], themes: { builtin: [], custom: {} }, sel: null, dev: null, tab: "panels", error: null };

const LOCALES = [["en_US", "English"], ["de_DE", "Deutsch"], ["nl_NL", "Nederlands"], ["pl_PL", "Polski"], ["fr_FR", "Français"], ["sk_SK", "Slovenčina"]];
const CONFIG_STATE = { disconnected: "Déconnecté", handshaking: "Connexion…", connected: "Connecté" };

async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: { "Content-Type": "application/json" } });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `Erreur ${res.status}`);
  return body;
}
const put = (path, data) => api(path, { method: "PUT", body: JSON.stringify(data) });
const post = (path, data) => api(path, { method: "POST", body: JSON.stringify(data) });

function toast(text, isError = false) {
  const el = document.createElement("div");
  el.className = "toast" + (isError ? " error" : "");
  el.textContent = text;
  $("#toast-zone").appendChild(el);
  setTimeout(() => el.remove(), isError ? 6000 : 3500);
}

/* ------------------------------------------------------------------ dialogues et menu */
function openDialog(html, wide = false) {
  const d = $("#dialog");
  d.innerHTML = `<div class="dialog${wide ? " wide" : ""}">${html}</div>`;
  d.classList.remove("hidden");
  d.onmousedown = (e) => { d.dataset.down = e.target === d ? "1" : ""; };
  d.onclick = (e) => { if (e.target === d && d.dataset.down) closeDialog(); };
}
function closeDialog() { $("#dialog").classList.add("hidden"); $("#dialog").innerHTML = ""; }
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDialog(); });

function showMenu(anchor, items) {
  const m = $("#menu");
  if (!m.classList.contains("hidden")) { m.classList.add("hidden"); return; }
  m.innerHTML = items.map(([id, label]) => `<button data-id="${id}" type="button">${esc(label)}</button>`).join("");
  const r = anchor.getBoundingClientRect();
  m.style.top = r.bottom + 4 + "px";
  m.style.right = window.innerWidth - r.right + "px";
  m.classList.remove("hidden");
  m.onclick = (e) => {
    const item = items.find(([id]) => id === e.target.dataset.id);
    m.classList.add("hidden");
    if (item) item[2]();
  };
}
document.addEventListener("click", () => $("#menu").classList.add("hidden"));

/* ------------------------------------------------------------------ appareils */
async function refresh() {
  try {
    S.state = await api("api/state");
    S.error = null;
  } catch (err) {
    S.error = err.message;
  }
  renderHeader();
  renderDevices();
  renderStrip();
}

function renderHeader() {
  const s = S.state;
  const banner = $("#banner");
  if (S.error) { banner.textContent = S.error; banner.classList.add("error"); banner.classList.remove("hidden"); $("#status-line").textContent = "Connexion impossible"; return; }
  if (s && !s.ha_connected) { banner.textContent = "Connexion à Home Assistant en cours…"; banner.classList.remove("error", "hidden"); }
  else banner.classList.add("hidden");
  if (s) {
    const online = s.devices.filter((d) => d.connected).length;
    $("#status-line").textContent = `${s.devices.length} appareil(s) · ${online} connecté(s)`;
  }
}

function badgeFor(d) {
  if (d.error) return '<span class="badge err">Erreur</span>';
  if (!d.running) return '<span class="badge off">Arrêté</span>';
  return d.connected ? '<span class="badge on">Connecté</span>' : '<span class="badge off">Hors ligne</span>';
}

const ICON_PANEL = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M4 12h16M12 4v16"/></svg>';

function renderDevices() {
  const s = S.state;
  if (!s) { $("#devices").innerHTML = '<div class="card empty">Chargement…</div>'; return; }
  $("#devices").innerHTML = s.devices.length ? s.devices.map((d) => {
    const info = d.device_info || {};
    const sub = d.error ? d.error : d.connected ? `Page : ${esc(d.current_page || "—")}` : (d.hint ? "Panneau introuvable (voir le détail)" : "En attente du panneau");
    return `<div class="card dev ${S.sel === d.name ? "sel" : ""}" data-dev="${esc(d.name)}">
      <div class="dev-ico">${ICON_PANEL}</div>
      <div class="dev-body"><div class="dev-name truncate">${esc(d.name)}</div><div class="dev-sub truncate">${sub}</div></div>${badgeFor(d)}</div>`;
  }).join("") : '<div class="card empty">Aucun appareil.<br>Ajoute ton NSPanel avec le bouton en bas à droite.</div>';
  const disc = s.discovered || [];
  $("#discovered").innerHTML = disc.length ? `<h2 class="section-title" style="margin-top:18px">Panneaux détectés</h2><div class="chips">${disc.map((n) =>
    `<button class="chip accent" data-add="${esc(n)}" type="button">+ ${esc(n)}</button>`).join("")}</div>` : "";
}

$("#devices").addEventListener("click", (e) => {
  const c = e.target.closest("[data-dev]");
  if (c) selectDevice(c.dataset.dev);
});
$("#discovered").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-add]");
  if (!b) return;
  await addDevice(b.dataset.add);
});

async function addDevice(name) {
  try {
    const r = await post("api/devices", { name });
    toast(r.warning ? `Appareil « ${name} » ajouté, mais : ${r.warning}` : `Appareil « ${name} » ajouté`, Boolean(r.warning));
    await refresh();
    await selectDevice(name);
  } catch (err) { toast(err.message, true); }
}

function openAddDevice() {
  const disc = (S.state?.discovered || []).map((n) => `<option value="${esc(n)}"></option>`).join("");
  openDialog(`<h3>Ajouter un appareil</h3>
    <div class="muted">Le nom est celui du panneau dans ESPHome (par exemple <b>nspanel-haui</b>).</div>
    <label>Nom de l'appareil<input id="a-name" type="text" list="a-list" placeholder="nspanel-haui" autocomplete="off"></label>
    <datalist id="a-list">${disc}</datalist>
    <div class="actions"><button class="btn-ghost" id="a-cancel" type="button">Fermer</button><button class="btn-primary" id="a-ok" type="button">Ajouter</button></div>`);
  $("#a-cancel").onclick = closeDialog;
  $("#a-ok").onclick = async () => { const n = $("#a-name").value.trim(); if (n) { closeDialog(); await addDevice(n); } };
  $("#a-name").focus();
}
$("#add-device").addEventListener("click", openAddDevice);
$("#header-menu").addEventListener("click", (e) => {
  e.stopPropagation();
  showMenu(e.currentTarget, [["add", "Ajouter un appareil", openAddDevice], ["guide", "Guide de migration (Blackymas → HAUI)", openMigration], ["refresh", "Actualiser", refresh]]);
});

function openMigration() {
  openDialog(`<h3>Migrer depuis le blueprint Blackymas</h3><div class="muted">Firmware NSPanel HAUI v0.5.8. Garde un adaptateur USB-UART à portée de main.</div><div class="cat">Les deux fichiers</div><div class="note"><b>nspanel_haui.bin</b> (≈ 1,1 Mo) : premier flash par câble USB-UART, méthode officielle.<br><b>nspanel_haui_ota.bin</b> (≈ 1,0 Mo) : à envoyer par Wi-Fi à un panneau qui a déjà un firmware ESPHome. Le nom s'écrit avec un tiret bas.</div><div class="cat">Voie Wi-Fi, sans câble</div><ol class="steps"><li>Télécharge <b>nspanel_haui_ota.bin</b> dans les <i>Assets</i> de la version v0.5.8 du projet NSPanel HAUI.</li><li>ESPHome → <i>Edit</i> sur ton NSPanel actuel (ESPHome 2025.7.0 ou plus). Garde <code>web_server:</code> et <b>ajoute une authentification</b> (sans elle, tout le réseau peut envoyer un firmware ; ajoute <code>web_password</code> dans les <i>Secrets</i> d'ESPHome) :<pre class="code">web_server:
  port: 80
  auth:
    username: admin
    password: !secret web_password</pre>Puis <b>transforme le bloc <code>ota:</code> en liste</b> et ajoute la plateforme web (un seul <code>ota:</code>) :<pre class="code">ota:
  - platform: esphome
    password: !secret ota_password
  - platform: web_server</pre><i>Save</i> → <i>Install</i> → <i>Wirelessly</i>, puis attends le redémarrage du panneau.</li><li>Ouvre <code>http://adresse-IP-du-panneau/</code> (ou <code>http://nspanel.local/</code>), saisis l'identifiant et le mot de passe, descends à la section <b>OTA Update</b>, <i>Choose File</i> → <b>nspanel_haui_ota.bin</b>, puis <i>Update</i>. C'est un fichier OTA : ESPHome refuse les fichiers <i>factory</i> (n'utilise pas <b>nspanel_haui.bin</b>). L'interface peut ne plus répondre pendant l'envoi, c'est normal ; le panneau redémarre seul. Ne coupe pas l'alimentation (1 à 2 minutes).</li></ol><div class="note">Le formulaire n'apparaît pas ? Vérifie que l'installation <i>Wirelessly</i> s'est terminée et que ESPHome est en 2025.7.0 ou plus. La documentation ne parle pas de <code>version: 1</code> sous <code>web_server:</code> ; essaie sans cette ligne.</div><div class="note">Cette voie Wi-Fi n'est pas décrite dans la documentation de HAUI. Si le panneau ne redémarre pas, il faudra le flasher par câble avec <b>nspanel_haui.bin</b>.</div><div class="cat">Ensuite (les deux voies)</div><ol class="steps" start="4"><li>Le firmware HAUI ne contient pas ton Wi-Fi : le panneau crée son propre réseau, <b>ouvert (sans mot de passe)</b>, nommé <b>nspanel-haui-</b> + les 6 derniers caractères de son adresse MAC (par exemple <code>nspanel-haui-a1b2c3</code>). Avec un téléphone ou un PC :<ol type="a"><li>connecte-toi à ce réseau (si le téléphone dit « pas d'Internet », reste connecté) ;</li><li>une page de connexion s'ouvre seule (portail captif) ; sinon ouvre <code>http://192.168.4.1</code> ;</li><li>choisis <b>ton Wi-Fi</b> dans la liste, saisis son mot de passe, puis valide (<i>Save</i>) ;</li><li>le panneau redémarre sur ton réseau : <code>nspanel-haui-…</code> disparaît, c'est normal.</li></ol>Rien n'apparaît ? Attends 1 à 2 minutes après l'envoi, puis regarde si ESPHome propose déjà un nouvel appareil <code>nspanel-haui-…</code>.</li><li><b>Supprime d'abord l'ancienne entrée ESPHome (Blackymas)</b> et l'automatisation du blueprint : sinon HA rattache le nouveau panneau à cette entrée (même adresse MAC), ses entités restent indisponibles et aucun service HAUI n'apparaît.</li><li>Ajoute le panneau à l'intégration ESPHome (adresse IP du panneau ou <code>nspanel-haui-xxxxxx.local</code>). Clé demandée (publique) : <code>TlNwYW5lbC1IQVVJLXVuaXZlcnNhbC1rZXktMDAwMDE=</code></li><li><b>N'installe pas l'intégration NSPanel HAUI</b> : Studio NSPanel la remplace (deux applications ne doivent pas piloter le même panneau). Ajoute le panneau ici, sous « Panneaux détectés ».</li><li>Environ une minute après la connexion, Studio installe l'écran (TFT 1.1.0, ≈ 11,5 Mo) : suis l'avancement dans l'onglet <i>Mises à jour</i> et ne coupe pas l'alimentation.</li></ol><div class="actions"><button class="btn-primary" id="mg-close" type="button">Fermer</button></div>`, true);
  $("#mg-close").onclick = closeDialog;
}

async function selectDevice(name) {
  S.sel = name;
  S.tab = "panels";
  try { S.dev = await api(`api/devices/${encodeURIComponent(name)}`); } catch (err) { toast(err.message, true); S.dev = null; }
  renderDevices();
  renderDetail();
}

async function reloadDevice() {
  S.dev = await api(`api/devices/${encodeURIComponent(S.sel)}`);
  renderDetail();
}

/* ------------------------------------------------------------------ détail d'un appareil */
function statusOf(name) { return (S.state?.devices || []).find((d) => d.name === name); }

function renderStrip() {
  const el = $("#strip");
  if (!el) return;
  const d = statusOf(S.sel);
  if (!d) return;
  const i = d.device_info || {};
  const bits = [CONFIG_STATE[d.connection_state] || "—"];
  const hint = $("#hint");
  if (hint) { hint.textContent = d.connected ? "" : (d.hint || ""); hint.classList.toggle("hidden", d.connected || !d.hint); }
  if (d.connected) bits.push(`page : ${d.current_page || "—"}`);
  if (i.yaml_version) bits.push(`firmware ${i.yaml_version}`);
  if (i.tft_version) bits.push(`écran ${i.tft_version}`);
  el.innerHTML = bits.map((b) => `<span>${esc(b)}</span>`).join("");
}

function themeLabel(id) { const l = id.replace(/_/g, " "); return l.charAt(0).toUpperCase() + l.slice(1); }

function typeOf(key) { return S.types.find((t) => t.type_key === key); }

function renderDetail() {
  const box = $("#detail");
  if (!S.sel || !S.dev) { box.innerHTML = '<div class="card empty">Choisis un appareil à gauche pour modifier ses panneaux et ses réglages.</div>'; return; }
  const d = statusOf(S.sel) || {};
  box.innerHTML = `<div class="panel-head"><h2>${esc(S.sel)}</h2>${badgeFor(d)}<span class="grow"></span>
      <button class="icon-btn" id="dev-menu" type="button" aria-label="Options">⋮</button></div>
    <div class="strip" id="strip"></div><div class="banner hidden" id="hint" style="margin:8px 0"></div>
    <div class="tabs"><button class="tab ${S.tab === "panels" ? "active" : ""}" data-tab="panels" type="button">Panneaux</button>
      <button class="tab ${S.tab === "settings" ? "active" : ""}" data-tab="settings" type="button">Réglages</button>
      <button class="tab ${S.tab === "updates" ? "active" : ""}" data-tab="updates" type="button">Mises à jour</button></div>
    <div id="tab-body"></div>`;
  renderStrip();
  renderTab();
  $("#dev-menu").onclick = (e) => { e.stopPropagation(); showMenu(e.currentTarget, [["del", "Supprimer l'appareil…", confirmDelete]]); };
  box.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => { S.tab = b.dataset.tab; renderDetail(); }));
}

function confirmDelete() {
  openDialog(`<h3>Supprimer « ${esc(S.sel)} » ?</h3><div class="muted">Ses panneaux et réglages seront effacés. Le panneau physique n'est pas modifié.</div>
    <div class="actions"><button class="btn-ghost" id="c-no" type="button">Annuler</button><button class="btn-primary" id="c-yes" type="button">Supprimer</button></div>`);
  $("#c-no").onclick = closeDialog;
  $("#c-yes").onclick = async () => {
    closeDialog();
    try { await api(`api/devices/${encodeURIComponent(S.sel)}`, { method: "DELETE" }); toast("Appareil supprimé"); S.sel = null; S.dev = null; renderDetail(); refresh(); }
    catch (err) { toast(err.message, true); }
  };
}

function renderTab() { clearTimeout(updTimer); ({ panels: renderPanels, settings: renderSettings, updates: renderUpdates })[S.tab](); }

/* ------------------------------------------------------------------ panneaux */
function renderPanels() {
  const panels = S.dev.panels;
  $("#tab-body").innerHTML = `<div class="stack">${panels.length ? panels.map((p, i) => {
    const t = typeOf(p.type) || {};
    return `<div class="card prow"><div class="pico">▦</div>
      <div class="pbody" data-edit="${i}"><div class="ptitle">${esc(p.title || p.key || t.label || p.type)}</div><div class="psub">${esc(t.label || p.type)}${p.key ? " · " + esc(p.key) : ""}</div></div>
      <div class="btns"><button class="icon-btn" data-up="${i}" type="button" title="Monter">↑</button><button class="icon-btn" data-down="${i}" type="button" title="Descendre">↓</button>
      <button class="icon-btn" data-edit="${i}" type="button" title="Modifier">✎</button><button class="icon-btn danger" data-del="${i}" type="button" title="Supprimer">✕</button></div></div>`;
  }).join("") : '<div class="card empty">Aucun panneau. Ajoute-en un : une grille de tuiles, une horloge, un thermostat…</div>'}</div>
    <div class="card-foot" style="margin-top:14px"><button class="btn-blue" id="add-panel" type="button">+ Ajouter un panneau</button></div>`;
  $("#add-panel").onclick = openAddPanel;
  $("#tab-body").onclick = async (e) => {
    const b = e.target.closest("button, [data-edit]");
    if (!b) return;
    const i = Number((b.dataset.edit ?? b.dataset.up ?? b.dataset.down ?? b.dataset.del));
    if (b.dataset.edit !== undefined) return openPanelDialog(i);
    if (b.dataset.del !== undefined) return savePanels(panels.filter((_, k) => k !== i), "Panneau supprimé");
    const j = b.dataset.up !== undefined ? i - 1 : i + 1;
    if (j < 0 || j >= panels.length) return;
    const next = [...panels];
    [next[i], next[j]] = [next[j], next[i]];
    savePanels(next);
  };
}

async function savePanels(panels, msg) {
  try {
    await put(`api/devices/${encodeURIComponent(S.sel)}/panels`, panels);
    if (msg) toast(msg);
    await reloadDevice();
    return true;
  } catch (err) { toast(err.message, true); return false; }
}

function openAddPanel() {
  const cats = [];
  S.types.forEach((t) => { if (!cats.find((c) => c.key === t.category.key)) cats.push(t.category); });
  openDialog(`<h3>Ajouter un panneau</h3>` + cats.map((c) => `<div class="cat">${esc(c.label)}</div><div class="type-grid">${
    S.types.filter((t) => t.category.key === c.key).map((t) => `<button class="type-btn" data-type="${esc(t.type_key)}" type="button"><b>${esc(t.label)}</b><span>${esc(t.description)}</span></button>`).join("")}</div>`).join("")
    + '<div class="actions"><button class="btn-ghost" id="t-close" type="button">Fermer</button></div>', true);
  $("#t-close").onclick = closeDialog;
  $("#dialog").querySelectorAll("[data-type]").forEach((b) => (b.onclick = () => {
    const t = typeOf(b.dataset.type);
    const used = new Set(S.dev.panels.map((p) => p.key));
    let n = 1;
    while (used.has(`${t.type_key}${n}`)) n += 1;
    const panel = { type: t.type_key, key: `${t.type_key}${n}`, title: t.label };
    S.dev.panels.push(panel);
    openPanelDialog(S.dev.panels.length - 1, true);
  }));
}

/* ------------------------------------------------------------------ formulaire d'un panneau (généré d'après les descripteurs du cœur) */
const STD_ITEM_FIELDS = [
  { key: "item", kind: "item", label: "Entité", description: "Entité à afficher et commander." },
  { key: "name", kind: "generic", label: "Nom affiché" },
  { key: "icon", kind: "icon", label: "Icône (mdi:…)" },
  { key: "color", kind: "color", label: "Couleur" },
];

function hexOf(v) {
  if (typeof v === "string" && /^#[0-9a-f]{6}$/i.test(v)) return v;
  if (Array.isArray(v) && v.length === 3) return "#" + v.map((n) => Number(n).toString(16).padStart(2, "0")).join("");
  if (typeof v === "string" && /^\[\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\]$/.test(v)) return hexOf(JSON.parse(v));
  if (typeof v === "number") { // RGB565
    const r = ((v >> 11) & 31) * 255 / 31, g = ((v >> 5) & 63) * 255 / 63, b = (v & 31) * 255 / 31;
    return "#" + [r, g, b].map((n) => Math.round(n).toString(16).padStart(2, "0")).join("");
  }
  return "";
}

function fieldHtml(o, value, id) {
  const label = `<label class="${o.required ? "req" : ""}">${esc(o.label || o.key)}`;
  const hint = o.description ? `<div class="muted">${esc(o.description)}</div>` : "";
  switch (o.kind) {
    case "bool":
      return `<label class="check"><input type="checkbox" id="${id}" ${(value ?? o.default) ? "checked" : ""}> ${esc(o.label || o.key)}</label>${hint}`;
    case "int": case "float":
      return `${label}<input type="number" id="${id}" value="${esc(value ?? "")}" ${o.min != null ? `min="${o.min}"` : ""} ${o.max != null ? `max="${o.max}"` : ""} step="${o.kind === "float" ? "any" : "1"}" placeholder="${esc(o.default ?? "")}"></label>${hint}`;
    case "color": {
      const hex = hexOf(value);
      return `${label}<div class="inline"><input type="color" id="${id}" value="${hex || "#000000"}" data-empty="${hex ? "" : "1"}"><button class="btn-ghost" type="button" data-clear="${id}">Par défaut</button></div></label>${hint}`;
    }
    case "select":
      return `${label}<select id="${id}"><option value="">(par défaut)</option>${(o.choices || []).map((c) => `<option value="${esc(c.value)}" ${String(value ?? "") === String(c.value) ? "selected" : ""}>${esc(c.label)}</option>`).join("")}</select></label>${hint}`;
    case "item": case "list_entities": case "list_items": case "list_str":
      if (o.kind === "item") return `${label}<input type="text" id="${id}" list="entity-list" value="${esc(value ?? "")}" autocomplete="off"></label>${hint}`;
      return `${label}<textarea id="${id}" rows="3" placeholder="un par ligne">${esc((value || []).join("\n"))}</textarea></label>${hint}`;
    default: // str, generic, icon
      return `${label}<input type="text" id="${id}" value="${esc(value ?? "")}" placeholder="${esc(o.default ?? "")}"></label>${hint}`;
  }
}

function readField(o, id) {
  const el = document.getElementById(id);
  if (!el) return undefined;
  switch (o.kind) {
    case "bool": return el.checked;
    case "int": return el.value === "" ? undefined : parseInt(el.value, 10);
    case "float": return el.value === "" ? undefined : parseFloat(el.value);
    case "color": return el.dataset.empty ? undefined : el.value;
    case "list_entities": case "list_items": case "list_str": {
      const l = el.value.split("\n").map((x) => x.trim()).filter(Boolean);
      return l.length ? l : undefined;
    }
    default: return el.value.trim() === "" ? undefined : el.value.trim();
  }
}

function itemFields(t) { return [...STD_ITEM_FIELDS, ...(t.item_options || []).filter((o) => !STD_ITEM_FIELDS.find((s) => s.key === o.key))]; }

function itemRowHtml(t, item, n, optKey) {
  return `<div class="item-row" data-row="${optKey}:${n}"><div class="row-head"><span class="grow">Tuile ${n + 1}</span>
      <button class="icon-btn" data-rup type="button" title="Monter">↑</button><button class="icon-btn" data-rdown type="button" title="Descendre">↓</button>
      <button class="icon-btn danger" data-rdel type="button" title="Retirer">✕</button></div>
      <div class="form-grid">${itemFields(t).map((o) => `<div class="${o.key === "item" || o.kind === "list_str" ? "full" : ""}">${fieldHtml(o, item[o.key], `i-${optKey}-${n}-${o.key}`)}</div>`).join("")}</div></div>`;
}

function readItems(t, optKey) {
  const rows = [...document.querySelectorAll(`[data-row^="${optKey}:"]`)];
  return rows.map((row, n) => {
    const idx = row.dataset.row.split(":")[1];
    const item = {};
    itemFields(t).forEach((o) => { const v = readField(o, `i-${optKey}-${idx}-${o.key}`); if (v !== undefined && v !== "") item[o.key] = v; });
    return item;
  });
}

function openPanelDialog(index, isNew = false) {
  const panel = JSON.parse(JSON.stringify(S.dev.panels[index]));
  const t = typeOf(panel.type);
  if (!t) { toast(`Type de panneau inconnu : ${panel.type}`, true); return; }
  let items = {};
  (t.options || []).filter((o) => o.kind === "item_list").forEach((o) => { items[o.key] = [...(panel[o.key] || [])]; });
  const themeOpts = ['<option value="">(thème de l\'appareil)</option>', ...S.themes.builtin.map((id) => `<option value="${esc(id)}" ${panel.theme_id === id ? "selected" : ""}>${esc(themeLabel(id))}</option>`)].join("");
  const sections = [];
  (t.options || []).forEach((o) => {
    if (o.kind === "item_list") return;
    sections.push(`<div class="${["list_str", "list_items", "list_entities"].includes(o.kind) ? "full" : ""}">${fieldHtml(o, panel[o.key], `o-${o.key}`)}</div>`);
  });
  const lists = Object.keys(items).map((k) => `<h4>${esc((t.options.find((o) => o.key === k).description) || "Éléments")}</h4><div id="list-${k}"></div>
      <div class="card-foot"><button class="btn-ghost" data-add-item="${k}" type="button">+ Ajouter une tuile</button></div>`).join("");
  openDialog(`<h3>${isNew ? "Nouveau panneau" : "Modifier le panneau"} · ${esc(t.label)}</h3><div class="muted">${esc(t.description)}</div>
    <div class="form-grid"><div><label>Titre<input type="text" id="p-title" value="${esc(panel.title || "")}"></label></div>
    <div><label>Identifiant<input type="text" id="p-key" value="${esc(panel.key || "")}"></label></div>
    <div class="full"><label>Thème<select id="p-theme">${themeOpts}</select></label></div>${sections.join("")}</div>${lists}
    <div id="preview-box"></div>
    <div class="actions"><button class="btn-ghost" id="p-cancel" type="button">${isNew ? "Annuler" : "Fermer"}</button><button class="btn-primary" id="p-save" type="button">Enregistrer</button></div>`, true);

  const drawLists = () => Object.keys(items).forEach((k) => {
    $("#list-" + k).innerHTML = items[k].map((it, n) => itemRowHtml(t, it, n, k)).join("") || '<div class="muted">Aucune tuile.</div>';
    wirePreview();
  });
  const syncItems = () => Object.keys(items).forEach((k) => { items[k] = readItems(t, k); });
  const wirePreview = () => {
    const box = $("#preview-box");
    const key = Object.keys(items)[0];
    if (!key || !["grid", "row"].includes(t.type_key)) { box.innerHTML = ""; return; }
    const names = readItems(t, key);
    box.innerHTML = `<div class="preview"><div class="pv-title">Aperçu approximatif (thème Aqua Pro)</div><div class="pv-grid">${
      (names.length ? names : [{}]).slice(0, 6).map((it, n) => `<div class="pv-tile ${n % 2 === 0 ? "on" : ""}"><div class="pv-ico"></div><div>${esc(it.name || it.item || "—")}</div></div>`).join("")}</div>
      <div class="pv-note">Le rendu réel (formes, polices) dépend de l'écran Nextion ; seules les couleurs changent.</div></div>`;
  };
  drawLists();
  $("#dialog").oninput = (e) => { if (e.target.id?.startsWith("i-")) wirePreview(); };
  $("#dialog").onclick = (e) => {
    if (e.target.id === "dialog") return;
    const clear = e.target.closest("[data-clear]");
    if (clear) { const el = document.getElementById(clear.dataset.clear); el.dataset.empty = "1"; el.value = "#000000"; return; }
    const add = e.target.closest("[data-add-item]");
    if (add) { syncItems(); items[add.dataset.addItem].push({}); drawLists(); return; }
    const row = e.target.closest("[data-row]");
    const btn = e.target.closest("[data-rup],[data-rdown],[data-rdel]");
    if (row && btn) {
      syncItems();
      const [k, n] = [row.dataset.row.split(":")[0], Number(row.dataset.row.split(":")[1])];
      if (btn.dataset.rdel !== undefined) items[k].splice(n, 1);
      else { const j = btn.dataset.rup !== undefined ? n - 1 : n + 1; if (j >= 0 && j < items[k].length) [items[k][n], items[k][j]] = [items[k][j], items[k][n]]; }
      drawLists();
    }
  };
  $("#dialog").addEventListener("input", (e) => { if (e.target.type === "color") delete e.target.dataset.empty; });
  $("#p-cancel").onclick = () => { if (isNew) S.dev.panels.splice(index, 1); closeDialog(); };
  $("#p-save").onclick = async () => {
    const out = { type: panel.type };
    const title = $("#p-title").value.trim();
    const key = $("#p-key").value.trim();
    if (title) out.title = title;
    if (key) out.key = key;
    const theme = $("#p-theme").value;
    if (theme) out.theme_id = theme;
    (t.options || []).forEach((o) => {
      if (o.kind === "item_list") return;
      const v = readField(o, `o-${o.key}`);
      if (v !== undefined && v !== "") out[o.key] = v;
    });
    syncItems();
    Object.keys(items).forEach((k) => { if (items[k].length) out[k] = items[k]; });
    const all = S.dev.panels.map((p, i) => (i === index ? out : p));
    if (new Set(all.map((p) => p.key).filter(Boolean)).size !== all.filter((p) => p.key).length) { toast("Deux panneaux ont le même identifiant.", true); return; }
    $("#p-save").disabled = true;
    if (await savePanels(all, "Panneau enregistré")) closeDialog(); else $("#p-save").disabled = false;
  };
}

/* ------------------------------------------------------------------ réglages de l'appareil */
const SWIPES = [["swipe_left", "← Gauche"], ["swipe_right", "→ Droite"], ["swipe_up", "↑ Haut"], ["swipe_down", "↓ Bas"]];

function renderSettings() {
  const c = S.dev.config;
  const keys = S.dev.panels.filter((p) => p.key).map((p) => [p.key, p.title || p.key]);
  const st = { gestures: JSON.parse(JSON.stringify(c.gestures || [])), schedule: JSON.parse(JSON.stringify(c.schedule || [])) };
  const sel = (id, options, cur, empty) => `<select id="${id}">${empty ? `<option value="">${esc(empty)}</option>` : ""}${options.map(([v, l]) => `<option value="${esc(v)}" ${String(cur ?? "") === String(v) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const chk = (id, label, v) => `<label class="check"><input type="checkbox" id="${id}" ${v ? "checked" : ""}> ${esc(label)}</label>`;
  const num = (id, label, v, min, max, step = 1, ph = "") => `<div><label>${esc(label)}<input type="number" id="${id}" min="${min}" max="${max}" step="${step}" value="${esc(v ?? "")}" placeholder="${esc(ph)}"></label></div>`;
  const txt = (id, label, v, list) => `<div><label>${esc(label)}<input type="text" id="${id}" ${list ? `list="${list}"` : ""} value="${esc(v ?? "")}" autocomplete="off"></label></div>`;
  const section = (title, hint, body, open = false) => `<details class="sect" ${open ? "open" : ""}><summary>${esc(title)}${hint ? ` <span class="muted">${esc(hint)}</span>` : ""}</summary><div class="sect-body">${body}</div></details>`;
  const actions = [["next_panel", "Panneau suivant"], ["prev_panel", "Panneau précédent"], ["sys_about", "Page « À propos »"], ["sys_settings", "Page « Réglages »"], ...keys];

  const general = `<div class="form-grid">
    <div><label>Langue${sel("s-locale", LOCALES, c.locale)}</label></div>
    <div><label>Thème de couleurs${sel("s-theme", S.themes.builtin.map((id) => [id, themeLabel(id)]), c.theme_id)}</label></div>
    <div><label>Style des tuiles de la grille${sel("s-style", Object.entries(S.themes.tile_styles || {}), S.dev.style?.tile_style || "")}</label>
      <div class="muted">« Aqua Pro » : tuile allumée claire, tuile éteinte sombre. Vos couleurs explicites restent prioritaires.</div></div>
    <div><label>Modèle d'écran${sel("s-model", [["eu", "EU, paysage (480×320)"], ["us", "US, portrait"]], c.display_model)}</label></div>
    <div><label>Panneau d'accueil${sel("s-home", keys, c.home_panel, "(aucun)")}</label></div>
    <div><label>Panneau de veille${sel("s-idle", keys, c.idle_panel, "(aucun)")}</label></div>
    ${txt("s-idle-extra", "Autres panneaux de veille (identifiants séparés par des virgules)", c.idle_panel_extra)}
    <div class="full">${chk("s-show-home", "Bouton « accueil » dans l'en-tête", c.show_home_button)}${chk("s-show-notif", "Bouton « notifications » dans l'en-tête", c.show_notifications_button)}${chk("s-enabled", "Appareil actif", c.enabled !== false)}</div></div>`;

  const screen = `<div class="form-grid">
    ${num("s-bright", "Luminosité (%) — obligatoire si un planning existe", c.brightness, 0, 100, 1, "celle du panneau")}${num("s-bright-dim", "Luminosité atténuée (%)", c.brightness_dim, 0, 100, 1, "celle du panneau")}
    <div class="full">${chk("s-auto-dim", "Atténuer l'écran après un moment d'inactivité", c.use_auto_dimming)}</div>
    ${num("s-t-dim", "Délai avant atténuation (s)", c.timeout_dimming, 0, 3600)}${num("s-dur-dim", "Durée du fondu (s, 0 à 5)", c.duration_dimming, 0, 5, 0.5)}
    <div class="full">${chk("s-auto-off", "Éteindre l'écran après un moment d'inactivité", c.use_auto_display_off)}</div>
    ${num("s-t-off", "Délai avant extinction (s)", c.timeout_display_off, 0, 3600)}
    <div class="full">${chk("s-auto-page", "Passer à la page de veille après un moment d'inactivité", c.use_auto_page)}</div>
    ${num("s-t-page", "Délai avant la page de veille (s)", c.timeout_page, 0, 3600)}${num("s-home-t", "Retour à l'accueil après (s, 0 = jamais)", c.auto_navigate_home_timeout ?? 0, 0, 86400)}
    ${num("s-stale", "Griser une valeur non mise à jour depuis (s, 0 = jamais)", c.stale_data_seconds ?? 0, 0, 86400)}</div>`;

  const buttons = `<div class="form-grid">${txt("s-bl", "Bouton gauche (entité)", c.button_left_entity, "entity-list")}${txt("s-br", "Bouton droit (entité)", c.button_right_entity, "entity-list")}
    <div class="full">${chk("s-relay-l", "Le bouton gauche commande son relais", c.use_relay_left)}${chk("s-relay-r", "Le bouton droit commande son relais", c.use_relay_right)}</div></div>`;

  const sounds = `<div class="form-grid"><div class="full">${chk("s-snd-start", "Jouer un son au démarrage", c.sound_on_startup)}${chk("s-snd-notif", "Jouer un son à chaque notification", c.sound_on_notification)}</div>
    ${num("s-snd-int", "Répétition du son d'une notification persistante (s)", c.persistent_sound_interval, 1, 3600)}</div>`;

  const body = `${section("Général", "langue, thème, accueil, veille", general, true)}
    ${section("Écran et veille", "luminosité, atténuation, extinction, page de veille", screen)}
    ${section("Boutons physiques", "relais ou entité", buttons)}
    ${section("Sons", "démarrage, notifications", sounds)}
    ${section("Gestes", "glissements du doigt", '<div id="g-list"></div><div class="card-foot"><button class="btn-ghost" id="g-add" type="button">+ Ajouter un geste</button></div>')}
    ${section("Planning", "plages horaires : luminosité, extinction, sons", '<div id="p-list"></div><div class="card-foot"><button class="btn-ghost" id="p-add" type="button">+ Ajouter une plage</button></div>')}
    <datalist id="boundary-list"><option value="sunrise"></option><option value="sunset"></option></datalist>
    <div class="actions"><button class="btn-primary" id="s-save" type="button">Enregistrer</button></div>`;
  $("#tab-body").innerHTML = `<div class="card">${body}</div>`;

  const val = (id) => document.getElementById(id).value.trim();
  const numOrNull = (id) => (val(id) === "" ? null : Number(val(id)));
  const readGestures = () => [...document.querySelectorAll("[data-g]")].map((row) => ({
    swipes: [...row.querySelectorAll("select.g-swipe")].map((s) => s.value),
    action: row.querySelector(".g-action").value,
    timeframe: Number(row.querySelector(".g-time").value) || 3,
  }));
  const readSchedule = () => [...document.querySelectorAll("[data-p]")].map((row) => {
    const f = (k) => row.querySelector(`[data-f="${k}"]`);
    const n = (k) => (f(k).value.trim() === "" ? null : Number(f(k).value));
    const e = { start: f("start").value.trim(), end: f("end").value.trim(), sound: f("sound").checked, display_off: f("display_off").checked };
    if (n("start_offset") != null) e.start_offset = n("start_offset");
    if (n("end_offset") != null) e.end_offset = n("end_offset");
    ["brightness", "brightness_dim", "timeout_dimming", "timeout_display_off"].forEach((k) => { if (n(k) != null) e[k] = n(k); });
    return e;
  });
  const drawGestures = () => {
    $("#g-list").innerHTML = st.gestures.map((g, i) => `<div class="item-row" data-g="${i}"><div class="row-head"><span class="grow">Geste ${i + 1}</span><button class="icon-btn danger" data-gdel="${i}" type="button" title="Retirer">✕</button></div>
      <div class="form-grid"><div class="full"><label>Glissements, dans l'ordre</label><div class="swipes">${g.swipes.map((s) => sel(`g${i}`, SWIPES, s).replace("<select", '<select class="g-swipe"')).join("")}
        <button class="btn-ghost" data-gswipe="${i}" type="button">+</button></div></div>
        <div><label>Action${sel(`ga${i}`, actions, g.action, "(aucune)").replace("<select", '<select class="g-action"')}</label></div>
        <div><label>En moins de (s)<input type="number" class="g-time" min="1" max="60" value="${esc(g.timeframe ?? 3)}"></label></div></div></div>`).join("") || '<div class="muted">Aucun geste.</div>';
  };
  const drawSchedule = () => {
    $("#p-list").innerHTML = st.schedule.map((e, i) => {
      const f = (k, label, v, extra = "") => `<div><label>${label}<input type="text" data-f="${k}" value="${esc(v ?? "")}" ${extra} autocomplete="off"></label></div>`;
      return `<div class="item-row" data-p="${i}"><div class="row-head"><span class="grow">Plage ${i + 1}</span><button class="icon-btn danger" data-pdel="${i}" type="button" title="Retirer">✕</button></div>
      <div class="form-grid">${f("start", "Début (HH:MM, sunrise ou sunset)", e.start, 'list="boundary-list"')}${f("end", "Fin (HH:MM, sunrise ou sunset)", e.end, 'list="boundary-list"')}
        ${f("start_offset", "Décalage du début (min, pour le soleil)", e.start_offset)}${f("end_offset", "Décalage de la fin (min, pour le soleil)", e.end_offset)}
        ${f("brightness", "Luminosité (%)", e.brightness)}${f("brightness_dim", "Luminosité atténuée (%)", e.brightness_dim)}
        ${f("timeout_dimming", "Délai d'atténuation (s)", e.timeout_dimming)}${f("timeout_display_off", "Délai d'extinction (s)", e.timeout_display_off)}
        <div class="full"><label class="check"><input type="checkbox" data-f="sound" ${e.sound ? "checked" : ""}> Sons actifs pendant cette plage</label>
        <label class="check"><input type="checkbox" data-f="display_off" ${e.display_off ? "checked" : ""}> Éteindre l'écran pendant cette plage</label></div></div></div>`;
    }).join("") || '<div class="muted">Aucune plage : les réglages de l\'appareil s\'appliquent toujours.</div>';
  };
  drawGestures(); drawSchedule();
  $("#g-add").onclick = () => { st.gestures = readGestures(); st.gestures.push({ swipes: ["swipe_left"], action: "next_panel", timeframe: 3 }); drawGestures(); };
  $("#p-add").onclick = () => { st.schedule = readSchedule(); st.schedule.push({ start: "22:00", end: "sunrise", sound: false, display_off: true }); drawSchedule(); };
  $("#g-list").onclick = (e) => {
    const del = e.target.closest("[data-gdel]"), add = e.target.closest("[data-gswipe]");
    if (!del && !add) return;
    st.gestures = readGestures();
    if (del) st.gestures.splice(Number(del.dataset.gdel), 1);
    else if (st.gestures[Number(add.dataset.gswipe)].swipes.length < 4) st.gestures[Number(add.dataset.gswipe)].swipes.push("swipe_left");
    drawGestures();
  };
  $("#p-list").onclick = (e) => {
    const del = e.target.closest("[data-pdel]");
    if (!del) return;
    st.schedule = readSchedule(); st.schedule.splice(Number(del.dataset.pdel), 1); drawSchedule();
  };
  $("#s-save").onclick = async () => {
    const data = {
      locale: val("s-locale"), theme_id: val("s-theme"), display_model: val("s-model"), home_panel: val("s-home"), idle_panel: val("s-idle"), idle_panel_extra: val("s-idle-extra"),
      show_home_button: $("#s-show-home").checked, show_notifications_button: $("#s-show-notif").checked, enabled: $("#s-enabled").checked,
      brightness: numOrNull("s-bright"), brightness_dim: numOrNull("s-bright-dim"),
      use_auto_dimming: $("#s-auto-dim").checked, use_auto_display_off: $("#s-auto-off").checked, use_auto_page: $("#s-auto-page").checked,
      button_left_entity: val("s-bl"), button_right_entity: val("s-br"), use_relay_left: $("#s-relay-l").checked, use_relay_right: $("#s-relay-r").checked,
      sound_on_startup: $("#s-snd-start").checked, sound_on_notification: $("#s-snd-notif").checked,
      gestures: readGestures(), schedule: readSchedule(),
    };
    [["timeout_dimming", "s-t-dim"], ["duration_dimming", "s-dur-dim"], ["timeout_display_off", "s-t-off"], ["timeout_page", "s-t-page"], ["auto_navigate_home_timeout", "s-home-t"],
      ["stale_data_seconds", "s-stale"], ["persistent_sound_interval", "s-snd-int"]].forEach(([k, id]) => { if (val(id) !== "") data[k] = Number(val(id)); });
    try {
      await put(`api/devices/${encodeURIComponent(S.sel)}/config`, data);
      await put(`api/devices/${encodeURIComponent(S.sel)}/style`, { tile_style: val("s-style") });
      toast("Réglages enregistrés"); await reloadDevice(); refresh();
    } catch (err) { toast(err.message, true); }
  };
}

/* ------------------------------------------------------------------ mises à jour du firmware et de l'écran */
const PHASES = { scheduled: "Planifiée", starting: "Démarrage", transferring: "Transfert en cours", verifying: "Vérification", done: "Terminée", failed: "Échec" };
const INTERVALS = [[0, "Jamais"], [3600, "Toutes les heures"], [21600, "Toutes les 6 heures"], [86400, "Tous les jours"]];
let updTimer = null;

/* Le cœur de HAUI écrit ses raisons en anglais : traduction des cas courants (le reste est affiché tel quel). */
function trReason(text) {
  if (!text) return "";
  const rules = [
    [/^TFT required by firmware: (.+?); manifest provides: (.+?)\.?$/, "Écran demandé par le firmware : $1 ; proposé par cette version : $2."],
    [/^The hub has not checked for updates yet$/, "Aucune vérification n'a encore été faite."],
    [/^Update checks are disabled$/, "Les vérifications de mises à jour sont désactivées."],
    [/^No update available$/, "Aucune mise à jour disponible."],
  ];
  for (const [re, out] of rules) if (re.test(text)) return text.replace(re, out);
  return text;
}

function fmtElapsed(iso) {
  if (!iso) return "";
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
}

function progressHtml(p) {
  if (!p) return "";
  const long = p.started_at && (Date.now() - new Date(p.started_at).getTime()) / 1000 > p.expected_seconds * 1.7 && !["done", "failed"].includes(p.phase);
  return `<div class="note">${esc(PHASES[p.phase] || p.phase)} · depuis ${esc(fmtElapsed(p.phase_started_at))}${p.started_at ? ` · durée totale ${esc(fmtElapsed(p.started_at))}` : ""}${long ? " — plus long que d'habitude, ne coupe pas l'alimentation." : ""}</div>`;
}

async function renderUpdates() {
  const box = $("#tab-body");
  box.innerHTML = '<div class="card empty">Chargement…</div>';
  let u;
  try { u = await api(`api/devices/${encodeURIComponent(S.sel)}/updates`); }
  catch (err) { box.innerHTML = `<div class="card empty">${esc(err.message)}</div>`; return; }
  if (S.tab !== "updates") return;
  const fw = u.snapshot.firmware, tft = u.snapshot.display, st = u.state, cfg = u.settings;
  const busy = fw.installing || ["installing", "checking"].includes(tft.state) || (tft.progress && !["done", "failed"].includes(tft.progress.phase));
  const badge = (on, text) => `<span class="badge ${on ? "handled" : "off"}">${esc(text)}</span>`;
  const interval = INTERVALS.some(([v]) => v === cfg.update_interval) ? cfg.update_interval : 3600;
  box.innerHTML = `<div class="card"><h3 style="margin:0 0 6px;font-weight:500">Firmware du panneau ${fw.available ? badge(true, "Mise à jour disponible") : badge(false, "À jour")}</h3>
      <div class="strip"><span>Installé : <b>${esc(fw.installed_version || "inconnu")}</b></span><span>Dernière version : <b>${esc(fw.latest_version || "non vérifiée")}</b></span><span>Canal : ${esc(cfg.firmware_update_channel === "dev" ? "développement" : "stable")}</span></div>
      ${fw.reason ? `<div class="note">${esc(trReason(fw.reason))}</div>` : ""}${fw.last_error ? `<div class="note" style="color:var(--danger)">Dernière erreur : ${esc(fw.last_error)}</div>` : ""}${progressHtml(fw.progress)}
      ${fw.scheduled ? `<div class="note">Installation planifiée. <button class="btn-link-inline" data-ctl="start_now" type="button">Installer maintenant</button> · <button class="btn-link-inline" data-ctl="defer:3600" type="button">Dans 1 heure</button> · <button class="btn-link-inline" data-ctl="skip" type="button">Ignorer cette version</button></div>` : ""}
      <div class="card-foot"><button class="btn-blue" id="u-check" type="button">Rechercher des mises à jour</button>
        <button class="btn-ghost" id="u-fw" type="button" ${busy ? "disabled" : ""}>${fw.available ? "Installer le firmware " + esc(fw.latest_version) : "Réinstaller / choisir une version…"}</button></div></div>
    <div class="card" style="margin-top:10px"><h3 style="margin:0 0 6px;font-weight:500">Écran (fichier TFT) ${tft.available ? badge(true, "Mise à jour disponible") : badge(false, "À jour")}</h3>
      <div class="strip"><span>Installé : <b>${esc(tft.installed_version || "inconnu")}</b></span><span>Proposé : <b>${esc(tft.latest_version || "—")}</b></span></div>
      ${st.tft_update_reason ? `<div class="note">${esc(trReason(st.tft_update_reason))}</div>` : ""}${tft.last_error ? `<div class="note" style="color:var(--danger)">Dernière erreur : ${esc(tft.last_error)}</div>` : ""}${progressHtml(tft.progress)}
      <div class="note">L'écran est mis à jour automatiquement environ une minute après la connexion du panneau, si le firmware en demande une nouvelle version. L'installation dure plusieurs minutes (environ 11 Mo).</div>
      <div class="card-foot"><button class="btn-ghost" id="u-tft" type="button" ${busy ? "disabled" : ""}>Installer / choisir une version…</button>
        ${st.repair_available ? '<button class="btn-ghost" id="u-repair" type="button" ' + (busy ? "disabled" : "") + '>Réparer l\'écran</button>' : ""}</div></div>
    <div class="card" style="margin-top:10px"><h3 style="margin:0 0 6px;font-weight:500">Réglages des mises à jour</h3><div class="form-grid">
      <div class="full"><label class="check"><input type="checkbox" id="us-enabled" ${cfg.enabled ? "checked" : ""}> Mises à jour activées</label></div>
      <div><label>Canal<select id="us-channel"><option value="stable" ${cfg.firmware_update_channel !== "dev" ? "selected" : ""}>Stable</option><option value="dev" ${cfg.firmware_update_channel === "dev" ? "selected" : ""}>Développement (préversions)</option></select></label></div>
      <div><label>Vérifier les nouvelles versions<select id="us-interval">${INTERVALS.map(([v, l]) => `<option value="${v}" ${interval === v ? "selected" : ""}>${l}</option>`).join("")}</select></label></div>
      <div class="full"><label class="check"><input type="checkbox" id="us-connect" ${cfg.check_on_connect ? "checked" : ""}> Vérifier aussi à la connexion du panneau</label>
        <label class="check"><input type="checkbox" id="us-auto-tft" ${cfg.auto_install ? "checked" : ""}> Installer l'écran automatiquement quand le firmware en demande un nouveau</label>
        <label class="check"><input type="checkbox" id="us-auto-fw" ${cfg.firmware_auto_update ? "checked" : ""}> Installer le firmware automatiquement (déconseillé : possible avant de lire les notes de version)</label></div>
      <div><label>Attente avant une installation automatique (minutes)<input type="number" id="us-delay" min="0" value="${Math.round((cfg.install_delay || 0) / 60)}"></label></div></div>
      <div class="actions"><button class="btn-primary" id="us-save" type="button">Enregistrer</button></div></div>`;
  $("#u-check").onclick = async (e) => {
    e.target.disabled = true;
    try { await post(`api/devices/${encodeURIComponent(S.sel)}/updates/check`, {}); toast("Vérification terminée"); } catch (err) { toast(err.message, true); }
    renderUpdates();
  };
  $("#u-fw").onclick = () => (fw.available ? confirmInstall("firmware", fw.latest_version) : pickVersion("firmware"));
  $("#u-tft").onclick = () => pickVersion("tft");
  if ($("#u-repair")) $("#u-repair").onclick = () => confirmInstall("repair", "");
  box.querySelectorAll("[data-ctl]").forEach((b) => (b.onclick = async () => {
    const [action, sec] = b.dataset.ctl.split(":");
    try { await post(`api/devices/${encodeURIComponent(S.sel)}/updates/control`, { action, seconds: sec ? Number(sec) : undefined }); } catch (err) { toast(err.message, true); }
    renderUpdates();
  }));
  $("#us-save").onclick = async () => {
    try {
      await put(`api/devices/${encodeURIComponent(S.sel)}/updates/settings`, {
        enabled: $("#us-enabled").checked, firmware_update_channel: $("#us-channel").value, update_interval: Number($("#us-interval").value),
        check_on_connect: $("#us-connect").checked, auto_install: $("#us-auto-tft").checked, firmware_auto_update: $("#us-auto-fw").checked,
        install_delay: Math.max(0, Number($("#us-delay").value) || 0) * 60,
      });
      toast("Réglages enregistrés"); renderUpdates();
    } catch (err) { toast(err.message, true); }
  };
  clearTimeout(updTimer);
  if (busy) updTimer = setTimeout(() => { if (S.tab === "updates") renderUpdates(); }, 5000);
}

function confirmInstall(kind, version) {
  const what = kind === "firmware" ? `le firmware ${version || ""}`.trim() : kind === "tft" ? `l'écran (TFT) ${version || ""}`.trim() : "le fichier de réparation de l'écran, puis l'écran requis";
  const warn = kind === "firmware"
    ? "Le panneau télécharge le firmware, redémarre, puis se reconnecte (1 à 3 minutes). Le firmware d'origine est remplacé."
    : "Le panneau reste inutilisable pendant le transfert (plusieurs minutes, environ 11 Mo). Ne coupe pas l'alimentation.";
  openDialog(`<h3>Installer ${esc(what)} ?</h3><div class="muted">${esc(warn)}</div>
    <div class="actions"><button class="btn-ghost" id="i-no" type="button">Annuler</button><button class="btn-primary" id="i-yes" type="button">Installer</button></div>`);
  $("#i-no").onclick = closeDialog;
  $("#i-yes").onclick = async () => {
    closeDialog();
    try {
      const body = kind === "repair" ? {} : { kind, version: version || undefined };
      const r = await post(`api/devices/${encodeURIComponent(S.sel)}/updates/${kind === "repair" ? "repair" : "install"}`, body);
      toast(r.error || r.message || "Installation lancée", Boolean(r.error));
    } catch (err) { toast(err.message, true); }
    renderUpdates();
  };
}

async function pickVersion(kind) {
  openDialog(`<h3>${kind === "firmware" ? "Choisir une version du firmware" : "Choisir une version de l'écran"}</h3><div class="muted">Chargement de la liste depuis GitHub…</div>`);
  let r;
  try { r = await api(`api/devices/${encodeURIComponent(S.sel)}/updates/releases?kind=${kind}`); }
  catch (err) { openDialog(`<h3>Versions</h3><div class="muted">${esc(err.message)}</div><div class="actions"><button class="btn-ghost" id="v-close" type="button">Fermer</button></div>`); $("#v-close").onclick = closeDialog; return; }
  const list = r.releases || [];
  openDialog(`<h3>${kind === "firmware" ? "Choisir une version du firmware" : "Choisir une version de l'écran"}</h3>
    ${r.error ? `<div class="muted">${esc(r.error)}</div>` : ""}
    <label>Version<select id="v-sel">${list.map((v) => `<option value="${esc(v)}">${esc(v)}</option>`).join("")}</select></label>
    <div class="muted">Les versions « dev » sont des préversions. Reviens à une version stable en cas de doute.</div>
    <div class="actions"><button class="btn-ghost" id="v-close" type="button">Fermer</button><button class="btn-primary" id="v-ok" type="button" ${list.length ? "" : "disabled"}>Continuer</button></div>`);
  $("#v-close").onclick = closeDialog;
  $("#v-ok").onclick = () => { const v = $("#v-sel").value; closeDialog(); confirmInstall(kind, v); };
}

/* ------------------------------------------------------------------ entités (aide à la saisie) */
let entityTimer = null;
async function loadEntities(q = "") {
  try {
    const list = await api(`api/entities?q=${encodeURIComponent(q)}`);
    $("#entity-list").innerHTML = list.map((e) => `<option value="${esc(e.id)}">${esc(e.name)}</option>`).join("");
  } catch (_) { /* facultatif */ }
}
document.addEventListener("input", (e) => {
  if (e.target.matches('input[list="entity-list"]')) { clearTimeout(entityTimer); entityTimer = setTimeout(() => loadEntities(e.target.value), 250); }
});

/* ------------------------------------------------------------------ thème : copié depuis Home Assistant (même origine par ingress) */
const THEME_VARS = ["--primary-background-color", "--card-background-color", "--secondary-background-color", "--primary-text-color", "--secondary-text-color",
  "--divider-color", "--primary-color", "--text-primary-color", "--error-color", "--success-color", "--warning-color", "--ha-card-border-radius", "--ha-font-family-body"];
function syncTheme() {
  try {
    const cs = getComputedStyle(window.parent.document.documentElement);
    THEME_VARS.forEach((v) => { const val = cs.getPropertyValue(v).trim(); if (val) document.documentElement.style.setProperty(v, val); else document.documentElement.style.removeProperty(v); });
  } catch (_) { /* page parente inaccessible */ }
}
syncTheme();
try { new MutationObserver(syncTheme).observe(window.parent.document.documentElement, { attributes: true, attributeFilter: ["style", "class"] }); } catch (_) { /* idem */ }

/* ------------------------------------------------------------------ démarrage */
(async () => {
  renderDevices(); renderDetail();
  try { S.types = await api("api/panel_types?language=fr"); S.themes = await api("api/themes"); } catch (err) { toast(err.message, true); }
  loadEntities();
  await refresh();
  setInterval(refresh, 5000);
})();
