/**
 * Studio NSPanel - équivalents des éléments de Home Assistant que l'éditeur de NSPanel HAUI utilise
 * (ha-icon, ha-svg-icon, ha-button, ha-icon-button, ha-alert, ha-card, ha-dialog, ha-dialog-footer, ha-input, ha-form).
 *
 * L'éditeur tourne ici dans un cadre (ingress) : les éléments de HA n'y existent pas. Pour les icônes MDI on réutilise celles de la page parente
 * (même origine) : un `ha-icon` y est créé, on lit le chemin SVG qu'il affiche, puis on le garde en mémoire.
 */
const parentDoc = (() => {
  try { return window.parent !== window ? window.parent.document : null; } catch (_) { return null; }
})();

const iconCache = new Map();
let probe = null;

async function mdiPath(name) {
  if (iconCache.has(name)) return iconCache.get(name);
  const job = (async () => {
    if (!parentDoc || !parentDoc.defaultView.customElements.get("ha-icon")) return "";
    if (!probe) {
      probe = parentDoc.createElement("div");
      probe.style.cssText = "position:fixed;left:-9999px;top:0;width:24px;height:24px;overflow:hidden;visibility:hidden";
      parentDoc.body.appendChild(probe);
    }
    const el = parentDoc.createElement("ha-icon");
    el.setAttribute("icon", name);
    probe.appendChild(el);
    try {
      for (let i = 0; i < 40; i++) {
        await new Promise((r) => setTimeout(r, 50));
        const svg = el.shadowRoot && el.shadowRoot.querySelector("ha-svg-icon");
        const path = svg && (svg.path || (svg.shadowRoot && svg.shadowRoot.querySelector("path") && svg.shadowRoot.querySelector("path").getAttribute("d")));
        if (path) return path;
      }
      return "";
    } finally {
      el.remove();
    }
  })();
  iconCache.set(name, job);
  return job;
}

const BASE_CSS = `:host{display:inline-flex;vertical-align:middle;box-sizing:border-box}*{box-sizing:border-box}`;

function define(name, cls) { if (!customElements.get(name)) customElements.define(name, cls); }

class HaSvgIcon extends HTMLElement {
  static get observedAttributes() { return ["path"]; }
  constructor() { super(); this.attachShadow({ mode: "open" }); this._path = ""; }
  get path() { return this._path; }
  set path(v) { this._path = v || ""; this._render(); }
  attributeChangedCallback(n, _o, v) { if (n === "path") { this._path = v || ""; this._render(); } }
  connectedCallback() { this._render(); }
  _render() {
    this.shadowRoot.innerHTML = `<style>${BASE_CSS}:host{width:var(--mdc-icon-size,24px);height:var(--mdc-icon-size,24px);fill:currentColor}svg{width:100%;height:100%;pointer-events:none;display:block}</style><svg viewBox="0 0 24 24" focusable="false"><path d="${this._path}"></path></svg>`;
  }
}

class HaIcon extends HTMLElement {
  static get observedAttributes() { return ["icon"]; }
  constructor() { super(); this.attachShadow({ mode: "open" }); this._icon = ""; }
  get icon() { return this._icon; }
  set icon(v) { this._icon = v || ""; this._render(); }
  attributeChangedCallback(n, _o, v) { if (n === "icon") { this._icon = v || ""; this._render(); } }
  connectedCallback() { this._render(); }
  async _render() {
    const name = this._icon;
    const css = `<style>${BASE_CSS}:host{width:var(--mdc-icon-size,24px);height:var(--mdc-icon-size,24px);fill:currentColor}svg{width:100%;height:100%;display:block}</style>`;
    if (!name || !name.startsWith("mdi:")) { this.shadowRoot.innerHTML = css; return; }
    const path = await mdiPath(name);
    if (name !== this._icon) return;
    this.shadowRoot.innerHTML = css + (path ? `<svg viewBox="0 0 24 24"><path d="${path}"></path></svg>` : "");
  }
}

const BUTTON_CSS = `${BASE_CSS}
:host{--_bg:transparent;--_fg:var(--primary-text-color);--_bd:transparent}
button{all:unset;box-sizing:border-box;display:inline-flex;align-items:center;justify-content:center;gap:8px;cursor:pointer;min-height:40px;padding:0 20px;border-radius:var(--ha-button-border-radius,20px);font:500 14px/1 var(--ha-font-family-body,Roboto,sans-serif);background:var(--_bg);color:var(--_fg);border:1px solid var(--_bd);transition:filter .15s}
:host([size="s"]) button{min-height:32px;padding:0 14px}
button:hover{filter:brightness(.96)}:host([disabled]) button{opacity:.4;pointer-events:none}
:host([variant="brand"]){--_bg:var(--primary-color);--_fg:var(--text-primary-color,#fff)}
:host([variant="brand"][appearance="plain"]){--_bg:transparent;--_fg:var(--primary-color)}
:host([variant="danger"]){--_bg:var(--error-color,#db4437);--_fg:#fff}
:host([variant="danger"][appearance="plain"]){--_bg:transparent;--_fg:var(--error-color,#db4437)}
:host([variant="neutral"]){--_bg:var(--secondary-background-color);--_fg:var(--primary-text-color)}
:host([variant="neutral"][appearance="plain"]){--_bg:transparent}
:host([appearance="outlined"]){--_bg:transparent;--_bd:var(--divider-color)}
::slotted([slot="start"]){margin-inline-start:-6px}`;

