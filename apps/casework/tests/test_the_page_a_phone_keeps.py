"""The visit page works with no signal because the phone keeps a copy of it (templates/casework/sw.js).

The copy is always the page as it was last opened: today's cases, today's date, and the person who is signed in now.
Signing out takes it off the phone. And it only ever stands in for this one page: whatever else the page asks, "am I
still signed in?" among it, is for the server to answer.

These run the real worker in node, on a phone made of stand-ins.
"""

import json
import re
import shutil
import subprocess

import pytest
from django.test import Client

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed"),
]

PHONE = r"""
const [WORKER, PAGE, BYE] = JSON.parse(process.argv[1]);
const SITE = "https://umi.test", VISIT = WORKER.match(/VISIT_URL = "([^"]+)"/)[1];
const at = r => new URL(typeof r === "string" ? r : r.url, SITE), stores = new Map(), asked = [], server = new Map();
let signal = true, clock = 1000;
Date.now = () => clock;
async function net(r) {
  const u = at(r);
  asked.push(u.pathname + u.search);
  if (!signal) throw new TypeError("Failed to fetch");
  const answer = server.get(u.href) || server.get(u.pathname + u.search) || server.get(u.pathname);
  return answer ? answer() : new Response("nothing here", { status: 404 });
}
class Store {
  constructor() { this.m = new Map(); }
  async put(r, a) { this.m.set(at(r).href, a); }
  async match(r) { const a = this.m.get(at(r).href); return a && a.clone(); }
  async delete(r) { return this.m.delete(at(r).href); }
  async addAll(list) {
    for (const u of list) { const a = await net(u); if (!a.ok) throw new TypeError("not ok"); await this.put(u, a); }
  }
}
const caches = {
  open: async n => { if (!stores.has(n)) stores.set(n, new Store()); return stores.get(n); },
  match: async r => { for (const s of stores.values()) { const a = await s.match(r); if (a) return a; } },
  keys: async () => [...stores.keys()],
  delete: async n => stores.delete(n),
};
const on = {}, self = {
  location: at(VISIT + "sw.js"), skipWaiting: async () => {}, clients: { claim: async () => {} },
  addEventListener: (name, f) => { on[name] = f; },
};
new Function("self", "caches", "fetch", "location", WORKER)(self, caches, net, self.location);
async function fire(name, request) {
  const waits = [];
  let answer = null;
  on[name]({ request, waitUntil: p => waits.push(p), respondWith: p => { answer = Promise.resolve(p); } });
  const out = answer && await answer.catch(() => null);
  for (const w of waits) await w;
  return { left_alone: !answer, says: out ? await out.clone().text() : null, out };
}
const open = path => fire("fetch", { url: SITE + path, method: "GET", mode: "navigate" });
const get = url => fire("fetch", { url: at(url).href, method: "GET", mode: "cors" });
const page = (who, status = 200, headers = {}) =>
  () => new Response(PAGE.replace('id="visit-form"', 'id="visit-form" data-of="' + who + '"'), { status, headers });
const whose = a => a.says && (a.says.match(/data-of="(\w+)"/) || [])[1];
const kept = a => a.says && (a.says.match(/<form[^>]* data-kept="(\d+)"/) || [])[1];
const SCRIPT = WORKER.match(/"([^"]*visit_offline[^"]*\.js)"/)[1];
server.set(SCRIPT, () => new Response("// the script"));
const start = async who => { server.set(VISIT, page(who)); await fire("install"); await fire("activate"); };
const say = o => console.log(JSON.stringify(o));
(async () => {
"""


