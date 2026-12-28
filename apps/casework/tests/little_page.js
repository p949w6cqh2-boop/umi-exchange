// The stand-in little_page.py runs in node. It ends open: the steps of one test come after it.
const [TREE, SCRIPT, GIVEN] = JSON.parse(require("fs").readFileSync(0, "utf8"));
const { webcrypto } = require("crypto");
let clock = 1766880000000;  // 2025-12-27, 7 in the evening in New York
Date.now = () => clock;
const kebab = k => "data-" + String(k).replace(/[A-Z]/g, c => "-" + c.toLowerCase());
let active = null;
class El {
  constructor(tag, a = {}, kids = []) {
    this.tag = tag; this.a = { ...a }; this.kids = []; this.on = {}; this.parent = null;
    kids.forEach(k => this.append(Array.isArray(k) ? new El(...k) : k));
    this.dataset = new Proxy({}, {
      get: (_, k) => this.a[kebab(k)], set: (_, k, v) => { this.a[kebab(k)] = String(v); return true; },
      deleteProperty: (_, k) => delete this.a[kebab(k)],
    });
    this.start();
  }
  start() {
    if (this.tag === "input") { this.checked = "checked" in this.a; this.value = this.a.value ?? (this.a.type === "checkbox" ? "on" : ""); }
    if (this.tag === "textarea") this.value = this.textContent.replace(/^\n/, "");
    if (this.tag === "select") {
      const all = this.querySelectorAll("option"), on = all.find(o => "selected" in o.a) || all[0];
      this.picked = on ? all.indexOf(on) : -1;
    }
  }
  get selectedIndex() { return this.picked; }
  get options() { return this.querySelectorAll("option"); }
  get value() {
    if (this.tag === "select") { const o = this.options[this.picked]; return o ? o.value : ""; }
    if (this.tag === "option") return this.a.value ?? this.textContent.trim();
    return this.v;
  }
  set value(x) {
    if (this.tag === "select") this.picked = this.options.findIndex(o => o.value === String(x)); else this.v = String(x);
  }
  get name() { return this.a.name || ""; }
  get id() { return this.a.id || ""; }
  get hidden() { return "hidden" in this.a; }
  set hidden(x) { if (x) this.a.hidden = ""; else delete this.a.hidden; }
  get disabled() { return "disabled" in this.a; }
  set disabled(x) { if (x) this.a.disabled = ""; else delete this.a.disabled; }
  get content() { return this; }
  get children() { return this.kids.filter(k => k instanceof El); }
  get textContent() { return this.kids.map(k => k instanceof El ? k.textContent : k).join(""); }
  set textContent(x) { this.kids = [String(x)]; }
  append(...nodes) {
    for (const n of nodes) {
      if (n instanceof El && n.tag === "#piece") { this.append(...n.kids); continue; }
      if (n instanceof El) n.parent = this;
      this.kids.push(n);
    }
  }
  appendChild(n) { this.append(n); return n; }
  replaceChildren(...nodes) { this.kids = []; this.append(...nodes); }
  cloneNode() {
    const kids = this.kids.map(k => k instanceof El ? k.cloneNode(true) : k);
    const copy = new El(this.tag === "template" ? "#piece" : this.tag, this.a);
    copy.append(...kids); copy.start(); return copy;
  }
  is(sel) {
    const m = sel.match(/^(\w+)?((?:#[\w-]+|\.[\w-]+|\[[^\]]+\]|:checked)*)$/);
    if (!m) throw new Error("the stand-in can't read this selector: " + sel);
    if (m[1] && m[1] !== this.tag) return false;
    return (m[2].match(/#[\w-]+|\.[\w-]+|\[[^\]]+\]|:checked/g) || []).every(p => {
      if (p === ":checked") return this.checked;
      if (p[0] === "#") return this.id === p.slice(1);
      if (p[0] === ".") return (this.a.class || "").split(/\s+/).includes(p.slice(1));
      const [, k, v] = p.match(/^\[([\w-]+)(?:="([^"]*)")?\]$/);
      return k in this.a && (v === undefined || this.a[k] === v);
    });
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = n => n.children.forEach(k => { if (k.is(sel)) out.push(k); if (k.tag !== "template") walk(k); });
    walk(this); return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  addEventListener(name, f) { (this.on[name] ||= []).push(f); }
  fire(name, more = {}) {
    const e = { target: this, stopped: false, preventDefault() { this.stopped = true; }, ...more };
    (this.on[name] || []).forEach(f => f(e)); return e;
  }
  click() { this.fire("click"); }
  focus() { active = this; }
  scrollIntoView() {}
  reset() { this.querySelectorAll("input").concat(this.querySelectorAll("textarea"), this.querySelectorAll("select")).forEach(b => b.start()); }
  submit() {  // the form leaves: what a browser would put in it, and how many notes the phone had by then
    this.sent = (this.sent || 0) + 1; this.onPhone = phone.drafts.size; this.took = {};
    for (const b of ["input", "textarea", "select"].flatMap(t => this.querySelectorAll(t)))
      if (b.name && !b.disabled && (b.a.type !== "checkbox" || b.checked)) this.took[b.name] = b.value;
  }
}

// What stays on the phone between two openings of the page.
const phone = { drafts: new Map(), keys: new Map(), session: new Map(), broken: false };
let busy = 0;  // what the phone still has to come back to: its storage, and the locking of a note's words
const later = f => { busy++; setTimeout(() => { busy--; f(); }, 0); };
const indexedDB = { open() {
  const r = {};
  if (phone.hangs) return r;
  later(() => {
    if (phone.broken) { r.error = new Error("no room"); r.onerror && r.onerror(); return; }
    r.result = { objectStoreNames: { contains: () => true }, transaction(names) {
      const tx = { left: 0 };
      const ask = f => {
        const q = {}; tx.left++;
        later(() => { q.result = f(); q.onsuccess && q.onsuccess({ target: q }); if (!--tx.left) later(() => tx.oncomplete && tx.oncomplete()); });
        return q;
      };
      tx.objectStore = name => {
        const m = phone[name], key = name === "keys" ? "id" : "client_uuid", copy = x => name === "keys" || !x ? x : structuredClone(x);
        return {
          put: x => { const own = copy(x); return ask(() => { m.set(own[key], own); }); },
          get: k => ask(() => copy(m.get(k))), delete: k => ask(() => { m.delete(k); }),
          openCursor() {
            const all = [...m.values()].map(copy), q = {}; let i = 0; tx.left++;
            const step = () => later(() => {
              q.result = i < all.length ? { value: all[i++], continue: step } : null;
              q.onsuccess && q.onsuccess({ target: q });
              if (!q.result && !--tx.left) later(() => tx.oncomplete && tx.oncomplete());
            });
            step(); return q;
          },
        };
      };
      later(() => { if (!tx.left) tx.oncomplete && tx.oncomplete(); });
      return tx;
    } };
    r.onsuccess && r.onsuccess();
  });
  return r;
} };

const locking = new Proxy(webcrypto.subtle, {
  get: (real, name) => async (...a) => { busy++; try { return await real[name](...a); } finally { busy--; } },
});
// Until the phone has nothing left to do, by count and not by the clock: a machine can be slower than any clock allows.
const rest = async () => { do await new Promise(done => setTimeout(done, 1)); while (busy); };
const posted = [];
const asks = [];  // every question put to the server: how many notes went with it, and its headers
let signed_in = null;  // who the server takes this phone for: whoever opened the page, until a test says otherwise
let answer = () => ({ results: [] });  // what the server says to a batch: an object, or a whole response of its own
async function fetchIt(url, how = {}) {
  if (how.method !== "POST") return { ok: true, status: 200, json: async () => ({}) };
  const drafts = JSON.parse(how.body).drafts;
  asks.push({ notes: drafts.length, headers: how.headers });
  if (drafts.length) posted.push({ url: String(url), drafts, token: how.headers["X-CSRFToken"] });
  const given_up = new Promise((_, no) => how.signal && how.signal.addEventListener("abort", () => no(new Error("given up"))));
  const a = await Promise.race([answer(drafts, String(url)), given_up]);
  return a && a.whole ? { ok: a.status < 400, redirected: false, json: async () => { throw new SyntaxError("not JSON"); }, ...a }
                      : { ok: true, status: 200, redirected: false, json: async () => ({ author: signed_in, ...a }) };
}
const every = status => drafts => ({ results: drafts.map(d => ({ client_uuid: d.client_uuid, ...status })) });

// Opens the page once, on this phone. What it returns is what a person could see and touch.
async function visit({ online = true, search = "", kept = null, made = null, yes = true, uuid = true, locks = true,
                       tree = TREE, user = null, filled = {}, number = null } = {}) {
  const doc = new El(...tree), form = doc.querySelector("#visit-form"), on = {}, asked = [];
  let timers = [], stopped = 0;
  if (kept) form.dataset.kept = kept;
  if (user) form.dataset.userId = user;
  form.dataset.made = String(made ?? clock);
  signed_in = form.dataset.userId;
  if (GIVEN.when) { const w = doc.querySelector('[name="occurred_at"]'); w.a.value = GIVEN.when; w.start(); }
  // What a browser fills in by itself when it comes back to a page it had let go of.
  for (const [k, v] of Object.entries(filled)) form.querySelector('[name="' + k + '"]').value = v;
  const crypto = { getRandomValues: a => webcrypto.getRandomValues(a), ...(locks ? { subtle: locking } : {}),
                   ...(uuid ? { randomUUID: () => { const n = number || webcrypto.randomUUID(); number = null; return n; } } : {}) };
  const navigator = { onLine: online, serviceWorker: { register: async () => {} } };
  const location = { search, href: "https://umi.test" + GIVEN.path + search, origin: "https://umi.test", pathname: GIVEN.path };
  const sessionStorage = {
    getItem: k => phone.session.get(k) ?? null, setItem: (k, v) => phone.session.set(k, String(v)), removeItem: k => phone.session.delete(k),
  };
  const window = {
    crypto, location, sessionStorage, confirm: words => { asked.push(words); return yes; },
    addEventListener: (name, f) => { (on[name] ||= []).push(f); },
    setTimeout: (f, ms) => { timers.push([ms, f]); return f; }, clearTimeout: f => { timers = timers.filter(t => t[1] !== f); },
    AbortController, stop: () => { stopped++; },
  };
  const document = {
    visibilityState: "visible", addEventListener: window.addEventListener,
    cookie: "csrftoken=abc", getElementById: id => doc.querySelector("#" + id), querySelector: s => doc.querySelector(s),
    get activeElement() { return active; },
  };
  new Function("window", "document", "navigator", "fetch", "indexedDB", "location", "sessionStorage", "crypto", SCRIPT)(
    window, document, navigator, fetchIt, indexedDB, location, sessionStorage, crypto);
  await rest();
  const box = name => form.querySelector('[name="' + name + '"]');
  const happen = async (name, more = {}) => { (on[name] || []).forEach(f => f(more)); await rest(); };
  const tidy = t => t.replace(/\s+/g, " ").trim();
  const button = finalize => form.querySelectorAll("button").find(b => (b.name === "finalize") === finalize);
  return {
    doc, form, box, asked, navigator, button,
    label: finalize => tidy(button(finalize).textContent), stopped: () => stopped,
    says: () => doc.querySelector("#offline-banner").hidden ? "" : tidy(doc.querySelector("#offline-banner-text").textContent),
    age: () => { const a = doc.querySelector("#offline-age"); return !a || a.hidden ? "" : tidy(a.textContent); },
    aloud: () => tidy(doc.querySelector("#offline-said").textContent),
    listen: () => {  // all that a screen reader says from now on
      const line = doc.querySelector("#offline-said"), own = Object.getOwnPropertyDescriptor(El.prototype, "textContent"), heard = [];
      Object.defineProperty(line, "textContent", { get: () => own.get.call(line), set: x => { heard.push(tidy(x)); own.set.call(line, x); } });
      return heard;
    },
    link: () => { const a = doc.querySelector("#offline-reauth-link"); return a.hidden ? null : tidy(a.textContent); },
    stuck: () => doc.querySelector("#offline-stuck").hidden ? [] : doc.querySelector("#offline-stuck").children.map(li => tidy(li.querySelector("p").textContent)),
    press: async (which, i = 0) => { doc.querySelector("#offline-stuck").children[i].querySelector("[data-" + which + "]").click(); await rest(); },
    write: async ({ actions = [], finalize = true, tells = true, ...values }) => {
      for (const [k, v] of Object.entries(values)) box(k).value = v;
      form.querySelectorAll('input[name="actions"]').forEach(b => { b.checked = actions.includes(b.value); });
      button(finalize).click();
      const e = form.fire("submit", tells ? { submitter: button(finalize) } : {});  // before iOS 15.4 it doesn't say
      await rest(); return e.stopped;
    },
    signal: async there => { navigator.onLine = there; await happen(there ? "online" : "offline"); },
    look: async (there = true) => { document.visibilityState = there ? "visible" : "hidden"; await happen("visibilitychange"); },
    back: () => happen("pageshow", { persisted: true }),
    timers: () => timers.map(t => t[0]),
    later: async ms => {  // that much time goes by with the page open
      const due = timers.filter(t => t[0] <= ms); timers = timers.filter(t => t[0] > ms);
      due.forEach(t => t[1]()); await rest();
    },
    values: () => Object.fromEntries(["case", "kind", "occurred_at", "duration_minutes", "location_kind", "aid_amount", "co_visitor", "body", "client_uuid"].map(n => [n, box(n).value])),
    ticked: () => form.querySelectorAll('input[name="actions"]:checked').map(b => b.value),
    focused: () => active && active.name,
  };
}
const waiting = () => [...phone.drafts.values()];
const say = o => console.log(JSON.stringify(o));
(async () => {