class HaButton extends HTMLElement {
  static get observedAttributes() { return ["disabled"]; }
  constructor() { super(); this.attachShadow({ mode: "open" }); this.shadowRoot.innerHTML = `<style>${BUTTON_CSS}</style><button part="base"><slot name="start"></slot><slot></slot><slot name="end"></slot></button>`; }
  get disabled() { return this.hasAttribute("disabled"); }
  set disabled(v) { this.toggleAttribute("disabled", Boolean(v)); }
  attributeChangedCallback() { const b = this.shadowRoot.querySelector("button"); if (b) b.disabled = this.disabled; }
}

class HaIconButton extends HTMLElement {
  static get observedAttributes() { return ["label", "disabled"]; }
  constructor() { super(); this.attachShadow({ mode: "open" }); this._path = ""; this._render(); }
  get path() { return this._path; }
  set path(v) { this._path = v || ""; this._render(); }
  get label() { return this.getAttribute("label") || ""; }
  set label(v) { this.setAttribute("label", v || ""); }
  attributeChangedCallback() { this._render(); }
  _render() {
    this.shadowRoot.innerHTML = `<style>${BASE_CSS}button{all:unset;cursor:pointer;width:var(--mdc-icon-button-size,40px);height:var(--mdc-icon-button-size,40px);border-radius:50%;display:inline-flex;align-items:center;justify-content:center;color:var(--icon-button-color,var(--secondary-text-color))}
      button:hover{background:rgba(127,127,127,.15)}svg{width:24px;height:24px;fill:currentColor}</style>
      <button aria-label="${this.label}" ${this.hasAttribute("disabled") ? "disabled" : ""}>${this._path ? `<svg viewBox="0 0 24 24"><path d="${this._path}"></path></svg>` : ""}<slot></slot></button>`;
  }
}

const ALERT_COLORS = { info: "var(--info-color,#039be5)", warning: "var(--warning-color,#ff9800)", error: "var(--error-color,#db4437)", success: "var(--success-color,#43a047)" };

class HaAlert extends HTMLElement {
  static get observedAttributes() { return ["alert-type", "title"]; }
  constructor() { super(); this.attachShadow({ mode: "open" }); this._render(); }
  attributeChangedCallback() { this._render(); }
  _render() {
    const type = this.getAttribute("alert-type") || "info";
    const c = ALERT_COLORS[type] || ALERT_COLORS.info;
    const title = this.getAttribute("title");
    this.shadowRoot.innerHTML = `<style>:host{display:block}.a{display:flex;gap:12px;align-items:flex-start;border-radius:8px;padding:12px 16px;border:1px solid ${c};background:color-mix(in srgb,${c} 14%,var(--card-background-color,#fff));color:var(--primary-text-color)}
      .t{font-weight:500}.dot{flex:none;width:8px;height:8px;border-radius:50%;background:${c};margin-top:7px}</style>
      <div class="a" role="alert"><span class="dot"></span><div>${title ? `<div class="t">${title}</div>` : ""}<slot></slot></div></div>`;
  }
}

class HaCard extends HTMLElement {
  static get observedAttributes() { return ["header", "outlined"]; }
  constructor() { super(); this.attachShadow({ mode: "open" }); this._render(); }
  get header() { return this.getAttribute("header") || ""; }
  set header(v) { this.setAttribute("header", v || ""); }
  attributeChangedCallback() { this._render(); }
  _render() {
    this.shadowRoot.innerHTML = `<style>:host{display:block;background:var(--ha-card-background,var(--card-background-color,#fff));border-radius:var(--ha-card-border-radius,12px);
      border:1px solid var(--ha-card-border-color,var(--divider-color,#e0e0e0));color:var(--primary-text-color);box-shadow:var(--ha-card-box-shadow,none);overflow:hidden}
      .h{padding:16px 16px 0;font:500 20px/1.3 var(--ha-font-family-body,Roboto,sans-serif)}</style>${this.header ? `<div class="h">${this.header}</div>` : ""}<slot></slot>`;
  }
}

