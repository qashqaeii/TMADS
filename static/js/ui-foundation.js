/* Shared confirmation dialog. Backend authorization and CSRF remain unchanged. */
(function () {
  "use strict";
  var dialog = null;
  var pending = null;
  var bypass = null;
  function boot() {
    dialog = document.getElementById("ui-confirmation");
    document.querySelectorAll("[data-dismiss-notice]").forEach(function (button) {
      button.hidden = false;
      button.addEventListener("click", function () {
        var notice = button.closest(".ui-notice");
        if (notice) notice.remove();
      });
    });
    if (!dialog || typeof dialog.showModal !== "function") return;
    window.tmadsConfirmReady = true;
    document.addEventListener("submit", function (event) {
      var form = event.target;
      if (!(form instanceof HTMLFormElement)) return;
      if (bypass === form) { bypass = null; return; }
      var source = event.submitter && event.submitter.dataset.confirmMessage ? event.submitter.dataset : form.dataset;
      if (!source.confirmMessage) return;
      event.preventDefault();
      if (dialog.open) return;
      if (!form.isConnected) return;
      pending = { form:form, submitter:event.submitter, focus:document.activeElement };
      dialog.querySelector("#ui-confirm-title").textContent = source.confirmTitle || "تأیید عملیات";
      dialog.querySelector("#ui-confirm-description").textContent = source.confirmMessage;
      var confirmButton = dialog.querySelector("[data-confirm-action]");
      confirmButton.textContent = source.confirmLabel || "تأیید";
      var primary = source.confirmTone === "primary";
      confirmButton.classList.toggle("btn-primary", primary);
      confirmButton.classList.toggle("btn-danger", !primary);
      dialog.classList.toggle("ui-dialog--primary", primary);
      dialog.returnValue = "cancel";
      try { dialog.showModal(); } catch (error) { pending = null; throw error; }
    }, true);
    dialog.addEventListener("cancel", function () { dialog.returnValue = "cancel"; });
    dialog.addEventListener("close", function () {
      var action = pending;
      pending = null;
      if (!action) return;
      if (dialog.returnValue === "confirm" && action.form.isConnected) {
        bypass = action.form;
        try {
          if (action.submitter && action.submitter.form === action.form) action.form.requestSubmit(action.submitter);
          else action.form.requestSubmit();
        } finally { bypass = null; }
      }
      if (action.focus && action.focus.isConnected) action.focus.focus();
    });
    dialog.addEventListener("click", function (event) {
      if (event.target !== dialog) return;
      var r = dialog.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close("cancel");
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();

/* Toast timing: errors and warnings remain until explicitly dismissed. */
(function () {
  "use strict";
  function bootToasts() {
    var stack = document.querySelector(".toast-stack");
    if (!stack) return;
    var header = document.querySelector(".app-main > .topbar");
    function position() {
      if (header) stack.style.setProperty("--ga-toast-top", Math.max(12, header.getBoundingClientRect().bottom + 8) + "px");
    }
    position();
    window.addEventListener("resize", position);
    if (header && window.ResizeObserver) new ResizeObserver(position).observe(header);
    stack.querySelectorAll(".toast").forEach(function (notice) {
      if (!notice.matches(".toast-success,.toast-info") || notice.matches(".toast-error,.toast-warning")) return;
      var remaining = 6500, started = 0, timer = null, hovered = false, focused = false;
      function pause() {
        if (timer !== null) { clearTimeout(timer); timer = null; remaining = Math.max(0, remaining - (Date.now() - started)); }
      }
      function resume() {
        if (timer !== null || hovered || focused || document.hidden || !notice.isConnected) return;
        started = Date.now();
        timer = setTimeout(function () { timer = null; notice.remove(); }, remaining);
      }
      notice.addEventListener("pointerenter", function () { hovered = true; pause(); });
      notice.addEventListener("pointerleave", function () { hovered = false; resume(); });
      notice.addEventListener("focusin", function () { focused = true; pause(); });
      notice.addEventListener("focusout", function (event) { if (!notice.contains(event.relatedTarget)) { focused = false; resume(); } });
      document.addEventListener("visibilitychange", function () { if (document.hidden) pause(); else resume(); });
      resume();
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bootToasts); else bootToasts();
})();