@pytest.fixture
def phone(world, auth, u):
    client = auth(world.coord_u)
    worker, page = client.get(u("sw")).content.decode(), client.get(u("visit")).content.decode()
    bye = "\n".join(
        s for s in re.findall(r"<script nonce=[^>]*>(.*?)</script>", Client().get("/").content.decode(), re.S)
    )

    def run(steps):
        done = subprocess.run(
            ["node", "-e", PHONE + steps + "\n})();", json.dumps([worker, page, bye])],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert done.returncode == 0, done.stderr[-1500:]
        return json.loads(done.stdout)

    return run


def test_with_no_signal_it_is_the_page_as_last_opened(phone):
    """A note goes in under the name of whoever is signed in now, not of whoever opened the page first."""
    got = phone("""
      await start("Tom");
      server.set(VISIT, page("Marta"));
      const online = await open(VISIT);
      signal = false;
      say({ online: whose(online), no_signal: whose(await open(VISIT)) });
    """)
    assert got == {"online": "Marta", "no_signal": "Marta"}


def test_the_copy_says_it_is_one_and_since_when(phone):
    """So the page can put the right date in its box, and say which day its list of cases is from."""
    got = phone("""
      await start("Tom");
      signal = false;
      const first = kept(await open(VISIT));
      signal = true; clock = 5000;
      const online = kept(await open(VISIT)) || null;
      signal = false; clock = 9000;
      say({ first, online, later: kept(await open(VISIT)) });
    """)
    assert got == {"first": "1000", "online": None, "later": "5000"}


def test_the_copy_keeps_its_rules_about_scripts(phone):
    """The nonce in the page only works with the one in its header."""
    got = phone("""
      await start("Tom");
      const rules = { "Content-Security-Policy": "script-src 'nonce-abc'", "Content-Type": "text/html" };
      server.set(VISIT, page("Tom", 200, rules));
      await open(VISIT);
      signal = false;
      const copy = (await open(VISIT)).out;
      say([copy.status, copy.headers.get("Content-Security-Policy"), copy.headers.get("Content-Type")]);
    """)
    assert got == [200, "script-src 'nonce-abc'", "text/html"]


def test_only_the_plain_page_is_kept(phone):
    """Not the one that says "Visit saved to case …", not an error, not the way to the password page."""
    got = phone("""
      await start("Tom");
      const after = {};
      const then = async (name, path, answer) => {
        server.set(path, answer); await open(path);
        signal = false; after[name] = whose(await open(VISIT)); signal = true;
      };
      await then("saved", VISIT + "?saved=AB12", page("Saved"));
      await then("an error", VISIT, page("Broken", 500));
      await then("a redirect", VISIT, () => ({ ok: false, status: 0, clone() { return this; }, text: async () => "" }));
      await then("the list by itself", VISIT + "manifest.json", () => new Response("{}"));
      say(after);
    """)
    assert set(got.values()) == {"Tom"} and len(got) == 4


@pytest.mark.parametrize("status", [403, 404])
def test_the_copy_goes_when_the_page_is_not_theirs_any_more(phone, status):
    got = phone(f"""
      await start("Tom");
      server.set(VISIT, page("nobody", {status}));
      await open(VISIT);
      signal = false;
      say(whose(await open(VISIT)));
    """)
    assert got is None


def test_the_page_asks_the_server_itself(phone):
    """Only the server knows the answer to "am I still signed in?", and somebody writing a long note depends on it."""
    got = phone("""
      await start("Tom");
      server.set("/auth/still-here/", () => new Response("{}"));
      const seen = [], far = "https://elsewhere.test/static/a.js";
      for (const url of ["/auth/still-here/", "/auth/still-here/", VISIT + "manifest.json", far])
        seen.push((await get(url)).left_alone);
      say(seen);
    """)
    assert got == [True, True, True, True]


def test_the_sites_own_files_are_kept_but_never_a_broken_one(phone):
    got = phone("""
      await start("Tom");
      server.set("/static/css/a.css", () => new Response("gone wrong", { status: 500 }));
      await get("/static/css/a.css");
      server.set("/static/css/a.css", () => new Response("body {}"));
      const second = (await get("/static/css/a.css")).says;
      signal = false;
      say([second, (await get("/static/css/a.css")).says, (await get(SCRIPT)).says]);
    """)
    assert got == ["body {}", "body {}", "// the script"]


def test_the_old_copies_go(phone):
    got = phone("""
      const old = await caches.open("umi-casework-visit-v1");
      await old.put(VISIT, page("Old")());
      await start("Tom");
      say([await caches.keys().then(k => k.length), stores.has("umi-casework-visit-v1")]);
    """)
    assert got == [1, False]


def test_signing_out_takes_the_page_off_the_phone(phone):
    """The next page anybody sees after signing out is a signed-out one. Notes waiting to be sent are kept somewhere
    else, and stay."""
    got = phone("""
      await start("Tom");
      await caches.open("something-else");
      const noop = () => {}, el = { classList: { add: noop }, addEventListener: noop, querySelectorAll: () => [] };
      const document = { ...el, documentElement: el, body: el, getElementById: () => null };
      const window = { caches, addEventListener: noop, matchMedia: () => ({ matches: true }) };
      new Function("window", "document", "caches", "indexedDB", BYE)(window, document, caches, undefined);
      await new Promise(done => setTimeout(done, 20));
      signal = false;
      say([await caches.keys(), whose(await open(VISIT))]);
    """)
    assert got == [["something-else"], None]


def test_a_signed_in_page_leaves_it_alone(world, auth, u):
    assert "umi-casework-visit" not in auth(world.coord_u).get(u("list")).content.decode()


def test_the_page_says_when_it_was_made_and_by_which_clock(world, auth, u, settings):
    import time

    html = auth(world.coord_u).get(u("visit")).content.decode()
    form = re.search(r'<form id="visit-form"[^>]*>', html).group(0)
    made = int(re.search(r'data-made="(\d+)"', form).group(1))
    assert abs(made - time.time() * 1000) < 60_000
    assert f'data-zone="{settings.TIME_ZONE}"' in form
