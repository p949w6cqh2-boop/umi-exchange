{% load static %}// UMI casework offline visit-capture service worker (design §3.6, item 4).
// Served from /c/<slug>/cases/visit/sw.js so its scope is limited to the visit
// routes: it can never cache the rest of the app. It keeps one page, the visit
// form, so a coordinator can open it with no connectivity. The form's list of
// cases is short codes + initials only; queued notes live in IndexedDB,
// managed by visit_offline.js, not here.
//
// The copy is always the page as last opened: its cases, its date and the
// person it belongs to, so a note goes in under the name of whoever is signed
// in now, on a shared tablet too. Signing out takes it away again (base.html).
"use strict";

var CACHE = "umi-casework-visit-v2";
var VISIT_URL = "{% url 'casework:visit' slug=community.slug %}";
var SCRIPT_URL = "{% static 'casework/visit_offline.js' %}";
var SITE_FILES = "{% get_static_prefix %}";

// The copy says that it is one, and since when by this phone's own clock, so
// visit_offline.js can put the right date in it and say how old its list is.
//
// `cache` was opened before the page was asked for. Somebody can sign out while
// it's still on its way. That takes the cache off the phone, and what is put
// into it afterwards is gone with it.
function keepPage(resp, cache) {
  return resp.text().then(function (html) {
    var copy = html.replace('id="visit-form"', 'id="visit-form" data-kept="' + Date.now() + '"');
    return cache.put(VISIT_URL, new Response(copy, { headers: resp.headers }));
  });
}

self.addEventListener("install", function (event) {
  event.waitUntil(
    caches.open(CACHE)
      .then(function (cache) {
        return cache.addAll([SCRIPT_URL])
          .then(function () { return fetch(VISIT_URL, { credentials: "same-origin" }); })
          .then(function (resp) { if (resp.ok && !resp.redirected) return keepPage(resp, cache); });
      })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches.keys()
      .then(function (keys) {
        return Promise.all(
          keys.filter(function (k) { return k !== CACHE; })
              .map(function (k) { return caches.delete(k); })
        );
      })
      .then(function () { return self.clients.claim(); })
  );
});

// The network's answer, or the copy when there is none, or none for eight
// seconds: with one bar of signal a page can take minutes to say it won't come.
function orTheCopy(answer, event) {
  event.waitUntil(answer.catch(function () {}));  // when it does come, it's still the newer one
  return new Promise(function (resolve, reject) {
    function copyOr(otherwise) {
      caches.match(VISIT_URL).then(function (copy) { if (copy) resolve(copy); else otherwise(); });
    }
    var timer = setTimeout(function () { copyOr(function () {}); }, 8000);
    answer.then(function (resp) { clearTimeout(timer); resolve(resp); }, function (lost) {
      clearTimeout(timer);
      copyOr(function () { reject(lost); });
    });
  });
}

// Opening the page: from the network, with the copy as the fallback when there
// is none. Saving a note: the same, once it's clear that it didn't get there.
// The site's own files (styles, fonts, scripts): from the phone, once they are
// there. Everything else, the POST sync and "am I still signed in?"
// (idle-timeout.js) included, is left to the network: only the server knows.
self.addEventListener("fetch", function (event) {
  var req = event.request;
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.method === "POST" && req.mode === "navigate" && url.pathname === VISIT_URL) {
    // A note on its way, the ordinary way. If it doesn't get there, or the site is down, the page comes back
    // instead of the browser's own error page: visit_offline.js put the note on the phone first, and sends it.
    event.respondWith(
      fetch(req).then(function (resp) {
        if (resp.status < 500) return resp;
        return caches.match(VISIT_URL).then(function (copy) { return copy || resp; });
      }, function (lost) {
        return caches.match(VISIT_URL).then(function (copy) { if (copy) return copy; throw lost; });
      })
    );
    return;
  }
  if (req.method !== "GET") return;
  if (req.mode === "navigate") {
    var opened = caches.open(CACHE);
    event.respondWith(
      orTheCopy(fetch(req).then(function (resp) {
        if (url.pathname === VISIT_URL && !url.search) {
          var page = resp.clone();
          if (resp.ok) {
            event.waitUntil(opened.then(function (cache) { return keepPage(page, cache); }));
          } else if (resp.status === 403 || resp.status === 404) {
            // Not theirs any more, so neither is the list of cases in the copy.
            event.waitUntil(opened.then(function (cache) { return cache.delete(VISIT_URL); }));
          }
        }
        return resp;
      }), event)
    );
    return;
  }
  if (url.pathname.indexOf(SITE_FILES) !== 0) return;
  event.respondWith(
    caches.match(req).then(function (hit) {
      if (hit) return hit;
      return fetch(req).then(function (resp) {
        if (resp.ok) {
          var copy = resp.clone();
          event.waitUntil(caches.open(CACHE).then(function (cache) { return cache.put(req, copy); }));
        }
        return resp;
      });
    })
  );
});
