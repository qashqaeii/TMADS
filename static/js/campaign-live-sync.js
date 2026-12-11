/* Database-only live fragments. Never submit a form or request a Telegram refresh. */
(function () {
  "use strict";
  const busy = new WeakSet();
  const last = new WeakMap();
  async function poll(node) {
    if (busy.has(node) || document.hidden || !node.isConnected || !node.getClientRects().length ||
        node.closest('[aria-busy="true"]') || node.contains(document.activeElement)) return;
    if (node.dataset.gaPollKind === "snapshot" && document.querySelector("dialog[open]")) return;
    const interval = node.dataset.gaPollKind === "history" ? 8000 : 30000;
    if (Date.now() - (last.get(node) || 0) < interval) return;
    last.set(node, Date.now());
    busy.add(node);
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      const url = new URL(node.dataset.gaPollUrl, location.href);
      if (url.origin !== location.origin) return;
      const response = await fetch(url.href, {credentials:"same-origin", cache:"no-store",
        redirect:"error", signal:controller.signal, headers:{Accept:"text/html"}});
      if (!response.ok) return;
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      const next = doc.querySelector("[data-ga-poll-kind]");
      if (!next || next.dataset.gaPollKind !== node.dataset.gaPollKind ||
          next.dataset.gaPollVersion === node.dataset.gaPollVersion || !node.isConnected || !node.getClientRects().length ||
          node.closest('[aria-busy="true"]') || node.contains(document.activeElement)) return;
      if (node.dataset.gaPollKind === "snapshot" && document.querySelector("dialog[open]")) return;
      const replacement = document.importNode(next, true);
      // Do not reinitialize or replace the surrounding form/dialog.
      node.replaceWith(replacement);
      last.set(replacement, Date.now());
      if (replacement.dataset.gaPollKind === "snapshot") {
        const status = document.querySelector("[data-ga-live-campaign-status]");
        if (status) {
          status.className = "status status--pill status--compact " + replacement.dataset.campaignStatusClass;
          status.textContent = replacement.dataset.campaignStatus;
        }
      }
      if (window.lucide && typeof window.lucide.createIcons === "function") window.lucide.createIcons();
      if (window.tmadsRevealIn) window.tmadsRevealIn(replacement);
    } catch (error) {
      // Retain the last successful render. Never clear valid data on network failure.
    } finally { clearTimeout(timeout); busy.delete(node); }
  }
  function tick() {
    if (!document.hidden) document.querySelectorAll("[data-ga-poll-url]").forEach(poll);
  }
  setInterval(tick, 4000);
  document.addEventListener("visibilitychange", tick);
})();
