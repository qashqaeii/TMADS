(function () {
  "use strict";

  function node(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  }

  function variantText(entry) {
    if (typeof entry === "string") return entry;
    if (entry && typeof entry === "object" && typeof entry.text === "string") return entry.text;
    return "";
  }

  function variantAngle(entry) {
    if (entry && typeof entry === "object" && typeof entry.angle === "string") return entry.angle.trim();
    return "";
  }

  function renderCreative(root, payload, editor, status) {
    var limit = editor && editor.name === "cta_label" ? 24 : editor && editor.name === "website_name" ? 40 : 160;
    if (!editor || !Array.isArray(payload.variants)) return;
    payload.variants.forEach(function (entry, index) {
      var text = variantText(entry);
      if (!text) return;
      var angle = variantAngle(entry);
      var card = node("article", "tm-ai-option tm-ai-creative-option");
      var head = node("div", "tm-ai-option-head");
      var title = node("div", "tm-ai-option-title");
      title.append(node("strong", "", "پیشنهاد " + (index + 1).toLocaleString("fa-IR")));
      if (angle) title.append(node("span", "tm-ai-angle", angle));
      head.append(
        title,
        node("small", "", Array.from(text).length.toLocaleString("fa-IR") + " از " + limit.toLocaleString("fa-IR") + " نویسه")
      );
      var copy = node("p", "", text);
      var apply = node("button", "btn btn-ghost tm-ai-use-copy", "انتخاب متن ←");
      apply.type = "button";
      apply.addEventListener("click", function () {
        editor.value = text;
        editor.dispatchEvent(new Event("input", { bubbles: true }));
        editor.dispatchEvent(new Event("change", { bubbles: true }));
        status.textContent = "متن در پیش‌نویس قرار گرفت؛ قبل از ادامه حتماً بازبینی کنید.";
        var dialog = root.closest("dialog");
        if (dialog && dialog.open) dialog.close();
        editor.focus();
      });
      var meter = node("progress", "tm-ai-copy-meter");
      meter.max = limit; meter.value = Array.from(text).length;
      meter.setAttribute("aria-label", "میزان استفاده از ظرفیت متن");
      card.append(head, copy, meter, apply);
      root.append(card);
    });
  }

  function advisorAction(root, item) {
    var surface = root.closest("[data-tm-ai]");
    if (!surface) return null;
    var routes = {
      creative_test: ["ساخت نسخه آزمایشی", "creative"],
      targeting_review: ["بازبینی هدف‌گیری", "targeting"],
      delivery_review: ["تنظیم نسخه آزمایشی", "finance"],
      policy_review: ["بازبینی محتوا", "creative"],
      destination_review: ["بررسی مقصد تبلیغ", "creative"],
      outcome_review: ["بررسی آمار نتیجه", "analytics"],
      observe: ["مشاهده روند عملکرد", "analytics"],
      budget_review: ["مدیریت بودجه", "finance"],
      review_paused: ["بررسی وضعیت انتشار", "overview"]
    };
    if (!Object.prototype.hasOwnProperty.call(routes, item.id)) return null;
    var route = routes[item.id];
    var remote = surface.dataset.advisorManageUrl;
    if (remote && ["budget_review", "review_paused"].includes(item.id)) {
      var link = node("a", "btn btn-ghost btn-sm ga-advisor-execute", route[0]);
      link.href = remote + (item.id === "budget_review" ? "?scope=budget" : "");
      link.dataset.remoteModalOpen = item.id === "budget_review" ? "budget" : "management";
      link.setAttribute("aria-haspopup", "dialog");
      return link;
    }
    var button = node("button", "btn btn-ghost btn-sm ga-advisor-execute", route[0]);
    button.type = "button";
    var experiment = ["creative_test", "targeting_review", "delivery_review", "policy_review"].includes(item.id);
    button.addEventListener("click", function () {
      if (!experiment) {
        var tab = document.getElementById("campaign-tab-" + route[1]);
        if (tab) { tab.click(); tab.focus(); }
        return;
      }
      var dialog = node("dialog", "ui-dialog ga-advisor-experiment");
      dialog.setAttribute("aria-label", "آماده‌سازی نسخه آزمایشی");
      var heading = node("h3", "", route[0]);
      var explanation = node("p", "", "یک پیش‌نویس از کمپین فعلی ساخته می‌شود. تبلیغ اصلی، اعتبار و وضعیت انتشار آن تغییر نمی‌کند.");
      var steps = node("ol", "ga-advisor-experiment-steps");
      ["بررسی پیشنهاد", "اعتبارسنجی و ذخیره پیش‌نویس", "بازبینی و تکمیل در استودیو"].forEach(function (name) { steps.append(node("li", "", name)); });
      var proposed = null;
      if (item.id === "creative_test") {
        var field = node("label", "", "متن پیشنهادی تبلیغ");
        proposed = node("textarea", ""); proposed.maxLength = 160; proposed.rows = 4;
        proposed.value = typeof item.proposed_text === "string" ? item.proposed_text : "";
        proposed.placeholder = "متن تازه را وارد کن یا بعداً در استودیو تکمیل کن.";
        field.append(proposed);
        dialog.append(heading, explanation, field, steps);
      } else {
        dialog.append(heading, explanation, node("p", "", item.body), steps);
      }
      var status = node("p", "tm-ai-status"); status.setAttribute("role", "status");
      var footer = node("div", "ga-advisor-experiment-footer");
      var confirm = node("button", "btn btn-primary", "تأیید و ساخت پیش‌نویس");
      var cancel = node("button", "btn btn-ghost", "انصراف");
      confirm.type = cancel.type = "button";
      footer.append(confirm, cancel); dialog.append(status, footer);
      document.body.append(dialog);
      dialog.addEventListener("close", function () { dialog.remove(); button.focus(); });
      cancel.addEventListener("click", function () { dialog.close(); });
      dialog.addEventListener("cancel", function (event) { if (confirm.disabled) event.preventDefault(); });
      confirm.addEventListener("click", async function () {
        if (confirm.disabled) return;
        var csrf = surface.querySelector("[name=csrfmiddlewaretoken]");
        if (!csrf || !surface.dataset.advisorDuplicateUrl) { status.textContent = "مسیر ثبت در دسترس نیست."; return; }
        confirm.disabled = cancel.disabled = true;
        steps.children[0].dataset.state = "done"; steps.children[1].dataset.state = "active";
        status.textContent = "در حال اعتبارسنجی و ذخیره نسخه آزمایشی…";
        try {
          var data = new URLSearchParams({csrfmiddlewaretoken:csrf.value, advisor_action:item.id});
          if (proposed) data.set("proposed_text", proposed.value);
          var response = await fetch(surface.dataset.advisorDuplicateUrl, {method:"POST", body:data, credentials:"same-origin",headers:{Accept:"application/json"}});
          var result = await response.json();
          if (!response.ok || !result.ok) { status.textContent = result.message || "ثبت پیش‌نویس ناموفق بود."; confirm.disabled = cancel.disabled = false; return; }
          steps.children[1].dataset.state = "done"; steps.children[2].dataset.state = "active";
          status.textContent = result.message;
          var url = new URL(result.url, location.origin);
          if (url.origin !== location.origin) throw new Error("invalid redirect");
          var next = node("a", "btn btn-primary", "ادامه در استودیو"); next.href = url.href;
          footer.replaceChildren(next); cancel.disabled = false; footer.append(cancel); next.focus();
        } catch (_) {
          status.textContent = "نتیجه ثبت مشخص نیست؛ پیش از تلاش مجدد فهرست کمپین‌ها را بررسی کن.";
          cancel.disabled = false;
        }
      });
      dialog.showModal();
      cancel.focus();
    });
    return button;
  }

  function renderAnalysis(root, payload) {
    if (typeof payload.summary !== "string" || !Array.isArray(payload.actions)) return;
    var summary = node("article", "ga-unified-narrative");
    summary.append(node("h3", "ga-report-title", "تبلیغت چطور عمل کرده؟"));
    var paragraphs = Array.isArray(payload.paragraphs) ? payload.paragraphs : [payload.summary];
    paragraphs.forEach(function (paragraph, index) {
      if (typeof paragraph === "string") summary.append(node("p", index === 0 ? "ga-report-evidence" : "tm-ai-narrative-paragraph", paragraph));
    });
    if (payload.as_of) {
      var date = new Date(payload.as_of);
      if (!isNaN(date.getTime())) summary.append(node("small", "ga-report-source", "مرجع آمار: " + date.toLocaleString("fa-IR", {calendar:"persian",numberingSystem:"arabext",timeZone:"Asia/Tehran"})));
    }
    root.append(summary);
    var actions = node("section", "ga-unified-actions");
    actions.append(node("h3", "ga-report-title", "برای نتیجه بهتر، این کارها رو انجام بده"));
    var list = node("ol", "ga-report-action-list");
    payload.actions.slice(0, 3).forEach(function (item, index) {
      if (!item || typeof item.title !== "string" || typeof item.body !== "string") return;
      var row = node("li", "ga-unified-action");
      var number = node("span", "tm-ai-action-number", (index + 1).toLocaleString("fa-IR"));
      number.setAttribute("aria-hidden", "true");
      var body = node("div", "ga-report-action-copy");
      var title = node("div", "ga-unified-action-heading");
      title.append(node("strong", "", item.title));
      var priorities = {high:"اولویت بالا", medium:"اولویت متوسط", low:"اولویت پایین"};
      if (Object.prototype.hasOwnProperty.call(priorities, item.priority)) title.append(node("small", "ga-advisor-priority ga-advisor-priority--" + item.priority, priorities[item.priority]));
      body.append(title, node("p", "", item.body));
      var action = advisorAction(root, item);
      if (action) body.append(action);
      row.append(number, body);
      list.append(row);
    });
    actions.append(list);
    root.append(actions);
    root.append(node("small", "ga-report-source", "پیشنهادها فقط با انتخاب و تأیید تو اجرا می‌شن؛ تبلیغ اصلی خودکار تغییر نمی‌کنه."));
  }

  function renderPlanner(root, payload, form, status) {
    var plan = payload.plan;
    if (!plan || typeof plan.campaign_name !== "string" || typeof plan.target_type !== "string") return;
    var card = node("article", "tm-ai-option tm-ai-plan");
    var head = node("div", "tm-ai-option-head");
    head.append(
      node("strong", "", plan.campaign_name),
      node("span", "tm-ai-plan-target", plan.target_type_label || "پیشنهاد هدف‌گیری")
    );
    card.append(head);
    var grid = node("div", "tm-ai-plan-grid");
    [
      ["چرا این نوع تبلیغ؟", plan.reason],
      ["مخاطب هدف", plan.audience_summary],
      ["پیشنهاد برای متن تبلیغ", plan.creative_direction]
    ].forEach(function (item) {
      if (typeof item[1] !== "string" || !item[1]) return;
      var block = node("div", "tm-ai-plan-item");
      block.append(node("strong", "", item[0]), node("p", "", item[1]));
      grid.append(block);
    });
    if (grid.childElementCount) card.append(grid);
    if (Array.isArray(plan.missing_information) && plan.missing_information.length) {
      var missing = node("div", "tm-ai-plan-missing");
      missing.append(node("strong", "", "برای دقیق‌تر شدن، این‌ها را مشخص کنید"));
      var list = node("ul", "");
      plan.missing_information.forEach(function (item) {
        if (typeof item === "string" && item) list.append(node("li", "", item));
      });
      missing.append(list);
      card.append(missing);
    }
    var apply = node("button", "btn btn-primary", "اعمال نام و نوع نمایش");
    apply.type = "button";
    apply.addEventListener("click", function () {
      var name = form && form.querySelector('[name="campaign_name"]');
      var target = form && Array.from(form.querySelectorAll('[name="target_type"]')).find(function (input) {
        return input.value === plan.target_type;
      });
      if (!name || !target) {
        status.textContent = "فیلدهای پیش‌نویس برای اعمال پیشنهاد در دسترس نیستند.";
        return;
      }
      name.value = plan.campaign_name;
      name.dispatchEvent(new Event("input", { bubbles: true }));
      name.dispatchEvent(new Event("change", { bubbles: true }));
      target.checked = true;
      target.dispatchEvent(new Event("change", { bubbles: true }));
      status.textContent = "استراتژی روی پیش‌نویس اعمال شد؛ مقصد و جزئیات هدف‌گیری را خودتان کامل کنید.";
      var dialog = root.closest("dialog");
      if (dialog && dialog.open) dialog.close();
      name.focus();
    });
    card.append(apply);
    root.append(card);
  }

  function renderOptimization(root, payload) {
    if (typeof payload.summary !== "string" || !Array.isArray(payload.recommendations)) return;
    var summary = node("article", "tm-ai-option tm-ai-summary");
    summary.append(node("strong", "", "اولویت‌های پیشنهادی"), node("p", "", payload.summary));
    root.append(summary);
    var recommendations = node("div", "tm-ai-actions tm-ai-optimization-list");
    payload.recommendations.forEach(function (item) {
      if (!item || typeof item.title !== "string" || typeof item.reason !== "string") return;
      var card = node("article", "tm-ai-option tm-ai-optimization-item");
      var head = node("div", "tm-ai-option-head");
      head.append(
        node("strong", "", item.title),
        node("span", "tm-ai-priority tm-ai-priority--" + (item.priority || "medium"), item.priority_label || "پیشنهاد")
      );
      card.append(head, node("p", "", item.reason));
      if (item.next_step) {
        card.append(node("small", "tm-ai-hint tm-ai-next-step", "گام بعدی: " + item.next_step));
      }
      recommendations.append(card);
    });
    if (recommendations.childElementCount) root.append(recommendations);
  }

  function busyLabel(kind) {
    if (kind === "planner") return "در حال طراحی استراتژی…";
    if (kind === "creative") return "در حال نوشتن پیشنهادها…";
    if (kind === "analysis") return "در حال تحلیل عملکرد…";
    if (kind === "optimization") return "در حال اولویت‌بندی اقدام‌ها…";
    return "در حال آماده‌سازی…";
  }

  function readyStatus(kind, cached) {
    if (cached) return "نتیجه ذخیره‌شده نمایش داده شد؛ هزینه‌ای از کیف پولت کم نشد.";
    if (kind === "planner") return "استراتژی آماده است؛ قبل از اعمال بررسی کنید.";
    if (kind === "creative") return "سه زاویهٔ متن آماده است؛ یکی را انتخاب و بازبینی کنید.";
    if (kind === "analysis") return "";
    if (kind === "optimization") return "فرصت‌های بهینه‌سازی آماده است.";
    return "پیشنهاد آماده است؛ پیش از استفاده بررسی کنید.";
  }

  // Browser speech adapter; explicit opt-in, no automatic submission.
  function bindVoice(dialog, brief, generate) {
    var mic = dialog.querySelector("[data-ai-mic]");
    var cancel = dialog.querySelector("[data-ai-voice-cancel]");
    var status = dialog.querySelector("[data-ai-voice-status]");
    if (!mic || !brief || !cancel || !status) return;
    var Ctor = window.SpeechRecognition || window.webkitSpeechRecognition;
    var active = null, timer = null, base = "", finalText = "";
    function reset(message, abort) {
      var old = active; active = null; clearTimeout(timer);
      if (old && abort) { try { old.abort(); } catch (_) {} }
      mic.setAttribute("aria-pressed", "false");
      mic.querySelector("[data-ai-mic-label]").textContent = "شروع ورودی صوتی";
      mic.setAttribute("aria-label", "شروع ورودی صوتی"); mic.title = "شروع ورودی صوتی";
      cancel.hidden = true; generate.disabled = false;
      status.textContent = message || "";
    }
    mic.addEventListener("click", function () {
      if (active) { try { active.stop(); } catch (_) { reset("دوباره تلاش کنید.", true); } return; }
      if (brief.disabled || generate.disabled) return;
      if (!Ctor) { status.textContent = "مرورگر شما از فرمان صوتی پشتیبانی نمی‌کند؛ متن را تایپ کنید."; return; }
      base = brief.value; finalText = "";
      var rec;
      try { rec = new Ctor(); } catch (_) { status.textContent = "تشخیص گفتار در دسترس نیست."; return; }
      active = rec; rec.lang = "fa-IR"; rec.interimResults = true; rec.continuous = true;
      generate.disabled = true; cancel.hidden = false;
      mic.setAttribute("aria-pressed", "true");
      mic.querySelector("[data-ai-mic-label]").textContent = "پایان ضبط";
      mic.setAttribute("aria-label", "پایان ضبط"); mic.title = "پایان ضبط";
      status.textContent = "در انتظار میکروفون…";
      function arm(ms) { clearTimeout(timer); timer = setTimeout(function () { if (active === rec) reset("زمان گوش دادن پایان یافت؛ متن را بررسی کنید.", true); }, ms); }
      rec.onstart = function () { if (active === rec) { status.textContent = "دارم گوش می‌دهم…"; arm(15000); } };
      rec.onresult = function (event) {
        if (active !== rec) return;
        var interim = ""; finalText = "";
        for (var i = 0; i < event.results.length; i++) {
          var result = event.results[i];
          if (result.isFinal) finalText += result[0].transcript + " ";
          else interim += result[0].transcript;
        }
        brief.value = [base.trim(), finalText.trim()].filter(Boolean).join(" ").slice(0, brief.maxLength > 0 ? brief.maxLength : 800);
        brief.dispatchEvent(new Event("input", { bubbles: true }));
        status.textContent = interim || "دارم گوش می‌دهم…"; arm(15000);
      };
      rec.onerror = function (event) {
        if (active !== rec) return;
        var messages = {"not-allowed":"اجازه میکروفون داده نشد.","service-not-allowed":"سرویس گفتار مجاز نیست.","no-speech":"صدایی تشخیص داده نشد.","audio-capture":"میکروفون در دسترس نیست.","network":"ارتباط با سرویس گفتار برقرار نشد."};
        reset(messages[event.error] || "تشخیص گفتار متوقف شد؛ دوباره تلاش کنید.", true);
      };
      rec.onend = function () { if (active === rec) reset(finalText.trim() ? "" : "صدایی ثبت نشد؛ دوباره تلاش کنید.", false); };
      try { rec.start(); arm(15000); } catch (_) { reset("شروع میکروفون ممکن نیست.", true); }
    });
    cancel.addEventListener("click", function () { if (!active) return; brief.value = base; brief.dispatchEvent(new Event("input", { bubbles: true })); reset("فرمان صوتی لغو شد.", true); });
    dialog.addEventListener("close", function () { if (active) reset("", true); });
    window.addEventListener("pagehide", function () { if (active) reset("", true); });
  }

  var seenWalletReceipts = new Set();
  var walletAnimation = 0, debitAudio;
  function prepareDebitAudio() {
    try {
      if (localStorage.getItem("ga-ai-sound") === "off") return;
      var Audio = window.AudioContext || window.webkitAudioContext;
      if (!Audio) return;
      debitAudio = debitAudio || new Audio();
      debitAudio.resume().catch(function () {});
    } catch (_) {}
  }
  function playDebitAudio() {
    try {
      if (!debitAudio || debitAudio.state !== "running" || localStorage.getItem("ga-ai-sound") === "off") return;
      var t = debitAudio.currentTime;
      [660, 440].forEach(function (frequency, i) {
        var oscillator = debitAudio.createOscillator(), gain = debitAudio.createGain();
        var start = t + i * .085;
        oscillator.type = "sine"; oscillator.frequency.value = frequency;
        gain.gain.setValueAtTime(.001, start);
        gain.gain.exponentialRampToValueAtTime(.035, start + .025);
        gain.gain.exponentialRampToValueAtTime(.001, start + .18);
        oscillator.connect(gain); gain.connect(debitAudio.destination);
        oscillator.start(start); oscillator.stop(start + .19);
      });
    } catch (_) {}
  }
  function debitNotice(host, amount, format) {
    var notice = node("div", "ga-ai-debit-notice");
    var copy = node("div", "ga-ai-debit-copy");
    copy.append(node("strong", "", "درخواست هوشمند انجام شد"), node("small", "", "هزینه استفاده از هوش مصنوعی"));
    var sound = node("button", "ga-ai-debit-control");
    sound.type = "button";
    function syncSound() {
      var enabled = true;
      try { enabled = localStorage.getItem("ga-ai-sound") !== "off"; } catch (_) {}
      sound.textContent = enabled ? "صدا روشن" : "صدا خاموش";
      sound.setAttribute("aria-pressed", String(enabled));
    }
    syncSound();
    sound.addEventListener("click", function () {
      try { localStorage.setItem("ga-ai-sound", sound.getAttribute("aria-pressed") === "true" ? "off" : "on"); } catch (_) {}
      syncSound();
    });
    var close = node("button", "ga-ai-debit-control", "×");
    close.type = "button"; close.setAttribute("aria-label", "بستن اعلان");
    close.addEventListener("click", function () { notice.remove(); });
    notice.append(copy, node("bdi", "ga-ai-debit-amount", "−" + format.format(amount) + " تومان"), sound, close);
    host.append(notice);
    var timer = setTimeout(function () { notice.remove(); }, 6500);
    notice.addEventListener("focusin", function () { clearTimeout(timer); });
    notice.addEventListener("focusout", function () { clearTimeout(timer); timer = setTimeout(function () { notice.remove(); }, 6500); });
  }
  function showWalletReceipt(billing, root) {
    if (!billing || !Number.isSafeInteger(billing.available_irr) || billing.available_irr < 0 ||
        !Number.isSafeInteger(billing.charged_irr) || billing.charged_irr < 0) return;
    if (billing.transaction_id && seenWalletReceipts.has(billing.transaction_id)) return;
    if (billing.transaction_id) seenWalletReceipts.add(billing.transaction_id);
    var amount = billing.charged_irr / 10;
    var target = Math.floor(billing.available_irr / 10);
    var format = new Intl.NumberFormat("fa-IR", {maximumFractionDigits: 1});
    var balances = Array.from(document.querySelectorAll("[data-ai-wallet-balance]"));
    var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    cancelAnimationFrame(walletAnimation);
    var initial = balances.length ? Number(balances[0].textContent.replace(/[۰-۹٠-٩]/g, function (x) { return String(x.charCodeAt(0) - (x >= "۰" && x <= "۹" ? 0x06f0 : 0x0660)); }).replace(/[^0-9]/g, "")) : target;
    if (!Number.isSafeInteger(initial)) initial = target;
    function update(value) { balances.forEach(function (el) { el.textContent = format.format(value); }); }
    if (reduced || !amount) update(target);
    else {
      var start = performance.now();
      function tick(now) {
        var t = Math.min(1, (now - start) / 1200);
        update(Math.round(initial + (target - initial) * (1 - Math.pow(1 - t, 3))));
        if (t < 1) walletAnimation = requestAnimationFrame(tick);
      }
      walletAnimation = requestAnimationFrame(tick);
    }
    if (!amount) return;
    playDebitAudio();
    var receipt = node("div", "ga-ai-wallet-receipt", "−" + format.format(amount) + " تومان");
    var balance = balances.find(function (el) { var r = el.getBoundingClientRect(); return r.width && r.height && r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight; });
    var dialog = root.closest("dialog[open]") || root.querySelector("dialog[open]");
    if (balance && !dialog) {
      var rect = (balance.closest(".sidebar-foot__balance") || balance).getBoundingClientRect();
      receipt.style.left = (rect.left + rect.width / 2) + "px";
      receipt.style.top = Math.max(90, rect.top) + "px";
    } else {
      receipt.classList.add("ga-ai-wallet-receipt--fallback");
    }
    receipt.setAttribute("aria-hidden", "true");
    (dialog || document.body).append(receipt);
    debitNotice(dialog || document.body, amount, format);
    setTimeout(function () { receipt.remove(); }, reduced ? 4500 : 4800);
    var live = document.getElementById("ga-ai-wallet-announcement");
    if (!live) { live = node("div", "sr-only"); live.id = "ga-ai-wallet-announcement"; live.setAttribute("role", "status"); (dialog || document.body).append(live); }
    live.textContent = format.format(amount) + " تومان بابت هوش مصنوعی کسر شد. موجودی جدید " + format.format(target) + " تومان.";
  }

  function init(root) {
    var button = root.querySelector("[data-ai-generate]");
    var label = root.querySelector("[data-ai-label]");
    var status = root.querySelector("[data-ai-status]");
    var results = root.querySelector("[data-ai-results]");
    var form = root.closest("form") || root.querySelector("form");
    var csrf = form && form.querySelector("[name=csrfmiddlewaretoken]");
    var editor = form && form.querySelector('[name="ad_text"]');
    var brief = root.querySelector("[data-ai-brief]");
    var audience = root.querySelector("[data-ai-audience]");
    var goal = root.querySelector("[data-ai-goal]");

    if (!button || !label || !status || !results || !csrf || !root.dataset.aiUrl) return;
    [brief, audience, goal].filter(Boolean).forEach(function (field) {
      ["input", "change"].forEach(function (event) {
        field.addEventListener(event, function (e) { e.stopPropagation(); });
      });
    });
    root.hidden = false;
    var field = "ad_text";
    var style = "professional";
    var styleSelect = root.querySelector("[data-ai-style]");
    function styleLabel() {
      var selected = styleSelect && styleSelect.options[styleSelect.selectedIndex];
      return selected ? "ساخت ۳ پیشنهاد · " + selected.textContent.trim() : "ساخت ۳ پیشنهاد متن";
    }
    if (styleSelect) styleSelect.addEventListener("change", function(){
      style = styleSelect.value;
      label.textContent = styleLabel();
      results.hidden = true;
      results.replaceChildren();
      status.textContent = "";
    });
    var dialog = root.querySelector(".tm-ai-dialog");
    var launch = root.querySelector("[data-ai-open]");
    if (dialog && launch) {
      bindVoice(dialog, brief, button);
      var choices = Array.from(dialog.querySelectorAll("[data-ai-goal-choice]"));
      function syncChoices() { choices.forEach(function (choice) { choice.setAttribute("aria-pressed", String(goal.value === choice.dataset.aiGoalChoice)); choice.disabled = goal.disabled; }); }
      if (goal) { choices.forEach(function (choice) { choice.addEventListener("click", function () { if (goal.disabled) return; goal.value = choice.dataset.aiGoalChoice; goal.dispatchEvent(new Event("input", {bubbles:true})); }); }); goal.addEventListener("input", syncChoices); new MutationObserver(syncChoices).observe(goal, {attributes:true, attributeFilter:["disabled"]}); syncChoices(); }
      function openField(next) {
        if (button.disabled) return;
        field = next;
        results.hidden = true; results.replaceChildren(); status.textContent = "";
        label.textContent = styleLabel();
        if (!dialog.open) dialog.showModal();
        if (brief) brief.focus();
      }
      launch.addEventListener("click", function () { openField("ad_text"); });
      if (root.dataset.tmAi === "creative" && form) form.querySelectorAll("[data-creative-ai-field]").forEach(function (control) { control.addEventListener("click", function () { openField(control.dataset.creativeAiField); }); });
      dialog.querySelector("[data-ai-close]").addEventListener("click", function () { dialog.close(); });
      dialog.addEventListener("keydown", function (event) { if (event.key === "Enter" && event.target.matches("input")) event.preventDefault(); });
      if (brief) {
        var counter = node("small", "tm-ai-counter");
        var composer = brief.closest(".creative-composer");
        if (composer) composer.append(counter); else brief.after(counter);
        function count() { counter.textContent = brief.value.length.toLocaleString("fa-IR") + " از " + (brief.maxLength > 0 ? brief.maxLength : 800).toLocaleString("fa-IR") + " نویسه"; }
        brief.addEventListener("input", count); count();
      }
      [brief, audience, goal].filter(Boolean).forEach(function (field) {
        field.addEventListener("input", function () {
          if (!results.hidden) { results.hidden = true; results.replaceChildren(); status.textContent = "اطلاعات تغییر کرد؛ دوباره پیشنهاد بگیرید."; }
        });
      });
    }

    button.addEventListener("click", async function () {
      if (button.disabled) return;
      var kind = root.dataset.tmAi;
      if (kind === "planner" && (!brief || !brief.value.trim())) {
        status.textContent = "ابتدا توضیح کوتاهی از محصول یا خدمت بنویسید.";
        if (brief) brief.focus();
        return;
      }
      if (kind === "creative" && editor && !editor.value.trim() && brief && !brief.value.trim()) {
        status.textContent = "توضیح کوتاهی از محصول بنویسید تا متن ساخته شود.";
        brief.focus();
        return;
      }

      prepareDebitAudio();
      delete label.dataset.retry;
      var original = label.textContent;
      var lockedFields = [brief, audience, goal].filter(function (field) { return field && !field.disabled; });
      button.disabled = true;
      label.textContent = busyLabel(kind);
      root.setAttribute("aria-busy", "true");
      status.textContent = "در حال دریافت پیشنهاد حرفه‌ای…";
      results.hidden = true;
      results.replaceChildren();

      var data = new URLSearchParams();
      if (brief) data.set("brief", brief.value);
      if (audience) data.set("audience", audience.value);
      if (goal) data.set("goal", goal.value);
      if (editor) data.set("current", editor.value);
      if (kind === "creative") {
        var selectedEditor = form.querySelector('[name="' + field + '"]');
        if (selectedEditor) data.set("current", selectedEditor.value);
      }
      if (kind === "creative") { data.set("field", field); data.set("style", style); if (styleSelect) styleSelect.disabled = true; }
      data.set("csrfmiddlewaretoken", csrf.value);
      lockedFields.forEach(function (field) { field.disabled = true; });

      var controller = new AbortController();
      var timeout = setTimeout(function () { controller.abort(); }, 30_000);
      try {
        var response = await fetch(root.dataset.aiUrl, {
          method: "POST",
          body: data,
          credentials: "same-origin",
          signal: controller.signal,
          headers: { "Accept": "application/json" }
        });
        var payload = await response.json();
        if (!response.ok || !payload.ok) {
          var message = typeof payload.message === "string" ? payload.message.trim() : "";
          status.textContent = !message || /[A-Za-z]{3,}/.test(message)
            ? "دریافت پیشنهاد ممکن نیست؛ کمی بعد دوباره تلاش کنید."
            : message;
          if (kind === "creative") label.dataset.retry = "true";
          return;
        }

        showWalletReceipt(payload.billing, root);
        if (kind === "creative") renderCreative(results, payload, form.querySelector('[name="' + field + '"]'), status);
        if (kind === "analysis") renderAnalysis(results, payload);
        if (kind === "planner") renderPlanner(results, payload, form, status);
        if (kind === "optimization") renderOptimization(results, payload);

        if (!results.childElementCount) {
          status.textContent = "پیشنهاد قابل اتکایی دریافت نشد.";
          return;
        }
        results.hidden = false;
        if (dialog && dialog.open) results.scrollIntoView({block:"start", behavior:"auto"});
        if (kind !== "planner" || !status.textContent.includes("اعمال شد")) {
          status.textContent = payload.cached ? readyStatus(kind, true) : kind === "creative" ? results.childElementCount.toLocaleString("fa-IR") + " پیشنهاد آماده است؛ انتخاب و بازبینی کنید." : readyStatus(kind, false);

        }
      } catch (error) {
        status.textContent = controller.signal.aborted
          ? "زمان پاسخ‌گویی تمام شد؛ دوباره تلاش کنید."
          : "ارتباط با دستیار برقرار نشد. بدون دستیار ادامه دهید.";
      } finally {
        clearTimeout(timeout);
        lockedFields.forEach(function (field) { field.disabled = false; });
        button.disabled = false;
        if (styleSelect) styleSelect.disabled = false;
        label.textContent = label.dataset.retry ? "تلاش مجدد" : original;
        root.removeAttribute("aria-busy");
      }
    });
  }

  function boot() {
    document.querySelectorAll("[data-tm-ai]").forEach(init);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
