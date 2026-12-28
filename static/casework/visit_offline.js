/* Offline visit capture (design §3.6, item 4).
 * - Registers the scope-limited service worker.
 * - With no signal, takes the visit form's submit, keeps the note in IndexedDB
 *   (client_uuid = idempotency key), and says so. With a signal, the form goes
 *   the ordinary way, and IndexedDB has the note until the server has answered.
 * - On reconnect (or page load), POSTs the notes, each to its own community's
 *   /cases/sync/. "created"/"duplicate" clear a note. An "error" is kept with
 *   the note, and the page says in plain words why it didn't go in, with a way
 *   to open it again and a way to be rid of it. A 403 {"reauth": true} keeps
 *   everything and shows the way to the password page (4-hour rule).
 * Each note names its author (data-user-id): only the signed-in person's
 * notes are sent, and another account's stay for them (2026-10 bug hunt: a
 * shared parish tablet filed one coordinator's notes under the next).
 * The only PII kept is the note body the user typed into their own waiting
 * notes; it is encrypted at rest in IndexedDB with a non-extractable
 * AES-GCM key and decrypted only in memory, just before it is sent or opened
 * again. Beside it stand ids and the case's short code: no names, no initials. */
(function () {
  "use strict";
  var form = document.getElementById("visit-form");
  if (!form) return;

  var syncUrl = form.dataset.syncUrl;
  var swUrl = form.dataset.swUrl;
  var userId = form.dataset.userId || "";
  function isMine(draft) { return !!userId && draft.author === userId; }
  function box(name) { return form.querySelector('[name="' + name + '"]'); }
  var banner = document.getElementById("offline-banner");
  var bannerText = document.getElementById("offline-banner-text");
  var ageLine = document.getElementById("offline-age");
  var reauthLink = document.getElementById("offline-reauth-link");
  var stuckList = document.getElementById("offline-stuck");
  var stuckNote = document.getElementById("offline-stuck-note");
  var said = document.getElementById("offline-said");

  // ---- service worker (scope = .../cases/visit/) ----
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register(swUrl).catch(function () {});
  }

  // ---- tiny IndexedDB queue ----
  function openDb() {
    return new Promise(function (resolve, reject) {
      var req = indexedDB.open("casework-drafts", 2);
      req.onupgradeneeded = function () {
        var db = req.result;
        if (!db.objectStoreNames.contains("drafts")) {
          db.createObjectStore("drafts", { keyPath: "client_uuid" });
        }
        if (!db.objectStoreNames.contains("keys")) {
          db.createObjectStore("keys", { keyPath: "id" });
        }
      };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error); };
    });
  }
  function withStore(mode, fn) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction("drafts", mode);
        var out = fn(tx.objectStore("drafts"));
        tx.oncomplete = function () { resolve(out && out.result); };
        tx.onerror = function () { reject(tx.error); };
      });
    });
  }
  function allDrafts() {
    return openDb().then(function (db) {
      return new Promise(function (resolve) {
        var items = [];
        var cur = db.transaction("drafts").objectStore("drafts").openCursor();
        cur.onsuccess = function (e) {
          var c = e.target.result;
          if (c) { items.push(c.value); c.continue(); } else { resolve(items); }
        };
      });
    });
  }

  // ---- at-rest encryption for the note body (WebCrypto, non-extractable key) ----
  var subtle = window.crypto && window.crypto.subtle ? window.crypto.subtle : null;

  function getKey() {
    // Resolves to a non-extractable AES-GCM CryptoKey, creating + persisting one
    // on first use. Resolves null when WebCrypto is unavailable (e.g. an
    // insecure context) so capture degrades to plaintext rather than failing.
    if (!subtle) return Promise.resolve(null);
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var get = db.transaction("keys").objectStore("keys").get("draft-key");
        get.onsuccess = function () {
          if (get.result && get.result.key) { resolve(get.result.key); return; }
          subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"])
            .then(function (key) {
              return openDb().then(function (db2) {
                return new Promise(function (res, rej) {
                  var tx = db2.transaction("keys", "readwrite");
                  tx.objectStore("keys").put({ id: "draft-key", key: key });
                  tx.oncomplete = function () { res(key); };
                  tx.onerror = function () { rej(tx.error); };
                });
              });
            })
            .then(resolve, reject);
        };
        get.onerror = function () { reject(get.error); };
      });
    });
  }

  function encryptBody(text) {
    // -> {body_ct, body_iv} when crypto is available, else {body: text}.
    return getKey().then(function (key) {
      if (!key) return { body: text };
      var iv = window.crypto.getRandomValues(new Uint8Array(12));
      return subtle.encrypt({ name: "AES-GCM", iv: iv }, key, new TextEncoder().encode(text))
        .then(function (ct) { return { body_ct: ct, body_iv: iv }; });
    }).catch(function () { return { body: text }; });
  }

  function decryptBody(draft) {
    // -> plaintext string. Handles encrypted drafts and legacy plaintext ones.
    if (draft.body_ct == null) return Promise.resolve(draft.body || "");
    if (!subtle) return Promise.resolve("");  // can't recover without WebCrypto
    return getKey().then(function (key) {
      if (!key) return "";
      return subtle.decrypt({ name: "AES-GCM", iv: new Uint8Array(draft.body_iv) }, key, draft.body_ct)
        .then(function (pt) { return new TextDecoder().decode(pt); });
    });
  }

  function readBack(draft) {
    // -> the note's text, or null when this phone can't read it any more. One
    // such note used to stop every other one from being sent.
    return decryptBody(draft).then(function (text) { return text || null; }, function () { return null; });
  }

  function getCookie(name) {
    var m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }

  // ---- a number for each note ----
  var ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
  function newId() {
    if (crypto.randomUUID) return crypto.randomUUID();
    // iPhones before iOS 15.4 can't make one that way.
    var b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 15) | 64;
    b[8] = (b[8] & 63) | 128;
    return Array.prototype.map.call(b, function (x) { return (x + 256).toString(16).slice(1); }).join("")
      .replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, "$1-$2-$3-$4-$5");
  }
  function giveIds() {
    // A note such a phone kept before it was given one has none, and the server takes no note without.
    return allDrafts().then(function (all) {
      return Promise.all(all.filter(function (d) { return !ID.test(d.client_uuid); }).map(function (d) {
        var old = d.client_uuid;
        d.client_uuid = newId();
        return withStore("readwrite", function (s) { s.put(d); return s.delete(old); });
      }));
    });
  }

  // ---- the "When" box ----
  // Filled in by the server as it made the page. A page this phone has kept (sw.js marks it data-kept) was made a
  // while ago, so the box moves on by as long: the server's clock, this phone's stopwatch, the server's time zone.
  var keptAt = Number(form.dataset.kept) || 0;
  var since = keptAt || Date.now();
  function setWhen() {
    var part = {};
    new Intl.DateTimeFormat("en-US", {
      timeZone: form.dataset.zone, hourCycle: "h23",
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
    }).formatToParts(new Date(Number(form.dataset.made) + Date.now() - since))
      .forEach(function (p) { part[p.type] = p.value; });
    box("occurred_at").value = part.year + "-" + part.month + "-" + part.day + "T" + part.hour + ":" + part.minute;
  }
  function blank() { form.reset(); box("client_uuid").value = newId(); setWhen(); }  // ready for the next note
  function say(when, zone) {
    return when.toLocaleString("en-US", { timeZone: zone, month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  }

  // ---- what the page says about the notes on this phone ----
  // Why a note didn't go in: the server's word for it (SyncView in apps/casework/views.py), and ours.
  var WHY = {
    "case_closed": "This case is closed, so nothing new can go in. An admin can open it again, or you can take the note off your phone.",
    "consent_revoked": "The consent for this case was taken back or has run out, so nothing new can go in. Ask the case's coordinator, or take the note off your phone.",
    "forbidden": "You can't add notes to this case anymore. If that's a mistake, ask a coordinator.",
    "unknown case": "This community has no such case. If you're in another community too, it may be one of theirs: open the note, copy it, and write it there.",
    "body required": "There's nothing written in it.",
    "invalid occurred_at": "The date or time can't be right. Open the note and fix it.",
    "invalid duration_minutes": "The minutes can't be right. Open the note and fix them.",
    "invalid aid_value_cents": "The dollar amount can't be right. Open the note and fix it.",
    "duplicate client_uuid": "It's in already, under another case. You can take it off your phone.",
    "sent before": "It's in the case already, with other words. Open the case and amend it there, or take this one off your phone.",
    "not saved": "Something went wrong on our side. It's tried again each time you open this page.",
    "unreadable": "This phone can't read it anymore, so it can't be sent.",
  };
  // The box to start in when the note is opened again. For every other reason: the note itself.
  var FIX = {
    "invalid occurred_at": "occurred_at", "invalid duration_minutes": "duration_minutes",
    "invalid aid_value_cents": "aid_amount", "unknown case": "case",
  };

  var sending = false;  // notes are on their way right now
  var trouble = "";     // why the last try didn't get through: "", "failed", "signed out" or "password"
  var wentIn = 0;       // notes the server has taken since this page was opened
  var twice = false;    // one of them looks like a note that was there already

  function count(n) { return n === 1 ? "1 note" : n + " notes"; }

  function howOld() {  // of a page this phone has kept; a page straight from the server says nothing about it
    if (!keptAt) return "";
    return "This page is from " + say(new Date(keptAt), form.dataset.zone) +
      (navigator.onLine ? ". Load it again to see newer cases." : ", so cases opened after that aren't in the list.");
  }

  function tell(words) {
    var old = howOld(), aloud = words && old ? words + " " + old : words || old;
    banner.hidden = !aloud;
    bannerText.textContent = words;
    ageLine.textContent = old;
    ageLine.hidden = !old;
    if (said.textContent !== aloud) said.textContent = aloud;  // read aloud, once
  }

  function draw(all) {
    var mine = all.filter(isMine);
    var others = all.length - mine.length;
    var stuck = mine.filter(function (d) { return d.why; });
    var waiting = mine.length - stuck.length;
    var one = waiting === 1;
    var link = "";
    var words = [];
    if (wentIn) words.push(count(wentIn) + " went in.");
    if (twice) words.push("One looks like a note that was there already, so the case asks a coordinator to check.");
    if (!navigator.onLine) {
      words.push("No signal right now.", waiting
        ? count(waiting) + (one ? " is saved on this phone and goes in" : " are saved on this phone and go in") + " when you're back online."
        : "Save as usual: the note stays on this phone and goes in when you're back online.");
    } else if (waiting && (sending || leaving)) {
      words.push("Sending " + count(waiting) + "…");
    } else if (waiting) {
      words.push(count(waiting) + (one ? " is" : " are") + " waiting on this phone.");
      if (trouble === "password") link = "Confirm your password to send " + (one ? "it" : "them");
      else if (trouble === "signed out") link = "Sign in to send " + (one ? "it" : "them");
      else words.push((one ? "It" : "They") + " didn't go through just now. We'll try again in a moment, and each time you open this page.");
    }
    if (others) {
      words.push(count(others) + (others === 1 ? " was saved here by somebody else. It waits" : " were saved here by somebody else. They wait") +
        " for them to sign in, and never " + (others === 1 ? "goes" : "go") + " out under your name.");
    }
    if (stuck.length) words.push(count(stuck.length) + " didn't go in:");
    tell(words.join(" "));
    offer(link);
    drawStuck(stuck);
  }
  function offer(link) {  // the way to the password page, in these words, or nothing
    reauthLink.hidden = !link;
    reauthLink.textContent = link;
  }

  function nameOf(d) {
    var option = Array.prototype.filter.call(box("case").options, function (o) { return o.value === d.case_id; })[0];
    var code = d.case_code || (option ? codeOf(option) : "");
    var when = d.occurred_at ? new Date(d.occurred_at + "Z") : null;
    return (code ? "Case " + code : "A note") + (when && !isNaN(when) ? ", " + say(when, "UTC") : "") + ".";
  }
  function codeOf(option) { return option.textContent.split("·")[0].trim(); }  // the initials stay off the phone's list

  var drawn = "";
  function drawStuck(stuck) {
    var now = JSON.stringify(stuck.map(function (d) { return [d.client_uuid, d.why, d.occurred_at]; }));
    stuckList.hidden = !stuck.length;
    if (now === drawn) return;  // nothing new: whoever is on one of its buttons stays there
    drawn = now;
    stuckList.textContent = "";
    stuck.forEach(function (d) {
      var row = stuckNote.content.cloneNode(true);
      row.querySelector("[data-which]").textContent = nameOf(d);
      row.querySelector("[data-why]").textContent = WHY[d.why] || WHY["not saved"];
      row.querySelector("[data-open]").hidden = d.why === "unreadable";
      row.querySelector("[data-open]").addEventListener("click", function () { openNote(d); });
      row.querySelector("[data-drop]").addEventListener("click", function () { dropNote(d); });
      stuckList.appendChild(row);
    });
  }

  function refresh() { return allDrafts().then(draw).catch(function () {}); }

  // ---- a note that didn't go in: open it again, or be rid of it ----
  function writing(d) {  // something else than this note
    if (!box("body").value.trim() || box("client_uuid").value === d.client_uuid) return false;
    tell("Save the note you're writing first. Then open this one.");
    box("body").focus();
    return true;
  }
  function openNote(d) {
    if (writing(d)) return;
    if (!navigator.onLine) { tell("You can open it when you're back online."); return; }
    // Its words are shown only when the server says that whoever wrote them is here now, with the password given
    // lately: as on every other page of a case. A page kept on a phone can't know that by itself.
    trouble = "";
    ask(syncUrl, []).then(function (data) {
      if (data && data.author === userId) { if (!writing(d)) putBack(d); return; }
      tell(trouble === "failed" ? "That didn't go through. Try again in a moment." : "The note is still on this phone.");
      offer(trouble === "failed" ? "" : trouble === "password" ? "Confirm your password to open it" : "Sign in to open it");
    });
  }
  function putBack(d) {
    readBack(d).then(function (text) {
      var cents = d.aid_value_cents;
      form.reset();
      box("client_uuid").value = d.client_uuid;
      var known = Array.prototype.some.call(box("case").options, function (o) { return o.value === d.case_id; });
      box("case").value = known ? d.case_id : "";
      box("kind").value = d.kind;
      box("occurred_at").value = d.occurred_at;
      box("duration_minutes").value = d.duration_minutes || "";
      box("location_kind").value = d.location_kind;
      box("aid_amount").value = cents == null ? "" : (cents / 100).toFixed(2);
      box("co_visitor").value = d.co_visitor || "";
      box("body").value = text || "";
      form.querySelectorAll('input[name="actions"]').forEach(function (b) {
        b.checked = (d.actions || []).indexOf(b.value) >= 0;
      });
      box(FIX[d.why] || "body").focus();
    });
  }
  function dropNote(d) {
    if (!window.confirm("Take this note off your phone? It isn't saved anywhere else, so it'll be gone for good.")) return;
    withStore("readwrite", function (s) { return s.delete(d.client_uuid); }).then(refresh).then(function () {
      (banner.hidden ? box("case") : banner).focus();
    });
  }
  function setWhy(d, why) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction("drafts", "readwrite");
        var store = tx.objectStore("drafts");
        var get = store.get(d.client_uuid);
        // Taken off the phone while it was on its way: it stays off.
        get.onsuccess = function () { if (get.result) { get.result.why = why; store.put(get.result); } };
        tx.oncomplete = resolve;
        tx.onerror = function () { reject(tx.error); };
      });
    });
  }

  // ---- saving ----
  // A note sent the ordinary way has a copy on this phone (goOnline, below). It goes once the server has answered about
  // it: the page that comes back says "Visit saved" (?saved=), or is the form again with something to put right.
  function remember(id) { try { window.sessionStorage.setItem("umi-visit-sent", id); } catch (e) { /* no matter */ } }
  var cameBack = form.dataset.answered !== undefined ? box("client_uuid").value : null;  // the note this form is about
  function settled() {
    var id = null;
    try {
      id = window.sessionStorage.getItem("umi-visit-sent");
      window.sessionStorage.removeItem("umi-visit-sent");
    } catch (e) { /* no matter */ }
    if (!id || !(/[?&]saved=/.test(window.location.search) || cameBack === id)) return Promise.resolve();
    return withStore("readwrite", function (s) { return s.delete(id); });
  }

  function written(finalize) {  // the note in the form, but for its words
    var checked = [];
    form.querySelectorAll('input[name="actions"]:checked').forEach(function (el) {
      checked.push(el.value);
    });
    var picked = box("case").options[box("case").selectedIndex];
    var aid = parseFloat(box("aid_amount").value || "");
    return {
      client_uuid: box("client_uuid").value,
      author: userId,
      sync_url: syncUrl,
      case_id: box("case").value,
      case_code: picked ? codeOf(picked) : "",
      kind: box("kind").value,
      occurred_at: box("occurred_at").value,
      duration_minutes: box("duration_minutes").value || null,
      location_kind: box("location_kind").value,
      co_visitor: box("co_visitor").value || null,
      actions: checked,
      aid_value_cents: isNaN(aid) ? null : Math.round(aid * 100),
      finalize: finalize,
    };
  }
  function keep(note, body, onlyLocked) {
    // Its words are locked before they touch the disk. -> whether the phone has it now.
    return encryptBody(body).then(function (enc) {
      if (enc.body_ct) { note.body_ct = enc.body_ct; note.body_iv = enc.body_iv; }
      else if (onlyLocked) return false;
      else { note.body = enc.body; }
      return withStore("readwrite", function (s) { return s.put(note); }).then(function () { return true; });
    });
  }

  // With a signal the form goes the ordinary way. But one bar of it is a signal too, and then the note may never
  // arrive, or the answer to it may not. So the phone gets a copy first, under the same number, and keeps it until the
  // server has answered about it (settled, above). No answer: this page sends it from the phone, now or the next time.
  var STORE_WAIT = 1500, LONG = 5000, AGAIN = 30000, GIVE_UP = 60000;
  var leaving = false, slow = null, label = "";
  function wait(ms, then) { return window.setTimeout(then, ms); }
  function goOnline(note, body) {
    var gone = false;
    function go(onPhone) {
      if (gone) return;
      gone = true;
      form.querySelector('input[name="finalize"]').disabled = !note.finalize;  // form.submit() leaves the button out
      form.submit();
      if (!onPhone) { leaving = false; return; }  // its words are only in the form, so there they stay
      // The phone has it, so the form is empty from here on. A browser can come back to this page as it was left, or
      // fill it in again, and saved from there as well the same visit would be in the case twice.
      blank();
      form.inert = true;  // nobody starts the next note on a page that's about to go
      if (pressed) { label = pressed.textContent; pressed.textContent = "Saving…"; }
      slow = wait(LONG, function () { window.stop(); stay(); });
    }
    leaving = true;
    remember(note.client_uuid);
    wait(STORE_WAIT, function () { go(false); });  // some phones never answer about their storage
    keep(note, body, true).then(go, function () { go(false); });
  }
  function stay() {  // on this page after all, and from here on it's the phone that sends it
    window.clearTimeout(slow);
    return refresh().then(function () {
      if (leaving && pressed) pressed.textContent = label;
      form.inert = leaving = false;
      if (!banner.hidden) banner.focus();
      return flush();
    });
  }

  var pressed = null;  // the button. Before iOS 15.4 the submit itself doesn't say which.
  form.querySelectorAll('button[type="submit"]').forEach(function (b) {
    b.addEventListener("click", function () { pressed = b; });
  });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (leaving) return;  // pressed twice
    pressed = e.submitter || pressed;
    var body = box("body").value;
    var note = written(!!(pressed && pressed.name === "finalize"));
    if (navigator.onLine) { goOnline(note, body); return; }
    if (!note.case_id || !body.trim()) {
      tell("Pick a case and write a note before saving.");
      return;
    }
    keep(note, body).then(function () {
      blank();
      return refresh();
    }, function () {
      tell("This phone couldn't keep the note. Don't close this page: copy what you wrote, or save it here when you're back online.");
    }).then(function () {
      banner.scrollIntoView({ block: "center" });  // the button is at the bottom, and this is what it did
    });
  });

  // ---- sending ----
  var BATCH = 50;  // as many as SyncView reads at once
  var OURS = ["body_ct", "body_iv", "why", "case_code", "sync_url"];  // the phone's own, not the server's

  function addressOf(d) {
    // Its own community's, whichever one's page is open. Always on this site.
    return new URL(d.sync_url || syncUrl, window.location.href).pathname;
  }
  function batches(notes) {
    var by = {};
    notes.forEach(function (d) { (by[addressOf(d)] = by[addressOf(d)] || []).push(d); });
    var out = [];
    Object.keys(by).forEach(function (address) {
      for (var i = 0; i < by[address].length; i += BATCH) out.push([address, by[address].slice(i, i + BATCH)]);
    });
    return out;
  }
  function ask(address, drafts, byItself) {
    // -> what the server said, or null when it never got that far, and then `trouble` says why.
    var stop = window.AbortController ? new window.AbortController() : null;
    var timer = wait(GIVE_UP, function () { if (stop) stop.abort(); });
    var headers = { "Content-Type": "application/json", "X-CSRFToken": getCookie("csrftoken") };
    // Nobody has to be there for it, so it doesn't keep them signed in (apps/accounts/idle.py).
    if (byItself) headers["X-Umi-Background"] = "1";
    return fetch(address, {
      method: "POST",
      signal: stop ? stop.signal : undefined,
      credentials: "same-origin",
      headers: headers,
      body: JSON.stringify({ drafts: drafts }),
    }).then(function (resp) {
      if (resp.redirected) { trouble = "signed out"; return null; }
      if (resp.status === 403) {
        return resp.json().then(function (j) { trouble = j && j.reauth ? "password" : "failed"; return null; });
      }
      if (!resp.ok) { trouble = "failed"; return null; }
      return resp.json().then(function (data) {
        if (!data.author || data.author === userId) return data;
        trouble = "signed out";  // somebody else has signed in on this phone meanwhile
        return null;
      });
    }).catch(function () { trouble = "failed"; return null; }).then(function (data) {
      window.clearTimeout(timer);
      return data;
    });
  }
  function send(address, notes) {
    // Decrypt each body in memory and build a plain copy for the wire; what is stored keeps its ciphertext.
    return Promise.all(notes.map(readBack)).then(function (texts) {
      var going = [], wire = [], lost = [];
      notes.forEach(function (d, i) {
        if (texts[i] === null) { lost.push(setWhy(d, "unreadable")); return; }
        var out = { body: texts[i] };
        for (var k in d) { if (OURS.indexOf(k) < 0 && k !== "body") out[k] = d[k]; }
        going.push(d); wire.push(out);
      });
      return Promise.all(lost).then(function () { return wire.length ? ask(address, wire, true) : null; }).then(function (data) {
        var results = (data && data.results) || [];  // one for each, in their order
        return Promise.all(going.map(function (d, i) {
          var r = results[i];
          if (!r) return null;  // nothing was said about it: it waits
          if (r.status !== "created" && r.status !== "duplicate") return setWhy(d, r.error || "not saved");
          wentIn += 1;
          if (r.dup_warning) twice = true;
          return withStore("readwrite", function (s) { return s.delete(d.client_uuid); });
        }));
      });
    });
  }
  var again = null;
  function flush() {
    if (sending || leaving || !navigator.onLine) return Promise.resolve();
    sending = true;
    trouble = "";
    return giveIds().then(allDrafts).then(function (all) {
      draw(all);
      // Only this person's notes: another account's stay for them. And not the one open in the form: it's being
      // changed. The ones that didn't go in last time come last, so they never keep a new one waiting.
      var open = box("client_uuid").value;
      var mine = all.filter(function (d) { return isMine(d) && d.client_uuid !== open; });
      var order = mine.filter(function (d) { return !d.why; }).concat(mine.filter(function (d) { return d.why; }));
      return batches(order).reduce(function (before, b) {
        return before.then(function () { return trouble ? null : send(b[0], b[1]); });
      }, Promise.resolve());
    }).catch(function () { trouble = "failed"; }).then(function () {
      sending = false;
      window.clearTimeout(again);
      again = trouble === "failed" ? wait(AGAIN, flush) : null;  // for the others, somebody has to sign in first
      return refresh();
    });
  }

  function tryAgain() { return refresh().then(flush); }
  window.addEventListener("online", tryAgain);
  window.addEventListener("offline", refresh);
  // Out of a pocket: nobody told it about the signal meanwhile.
  document.addEventListener("visibilitychange", function () { if (document.visibilityState === "visible") tryAgain(); });
  // Back to this page as it was left, with the Back button.
  window.addEventListener("pageshow", function (e) { if (e.persisted) stay(); });
  box("client_uuid").value = newId();
  if (keptAt) setWhen();
  settled().catch(function () {}).then(tryAgain);
})();