class HaDialog extends HTMLElement {
  static get observedAttributes() { return ["open"]; }
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `<style>:host{display:none}:host([open]){display:block;position:fixed;inset:0;z-index:100}
      .b{position:absolute;inset:0;background:rgba(0,0,0,.5)}
      .p{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:min(560px,calc(100vw - 32px));max-height:calc(100vh - 48px);overflow:auto;display:flex;flex-direction:column;
        background:var(--card-background-color,#fff);color:var(--primary-text-color);border-radius:28px;box-shadow:0 12px 40px rgba(0,0,0,.35)}
      .c{flex:1;overflow:auto}</style><div class="b"></div><div class="p" role="dialog"><div class="c"><slot></slot></div><slot name="footer"></slot></div>`;
    this.shadowRoot.querySelector(".b").addEventListener("click", () => this._close());
    this._key = (e) => { if (e.key === "Escape" && this.open) this._close(); };
  }
  get open() { return this.hasAttribute("open"); }
  set open(v) { this.toggleAttribute("open", Boolean(v)); }
  attributeChangedCallback() { if (this.isConnected) { document.removeEventListener("keydown", this._key); if (this.open) document.addEventListener("keydown", this._key); } }
  disconnectedCallback() { document.removeEventListener("keydown", this._key); }
  _close() { this.open = false; this.dispatchEvent(new CustomEvent("closed", { bubbles: true, composed: true })); }
  close() { this._close(); }
}

class HaDialogFooter extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `<style>:host{display:flex;justify-content:flex-end;gap:8px;padding:12px 24px 20px}.s{margin-inline-end:auto}</style><span class="s"><slot name="secondaryAction"></slot></span><slot name="primaryAction"></slot>`;
  }
}

class HaInput extends HTMLElement {
  static get observedAttributes() { return ["label", "value", "placeholder", "type", "disabled", "hint"]; }
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._render();
  }
  get value() { const i = this.shadowRoot.querySelector("input"); return i ? i.value : (this.getAttribute("value") || ""); }
  set value(v) { const i = this.shadowRoot.querySelector("input"); if (i) i.value = v ?? ""; else this.setAttribute("value", v ?? ""); }
  attributeChangedCallback(n, _o, v) { const i = this.shadowRoot && this.shadowRoot.querySelector("input"); if (!i) return; if (n === "value") i.value = v ?? ""; else this._render(); }
  focus() { const i = this.shadowRoot.querySelector("input"); if (i) i.focus(); }
  _render() {
    const val = this.shadowRoot.querySelector("input") ? this.value : (this.getAttribute("value") || "");
    this.shadowRoot.innerHTML = `<style>:host{display:block}label{display:block;font:12px var(--ha-font-family-body,Roboto,sans-serif);color:var(--secondary-text-color);margin-bottom:4px}
      input{width:100%;padding:10px 12px;border:1px solid var(--divider-color,#ccc);border-radius:8px;background:var(--secondary-background-color,transparent);color:var(--primary-text-color);font:14px var(--ha-font-family-body,Roboto,sans-serif);outline:0}
      input:focus{border-color:var(--primary-color)}.h{font-size:12px;color:var(--secondary-text-color);margin-top:4px}</style>
      <label>${this.getAttribute("label") || ""}</label><input type="${this.getAttribute("type") || "text"}" placeholder="${this.getAttribute("placeholder") || ""}" ${this.hasAttribute("disabled") ? "disabled" : ""}>
      ${this.getAttribute("hint") ? `<div class="h">${this.getAttribute("hint")}</div>` : ""}`;
    const i = this.shadowRoot.querySelector("input");
    i.value = val;
    i.addEventListener("input", (e) => { e.stopPropagation(); this.dispatchEvent(new CustomEvent("input", { bubbles: true, composed: true })); });
    i.addEventListener("change", (e) => { e.stopPropagation(); this.dispatchEvent(new CustomEvent("change", { bubbles: true, composed: true })); });
  }
}

/** ha-form n'est utilisé qu'à un endroit : un formulaire simple piloté par `schema` (texte seulement). */
class HaForm extends HTMLElement {
  constructor() { super(); this.attachShadow({ mode: "open" }); }
  set schema(v) { this._schema = v; this._render(); }
  get schema() { return this._schema || []; }
  set data(v) { this._data = v; this._render(); }
  get data() { return this._data || {}; }
  _render() {
    this.shadowRoot.innerHTML = `<style>:host{display:block}</style>${this.schema.map((f) => `<ha-input label="${f.name || ""}" data-n="${f.name}"></ha-input>`).join("")}`;
    this.shadowRoot.querySelectorAll("ha-input").forEach((el) => {
      el.value = this.data[el.dataset.n] ?? "";
      el.addEventListener("input", () => {
        this._data = { ...this.data, [el.dataset.n]: el.value };
        this.dispatchEvent(new CustomEvent("value-changed", { detail: { value: this._data }, bubbles: true, composed: true }));
      });
    });
  }
}

define("ha-svg-icon", HaSvgIcon);
define("ha-icon", HaIcon);
define("ha-button", HaButton);
define("ha-icon-button", HaIconButton);
define("ha-alert", HaAlert);
define("ha-card", HaCard);
define("ha-dialog", HaDialog);
define("ha-dialog-footer", HaDialogFooter);
define("ha-input", HaInput);
define("ha-form", HaForm);
