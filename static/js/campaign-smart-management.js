(() => {
  "use strict";
  let active = null;
  const panel = () => document.querySelector("[data-smart-panel]");
  async function exchange(current, method, data) {
    if (!current || (active && (active.method === "POST" || method === "GET"))) return;
    // A user save takes precedence over passive refresh; never cancel a mutation.
    if (active) active.controller.abort();
    const job = {method, controller:new AbortController()};
    active = job;
    const submit = current.querySelector('button[type="submit"]');
    const radios = Array.from(current.querySelectorAll('input[name="mode"]:not(:disabled)'));
    const timeout = setTimeout(() => job.controller.abort(), 15000);
    if (method === "POST") {
      if (submit) submit.disabled = true;
      radios.forEach(r => r.disabled = true);
      current.setAttribute("aria-busy", "true");
    }
    try {
      const url = new URL(current.dataset.url, location.href);
      if (url.origin !== location.origin) throw new Error("origin");
      const response = await fetch(url.href, {
        method, credentials: "same-origin", cache: "no-store", redirect:"error", signal:job.controller.signal,
        headers: {"X-GramAds-Smart": "1"}, ...(data ? {body: data} : {})
      });
      if (!response.ok && response.status !== 422) throw new Error("request");
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      const next = doc.querySelector("[data-smart-panel]");
      if (active !== job || !next || !current.isConnected) return;
      if (method === "GET" && (document.hidden || document.querySelector("dialog[open]") || current.contains(document.activeElement) || current.dataset.dirty)) return;
      const hadFocus = current.contains(document.activeElement);
      current.replaceWith(next);
      if (window.lucide && typeof window.lucide.createIcons === "function") window.lucide.createIcons();
      if (method === "POST" && hadFocus) {
        const feedback = next.querySelector(".ga-smart-feedback");
        if (feedback) {feedback.tabIndex=-1;feedback.focus({preventScroll:true});}
      }
    } catch (_) {
      if (active === job && method === "POST" && current.isConnected) {
        const feedback = current.querySelector(".ga-smart-feedback");
        if (feedback) feedback.textContent = "نتیجه ذخیره مشخص نیست؛ وضعیت را دوباره بررسی کنید.";
      }
    } finally {
      clearTimeout(timeout);
      if (active === job) {
        active = null;
        if (current.isConnected && method === "POST") {
          current.removeAttribute("aria-busy");
          if (submit) submit.disabled = false;
          radios.forEach(r => r.disabled = false);
        }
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
    if (e.target.closest("[data-smart-advisor]")) {
      const tab=document.getElementById("campaign-tab-advisor");
      if(tab){tab.click();tab.focus({preventScroll:true});}
    }
  });
  window.setInterval(() => {
    const current = panel();
    if (document.hidden || document.querySelector("dialog[open]") || !current || !current.getClientRects().length || current.dataset.dirty || current.contains(document.activeElement)) return;
    exchange(current, "GET");
  }, 60000);
})();
