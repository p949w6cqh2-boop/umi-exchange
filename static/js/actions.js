// Page actions that used to be inline onclick / onsubmit attributes. CSP stage 1 (option 303,
// 2026-12-12) took 'unsafe-inline' out of script-src, and a browser then refuses every inline
// handler and every javascript: link. One delegated listener per event covers the whole page,
// including content htmx swaps in later (the offer picker).
//
//   data-confirm="..."   on a form: ask before it submits. On a button: ask before its click
//                        does anything. Cancel stops the submit.
//   data-once            on a form: send it once. A second tap while the first send is on its way
//                        does nothing.
//   data-action="print"  print the page.
//   data-action="back"   go back a page; with no history to go back to, follow the link's href.
//   data-action="clear-closest" data-target="<selector>"
//                        empty the nearest enclosing element that matches the selector.
//
// Without JavaScript a confirm is skipped and the form posts, as before; the back link goes to
// its href and the print button does nothing.
(function () {
  "use strict";

  function refuse(event) {
    event.preventDefault();
    event.stopPropagation();
  }

  // How long a sent form stays sent. The answer replaces the page long before this; it only frees a
  // form whose answer never came.
  var ONCE_MS = 30000;

  // True when this form went out moments ago. A double tap on "Create account" used to send it
  // twice: the first send made the account and its page with the paper code, the second threw that
  // page away, and the code is shown only once. The button is not disabled, because a browser leaves
  // a disabled button's value out of what it sends.
  function alreadySent(form) {
    var now = Date.now();
    if (form.umiSentAt && now - form.umiSentAt < ONCE_MS) return true;
    form.umiSentAt = now;
    form.setAttribute("aria-busy", "true");
    // No answer came and the page is still here: the button works again, so it stops looking busy.
    setTimeout(function () {
      if (form.umiSentAt === now) form.removeAttribute("aria-busy");
    }, ONCE_MS);
    return false;
  }

  // Both listeners run in the capture phase, so a cancelled confirm stops the event before any
  // listener on the element itself (htmx's included) sees it.
  document.addEventListener(
    "submit",
    function (event) {
      var form = event.target;
      if (!form || !form.getAttribute) return;
      var message = form.getAttribute("data-confirm");
      if (message && !window.confirm(message)) {
        refuse(event);
        return;
      }
      if (form.hasAttribute("data-once") && alreadySent(form)) refuse(event);
    },
    true
  );

  // A form that htmx sends is still on the page when its answer says to go to another one. Until that
  // page comes, a tap would send it again, so from the answer on it is a form that has been sent.
  document.addEventListener("htmx:afterRequest", function (event) {
    var form = event.target;
    var xhr = event.detail && event.detail.xhr;
    if (!form || form.tagName !== "FORM" || !xhr || !xhr.getResponseHeader("HX-Redirect")) return;
    form.setAttribute("data-once", "");
    alreadySent(form);
  });

  // The Back button can bring a page back exactly as it was left, sent forms and all.
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) return;
    var forms = document.querySelectorAll("form[data-once]");
    for (var i = 0; i < forms.length; i++) {
      forms[i].umiSentAt = 0;
      forms[i].removeAttribute("aria-busy");
    }
  });

  document.addEventListener(
    "click",
    function (event) {
      var start = event.target;
      var el = start && start.closest ? start.closest("[data-confirm], [data-action]") : null;
      // A form's own data-confirm is asked on submit, above, not on every click inside it.
      if (!el || el.tagName === "FORM") return;

      var message = el.getAttribute("data-confirm");
      if (message && !window.confirm(message)) {
        refuse(event);
        return;
      }

      var box;
      switch (el.getAttribute("data-action")) {
        case "print":
          event.preventDefault();
          window.print();
          break;
        case "back":
          // A modified click (a new tab or window) keeps the link's ordinary meaning.
          if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) break;
          if (window.history.length > 1) {
            event.preventDefault();
            window.history.back();
          }
          break;
        case "clear-closest":
          event.preventDefault();
          box = el.closest(el.getAttribute("data-target"));
          if (box) box.textContent = "";
          break;
      }
    },
    true
  );
})();
