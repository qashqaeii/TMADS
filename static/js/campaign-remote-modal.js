/* Native dialog; all mutations use the existing authenticated management endpoint. */
(function () {
  "use strict";
  const dialog = document.getElementById("campaign-remote-dialog");
  if (!dialog || typeof dialog.showModal !== "function") return;
  const content = dialog.querySelector("[data-remote-modal-content]");
  const feedback = dialog.querySelector("[data-remote-modal-feedback]");
  const heading = dialog.querySelector("#campaign-remote-dialog-title");
  const close = dialog.querySelector("[data-remote-modal-close]");
  let opener = null, busy = false, posting = false, controller = null, generation = 0;
  function setBusy(value, mutation) {
    busy = value; posting = value && mutation;
    content.setAttribute("aria-busy", String(value));
    close.disabled = posting;
    content.querySelectorAll("button[type=submit]").forEach(b => {
      if (value) { if (!b.disabled) { b.disabled = true; b.dataset.remoteBusy = "1"; } }
      else if (b.dataset.remoteBusy) { b.disabled = false; delete b.dataset.remoteBusy; }
    });
  }
  async function load(url, body) {
    if (busy) return;
    const id = ++generation;
    controller = new AbortController();
    const timeout = setTimeout(() => controller && controller.abort(), 30000);
    feedback.textContent = body ? "در حال بررسی درخواست…" : "در حال دریافت اطلاعات…";
    setBusy(true, !!body);
    try {
      const response = await fetch(url, {method:body?"POST":"GET",body:body||undefined,
        credentials:"same-origin",redirect:"error",cache:"no-store",signal:controller.signal,
        headers:{"X-GramAds-Modal":"remote-management","Accept":"text/html"}});
      if (!response.ok && response.status !== 422) throw new Error("response");
      const doc = new DOMParser().parseFromString(await response.text(),"text/html");
      const fragment = doc.querySelector("[data-remote-management-fragment]");
      if (!fragment) throw new Error("fragment");
      if (id !== generation || !dialog.open) return;
      content.replaceChildren(document.importNode(fragment,true));
      if (window.lucide && typeof window.lucide.createIcons === "function") window.lucide.createIcons();
      feedback.textContent = "";
      const result = content.querySelector("[role=alert],[role=status]");
      if (result) { result.tabIndex = -1; result.focus(); }
      else { heading.focus(); }
      content.scrollTop = 0;
    } catch (error) {
      if (id !== generation || !dialog.open) return;
      feedback.textContent = body ? "نتیجه درخواست مشخص نیست. پیش از ارسال مجدد، مودال را ببندید و تاریخچه درخواست‌ها را بررسی کنید." : "دریافت اطلاعات ناموفق بود. مودال را ببندید و دوباره باز کنید.";
      if (body) { content.replaceChildren(); }
    } finally {
      clearTimeout(timeout);
      if (id === generation) { controller = null; setBusy(false,false); }
    }
  }
  document.addEventListener("click", event => {
    const trigger = event.target.closest("[data-remote-modal-open]");
    if (!trigger || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (dialog.open) return;
    opener = trigger;
    dialog.classList.toggle("ga-budget-premium", trigger.dataset.remoteModalOpen === "budget");
    heading.textContent = trigger.dataset.remoteModalOpen === "budget" ? "مدیریت بودجه کمپین" : "مدیریت تبلیغ";
    content.replaceChildren(); feedback.textContent = "";
    dialog.showModal(); heading.focus();
    load(trigger.href);
  });
  content.addEventListener("click", event => {
    const back = event.target.closest("[data-remote-modal-back]");
    if (!back) return;
    event.preventDefault(); if (!busy) load(back.href);
  });
  content.addEventListener("invalid", event => {
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || !["increase-budget", "decrease-budget"].includes(input.id)) return;
    input.setCustomValidity("");
    const v = input.validity;
    if (v.badInput) input.setCustomValidity("لطفاً یک عدد معتبر وارد کنید.");
    else if (v.valueMissing) input.setCustomValidity("لطفاً مبلغ موردنظر را وارد کنید.");
    else if (v.rangeUnderflow) input.setCustomValidity(input.id === "increase-budget" ? "حداقل مبلغ ۱۰۰ هزار تومان است." : "حداقل اعتبار ۰٫۰۱ تون است.");
    else if (v.stepMismatch) input.setCustomValidity(input.id === "increase-budget" ? "مبلغ تومان باید عدد صحیح باشد." : "مقدار اعتبار را با حداکثر دو رقم اعشار وارد کنید.");
  }, true);
  content.addEventListener("input", event => {
    if (event.target instanceof HTMLInputElement) event.target.setCustomValidity("");
  });
  content.addEventListener("submit", event => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "post") return;
    event.preventDefault();
    if (busy) return;
    const body = new FormData(form);
    if (event.submitter && event.submitter.name) body.set(event.submitter.name,event.submitter.value);
    load(form.action,body);
  });
  close.addEventListener("click", () => { if (!posting) dialog.close(); });
  dialog.addEventListener("cancel", event => { if (posting) event.preventDefault(); });
  dialog.addEventListener("close", () => {
    generation++; if (controller) controller.abort(); controller=null;
    setBusy(false,false); content.replaceChildren(); feedback.textContent="";
    if (opener && opener.isConnected) opener.focus(); opener=null;
  });
})();
