(function () {
  function debounce(fn, ms) {
    var t;
    return function () {
      clearTimeout(t);
      var args = arguments;
      var self = this;
      t = setTimeout(function () {
        fn.apply(self, args);
      }, ms);
    };
  }

  function dispatchInput(el) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function initAutosave(form) {
    var url = form.getAttribute("data-autosave-url");
    var status = document.getElementById("draft-save-status");
    var revisionInput = form.querySelector('input[name="draft_revision"]');
    if (!url || !status || !revisionInput) return;
    var timer = null, pending = null, dirty = false, leaving = false, conflicted = false;

    function show(message, state) {
      status.textContent = message;
      status.dataset.state = state;
    }
    function queue() {
      clearTimeout(timer);
      if (!leaving && !conflicted) timer = setTimeout(save, 1800);
    }
    function save() {
      if (pending || leaving || !dirty || conflicted) return;
      dirty = false;
      show("در حال ذخیره…", "pending");
      var data = new FormData(form);
      data.delete("creative_media");
      data.set("action", "save_draft");
      pending = fetch(url, {method: "POST", body: data, credentials: "same-origin",
        headers: {"X-Requested-With": "XMLHttpRequest"}})
        .then(function(r) {return r.json().then(function(body) {return {ok:r.ok, code:r.status, body:body};});})
        .then(function(res) {
          if (!res.ok) {
            conflicted = res.code === 409;
            show(res.body.message || "ذخیره انجام نشد", "error");
            return false;
          }
          revisionInput.value = res.body.revision;
          var media = form.querySelector('input[name="creative_media"]');
          show(media && media.files.length ? "متن ذخیره شد؛ فایل با ذخیره دستی ثبت می‌شود." :
            dirty ? "تغییرات جدید در انتظار ذخیره…" : "همه تغییرات ذخیره شد", dirty ? "pending" : "ok");
          return true;
        })
        .catch(function() {show("اتصال قطع شد؛ ذخیره ناموفق بود.", "error"); return false;})
        .finally(function() {pending = null; if (dirty && !leaving && !conflicted) queue();});
    }
    function changed(event) {
      if (event.target.matches && event.target.matches("input:not([name]), select:not([name]), textarea:not([name])")) return;
      if (event.target.name === "remove_creative_media") {
        show("حذف فایل با ذخیره دستی ثبت می‌شود.", "pending");
        return;
      }
      if (event.target.type === "file") {
        show("فایل را با ذخیره دستی یا دکمه بعدی ثبت کنید.", "pending");
        return;
      }
      if (leaving || conflicted) return;
      dirty = true;
      queue();
    }
    form.addEventListener("input", changed);
    form.addEventListener("change", changed);
    form.addEventListener("submit", function(event) {
      if (conflicted) {
        event.preventDefault();
        show("نسخه دیگری ذخیره شده است؛ پس از حفظ متن خود صفحه را تازه کنید.", "error");
        return;
      }
      clearTimeout(timer);
      if (pending) {
        event.preventDefault();
        if (leaving) return;
        leaving = true;
        var submitter = event.submitter;
        pending.then(function(ok) {
          leaving = false;
          if (ok) form.requestSubmit(submitter || undefined);
          else show("ذخیره قبلی تأیید نشد؛ دوباره تلاش کنید.", "error");
        });
      } else {
        leaving = true;
      }
    });
  }

  function initStudioMode(form) {
    var mode = form.getAttribute("data-studio-mode") || "simple";
    function apply(m) {
      form.classList.toggle("studio-mode--pro", m === "professional");
      form.classList.toggle("studio-mode--simple", m !== "professional");
    }
    apply(mode);
    form.querySelectorAll('input[name="studio_mode"]').forEach(function (r) {
      r.addEventListener("change", function () {
        apply(r.value);
        dispatchInput(form);
      });
    });
  }

  function initSearchChips(root) {
    var input = root.querySelector("[data-search-chip-input]");
    var list = root.querySelector("[data-search-chip-list]");
    var hidden = root.querySelector("[data-search-chip-hidden]");
    if (!input || !list || !hidden) return;
    var max = parseInt(root.getAttribute("data-max") || "10", 10);
    var chips = [];

    function sync() {
      hidden.value = JSON.stringify(chips);
      list.innerHTML = "";
      chips.forEach(function (q, idx) {
        var li = document.createElement("li");
        li.className = "chip";
        li.textContent = q;
        var btn = document.createElement("button");
        btn.type = "button";
        btn.setAttribute("aria-label", "حذف " + q);
        btn.textContent = "×";
        btn.addEventListener("click", function () {
          chips.splice(idx, 1);
          sync();
          dispatchInput(root);
        });
        li.appendChild(btn);
        list.appendChild(li);
      });
      var counter = root.querySelector("[data-search-counter]");
      if (counter) counter.textContent = chips.length + " از " + max + " عبارت جستجو";
    }

    function addQueries(raw) {
      String(raw || "")
        .split(/[\n,;]+/)
        .forEach(function (part) {
          var q = part.trim().replace(/\s+/g, " ");
          if (!q) return;
          if (
            chips.some(function (c) {
              return c.toLowerCase() === q.toLowerCase();
            })
          )
            return;
          if (chips.length >= max) return;
          chips.push(q);
        });
      sync();
      dispatchInput(root);
    }

    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        addQueries(input.value);
        input.value = "";
      }
    });
    var addButton = root.querySelector("[data-search-add]");
    if (addButton) addButton.addEventListener("click", function() {
      addQueries(input.value); input.value = ""; input.focus();
    });
    input.addEventListener("paste", function (e) {
      var text = (e.clipboardData || window.clipboardData).getData("text");
      if (text && /[\n,;]/.test(text)) {
        e.preventDefault();
        addQueries(text);
        input.value = "";
      }
    });

    try {
      var initial = JSON.parse(hidden.value || "[]");
      if (Array.isArray(initial)) chips = initial.slice(0, max);
    } catch (e) {
      chips = [];
    }
    sync();
  }

  function initAdTextCounter(ta) {
    var out = document.querySelector("[data-ad-text-count]");
    if (!ta || !out) return;
    var max = parseInt(ta.getAttribute("maxlength") || "160", 10);
    var sync = function () {
      var len = (ta.value || "").length;
      out.textContent = len + " از " + max + " کاراکتر";
      out.style.color = len > max ? "var(--danger, #c94b56)" : "";
    };
    ta.addEventListener("input", sync);
    sync();
  }

  function suggestionButton(list, label, note, onPick) {
    var li = document.createElement("li");
    var button = document.createElement("button");
    button.type = "button";
    button.className = "catalog-suggest__item";
    var name = document.createElement("span");
    name.textContent = label;
    button.appendChild(name);
    if (note) {
      var small = document.createElement("small");
      small.textContent = note;
      button.appendChild(small);
    }
    button.addEventListener("click", onPick);
    li.appendChild(button);
    list.appendChild(li);
    return button;
  }

  function appendChip(list, label, remove) {
    var li = document.createElement("li");
    li.className = "chip";
    var text = document.createElement("span");
    text.textContent = label;
    var btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = "×";
    btn.setAttribute("aria-label", "حذف " + label);
    btn.addEventListener("click", remove);
    li.append(text, btn);
    list.appendChild(li);
  }

  function initMultiselect(root) {
    var catalog;
    try { catalog = JSON.parse(root.getAttribute("data-catalog") || "[]"); } catch (_) { catalog = []; }
    if (!Array.isArray(catalog)) catalog = [];
    var kind = root.getAttribute("data-kind");
    var search = root.querySelector("[data-ms-search]");
    var chips = root.querySelector("[data-ms-chips]");
    var fields = root.querySelector("[data-ms-hidden]");
    var results = root.querySelector("[data-ms-results]");
    var status = root.querySelector("[data-ms-status]");
    if (!search || !chips || !fields || !results || !status) return;

    function inputs() { return Array.from(fields.querySelectorAll("input")); }
    function value(item) { return String(kind === "country" ? item.country_code : kind === "topic" ? item.topic_id : item.language_code); }
    function label(item) {
      // زبان‌ها مثل تلگرام با نام انگلیسی؛ جستجو هر دو نام را پوشش می‌دهد.
      if (kind === "language") return String(item.name || item.name_fa || value(item));
      return String(item.name_fa || item.name || value(item));
    }
    function matchesQuery(item, q) {
      if (!q) return true;
      var hay = [label(item), item.name || "", item.name_fa || "", value(item)].join(" ").toLocaleLowerCase();
      return hay.indexOf(q) >= 0;
    }
    function maximum() {
      var mode = root.closest("form").querySelector('[name="channel_mode"]');
      return kind === "topic" ? 20 : kind === "language" && mode && mode.value === "topics" ? 1 : 8;
    }
    function updateStatus() {
      var count = inputs().length;
      status.textContent = count
        ? count.toLocaleString("fa-IR") + " از " + maximum().toLocaleString("fa-IR") + " انتخاب"
        : "";
      if (!catalog.length) status.textContent = "فهرست در دسترس نیست";
      else if (count > maximum()) status.textContent += " · انتخاب اضافی را حذف کنید";
      status.hidden = !status.textContent;
    }
    function addValue(raw, opts) {
      opts = opts || {};
      var code = String(raw || "");
      if (!code) return false;
      if (inputs().length >= maximum()) return false;
      if (inputs().some(function (n) { return n.value === code; })) return false;
      var inp = document.createElement("input");
      inp.type = "hidden";
      inp.name = root.getAttribute("data-field");
      inp.value = code;
      fields.appendChild(inp);
      if (!opts.silent) {
        syncChips();
        dispatchInput(root);
      }
      return true;
    }
    function syncChips() {
      chips.replaceChildren();
      inputs().forEach(function(inp) {
        var item = catalog.find(function(row) { return value(row) === inp.value; });
        appendChip(chips, item ? label(item) + (item.verified === false ? " (در انتظار تأیید)" : "") : inp.value + " (نیازمند بررسی)", function() {
          inp.remove(); syncChips(); renderOptions(); dispatchInput(root); search.focus();
        });
      });
      chips.hidden = !inputs().length;
      updateStatus();
    }
    var suppressOpen = false;
    function isOpen() {
      return !results.hidden;
    }
    function closeOptions() {
      results.replaceChildren();
      results.hidden = true;
      search.setAttribute("aria-expanded", "false");
    }
    function renderOptions() {
      if (suppressOpen) return;
      results.replaceChildren();
      var q = search.value.trim().toLocaleLowerCase();
      var selected = new Set(inputs().map(function(inp) { return inp.value; }));
      // مثل تلگرام: کل فهرست فیلترشده با اسکرول، بدون سقف ۱۲ تایی
      var options = catalog.filter(function(item) {
        return !selected.has(value(item)) && matchesQuery(item, q);
      });
      if (inputs().length >= maximum() || !options.length) {
        closeOptions();
        updateStatus();
        if (q && !options.length) {
          status.hidden = false;
          status.textContent = "نتیجه‌ای یافت نشد";
        }
        return;
      }
      options.forEach(function(item) {
        suggestionButton(results, label(item), "", function() {
          if (!addValue(value(item))) return;
          search.value = "";
          closeOptions();
          // بعد از انتخاب فوکوس نده تا منو دوباره باز نشود
          suppressOpen = true;
          search.blur();
          setTimeout(function () { suppressOpen = false; }, 0);
        });
      });
      results.hidden = false;
      search.setAttribute("aria-expanded", "true");
    }
    search.addEventListener("focus", function () {
      if (!suppressOpen) renderOptions();
    });
    search.addEventListener("input", renderOptions);
    search.addEventListener("keydown", function(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeOptions();
        search.blur();
        return;
      }
      if (event.key === "ArrowDown") {
        event.preventDefault();
        renderOptions();
        var first = results.querySelector("button");
        if (first) first.focus();
      }
      if (event.key === "Enter") {
        event.preventDefault();
        var buttons = results.querySelectorAll("button");
        if (buttons.length === 1) buttons[0].click();
        else if (buttons.length) buttons[0].focus();
      }
    });
    results.addEventListener("keydown", function(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeOptions();
        search.blur();
        return;
      }
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        var buttons = Array.from(results.querySelectorAll("button"));
        var next = buttons.indexOf(document.activeElement) + (event.key === "ArrowDown" ? 1 : -1);
        if (next < 0) search.focus();
        else if (buttons[next]) buttons[next].focus();
      }
    });
    // کلیک روی عناصر غیرقابل‌فوکوس بیرون فیلد focusout نمی‌دهد؛ با pointerdown می‌بندیم
    document.addEventListener("pointerdown", function (event) {
      if (!isOpen()) return;
      if (root.contains(event.target)) return;
      closeOptions();
    });
    root.addEventListener("focusout", function(event) {
      var next = event.relatedTarget;
      if (next && root.contains(next)) return;
      // تاخیر کوتاه تا کلیک روی آیتم لیست اول ثبت شود
      setTimeout(function () {
        if (!root.contains(document.activeElement)) closeOptions();
      }, 0);
    });
    root.closest("form").addEventListener("change", function(event) {
      if (event.target.name === "channel_mode") { closeOptions(); updateStatus(); }
    });

    // پیش‌فرض زبان فارسی برای هدف‌گیری کانال (مثل تلگرام)
    var defaultCode = (root.getAttribute("data-default") || "").trim();
    if (defaultCode && kind === "language" && !inputs().length) {
      var hasDefault = catalog.some(function (row) { return value(row) === defaultCode; });
      var channelHidden = root.closest("form").querySelector("[data-channel-hidden]");
      var hasChannels = !!(channelHidden && String(channelHidden.value || "").trim());
      if (hasDefault && !hasChannels) addValue(defaultCode, { silent: true });
    }
    syncChips();
  }

  function initLineChips(root, opts) {
    var input = root.querySelector(opts.inputSel);
    var addBtn = root.querySelector(opts.addSel);
    var list = root.querySelector(opts.listSel);
    var hidden = root.querySelector(opts.hiddenSel);
    var status = opts.statusSel ? root.querySelector(opts.statusSel) : null;
    if (!input || !list || !hidden) return;
    var items = String(hidden.value || "")
      .split(/\n/)
      .map(function (s) {
        return s.trim();
      })
      .filter(Boolean);

    function sync() {
      hidden.value = items.join("\n");
      list.innerHTML = "";
      items.forEach(function (val, idx) {
        var li = document.createElement("li");
        li.className = "chip";
        li.textContent = val;
        var btn = document.createElement("button");
        btn.type = "button";
        btn.textContent = "×";
        btn.addEventListener("click", function () {
          items.splice(idx, 1);
          sync();
          dispatchInput(root);
        });
        li.appendChild(btn);
        list.appendChild(li);
      });
    }

    function normalize(raw) {
      raw = (raw || "").trim();
      if (!raw) return "";
      if (raw.indexOf("t.me/") >= 0) {
        var m = raw.match(/t\.me\/([A-Za-z0-9_]+)/);
        if (m) return "@" + m[1];
      }
      if (raw.charAt(0) !== "@") raw = "@" + raw.replace(/^@+/, "");
      return raw;
    }

    function add() {
      var v = normalize(input.value);
      if (!v) return;
      if (items.indexOf(v) >= 0) return;
      items.push(v);
      input.value = "";
      sync();
      dispatchInput(root);
      if (opts.resolveUrl && status) {
        status.textContent = "در حال بررسی…";
        fetch(opts.resolveUrl + "?username=" + encodeURIComponent(v.replace(/^@/, "")), {
          credentials: "same-origin",
        })
          .then(function (r) {
            return r.json();
          })
          .then(function (j) {
            if (j.ok && j.bot) status.textContent = "ربات تأیید شد: " + (j.bot.title || v);
            else if (j.ok && j.channel)
              status.textContent = "کانال تأیید شد: " + (j.channel.title || v);
            else status.textContent = j.pending ? "ذخیره شد — تأیید زنده پس از اتصال API" : "ذخیره شد";
          })
          .catch(function () {
            status.textContent = "ذخیره شد";
          });
      }
    }

    if (addBtn) addBtn.addEventListener("click", add);
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        add();
      }
    });
    sync();
  }

  function csrfTokenFrom(root) {
    var form = root && root.closest ? root.closest("form") : null;
    var input = form && form.querySelector("[name=csrfmiddlewaretoken]");
    if (input && input.value) return input.value;
    var match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function initBotTargetingSelector(root, resolveUrl, similarUrl) {
    var input = root.querySelector("[data-bot-input]");
    var addBtn = root.querySelector("[data-bot-add]");
    var list = root.querySelector("[data-bot-chip-list]");
    var hidden = root.querySelector("[data-bot-hidden]");
    var hiddenJson = root.querySelector("[data-bot-eligibility-hidden]");
    var preview = root.querySelector("[data-bot-preview]");
    var similarPanel = root.querySelector("[data-similar-bots-panel]");
    var similarBody = root.querySelector("[data-similar-bots-body]");
    var similarStatus = root.querySelector("[data-similar-bots-status]");
    var similarAddBtn = root.querySelector("[data-similar-bots-add]");
    var similarCount = root.querySelector("[data-similar-bots-count]");
    if (!input || !list || !hidden) return;

    var items = [];
    var checks = {};
    var lastResolve = null;
    var inflight = null;
    var similarInflight = null;
    var similarSuggestions = [];
    var similarSelected = {};
    var activeSimilarSeed = "";

    try {
      checks = JSON.parse(hiddenJson && hiddenJson.value ? hiddenJson.value : "{}") || {};
    } catch (e) {
      checks = {};
    }

    function normalize(raw) {
      raw = (raw || "").trim();
      if (!raw) return "";
      var direct = raw.match(/^@?([A-Za-z0-9_]{3,32})$/);
      if (direct) return "@" + direct[1];
      try {
        var url = new URL(raw.indexOf("://") >= 0 ? raw : "https://" + raw);
        var match = url.pathname.match(/^\/([A-Za-z0-9_]{3,32})\/?$/);
        if (/^https?:$/.test(url.protocol) && ["t.me", "telegram.me"].indexOf(url.hostname) >= 0 && !url.username && !url.password && !url.port && match) {
          return "@" + match[1];
        }
      } catch (_) {}
      return raw;
    }

    function eligibilityClass(state) {
      if (state === "eligible") return "bot-target-card--eligible";
      if (state === "insufficient_audience") return "bot-target-card--blocked";
      if (state === "invalid_bot") return "bot-target-card--invalid";
      return "bot-target-card--pending";
    }

    function syncHidden() {
      hidden.value = items
        .map(function (it) {
          return it.username;
        })
        .join("\n");
      var map = {};
      items.forEach(function (it) {
        map[it.username] = {
          eligibility: it.eligibility,
          message_fa: it.message_fa,
          hard_block: it.hard_block,
          verified: it.verified,
          bot: it.bot || {},
        };
      });
      if (hiddenJson) hiddenJson.value = JSON.stringify(map);
      updateDiscoveryCounters();
    }

    function textNode(tag, cls, value, dir) {
      var el = document.createElement(tag);
      if (cls) el.className = cls;
      if (dir) el.dir = dir;
      el.textContent = String(value || "");
      return el;
    }

    function appendBotContent(parent, prefix, title, user, message, photo, monthlyUsers) {
      var img = null;
      try {
        var url = new URL(photo);
        if (url.protocol === "https:") {
          img = document.createElement("img");
          img.className = prefix + "__avatar";
          img.src = url.href;
          img.alt = "";
          img.loading = "lazy";
          img.referrerPolicy = "no-referrer";
        }
      } catch (_) {}
      if (!img) {
        img = textNode("span", prefix + "__avatar " + prefix + "__avatar--empty", "🤖");
        img.setAttribute("aria-hidden", "true");
      }
      var body = document.createElement("div");
      body.className = prefix + "__body";
      body.appendChild(textNode("strong", prefix + "__title", title, "auto"));
      body.appendChild(textNode("span", prefix + "__user", user, "ltr"));
      if (parent.classList.contains("bot-target-card--eligible")) {
        var status = textNode("span", prefix + "__status", "تأیید شده");
        var check = textNode("span", "bot-target-check", "✓");
        check.setAttribute("aria-hidden", "true");
        status.appendChild(check);
        body.appendChild(status);
      } else if (message) {
        body.appendChild(textNode("p", prefix + "__status", message));
      }
      if (formatMonthly(monthlyUsers)) {
        body.appendChild(textNode("span", prefix + "__monthly bot-monthly-users", formatMonthly(monthlyUsers)));
      }
      parent.append(img, body);
    }

    function formatMonthly(n) {
      if (typeof n !== "number" || !isFinite(n) || n <= 0) return "";
      try {
        return new Intl.NumberFormat("fa-IR").format(n) + " کاربر ماهانه";
      } catch (_) {
        return String(n) + " کاربر ماهانه";
      }
    }

    function selectedSimilarCount() {
      return Object.keys(similarSelected).filter(function (k) {
        return similarSelected[k];
      }).length;
    }

    function updateSimilarAddState() {
      updateDiscoveryCounters();
      if (!similarAddBtn) return;
      var count = selectedSimilarCount();
      var room = Math.max(0, 100 - items.length);
      similarAddBtn.disabled = count === 0 || room === 0;
      if (similarCount) {
        similarCount.hidden = count === 0;
        similarCount.textContent = count ? String(count) : "";
      }
    }

    function setSimilarStatus(text) {
      if (similarStatus) similarStatus.textContent = text || "";
      updateDiscoveryCounters();
    }

    var discoveryCounters = null;
    function updateDiscoveryCounters() {
      if (!similarPanel || !similarBody || !similarBody.parentNode) return;
      if (!discoveryCounters) {
        discoveryCounters = document.createElement("div");
        discoveryCounters.setAttribute("role", "status");
        discoveryCounters.style.cssText = "display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;font-size:.85rem;padding:8px 0;";
        similarBody.parentNode.insertBefore(discoveryCounters, similarBody);
      }
      var format = new Intl.NumberFormat("fa-IR");
      var found = discoveryFound ? discoveryFound.size : 0;
      var confirmed = items.filter(function (it) { return it.verified && it.eligibility === "eligible"; }).length;
      var values = [
        ["کشف‌شده", format.format(found) + " / " + format.format(100)],
        ["پیشنهادهای موجود", format.format(similarSuggestions.length)],
        ["تیک‌خورده", format.format(selectedSimilarCount())],
        ["تأیید و اضافه‌شده", format.format(confirmed)]
      ];
      discoveryCounters.replaceChildren();
      values.forEach(function (pair) {
        var cell = document.createElement("span");
        cell.append(document.createTextNode(pair[0] + ": "), textNode("strong", "", pair[1]));
        discoveryCounters.appendChild(cell);
      });
    }

    function renderSimilarSkeleton() {
      if (!similarBody) return;
      similarBody.replaceChildren();
      var wrap = document.createElement("div");
      wrap.className = "similar-bots__grid similar-bots__grid--skeleton";
      wrap.setAttribute("aria-hidden", "true");
      for (var i = 0; i < 4; i++) {
        var sk = document.createElement("div");
        sk.className = "similar-bots__skeleton";
        wrap.appendChild(sk);
      }
      similarBody.appendChild(wrap);
    }

    function renderSimilarEmpty(message) {
      if (!similarBody) return;
      similarBody.replaceChildren();
      var empty = document.createElement("p");
      empty.className = "similar-bots__empty muted";
      empty.textContent = message || "ربات مشابه معتبری پیدا نشد.";
      similarBody.appendChild(empty);
      if (similarAddBtn) similarAddBtn.hidden = true;
      updateSimilarAddState();
    }

    function renderSimilarList() {
      if (!similarBody) return;
      similarBody.replaceChildren();
      if (!similarSuggestions.length) {
        renderSimilarEmpty("ربات مشابه معتبری پیدا نشد.");
        return;
      }
      var grid = document.createElement("div");
      grid.className = "similar-bots__grid";
      grid.setAttribute("role", "group");
      grid.setAttribute("aria-label", "پیشنهاد ربات‌های مشابه");
      similarSuggestions.forEach(function (sug) {
        var key = String(sug.username || "").toLowerCase();
        var label = document.createElement("label");
        label.className = "similar-bots__item";
        if (similarSelected[key]) label.classList.add("is-selected");
        var check = document.createElement("input");
        check.type = "checkbox";
        check.className = "similar-bots__check";
        check.checked = !!similarSelected[key];
        check.addEventListener("change", function () {
          if (check.checked) similarSelected[key] = true;
          else delete similarSelected[key];
          label.classList.toggle("is-selected", !!similarSelected[key]);
          updateSimilarAddState();
        });
        var media = document.createElement("span");
        media.className = "similar-bots__media";
        appendBotContent(media, "similar-bots-card", sug.title || sug.username, sug.username, formatMonthly(sug.monthly_users), sug.photo_url);
        label.append(media, check);
        grid.appendChild(label);
      });
      similarBody.appendChild(grid);
      updateSimilarAddState();
    }

    function hideSimilar() {
      if (similarPanel) similarPanel.hidden = true;
      similarSuggestions = [];
      similarSelected = {};
      activeSimilarSeed = "";
      discoveryGeneration += 1;
      clearTimeout(discoveryRetryTimer);
      discoveryRetryTimer = null;
      discoveryRetryCount = 0;
      discoveryQueue = [];
      discoverySeen = Object.create(null);
      discoveryFound = new Set();
      discoveryRequests = 0;
      discoveryStarted = false;
      if (similarInflight && similarInflight.abort) similarInflight.abort();
      updateSimilarAddState();
      updateDiscoveryMore();
    }

    var discoveryQueue = [];
    var discoverySeen = Object.create(null);
    var discoveryRunning = false;
    var discoveryGeneration = 0;
    var discoveryRetryTimer = null;
    var discoveryRetryCount = 0;
    var discoveryFound = new Set();
    var discoveryRequests = 0;
    var discoveryLimit = 100;
    var discoveryRequestLimit = 20;
    var discoveryStarted = false;
    var discoveryMore = null;

    function updateDiscoveryMore() {
      if (!similarBody || !similarBody.parentNode) return;
      if (!discoveryMore) {
        discoveryMore = document.createElement('button');
        discoveryMore.type = 'button';
        discoveryMore.className = 'btn btn-secondary';
        discoveryMore.style.marginBlock = '12px';
        similarBody.parentNode.insertBefore(discoveryMore, similarBody.nextSibling);
        discoveryMore.addEventListener('click', function () {
          if (discoveryRunning || discoveryStopped()) return;
          if (!discoveryQueue.length && activeSimilarSeed) discoveryQueue.push(activeSimilarSeed);
          drainDiscovery();
        });
      }
      discoveryMore.hidden = !activeSimilarSeed || discoveryFound.size >= discoveryLimit || discoveryRequests >= discoveryRequestLimit || items.length >= 100;
      discoveryMore.disabled = discoveryRunning;
      discoveryMore.textContent = discoveryRunning ? 'در حال کشف…' : 'کشف بیشتر';
    }

    function discoveryStopped() {
      if (discoveryFound.size < discoveryLimit && discoveryRequests < discoveryRequestLimit && items.length < 100) return false;
      discoveryQueue = [];
      clearTimeout(discoveryRetryTimer);
      discoveryRetryTimer = null;
      setSimilarStatus(discoveryFound.size >= discoveryLimit ? "سقف ۱۰۰ پیشنهاد یکتا تکمیل شد." : "جستجوی خودکار متوقف شد.");
      return true;
    }

    function discoveryKey(value) {
      return normalize(value).toLowerCase();
    }

    function pruneSuggestions() {
      var existing = new Set(items.map(function (it) {
        return discoveryKey(it.username);
      }));
      similarSuggestions = similarSuggestions.filter(function (row) {
        var key = discoveryKey(row.username);
        if (!existing.has(key)) return true;
        delete similarSelected[key];
        return false;
      });
      if (similarSuggestions.length) {
        if (similarAddBtn) similarAddBtn.hidden = false;
        renderSimilarList();
      } else {
        updateSimilarAddState();
      }
    }

    function fetchSimilar(seed) {
      if (!similarUrl || !similarPanel || !similarBody) return;
      seed = normalize(seed);
      if (!seed) return;
      activeSimilarSeed = seed;
      similarPanel.hidden = false;
      pruneSuggestions();
      if (discoveryStopped()) return;
      var key = discoveryKey(seed);
      if (!discoverySeen[key]) {
        discoverySeen[key] = "queued";
        discoveryQueue.push(seed);
      }
      updateDiscoveryMore();
      if (!discoveryStarted && !discoveryRunning) {
        discoveryStarted = true;
        drainDiscovery();
      }
    }

    async function drainDiscovery() {
      if (discoveryStopped() || discoveryRunning || discoveryRetryTimer || !discoveryQueue.length) return;
      discoveryRunning = true;
      updateDiscoveryMore();
      var generation = discoveryGeneration;
      try {
        if (discoveryQueue.length && generation === discoveryGeneration && !discoveryStopped()) {
          discoveryRequests += 1;
          var seed = discoveryQueue.shift();
          var key = discoveryKey(seed);
          setSimilarStatus("در حال یافتن ربات‌های مرتبط…");
          if (!similarSuggestions.length) renderSimilarSkeleton();
          var body = new FormData();
          body.set("seed", seed);
          body.set("limit", String(Math.min(24, discoveryLimit - discoveryFound.size)));
          body.set("exclude", JSON.stringify(items.map(function (it) { return it.username; }).concat(similarSuggestions.map(function (row) { return row.username; })).slice(0, 100)));
          var csrf = csrfTokenFrom(root);
          if (csrf) body.set("csrfmiddlewaretoken", csrf);
          try {
            var response = await fetch(similarUrl, {
              method: "POST", body: body, credentials: "same-origin",
              headers: {"X-Requested-With": "XMLHttpRequest", "X-CSRFToken": csrf || ""}
            });
            var data = await response.json();
            if (generation !== discoveryGeneration) return;
            if (data.feature_enabled === false) { hideSimilar(); return; }
            if (!response.ok) {
              delete discoverySeen[key];
              setSimilarStatus(data.message_fa || "دریافت پیشنهادها موقتاً ممکن نیست.");
              if (!similarSuggestions.length) renderSimilarEmpty(data.message_fa);
              return;
            }
            discoveryRetryCount = 0;
            discoverySeen[key] = "done";
            var known = new Set(similarSuggestions.map(function (row) { return discoveryKey(row.username); }));
            var existing = new Set(items.map(function (it) { return discoveryKey(it.username); }));
            (Array.isArray(data.items) ? data.items : []).forEach(function (row) {
              if (!row || !row.username || row.eligibility !== "eligible" || !row.verified) return;
              var u = normalize(row.username);
              var k = discoveryKey(u);
              if (!u || k === key || existing.has(k)) return;
              if (known.has(k) || discoveryFound.has(k) || discoveryFound.size >= discoveryLimit) return;
              discoveryFound.add(k);
              known.add(k);
              similarSuggestions.push(Object.assign({}, row, {username: u}));
            });
            pruneSuggestions();
            if (!similarSuggestions.length) renderSimilarEmpty(data.message_fa);
            if (!discoveryStopped()) setSimilarStatus(similarSuggestions.length ? "پیشنهادها بر اساس انتخاب‌های شما به‌روز شدند." : "");
          } catch (err) {
            if (generation !== discoveryGeneration) return;
            delete discoverySeen[key];
            setSimilarStatus("پیشنهادها موقتاً در دسترس نیست؛ می‌توانید دستی ادامه دهید.");
            if (!similarSuggestions.length) renderSimilarEmpty("پیشنهادها موقتاً در دسترس نیست.");
          }
        }
      } finally {
        discoveryRunning = false;
        discoveryStopped();
        updateDiscoveryMore();
      }
    }
    var fetchSimilarDebounced = debounce(function (seed) {
      fetchSimilar(seed);
    }, 450);

    function renderPreview(payload) {
      if (!preview) return;
      preview.replaceChildren();
      preview.hidden = !payload;
      if (addBtn) addBtn.disabled = true;
      if (!payload) return;
      var bot = payload.bot || {};
      var user = "@" + String(bot.username || payload.username || "").replace(/^@+/, "");
      var state = payload.eligibility || "unknown";
      preview.className = "bot-target-preview " + eligibilityClass(state);
      preview.setAttribute("aria-live", "polite");
      preview.setAttribute("aria-busy", payload.loading ? "true" : "false");
      if (payload.loading) {
        preview.classList.add("bot-target-preview--scanning");
        var scanner = document.createElement("span");
        scanner.className = "bot-scan__avatar";
        scanner.setAttribute("aria-hidden", "true");
        scanner.textContent = "⌕";
        var details = document.createElement("div");
        details.className = "bot-scan__details";
        details.appendChild(textNode("strong", "bot-scan__title", "در حال شناسایی ربات"));
        details.appendChild(textNode("span", "bot-scan__username", user, "ltr"));
        var track = document.createElement("span");
        track.className = "bot-scan__track";
        track.setAttribute("aria-hidden", "true");
        details.appendChild(track);
        var status = textNode("span", "bot-scan__status", "بررسی اطلاعات و صلاحیت تبلیغاتی");
        status.setAttribute("role", "status");
        preview.append(scanner, details, status);
        return;
      }
      appendBotContent(preview, "bot-target-preview", bot.title || payload.username, user, payload.message_fa, bot.photo_url, bot.monthly_users);
      if (addBtn) addBtn.disabled = items.length >= 100 || !lastResolve ||
        payload.hard_block || state === "insufficient_audience" || state === "invalid_bot";
    }

    function renderList() {
      list.replaceChildren();
      items.forEach(function (it, idx) {
        var li = document.createElement("li");
        li.className = "bot-target-card " + eligibilityClass(it.eligibility);
        var bot = it.bot || {};
        appendBotContent(li, "bot-target-card", bot.title || it.username, it.username, it.message_fa, bot.photo_url, bot.monthly_users);
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "bot-target-card__remove";
        btn.setAttribute("aria-label", "حذف " + it.username);
        btn.textContent = "×";
        btn.addEventListener("click", function () {
          items.splice(idx, 1);
          renderList();
          syncHidden();
          dispatchInput(root);
          if (activeSimilarSeed) fetchSimilarDebounced(activeSimilarSeed);
        });
        li.appendChild(btn);
        list.appendChild(li);
      });
    }

    function applyResolve(payload, query) {
      if (!payload || normalize(input.value) !== query) return;
      lastResolve = { query: query, payload: payload };
      renderPreview(payload);
      if (payload.eligibility === "eligible" && payload.verified) {
        fetchSimilar(query);
      } else if ((payload.hard_block || payload.eligibility === "invalid_bot") && !items.length) {
        hideSimilar();
      }
    }

    var resolveDebounced = debounce(function () {
      var v = normalize(input.value);
      if (!v) {
        lastResolve = null;
        renderPreview(null);
        return;
      }
      var existing = items.some(function (it) {
        return it.username.toLowerCase() === v.toLowerCase();
      });
      if (existing) {
        renderPreview({
          eligibility: "invalid_bot",
          message_fa: "این ربات قبلاً اضافه شده است.",
          hard_block: true,
          username: v,
        });
        return;
      }
      if (!resolveUrl) return;
      if (inflight && inflight.abort) inflight.abort();
      var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      inflight = ctrl;
      fetch(resolveUrl + "?username=" + encodeURIComponent(v), {
        credentials: "same-origin",
        signal: ctrl ? ctrl.signal : undefined,
      })
        .then(function (r) {
          return r.json();
        })
        .then(function (j) {
          applyResolve(j, v);
        })
        .catch(function (err) {
          if (err && err.name === "AbortError") return;
          if (normalize(input.value) === v) {
            applyResolve({
              ok: false,
              username: v,
              eligibility: "api_unavailable",
              message_fa: "بررسی ربات در حال حاضر امکان‌پذیر نیست.",
              hard_block: false,
              verified: false,
            }, v);
          }
        });
    }, 700);

    input.addEventListener("input", function () {
      lastResolve = null;
      if (inflight && inflight.abort) inflight.abort();
      if (addBtn) addBtn.disabled = true;
      renderPreview(input.value.trim() ? {eligibility: "unknown", loading: true, username: normalize(input.value), message_fa: "در حال بررسی ربات…"} : null);
      resolveDebounced();
    });

    function pushItem(entry) {
      if (!entry || !entry.username) return false;
      var u = normalize(entry.username);
      if (!u) return false;
      if (items.length >= 100) return false;
      if (
        items.some(function (it) {
          return it.username.toLowerCase() === u.toLowerCase();
        })
      ) {
        return false;
      }
      if (entry.hard_block || entry.eligibility === "insufficient_audience" || entry.eligibility === "invalid_bot") {
        return false;
      }
      if (!(entry.eligibility === "eligible" && entry.verified)) {
        // Allow pending add from manual resolve path for draft continuity (existing behavior),
        // but Similar Bots path always sends eligible+verified.
        if (entry.source === "similar") return false;
      }
      items.push({
        username: u,
        eligibility: entry.eligibility || "unknown",
        message_fa: entry.message_fa || "",
        hard_block: !!entry.hard_block,
        verified: !!entry.verified,
        bot: entry.bot || {},
      });
      return true;
    }

    function addCurrent() {
      var v = normalize(input.value);
      if (!v) return;
      var payload =
        lastResolve && lastResolve.query.toLowerCase() === v.toLowerCase() ? lastResolve.payload : null;
      if (!payload || !payload.eligibility) {
        return;
      }
      if (!pushItem({
        username: v,
        eligibility: payload.eligibility,
        message_fa: payload.message_fa,
        hard_block: !!payload.hard_block,
        verified: !!payload.verified,
        bot: payload.bot || {},
        source: "manual",
      })) {
        return;
      }
      input.value = "";
      lastResolve = null;
      renderPreview(null);
      renderList();
      syncHidden();
      dispatchInput(root);
      if (payload.eligibility === "eligible" && payload.verified) fetchSimilar(v);
    }

    function addSelectedSimilar() {
      var added = 0;
      var newSeeds = [];
      similarSuggestions.forEach(function (sug) {
        var key = String(sug.username || "").toLowerCase();
        if (!similarSelected[key]) return;
        if (
          pushItem({
            username: sug.username,
            eligibility: "eligible",
            message_fa: "ربات برای هدف‌گیری تبلیغاتی تأیید شد.",
            hard_block: false,
            verified: true,
            bot: {
              bot_id: sug.bot_id,
              title: sug.title,
              username: String(sug.username || "").replace(/^@+/, ""),
              photo_url: sug.photo_url,
              monthly_users: sug.monthly_users,
            },
            source: "similar",
          })
        ) {
          added += 1;
          newSeeds.push(sug.username);
        }
      });
      if (!added) return;
      similarSelected = {};
      renderList();
      syncHidden();
      dispatchInput(root);
      pruneSuggestions();
      newSeeds.forEach(fetchSimilar);
    }

    if (addBtn) addBtn.addEventListener("click", addCurrent);
    if (similarAddBtn) similarAddBtn.addEventListener("click", addSelectedSimilar);
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        if (addBtn && !addBtn.disabled) addCurrent();
      }
    });

    var seeds = String(hidden.value || "")
      .split(/\n/)
      .map(function (s) {
        return normalize(s.trim());
      })
      .filter(Boolean);
    seeds.forEach(function (uname) {
      var saved = checks[uname] || checks[uname.toLowerCase()] || {};
      items.push({
        username: uname,
        eligibility: saved.eligibility || "unknown",
        message_fa: saved.message_fa || "ربات شناسایی شد؛ واجد شرایط بودن آن هنوز تأیید نشده است.",
        hard_block: !!saved.hard_block,
        verified: !!saved.verified,
        bot: saved.bot || {},
      });
    });
    renderList();
    syncHidden();

    items.forEach(function (it) {
      if (!resolveUrl) return;
      fetch(resolveUrl + "?username=" + encodeURIComponent(it.username), { credentials: "same-origin" })
        .then(function (r) {
          return r.json();
        })
        .then(function (j) {
          if (!j || !j.username) return;
          var currentIndex = items.indexOf(it);
          if (currentIndex < 0) return;
          items[currentIndex] = {
            username: normalize(j.username || it.username),
            eligibility: j.eligibility || it.eligibility,
            message_fa: j.message_fa || it.message_fa,
            hard_block: !!j.hard_block,
            verified: !!j.verified,
            bot: Object.assign({}, it.bot, j.bot || {}),
          };
          renderList();
          syncHidden();
          if (j.eligibility === "eligible" && j.verified) {
            fetchSimilar(items[currentIndex].username);
          }
        })
        .catch(function () {});
    });
  }

  function initScheduleEditor(root) {
    if (!root) return;
    var enabled = root.querySelector("[data-schedule-enabled]");
    var trigger = root.querySelector("[data-schedule-trigger]");
    var modal = root.querySelector("[data-schedule-modal]");
    var openBtn = root.querySelector("[data-schedule-open]");
    var saveBtn = root.querySelector("[data-schedule-save]");
    var hidden = root.querySelector("[data-schedule-json]");
    var summaryList = root.querySelector("[data-schedule-summary]");
    var summaryTeaser = root.querySelector("[data-schedule-teaser]");
    var summaryBox = root.querySelector("[data-schedule-summary-box]");
    var masks = [0, 0, 0, 0, 0, 0, 0];
    var draft = null;
    var zoneSnapshot = null;
    var previousFocus = null;
    var inertSnapshot = [];

    function setBackgroundInert() {
      var node = modal;
      while (node && node !== document.body) {
        var parent = node.parentElement;
        if (!parent) break;
        Array.from(parent.children).forEach(function (sibling) {
          if (sibling === node || sibling.matches('script,style,link,template')) return;
          inertSnapshot.push([sibling, sibling.inert]);
          sibling.inert = true;
        });
        node = parent;
      }
    }

    function restoreBackground() {
      inertSnapshot.forEach(function (pair) { pair[0].inert = pair[1]; });
      inertSnapshot = [];
    }
    var FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹";

    function toFa(value) {
      return String(value).replace(/\d/g, function (d) { return FA_DIGITS[+d]; });
    }

    function pad2(n) {
      return n < 10 ? "0" + n : String(n);
    }

    function formatHourRanges(hrs) {
      if (!hrs.length) return "";
      var ranges = [];
      var start = hrs[0];
      var prev = hrs[0];
      for (var i = 1; i < hrs.length; i++) {
        if (hrs[i] === prev + 1) {
          prev = hrs[i];
          continue;
        }
        ranges.push(start === prev ? pad2(start) : pad2(start) + "–" + pad2(prev));
        start = prev = hrs[i];
      }
      ranges.push(start === prev ? pad2(start) : pad2(start) + "–" + pad2(prev));
      return toFa(ranges.join("، "));
    }

    function summaryRows() {
      var dayOrder = [5, 6, 0, 1, 2, 3, 4];
      var days = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه", "جمعه", "شنبه", "یکشنبه"];
      var rows = [];
      dayOrder.forEach(function (d) {
        var mask = masks[d];
        if (!mask) return;
        var hrs = [];
        for (var h = 0; h < 24; h++) if (mask & (1 << h)) hrs.push(h);
        if (hrs.length) rows.push({ day: days[d], hours: formatHourRanges(hrs) });
      });
      return rows;
    }

    function renderSummary() {
      var rows = summaryRows();
      if (summaryTeaser) {
        summaryTeaser.textContent = rows.length
          ? toFa(rows.length) + " روز انتخاب‌شده"
          : "بازه‌ای انتخاب نشده";
      }
      if (!summaryList) return;
      summaryList.innerHTML = "";
      if (!rows.length) {
        var empty = document.createElement("li");
        empty.className = "schedule-summary__empty";
        empty.textContent = "بازه‌ای انتخاب نشده — از ویرایش جدول را تنظیم کنید.";
        summaryList.appendChild(empty);
        return;
      }
      rows.forEach(function (row) {
        var li = document.createElement("li");
        li.className = "schedule-summary__day";
        var name = document.createElement("span");
        name.className = "schedule-summary__day-name";
        name.textContent = row.day;
        var hours = document.createElement("span");
        hours.className = "schedule-summary__day-hours tabnums";
        hours.textContent = row.hours;
        li.appendChild(name);
        li.appendChild(hours);
        summaryList.appendChild(li);
      });
      if (summaryBox && rows.length) summaryBox.open = true;
    }

    function load() {
      try {
        var parsed = JSON.parse(hidden.value || "{}");
        if (parsed.week_hours_mask && parsed.week_hours_mask.length === 7) {
          masks = parsed.week_hours_mask.map(function (m) {
            return parseInt(m, 10) || 0;
          });
        }
      } catch (e) {
        masks = [0, 0, 0, 0, 0, 0, 0];
      }
    }

    function cloneMasks(src) {
      return src.map(function (m) { return m; });
    }

    function persist() {
      hidden.value = JSON.stringify({
        week_hours_mask: masks,
        timezone: parseInt((root.querySelector('[name="schedule_timezone"]') || {}).value || "12600", 10),
        use_viewer_timezone: (function () {
          var checked = root.querySelector('[name="schedule_viewer_timezone"]:checked');
          return !!(checked && String(checked.value) === "1");
        })(),
      });
      paint();
      renderSummary();
      dispatchInput(root);
    }

    function paint() {
      root.querySelectorAll(".schedule-cell").forEach(function (btn) {
        var tr = btn.closest("tr");
        var day = parseInt(tr.getAttribute("data-day-index"), 10);
        var hour = parseInt(btn.getAttribute("data-hour"), 10);
        var on = (masks[day] >> hour) & 1;
        btn.classList.toggle("is-on", !!on);
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      });
    }

    function captureZone() {
      var zone = root.querySelector('[name="schedule_timezone"]');
      var checked = root.querySelector('[name="schedule_viewer_timezone"]:checked');
      return {
        timezone: zone ? zone.value : "",
        viewer: checked ? checked.value : "",
      };
    }

    function restoreZone(snap) {
      if (!snap) return;
      var zone = root.querySelector('[name="schedule_timezone"]');
      if (zone && snap.timezone !== "") zone.value = snap.timezone;
      root.querySelectorAll('[name="schedule_viewer_timezone"]').forEach(function (radio) {
        radio.checked = String(radio.value) === String(snap.viewer);
      });
      syncZone();
    }

    function openModal() {
      if (!modal || !modal.hidden) return;
      previousFocus = document.activeElement;
      draft = cloneMasks(masks);
      zoneSnapshot = captureZone();
      modal.hidden = false;
      setBackgroundInert();
      document.documentElement.classList.add("schedule-modal-open");
      paint();
      var heading = modal.querySelector('[aria-labelledby]');
      if (heading) heading.focus();
      else if (saveBtn) saveBtn.focus();
    }

    function closeModal() {
      if (!modal || modal.hidden) return;
      modal.hidden = true;
      restoreBackground();
      document.documentElement.classList.remove("schedule-modal-open");
      if (previousFocus && previousFocus.isConnected && previousFocus.getClientRects().length) previousFocus.focus();
      else if (enabled && enabled.isConnected) enabled.focus();
      previousFocus = null;
      draft = null;
      zoneSnapshot = null;
    }

    function cancelModal() {
      if (draft) masks = cloneMasks(draft);
      restoreZone(zoneSnapshot);
      paint();
      closeModal();
      renderSummary();
    }

    function saveModal() {
      persist();
      closeModal();
      if (trigger) trigger.hidden = !(enabled && enabled.checked);
    }

    load();
    paint();
    renderSummary();

    var viewerRadios = root.querySelectorAll('[name="schedule_viewer_timezone"]');
    var zone = root.querySelector('[name="schedule_timezone"]');
    function viewerEnabled() {
      var checked = root.querySelector('[name="schedule_viewer_timezone"]:checked');
      return !!(checked && checked.value === "1");
    }
    function syncZone() {
      if (!zone) return;
      var viewerOn = viewerEnabled();
      zone.classList.toggle("is-disabled", viewerOn);
      zone.setAttribute("aria-disabled", viewerOn ? "true" : "false");
      zone.tabIndex = viewerOn ? -1 : 0;
    }
    viewerRadios.forEach(function (radio) {
      radio.addEventListener("change", syncZone);
    });
    syncZone();

    var cells = Array.from(root.querySelectorAll(".schedule-cell"));
    cells.forEach(function (cell, index) {
      cell.tabIndex = index === 0 ? 0 : -1;
      cell.addEventListener("focus", function () {
        cells.forEach(function (other) { other.tabIndex = other === cell ? 0 : -1; });
      });
      cell.addEventListener("keydown", function (event) {
        if (event.altKey || event.metaKey) return;
        var next = index;
        var rtl = getComputedStyle(root).direction === "rtl";
        if (event.key === "ArrowRight") next += rtl ? -1 : 1;
        else if (event.key === "ArrowLeft") next += rtl ? 1 : -1;
        else if (event.key === "ArrowDown") next += 24;
        else if (event.key === "ArrowUp") next -= 24;
        else if (event.key === "Home") next = event.ctrlKey ? 0 : Math.floor(index / 24) * 24;
        else if (event.key === "End") next = event.ctrlKey ? cells.length - 1 : Math.floor(index / 24) * 24 + 23;
        else return;
        event.preventDefault();
        cells[Math.max(0, Math.min(cells.length - 1, next))].focus();
      });
    });

    root.querySelectorAll(".schedule-cell").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var tr = btn.closest("tr");
        var day = parseInt(tr.getAttribute("data-day-index"), 10);
        var hour = parseInt(btn.getAttribute("data-hour"), 10);
        masks[day] ^= 1 << hour;
        paint();
      });
    });

    root.querySelectorAll("[data-schedule-preset]").forEach(function (btn) {
      btn.addEventListener("click", function (event) {
        event.preventDefault();
        var p = btn.getAttribute("data-schedule-preset");
        if (p === "clear") masks = [0, 0, 0, 0, 0, 0, 0];
        else if (p === "all") masks = [(1 << 24) - 1, (1 << 24) - 1, (1 << 24) - 1, (1 << 24) - 1, (1 << 24) - 1, (1 << 24) - 1, (1 << 24) - 1];
        else if (p === "business") {
          var work = 0;
          for (var h = 9; h < 18; h++) work |= 1 << h;
          masks = [work, work, work, work, work, 0, 0];
        } else if (p === "evening") {
          var ev = 0;
          for (var h2 = 18; h2 < 23; h2++) ev |= 1 << h2;
          masks = [ev, ev, ev, ev, ev, ev, ev];
        }
        paint();
      });
    });

    if (openBtn) openBtn.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      openModal();
    });
    if (saveBtn) saveBtn.addEventListener("click", function (e) {
      e.preventDefault();
      saveModal();
    });
    root.querySelectorAll("[data-schedule-cancel]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.preventDefault();
        cancelModal();
      });
    });
    document.addEventListener("keydown", function (e) {
      if (!modal || modal.hidden) return;
      if (e.key === "Escape") {
        e.preventDefault();
        cancelModal();
        return;
      }
      if (e.key !== 'Tab') return;
      var focusable = Array.from(modal.querySelectorAll('button:not([disabled]),a[href],input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),[tabindex]')).filter(function (node) {
        return node.tabIndex >= 0 && node.getClientRects().length && node.getAttribute('aria-disabled') !== 'true';
      });
      if (!focusable.length) { e.preventDefault(); return; }
      var first = focusable[0], last = focusable[focusable.length - 1];
      if (e.shiftKey && (document.activeElement === first || focusable.indexOf(document.activeElement) < 0)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && (document.activeElement === last || focusable.indexOf(document.activeElement) < 0)) { e.preventDefault(); first.focus(); }
    });

    if (enabled) {
      enabled.addEventListener("change", function () {
        if (enabled.checked) {
          if (trigger) trigger.hidden = false;
          openModal();
        } else {
          masks = [0, 0, 0, 0, 0, 0, 0];
          persist();
          if (trigger) trigger.hidden = true;
          closeModal();
        }
        dispatchInput(root);
      });
    }
  }

  function clearMultiselectField(root) {
    if (!root) return;
    var fields = root.querySelector("[data-ms-hidden]");
    var chips = root.querySelector("[data-ms-chips]");
    var search = root.querySelector("[data-ms-search]");
    var status = root.querySelector("[data-ms-status]");
    if (fields) fields.replaceChildren();
    if (chips) chips.replaceChildren();
    if (search) {
      search.value = "";
      search.disabled = false;
    }
    if (status) status.textContent = "";
  }

  function setFieldDisabled(root, disabled) {
    if (!root) return;
    root.classList.toggle("is-exclusive-locked", !!disabled);
    root.querySelectorAll("input, button, textarea, select").forEach(function (el) {
      if (el.type === "hidden") return;
      el.disabled = !!disabled;
    });
  }

  function initChannelMode(form) {
    var modeInput = form.querySelector("[data-channel-mode-inferred]");
    var select = form.querySelector('select[name="channel_mode"]');
    if (select) {
      function syncSections() {
        form.querySelectorAll("[data-channel-modes]").forEach(function(section) {
          var active = section.dataset.channelModes.split(" ").includes(select.value);
          section.hidden = !active;
          section.querySelectorAll("input, textarea, select, button").forEach(function(control) {
            control.disabled = !active;
          });
        });
      }
      select.addEventListener("change", syncSections);
      syncSections();
      return;
    }
    if (!modeInput) return;
    var langField = form.querySelector("[data-channel-lang-field]");
    var topicField = form.querySelector("[data-channel-topic-field]");
    var exclusiveHint = form.querySelector("[data-channel-lang-exclusive]");
    var lastHadChannels = false;

    function hasSpecificChannels() {
      var channelHidden = form.querySelector("[data-channel-hidden]");
      return !!(channelHidden && String(channelHidden.value || "").trim());
    }

    function applyExclusivity(hasChannels) {
      // قانون تلگرام: با کانال مشخص، زبان باید خالی باشد.
      if (hasChannels) {
        if (langField) {
          clearMultiselectField(langField);
          setFieldDisabled(langField, true);
        }
        if (topicField) {
          clearMultiselectField(topicField);
          setFieldDisabled(topicField, true);
        }
        if (exclusiveHint) exclusiveHint.hidden = false;
        if (langField) langField.classList.add("is-invalid");
      } else {
        if (langField) {
          setFieldDisabled(langField, false);
          langField.classList.remove("is-invalid");
        }
        if (topicField) setFieldDisabled(topicField, false);
        if (exclusiveHint) exclusiveHint.hidden = true;
      }
    }

    function inferMode() {
      var hasChannels = hasSpecificChannels();
      var hasTopics = !!form.querySelector('[data-field="topic_ids"] [data-ms-hidden] input');
      modeInput.value = hasChannels ? "specific" : hasTopics ? "topics" : "language";
      if (hasChannels !== lastHadChannels) {
        lastHadChannels = hasChannels;
        applyExclusivity(hasChannels);
      } else if (hasChannels) {
        applyExclusivity(true);
      }
    }
    form.addEventListener("change", inferMode);
    form.addEventListener("input", inferMode);
    inferMode();
  }

  function initChannelTargetingSelector(root, resolveUrl, similarUrl) {
    var input = root.querySelector("[data-channel-input]");
    var addBtn = root.querySelector("[data-channel-add]");
    var list = root.querySelector("[data-channel-chip-list]");
    var hidden = root.querySelector("[data-channel-hidden]");
    var openBtn = root.querySelector("[data-similar-channels-open]");
    var similarPanel = root.querySelector("[data-similar-channels-panel]");
    var similarBody = root.querySelector("[data-similar-channels-body]");
    var similarStatus = root.querySelector("[data-similar-channels-status]");
    var similarAddBtn = root.querySelector("[data-similar-channels-add]");
    var similarCount = root.querySelector("[data-similar-channels-count]");
    if (!input || !list || !hidden) return;

    var items = String(hidden.value || "")
      .split(/\n/)
      .map(function (s) {
        return s.trim();
      })
      .filter(Boolean);
    var similarInflight = null;
    var similarSuggestions = [];
    var similarSelected = {};
    var activeSimilarSeed = "";

    function normalize(raw) {
      raw = (raw || "").trim();
      if (!raw) return "";
      if (raw.indexOf("t.me/") >= 0) {
        var m = raw.match(/t\.me\/([A-Za-z0-9_]+)/);
        if (m) return "@" + m[1];
      }
      if (raw.charAt(0) !== "@") raw = "@" + raw.replace(/^@+/, "");
      return raw;
    }

    function syncHidden() {
      hidden.value = items.join("\n");
    }

    function textNode(tag, cls, value, dir) {
      var el = document.createElement(tag);
      if (cls) el.className = cls;
      if (dir) el.dir = dir;
      el.textContent = String(value || "");
      return el;
    }

    function appendChannelContent(parent, prefix, title, user, message, photo) {
      var img = null;
      try {
        var url = new URL(photo);
        if (url.protocol === "https:") {
          img = document.createElement("img");
          img.className = prefix + "__avatar";
          img.src = url.href;
          img.alt = "";
          img.loading = "lazy";
          img.referrerPolicy = "no-referrer";
        }
      } catch (_) {}
      if (!img) {
        img = textNode("span", prefix + "__avatar " + prefix + "__avatar--empty", "#");
        img.setAttribute("aria-hidden", "true");
      }
      var body = document.createElement("div");
      body.className = prefix + "__body";
      body.appendChild(textNode("strong", prefix + "__title", title, "auto"));
      body.appendChild(textNode("span", prefix + "__user", user, "ltr"));
      if (message) body.appendChild(textNode("p", prefix + "__status", message));
      parent.append(img, body);
    }

    function formatSubscribers(n) {
      if (typeof n !== "number" || !isFinite(n) || n <= 0) return "";
      try {
        return new Intl.NumberFormat("fa-IR").format(n) + " مشترک";
      } catch (_) {
        return String(n) + " مشترک";
      }
    }

    function selectedSimilarCount() {
      return Object.keys(similarSelected).filter(function (k) {
        return similarSelected[k];
      }).length;
    }

    function updateSimilarAddState() {
      if (!similarAddBtn) return;
      var count = selectedSimilarCount();
      var room = Math.max(0, 100 - items.length);
      similarAddBtn.disabled = count === 0 || room === 0;
      if (similarCount) {
        similarCount.hidden = count === 0;
        similarCount.textContent = count ? String(count) : "";
      }
    }

    function setSimilarStatus(text) {
      if (similarStatus) similarStatus.textContent = text || "";
    }

    function updateOpenBtn() {
      if (!openBtn) return;
      openBtn.hidden = items.length === 0;
    }

    function renderSimilarSkeleton() {
      if (!similarBody) return;
      similarBody.replaceChildren();
      var wrap = document.createElement("div");
      wrap.className = "similar-bots__grid similar-bots__grid--skeleton";
      wrap.setAttribute("aria-hidden", "true");
      for (var i = 0; i < 4; i++) {
        var sk = document.createElement("div");
        sk.className = "similar-bots__skeleton";
        wrap.appendChild(sk);
      }
      similarBody.appendChild(wrap);
    }

    function renderSimilarEmpty(message) {
      if (!similarBody) return;
      similarBody.replaceChildren();
      var empty = document.createElement("p");
      empty.className = "similar-bots__empty muted";
      empty.textContent = message || "کانال مشابهی پیدا نشد.";
      similarBody.appendChild(empty);
      if (similarAddBtn) similarAddBtn.hidden = true;
      updateSimilarAddState();
    }

    function renderSimilarList() {
      if (!similarBody) return;
      similarBody.replaceChildren();
      if (!similarSuggestions.length) {
        renderSimilarEmpty("کانال مشابهی پیدا نشد.");
        return;
      }
      var grid = document.createElement("div");
      grid.className = "similar-bots__grid";
      grid.setAttribute("role", "group");
      grid.setAttribute("aria-label", "پیشنهاد کانال‌های مشابه");
      similarSuggestions.forEach(function (sug) {
        var key = String(sug.username || "").toLowerCase();
        var label = document.createElement("label");
        label.className = "similar-bots__item";
        if (similarSelected[key]) label.classList.add("is-selected");
        var check = document.createElement("input");
        check.type = "checkbox";
        check.className = "similar-bots__check";
        check.checked = !!similarSelected[key];
        check.addEventListener("change", function () {
          if (check.checked) similarSelected[key] = true;
          else delete similarSelected[key];
          label.classList.toggle("is-selected", !!similarSelected[key]);
          updateSimilarAddState();
        });
        var media = document.createElement("span");
        media.className = "similar-bots__media";
        appendChannelContent(
          media,
          "similar-bots-card",
          sug.title || sug.username,
          sug.username,
          formatSubscribers(sug.subscribers),
          sug.photo_url
        );
        label.append(check, media);
        grid.appendChild(label);
      });
      similarBody.appendChild(grid);
      if (similarAddBtn) similarAddBtn.hidden = false;
      updateSimilarAddState();
    }

    function hideSimilar() {
      if (similarPanel) similarPanel.hidden = true;
      similarSuggestions = [];
      similarSelected = {};
      activeSimilarSeed = "";
      discoveryGeneration += 1;
      clearTimeout(discoveryRetryTimer);
      discoveryRetryTimer = null;
      discoveryRetryCount = 0;
      discoveryQueue = [];
      discoverySeen = Object.create(null);
      if (similarInflight && similarInflight.abort) similarInflight.abort();
      updateSimilarAddState();
    }

    var discoveryQueue = [];
    var discoverySeen = Object.create(null);
    var discoveryRunning = false;
    var discoveryGeneration = 0;
    var discoveryRetryTimer = null;
    var discoveryRetryCount = 0;

    function discoveryKey(value) {
      return normalize(value).toLowerCase();
    }

    function pruneSuggestions() {
      var existing = new Set(items.map(function (it) {
        return discoveryKey(it);
      }));
      similarSuggestions = similarSuggestions.filter(function (row) {
        var key = discoveryKey(row.username);
        if (!existing.has(key)) return true;
        delete similarSelected[key];
        return false;
      });
      if (similarSuggestions.length) {
        if (similarAddBtn) similarAddBtn.hidden = false;
        renderSimilarList();
      } else {
        updateSimilarAddState();
      }
    }

    function fetchSimilar(seed) {
      if (!similarUrl || !similarPanel || !similarBody) return;
      seed = normalize(seed);
      if (!seed) return;
      activeSimilarSeed = seed;
      similarPanel.hidden = false;
      pruneSuggestions();
      if (items.length >= 100) {
        setSimilarStatus("به سقف ۱۰۰ کانال رسیده‌اید.");
        return;
      }
      var key = discoveryKey(seed);
      if (!discoverySeen[key]) {
        discoverySeen[key] = "queued";
        discoveryQueue.push(seed);
      }
      drainDiscovery();
    }

    async function drainDiscovery() {
      if (discoveryRunning || discoveryRetryTimer || !discoveryQueue.length || items.length >= 100) return;
      discoveryRunning = true;
      var generation = discoveryGeneration;
      try {
        while (discoveryQueue.length && items.length < 100 && generation === discoveryGeneration) {
          var seed = discoveryQueue.shift();
          var key = discoveryKey(seed);
          setSimilarStatus("در حال یافتن کانال‌های مرتبط…");
          if (!similarSuggestions.length) renderSimilarSkeleton();
          var body = new FormData();
          body.set("seed", seed);
          body.set("limit", "12");
          body.set("exclude", JSON.stringify(items.map(function (it) { return it; })));
          var csrf = csrfTokenFrom(root);
          if (csrf) body.set("csrfmiddlewaretoken", csrf);
          try {
            var response = await fetch(similarUrl, {
              method: "POST", body: body, credentials: "same-origin",
              headers: {"X-Requested-With": "XMLHttpRequest", "X-CSRFToken": csrf || ""}
            });
            var data = await response.json();
            if (generation !== discoveryGeneration) return;
            if (data.feature_enabled === false) { hideSimilar(); return; }
            if (!response.ok) {
              delete discoverySeen[key];
              setSimilarStatus(data.message_fa || "دریافت پیشنهادها موقتاً ممکن نیست.");
              if (!similarSuggestions.length) renderSimilarEmpty(data.message_fa);
              if (response.status === 429) {
                discoverySeen[key] = "queued";
                discoveryQueue.unshift(seed);
                var retryAfter = Number(response.headers.get("Retry-After"));
                var delay = Math.max(1000, retryAfter > 0 ? retryAfter * 1000 : Math.min(60000, 5000 * Math.pow(2, Math.min(discoveryRetryCount++, 4))));
                discoveryRetryTimer = setTimeout(function () {
                  discoveryRetryTimer = null;
                  drainDiscovery();
                }, delay);
                return;
              }
              continue;
            }
            discoveryRetryCount = 0;
            discoverySeen[key] = "done";
            var known = new Set(similarSuggestions.map(function (row) { return discoveryKey(row.username); }));
            var existing = new Set(items.map(function (it) { return discoveryKey(it); }));
            (Array.isArray(data.items) ? data.items : []).forEach(function (row) {
              if (!row || !row.username) return;
              var u = normalize(row.username);
              var k = discoveryKey(u);
              if (!u || k === key || known.has(k) || existing.has(k)) return;
              known.add(k);
              similarSuggestions.push(Object.assign({}, row, {username: u}));
            });
            pruneSuggestions();
            if (!similarSuggestions.length) renderSimilarEmpty(data.message_fa);
            setSimilarStatus(similarSuggestions.length ? "پیشنهادها بر اساس انتخاب‌های شما به‌روز شدند." : "");
          } catch (err) {
            if (generation !== discoveryGeneration) return;
            delete discoverySeen[key];
            setSimilarStatus("پیشنهادها موقتاً در دسترس نیست؛ می‌توانید دستی ادامه دهید.");
            if (!similarSuggestions.length) renderSimilarEmpty("پیشنهادها موقتاً در دسترس نیست.");
          }
        }
      } finally {
        discoveryRunning = false;
        if (discoveryQueue.length && items.length < 100) drainDiscovery();
      }
    }
    function renderList() {
      list.replaceChildren();
      items.forEach(function (val, idx) {
        var li = document.createElement("li");
        li.className = "chip";
        li.textContent = val;
        var btn = document.createElement("button");
        btn.type = "button";
        btn.textContent = "×";
        btn.setAttribute("aria-label", "حذف " + val);
        btn.addEventListener("click", function () {
          items.splice(idx, 1);
          syncHidden();
          renderList();
          updateOpenBtn();
          dispatchInput(root);
          if (!items.length) hideSimilar();
          else if (activeSimilarSeed) fetchSimilar(items[items.length - 1]);
        });
        li.appendChild(btn);
        list.appendChild(li);
      });
    }

    function addChannel(raw, opts) {
      opts = opts || {};
      var v = normalize(raw);
      if (!v) return false;
      if (items.length >= 100) return false;
      if (
        items.some(function (it) {
          return it.toLowerCase() === v.toLowerCase();
        })
      ) {
        return false;
      }
      items.push(v);
      syncHidden();
      renderList();
      updateOpenBtn();
      dispatchInput(root);
      if (opts.fetchSimilar !== false) fetchSimilar(v);
      return true;
    }

    function addCurrent() {
      var v = normalize(input.value);
      if (!v) return;
      if (!addChannel(v)) return;
      input.value = "";
      if (resolveUrl) {
        fetch(resolveUrl + "?username=" + encodeURIComponent(v.replace(/^@/, "")), {
          credentials: "same-origin",
        }).catch(function () {});
      }
    }

    if (addBtn) addBtn.addEventListener("click", addCurrent);
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        addCurrent();
      }
    });
    if (openBtn) {
      openBtn.addEventListener("click", function () {
        if (!items.length) return;
        fetchSimilar(items[items.length - 1]);
      });
    }
    if (similarAddBtn) {
      similarAddBtn.addEventListener("click", function () {
        var added = 0;
        var newSeeds = [];
        similarSuggestions.forEach(function (sug) {
          var key = String(sug.username || "").toLowerCase();
          if (!similarSelected[key]) return;
          if (addChannel(sug.username, { fetchSimilar: false })) { added += 1; newSeeds.push(sug.username); }
        });
        if (added) {
          similarSelected = {};
          updateSimilarAddState();
          pruneSuggestions();
          newSeeds.forEach(fetchSimilar);
        }
      });
    }

    syncHidden();
    renderList();
    updateOpenBtn();
    if (items.length && similarUrl) {
      // پنل را مخفی نگه می‌داریم تا کاربر خودش «افزودن کانال‌های مشابه» را بزند
      // مثل رفتار لینک Add similar channels در ads.telegram.org
    }
  }

  function initLocationPicker(form) {
    var root = form.querySelector("[data-location-picker]");
    if (!root) return;
    var search = root.querySelector("[data-location-search]");
    var results = root.querySelector("[data-location-results]");
    var chips = root.querySelector("[data-location-chips]");
    var hiddenWrap = root.querySelector("[data-location-hidden]");
    var status = root.querySelector("[data-location-status]");
    var base = form.getAttribute("data-catalog-locations");
    var countryRoot = form.querySelector('[data-field="country_codes"]');
    if (!search || !results || !chips || !hiddenWrap || !base || !status || !countryRoot) return;
    var requestNumber = 0, controller = null;

    function country() {
      var selected = countryRoot.querySelectorAll("[data-ms-hidden] input");
      return selected.length === 1 ? selected[0].value : "";
    }
    function resetResults() {
      requestNumber += 1;
      if (controller) controller.abort();
      results.replaceChildren(); results.hidden = true;
    }
    function renderChips() {
      chips.replaceChildren();
      Array.from(hiddenWrap.querySelectorAll("input")).forEach(function(inp) {
        appendChip(chips, inp.dataset.label || ("موقعیت #" + inp.value), function() {
          inp.remove(); renderChips(); dispatchInput(root);
        });
      });
    }
    var previousCountry = country();
    function countryChanged() {
      var selected = country();
      if (selected !== previousCountry) {
        previousCountry = selected;
        resetResults();
        hiddenWrap.replaceChildren(); renderChips();
        search.value = "";
        status.textContent = "با تغییر کشور، موقعیت‌های قبلی حذف شدند.";
        dispatchInput(root);
      }
      search.disabled = !selected;
      if (!selected) status.textContent = "برای انتخاب شهر، دقیقاً یک کشور انتخاب کنید.";
    }
    countryRoot.addEventListener("input", countryChanged);
    search.disabled = !previousCountry;
    if (!previousCountry) status.textContent = "برای انتخاب شهر، دقیقاً یک کشور انتخاب کنید.";
    renderChips();

    var queryLocations = debounce(function() {
      var selectedCountry = country(), q = search.value.trim();
      if (!selectedCountry || q.length < 2) return;
      var seq = ++requestNumber;
      controller = new AbortController();
      status.textContent = "در حال جستجو…";
      fetch(base + "?country=" + encodeURIComponent(selectedCountry) + "&q=" + encodeURIComponent(q),
        {credentials:"same-origin", signal:controller.signal})
        .then(function(r) { return r.json().then(function(body) {return {ok:r.ok,body:body};}); })
        .then(function(response) {
          if (seq !== requestNumber || country() !== selectedCountry || q !== search.value.trim()) return;
          results.replaceChildren();
          if (!response.ok || !response.body.ok) {
            status.textContent = response.body.message || "فهرست موقعیت‌ها در دسترس نیست.";
            return;
          }
          var items = response.body.items || [];
          var picked = new Set(Array.from(hiddenWrap.querySelectorAll("input")).map(function(inp){return inp.value;}));
          items.filter(function(loc){return loc.verified && loc.country_code === selectedCountry && !picked.has(String(loc.location_id));}).forEach(function(loc) {
            suggestionButton(results, loc.name, loc.region, function() {
              if (country() !== selectedCountry || hiddenWrap.querySelectorAll("input").length >= 20) {
                status.textContent = "حداکثر ۲۰ موقعیت در یک کشور قابل انتخاب است."; return;
              }
              var inp = document.createElement("input");
              inp.type = "hidden"; inp.name = "location_ids"; inp.value = String(loc.location_id); inp.dataset.label = loc.name;
              hiddenWrap.appendChild(inp);
              resetResults(); renderChips(); search.value = ""; status.textContent = "موقعیت اضافه شد.";
              dispatchInput(root); search.focus();
            });
          });
          results.hidden = !results.children.length;
          status.textContent = results.hidden ? "موقعیت دیگری یافت نشد." : "موقعیت موردنظر را انتخاب کنید.";
        })
        .catch(function(err) { if (err.name !== "AbortError" && seq === requestNumber) status.textContent = "ارتباط با فهرست موقعیت‌ها برقرار نشد."; });
    }, 350);
    search.addEventListener("input", function() {
      resetResults();
      status.textContent = search.value.trim().length >= 2 ? "در حال جستجو…" : "حداقل دو حرف بنویسید.";
      queryLocations();
    });
    search.addEventListener("keydown", function(event) {
      if (event.key === "Enter") event.preventDefault();
      if (event.key === "ArrowDown") {
        event.preventDefault(); var first = results.querySelector("button"); if (first) first.focus();
      }
      if (event.key === "Escape") resetResults();
    });
    root.addEventListener("focusout", function(event) {
      if (!root.contains(event.relatedTarget)) resetResults();
    });
  }

  function initPolicyRefresh(form) {
    var url = form.getAttribute("data-policy-preview-url");
    var panel = form.querySelector("[data-policy-panel]");
    var btn = form.querySelector("[data-policy-refresh]");
    var status = form.querySelector("[data-policy-refresh-status]");
    if (!url || !panel) return;

    var pending = null;
    var retryTimer = null;
    var requestSeq = 0;
    var severityLabel = {
      blocked: "نیازمند اصلاح",
      review_required: "نیازمند بررسی",
      warning: "هشدار",
      info: "راهنما",
    };

    function toPersianDigits(value) {
      return String(value == null ? 0 : value).replace(/\d/g, function (d) {
        return "۰۱۲۳۴۵۶۷۸۹"[d];
      });
    }

    function setStatus(text) {
      if (status) status.textContent = text || "";
    }

    function updateCounts(counts) {
      var map = counts || {};
      var blocked = Number(map.blocked || 0);
      var review = Number(map.review_required || 0);
      panel.querySelectorAll("[data-policy-count]").forEach(function (el) {
        var key = el.getAttribute("data-policy-count");
        var raw = Number(map[key] || 0);
        var value = toPersianDigits(raw);
        var strong = el.querySelector("strong");
        el.classList.toggle("is-zero", raw <= 0);
        if (strong) {
          strong.textContent = value;
          return;
        }
        var labels = {
          blocked: "مسدود",
          review_required: "بررسی",
          warning: "هشدار",
        };
        el.textContent = (labels[key] || key) + ": " + value;
      });
    }

    function updateFindings(findings) {
      var list = panel.querySelector("[data-policy-findings]");
      if (!list) return;
      list.replaceChildren();
      var items = findings || [];
      if (!items.length) {
        var empty = document.createElement("li");
        empty.className = "policy-findings__empty";
        empty.textContent = "مورد مهمی یافت نشد. می‌توانید ادامه دهید.";
        list.appendChild(empty);
        return;
      }
      items.forEach(function (finding) {
        var li = document.createElement("li");
        var severity = finding.severity || "info";
        li.className = "policy-findings__item policy-findings__item--" + severity;

        var top = document.createElement("div");
        top.className = "policy-findings__top";
        var badge = document.createElement("span");
        badge.className = "policy-findings__badge";
        badge.textContent = severityLabel[severity] || severity;
        top.appendChild(badge);
        var clause = finding.source_clause_label || "";
        if (clause) {
          var clauseEl = document.createElement("span");
          clauseEl.className = "policy-findings__clause";
          clauseEl.textContent = clause;
          top.appendChild(clauseEl);
        }
        li.appendChild(top);

        if (finding.rule_title_fa) {
          var ruleTitle = document.createElement("p");
          ruleTitle.className = "policy-findings__rule-title";
          ruleTitle.textContent = finding.rule_title_fa;
          li.appendChild(ruleTitle);
        }

        var message = document.createElement("p");
        message.className = "policy-findings__message";
        message.textContent = finding.message_fa || "";
        li.appendChild(message);

        if (finding.suggestion_fa) {
          var hint = document.createElement("p");
          hint.className = "policy-findings__hint";
          hint.textContent = finding.suggestion_fa;
          li.appendChild(hint);
        }

        var links = document.createElement("div");
        links.className = "policy-findings__links";
        if (finding.field_key) {
          var targetId = "field-" + finding.field_key;
          if (document.getElementById(targetId)) {
            var jump = document.createElement("a");
            jump.className = "policy-findings__jump";
            jump.href = "#" + targetId;
            jump.setAttribute("data-policy-jump", finding.field_key);
            jump.textContent = "رفتن به فیلد";
            links.appendChild(jump);
          }
        }
        if (finding.guide_url) {
          var ruleLink = document.createElement("a");
          ruleLink.className = "policy-findings__rule";
          ruleLink.href = finding.guide_url;
          ruleLink.target = "_blank";
          ruleLink.rel = "noopener";
          ruleLink.textContent = finding.guide_label || "مشاهده قانون";
          links.appendChild(ruleLink);
        }
        if (finding.source_url && finding.source_url !== finding.guide_url) {
          var sourceLink = document.createElement("a");
          sourceLink.className = "policy-findings__source";
          sourceLink.href = finding.source_url;
          sourceLink.target = "_blank";
          sourceLink.rel = "noopener";
          sourceLink.textContent = "منبع رسمی";
          links.appendChild(sourceLink);
        }
        if (links.childNodes.length) li.appendChild(links);

        list.appendChild(li);
      });
    }

    function focusPolicyField(fieldKey) {
      if (!fieldKey) return false;
      var target = document.getElementById("field-" + fieldKey);
      if (!target) return false;
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      target.classList.add("is-policy-focus");
      var focusable = target.matches("input, textarea, select, button")
        ? target
        : target.querySelector("input:not([type='hidden']), textarea, select, button");
      if (focusable && typeof focusable.focus === "function") {
        try {
          focusable.focus({ preventScroll: true });
        } catch (err) {
          focusable.focus();
        }
      }
      window.clearTimeout(focusPolicyField._timer);
      focusPolicyField._timer = window.setTimeout(function () {
        target.classList.remove("is-policy-focus");
      }, 2200);
      return true;
    }

    panel.addEventListener("click", function (event) {
      var jump = event.target.closest("[data-policy-jump]");
      if (!jump || !panel.contains(jump)) return;
      var key = jump.getAttribute("data-policy-jump");
      if (!focusPolicyField(key)) return;
      event.preventDefault();
    });

    function refresh(options) {
      var opts = options || {};
      if (pending && !opts.force) return;
      clearTimeout(retryTimer);
      var seq = ++requestSeq;
      panel.setAttribute("aria-busy", "true");
      panel.classList.add("is-refreshing");
      setStatus("در حال بررسی…");
      var data = new FormData(form);
      data.delete("creative_media");
      pending = fetch(url, { method: "POST", body: data, credentials: "same-origin" })
        .then(function (r) {
          return r.json().then(function (body) {
            return { ok: r.ok, status: r.status, body: body };
          });
        })
        .then(function (response) {
          if (seq !== requestSeq) return;
          var body = response.body || {};
          if (response.status === 429 || body.retry) {
            setStatus(body.message || "چند لحظه بعد دوباره…");
            retryTimer = setTimeout(function () {
              refresh({ force: true });
            }, 1200);
            return;
          }
          if (!response.ok || !body.ok) {
            setStatus(body.message || "بررسی ناموفق");
            return;
          }
          updateCounts(body.counts);
          updateFindings(body.findings);
          var blocked = (body.counts && body.counts.blocked) || 0;
          var review = (body.counts && body.counts.review_required) || 0;
          setStatus(
            body.ready
              ? "از نظر ساختاری آماده‌ست."
              : toPersianDigits(blocked) + " مسدود · " + toPersianDigits(review) + " نیازمند بررسی"
          );
        })
        .catch(function () {
          if (seq === requestSeq) setStatus("بررسی ناموفق");
        })
        .finally(function () {
          if (seq === requestSeq) {
            pending = null;
            panel.removeAttribute("aria-busy");
            panel.classList.remove("is-refreshing");
          }
        });
    }

    var scheduleRefresh = debounce(function () {
      refresh();
    }, 700);

    if (btn) {
      btn.addEventListener("click", function () {
        refresh({ force: true });
      });
    }

    form.addEventListener("input", function (event) {
      var target = event.target;
      if (!target || !target.name) return;
      if (target.type === "file" || target.name === "creative_media" || target.name === "website_photo") return;
      scheduleRefresh();
    });
    form.addEventListener("change", function (event) {
      var target = event.target;
      if (!target || !target.name) return;
      if (target.type === "file") return;
      scheduleRefresh();
    });
  }

  function initFinanceOptionalFields(root) {
    if (!root) return;

    function wireToggle(addSel, clearSel, showEls, hideEls, onClear) {
      var addBtn = root.querySelector(addSel);
      var clearBtn = root.querySelector(clearSel);
      function show() {
        (showEls || []).forEach(function (sel) {
          var el = root.querySelector(sel);
          if (el) el.hidden = false;
        });
        (hideEls || []).forEach(function (sel) {
          var el = root.querySelector(sel);
          if (el) el.hidden = true;
        });
      }
      function hide() {
        if (typeof onClear === "function") onClear();
        (showEls || []).forEach(function (sel) {
          var el = root.querySelector(sel);
          if (el) el.hidden = true;
        });
        (hideEls || []).forEach(function (sel) {
          var el = root.querySelector(sel);
          if (el) el.hidden = false;
        });
      }
      if (addBtn) addBtn.addEventListener("click", function (e) { e.preventDefault(); show(); });
      if (clearBtn) clearBtn.addEventListener("click", function (e) { e.preventDefault(); hide(); });
    }

    wireToggle(
      "[data-daily-cap-add]",
      "[data-daily-cap-clear]",
      ["[data-daily-cap-field]", "[data-daily-cap-clear]"],
      ["[data-daily-cap-add]"],
      function () {
        var wrap = root.querySelector("[data-daily-cap-wrap]");
        if (!wrap) return;
        var raw = wrap.querySelector('[name="daily_cap_toman"]');
        var visible = wrap.querySelector("[data-money-input]");
        if (raw) raw.value = "";
        if (visible) {
          visible.value = "";
          visible.dispatchEvent(new Event("input", { bubbles: true }));
        }
      }
    );

    wireToggle(
      "[data-end-add]",
      "[data-end-clear]",
      ["[data-end-wrap]"],
      ["[data-end-add]"],
      function () {
        var input = root.querySelector('[name="schedule_end"]');
        if (!input) return;
        input.value = "";
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
    );
  }

  document.addEventListener("DOMContentLoaded", function () {
    var form = document.querySelector(".studio-form");
    if (!form) return;
    var conditions = form.querySelector("[data-destination-kind]");
    var destination = form.querySelector('[name="destination"]');
    if (conditions && destination) {
      var lastDestination = destination.value.trim();
      function syncDestinationConditions() {
        var value = destination.value.trim();
        if (value === lastDestination) return;
        lastDestination = value;
        var kind = "";
        try {
          var u = new URL(value.includes("://") ? value : "https://" + value);
          kind = ["t.me","www.t.me","telegram.me","www.telegram.me"].includes(u.hostname)
            ? (conditions.dataset.destinationObjective === "bot" || /bot$/i.test(u.pathname.split("/")[1] || "") || u.searchParams.has("start") || u.searchParams.has("startapp") ? "bot" : "channel")
            : "website";
        } catch (_) {}
        conditions.querySelectorAll('input[type="checkbox"]').forEach(function(input){ input.checked = false; });
        conditions.querySelectorAll("[data-confirm-kind]").forEach(function(row) {
          var visible = row.dataset.confirmKind === kind;
          row.hidden = !visible;
          if (visible) row.style.removeProperty("display"); else row.style.setProperty("display","none","important");
          row.querySelector("input").disabled = !visible;
        });
      }
      destination.addEventListener("input", syncDestinationConditions);
      destination.addEventListener("change", syncDestinationConditions);
    }
    initAutosave(form);
    initStudioMode(form);
    initFinanceOptionalFields(form);
    form.querySelectorAll("[data-creative-template-text]").forEach(function(btn) {
      btn.addEventListener("click", function() {
        var text = form.querySelector('[name="ad_text"]');
        var cta = form.querySelector('[name="cta_label"]');
        if (text) {text.value = btn.dataset.creativeTemplateText; dispatchInput(text);}
        if (cta) {cta.value = btn.dataset.creativeTemplateCta || ""; dispatchInput(cta);}
      });
    });
    initPolicyRefresh(form);
    initLocationPicker(form);
    document.querySelectorAll("[data-search-chips]").forEach(initSearchChips);
    document.querySelectorAll("[data-multiselect]").forEach(initMultiselect);
    initChannelMode(form);
    document.querySelectorAll("[data-schedule-editor]").forEach(initScheduleEditor);
    document.querySelectorAll("[data-bot-selector]").forEach(function (el) {
      initBotTargetingSelector(
        el,
        form.getAttribute("data-resolve-bot"),
        form.getAttribute("data-similar-bots")
      );
    });
    document.querySelectorAll("[data-channel-selector]").forEach(function (el) {
      initChannelTargetingSelector(
        el,
        form.getAttribute("data-resolve-channel"),
        form.getAttribute("data-similar-channels")
      );
    });
    var adText = document.querySelector("[data-ad-text-counter]");
    if (adText) initAdTextCounter(adText);
  });
})();
