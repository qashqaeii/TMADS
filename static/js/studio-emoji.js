(() => {
  "use strict";
  const editor = document.querySelector(".studio-emoji-editor");
  if (!editor) return;
  const input = editor.querySelector("textarea"), toggle = editor.querySelector(".studio-emoji-toggle"), panel = editor.querySelector(".studio-emoji-panel");
  const groups = [
    ["اخیر","🕘",""],
    ["چهره‌ها","😀","😀 😃 😄 😁 😆 😅 😂 🤣 😊 🙂 🙃 😉 😍 🥰 😘 😎 🤩 🤔 🤗 🤭 😇 😌 😋 😜 🤪 😴 😮 😢 😭 😤 😡 🥳 😏 🫡"],
    ["دست‌ها","👍","👍 👎 👏 🙌 🤝 🙏 💪 ✌️ 👌 🤞 👋 🤟 ☝️ 👀 💯"],
    ["تبلیغات","🚀","🚀 ⚡ 🔥 ✨ ⭐ 🌟 💎 🎁 🎉 🎯 🏆 🥇 💰 💳 🛒 🛍️ 📦 📣 📢 🔔 ⏰ ⏳ ✅ ☑️ ❌ ➡️ 🔗 📌 📍 🆕 🆓"],
    ["فناوری","🌐","🌐 💻 📱 🖥️ ⌨️ 🖱️ 🔒 🔐 🔑 🛡️ 📡 📶 🤖 ⚙️ 🔧 💡 🔋 🔌 🎮 🎧 📷 🎥"],
    ["طبیعت","🌿","🌿 🌱 🍀 🌷 🌹 🌻 🌸 🌈 ☀️ 🌙 ☁️ ❄️ 🌊 🌍 🌎 🌏 🐱 🐶 🦋"],
    ["خوراک","🍕","🍕 🍔 🍟 🍎 🍓 🍇 🍉 🍰 🎂 🍫 ☕ 🍵 🥤 🍽️"],
    ["سفر و فعالیت","✈️","✈️ 🚗 🚕 🚌 🚆 🚢 🏠 🏢 🏖️ 🏔️ 🗺️ ⚽ 🏀 🏋️ 🏃 🚴 🎵 🎨 📚 🎓 🚙 🚐 🚎 🚓 🚑 🚒 🚚 🚛 🚜 🏍️ 🛵 🚲 🛴 🚦 ⛽ ⚓ ⛵ 🛥️ 🚁 🚂 🚇 🚊 🚉 🏆 🎾 🏐 🏓 🏸 🎮 🎸 🎬"],
    ["نمادها","❤️","❤️ 🧡 💛 💚 💙 💜 🖤 🤍 💖 💕 💬 💭 ❓ ❗ ⚠️ ℹ️ ➕ ➖ ♻️ 🔴 🟢 🔵 🟣"]
  ];
  const aliases = {"🚀":"موشک سرعت rocket","⚡":"برق سرعت lightning","🌐":"اینترنت شبکه globe","🎁":"هدیه رایگان gift","🔒":"قفل امنیت lock","🔥":"آتش fire","❤️":"قلب heart","🎯":"هدف target","😊":"لبخند smile","💰":"پول قیمت money","📱":"موبایل phone","✅":"تایید check","🌍":"زمین جهان world"};
  let recent = [], active = 1, start = 0, end = 0, page = 0;
  const pageSize = 32;
  try { const saved = JSON.parse(localStorage.getItem("studioEmojiRecent") || "[]"); if (Array.isArray(saved)) recent = saved.filter(x => typeof x === "string" && groups.some(g => g[2].split(" ").includes(x))).slice(0,24); } catch (_) {}
  const make = (tag, cls, value) => { const el = document.createElement(tag); el.className = cls; if (value) el.textContent = value; return el; };
  const search = make("input","studio-emoji-search"); search.type="search"; search.placeholder="جستجوی ایموجی"; search.setAttribute("aria-label","جستجوی ایموجی");
  const tabs = make("div","studio-emoji-tabs"), grid = make("div","studio-emoji-grid"), status = make("p","studio-emoji-status"); status.setAttribute("role","status");
  const footer = make("div","studio-emoji-footer"), prev = make("button","studio-emoji-page","‹"), next = make("button","studio-emoji-page","›"), pageLabel = make("span","studio-emoji-page-label");
  prev.type = next.type = "button";
  prev.setAttribute("aria-label","صفحه قبلی ایموجی‌ها"); next.setAttribute("aria-label","صفحه بعدی ایموجی‌ها");
  prev.onclick = () => { if(page>0){page--;render();} };
  next.onclick = () => { page++;render(); };
  footer.append(prev,pageLabel,next);
  panel.append(search,tabs,grid,status,footer);
  panel.setAttribute("role","region"); panel.setAttribute("aria-label","انتخاب ایموجی");
  function place(){
    const a=toggle.getBoundingClientRect(), w=Math.min(352,window.innerWidth-24);
    panel.style.width=w+"px";
    panel.style.left=Math.max(12,Math.min(a.left,window.innerWidth-w-12))+"px";
    const height=panel.offsetHeight;
    panel.style.top=Math.max(12,Math.min(a.top-height-8,window.innerHeight-height-12))+"px";
  }
  function remember(){ start=input.selectionStart; end=input.selectionEnd; }
  function close(focus=false){ panel.hidden=true; toggle.setAttribute("aria-expanded","false"); if(focus) input.focus(); }
  function insert(value){
    const next=input.value.slice(0,start)+value+input.value.slice(end);
    if(next.length>input.maxLength){status.textContent="ظرفیت متن تبلیغ تکمیل شده است.";return;}
    input.setRangeText(value,start,end,"end"); remember();
    recent=[value,...recent.filter(x=>x!==value)].slice(0,24);
    try{localStorage.setItem("studioEmojiRecent",JSON.stringify(recent));}catch(_){}
    input.dispatchEvent(new Event("input",{bubbles:true})); input.dispatchEvent(new Event("change",{bubbles:true}));
    close(true); input.setSelectionRange(start,end);
  }
  function render(){
    tabs.replaceChildren(); grid.replaceChildren(); status.textContent="";
    groups.forEach((g,i)=>{const b=make("button","studio-emoji-tab",g[1]);b.type="button";b.title=g[0];b.setAttribute("aria-label",g[0]);b.setAttribute("aria-pressed",String(i===active));b.onclick=()=>{active=i;page=0;search.value="";render();};tabs.append(b);});
    const q=search.value.trim().toLowerCase();
    const values=q?[...new Set(groups.flatMap(g=>g[2].split(" ").filter(e=>e&&(e.includes(q)||g[0].includes(q)||(aliases[e]||"").includes(q)))))]:active===0?recent:groups[active][2].split(" ");
    const all=values.filter(Boolean), pages=Math.max(1,Math.ceil(all.length/pageSize));
    page=Math.min(page,pages-1); prev.disabled=page===0; next.disabled=page>=pages-1; footer.hidden=pages<=1;
    pageLabel.textContent=(page+1).toLocaleString("fa-IR")+" / "+pages.toLocaleString("fa-IR");
    all.slice(page*pageSize,(page+1)*pageSize).forEach(e=>{const b=make("button","studio-emoji-item",e);b.type="button";b.title=aliases[e]||e;b.setAttribute("aria-label",aliases[e]||e);b.onclick=()=>insert(e);grid.append(b);});
    if(!all.length)status.textContent="ایموجی یافت نشد.";
    place();
  }
  ["input","click","keyup","select","blur"].forEach(event=>input.addEventListener(event,remember));
  toggle.addEventListener("click",()=>{if(!panel.hidden){close();return;}remember();panel.hidden=false;toggle.setAttribute("aria-expanded","true");search.value="";page=0;render();search.focus({preventScroll:true});});
  search.addEventListener("input",()=>{page=0;render();});
  window.addEventListener("resize",()=>{if(!panel.hidden)place();});
  window.addEventListener("scroll",()=>{if(!panel.hidden)place();},true);
  editor.querySelectorAll("[data-ai-open]").forEach(b=>b.addEventListener("click",()=>close()));
  document.addEventListener("pointerdown",e=>{if(!editor.contains(e.target))close();});
  editor.addEventListener("keydown",e=>{if(e.key==="Escape"&&!panel.hidden){e.preventDefault();close(true);}});
})();
