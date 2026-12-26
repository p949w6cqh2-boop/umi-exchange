/*
 * Alpine components for the CSP build (CSP stage 2, option 303).
 *
 * Alpine's CSP build (static/js/alpine-csp.min.js) never compiles an expression into code, so the
 * page's Content-Security-Policy can refuse 'unsafe-eval'. It reads each directive's value as ONE
 * name in the component's scope: a property or getter is read, a method is called (an x-on handler
 * receives the event). So `x-show="open"` and `@click="toggle"` work, and `x-show="!open"`,
 * `@click="open = true"` or `x-model` do not: the name has to exist here.
 *
 * Server values reach a component through data- attributes on its x-data element (read in init),
 * never through template text inside an expression. tests/test_csp_alpine_build.py holds the line:
 * every template expression is one name, every x-data is registered below, every name is defined.
 *
 * This file must load BEFORE the Alpine script (both deferred, in order), so the alpine:init
 * listener exists when Alpine starts.
 */
document.addEventListener("alpine:init", function () {
  var Alpine = window.Alpine;

  // An "are you sure?" box: <dialog x-ref="box" class="umi-confirm">, named by its title. The browser's own dialog
  // sits above the whole page, closes with Escape, and tells a screen reader it opened. Cancel hides it, and so
  // does a click on the page behind.
  Alpine.data("confirmDialog", function () {
    var button = null;
    return {
      show: function (event) {
        var box = this.$refs.box;
        button = event.currentTarget;
        if (box.showModal) box.showModal();
        else box.setAttribute("open", ""); // a phone too old to know showModal
        // Start at the title. Left alone, the browser starts at the first button, and large text puts that far down.
        document.getElementById(box.getAttribute("aria-labelledby")).focus();
      },
      hide: function () {
        var box = this.$refs.box;
        if (box.close) box.close();
        else box.removeAttribute("open");
        button.focus(); // Safari doesn't go back by itself: a tap there never gave the button the focus
      },
    };
  });

  // A menu or panel that one button opens and closes.
  Alpine.data("disclosure", function () {
    return {
      open: false,
      toggle: function () {
        this.open = !this.open;
      },
      close: function () {
        this.open = false;
      },
      // After an htmx form inside the panel: close it and reload, but only if the request worked.
      closeAndReloadOnSuccess: function (event) {
        if (event.detail.successful) {
          this.open = false;
          window.location.reload();
        }
      },
      get ariaExpanded() {
        return this.open ? "true" : "false";
      },
      get iconClass() {
        return this.open ? "rotate-45" : "";
      },
    };
  });

  // A tag in the review queue: three panels (verify, reject, revoke), at most one open.
  Alpine.data("queueRow", function () {
    return {
      verifyOpen: false,
      rejectOpen: false,
      revokeOpen: false,
      toggleVerify: function () {
        this.verifyOpen = !this.verifyOpen;
        this.rejectOpen = false;
        this.revokeOpen = false;
      },
      toggleReject: function () {
        this.rejectOpen = !this.rejectOpen;
        this.verifyOpen = false;
        this.revokeOpen = false;
      },
      toggleRevoke: function () {
        this.revokeOpen = !this.revokeOpen;
        this.verifyOpen = false;
        this.rejectOpen = false;
      },
      closeVerify: function () {
        this.verifyOpen = false;
      },
      closeReject: function () {
        this.rejectOpen = false;
      },
      closeRevoke: function () {
        this.revokeOpen = false;
      },
    };
  });

  // A join code with a copy button. The code comes from data-code on the x-data element.
  Alpine.data("copyCode", function () {
    return {
      copied: false,
      code: "",
      init: function () {
        this.code = this.$el.dataset.code || "";
      },
      copy: function () {
        var self = this;
        navigator.clipboard.writeText(this.code);
        this.copied = true;
        setTimeout(function () {
          self.copied = false;
        }, 2000);
      },
      get notCopied() {
        return !this.copied;
      },
      get ariaLabel() {
        return this.copied ? "Copied!" : "Copy join code";
      },
      get buttonText() {
        return this.copied ? "Copied!" : "Copy code";
      },
    };
  });

  // A community's look: a preset, or the coordinator's own two colours, previewed live.
  // data-custom ("true"/"false"), data-preset-primary, data-preset-accent, data-custom-primary,
  // data-custom-accent on the form carry the saved state.
  Alpine.data("themePicker", function () {
    return {
      custom: false,
      pp: "",
      pa: "",
      mp: "",
      ma: "",
      init: function () {
        var d = this.$el.dataset;
        this.custom = d.custom === "true";
        this.pp = d.presetPrimary || "";
        this.pa = d.presetAccent || "";
        this.mp = d.customPrimary || "";
        this.ma = d.customAccent || "";
      },
      pickPreset: function (event) {
        this.pp = event.target.dataset.primary;
        this.pa = event.target.dataset.accent;
      },
      setCustom: function (event) {
        this.custom = event.target.checked;
      },
      setCustomPrimary: function (event) {
        this.mp = event.target.value;
      },
      setCustomAccent: function (event) {
        this.ma = event.target.value;
      },
      get previewStyle() {
        var primary = this.custom ? this.mp : this.pp;
        var accent = this.custom ? this.ma : this.pa;
        return "--umi-primary: " + primary + "; --umi-accent: " + accent;
      },
    };
  });

  // A picture picker: the chosen option's data-preview shows beside it. data-preview on the
  // x-data element is the saved picture ("" for none).
  Alpine.data("scenePreview", function () {
    return {
      preview: "",
      init: function () {
        this.preview = this.$el.dataset.preview || "";
      },
      pick: function (event) {
        this.preview = event.target.selectedOptions[0].dataset.preview;
      },
      get noPreview() {
        return !this.preview;
      },
    };
  });

  // The hub's first-steps card, which stays dismissed per community in this browser.
  // data-slug on the x-data element names the community.
  Alpine.data("firstSteps", function () {
    return {
      dismissed: false,
      key: "",
      init: function () {
        this.key = "umi:first-steps:" + this.$el.dataset.slug;
        try {
          this.dismissed = window.localStorage.getItem(this.key) === "1";
        } catch (e) {
          this.dismissed = false;
        }
      },
      dismiss: function () {
        this.dismissed = true;
        try {
          window.localStorage.setItem(this.key, "1");
        } catch (e) {
          // Storage refused (a private window): the card hides for this page view only.
        }
      },
      get visible() {
        return !this.dismissed;
      },
    };
  });

  // A character count under the first field inside the x-data element, live as the person types.
  Alpine.data("charCount", function () {
    return {
      count: 0,
      init: function () {
        var self = this;
        var field = this.$el.querySelector("input, textarea");
        if (!field) {
          return;
        }
        this.count = field.value.length;
        field.addEventListener("input", function () {
          self.count = field.value.length;
        });
      },
      get countClass() {
        return this.count > 200 ? "text-red-500" : "text-parish-ink/70";
      },
      get countText() {
        return this.count + "/200";
      },
    };
  });
});
