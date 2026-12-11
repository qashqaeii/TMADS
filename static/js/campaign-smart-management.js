(() => {
  "use strict";
  let busy = false;
  const panel = () => document.querySelector("[data-smart-panel]");
  async function exchange(current, method, data) {
    if (busy || !current) return;
    busy = true;
    const submit = current.querySelector('button[type="submit"]');
    if (submit) submit.disabled = true;
    current.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(current.dataset.url, {
        method, credentials: "same-origin", cache: "no-store",
        headers: {"X-GramAds-Smart": "1"}, ...(data ? {body: data} : {})
      });
      if (!response.ok && response.status !== 422) throw new Error("request");
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      const next = doc.querySelector("[data-smart-panel]");
      if (!next || !current.isConnected) throw new Error("fragment");
      // Polling must not overwrite a selection made while a request was in flight.
      if (method === "GET" && (current.contains(document.activeElement) || current.dataset.dirty)) return;
      current.replaceWith(next);
    } catch (_) {
      if (method === "POST" && current.isConnected) {
        const feedback = current.querySelector(".ga-smart-feedback");
        if (feedback) feedback.textContent = "نتیجه ذخیره مشخص نیست؛ وضعیت را دوباره بررسی کنید.";
      }
    } finally {
      busy = false;
      if (current.isConnected) {
        current.removeAttribute("aria-busy");
        if (submit) submit.disabled = false;
      }
    }
  }
  document.addEventListener("change", e => {
    if (e.target.matches('[data-smart-form] input[name="mode"]')) e.target.closest("[data-smart-panel]").dataset.dirty = "1";
  });
  document.addEventListener("submit", e => {
    const form = e.target.closest("[data-smart-form]");
    if (!form) return;
    e.preventDefault();
    exchange(form.closest("[data-smart-panel]"), "POST", new FormData(form));
  });
  document.addEventListener("click", e => {
    if (e.target.closest("[data-smart-advisor]")) document.getElementById("campaign-tab-advisor")?.click();
  });
  window.setInterval(() => {
    const current = panel();
    if (document.hidden || !current || !current.getClientRects().length || current.dataset.dirty || current.contains(document.activeElement)) return;
    exchange(current, "GET");
  }, 60000);
})();
