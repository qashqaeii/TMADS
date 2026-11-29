/** Atlas progressive motion: content is never hidden, including with JS disabled.
 * Public pages retain their page-specific Orbit motion; workspace cards animate once.
 */
(function(){
  "use strict";
  function reveal(root){
    if(!root)return;
    if(root.classList && root.classList.contains("motion-reveal"))root.classList.add("is-revealed");
    if(root.querySelectorAll)root.querySelectorAll(".motion-reveal").forEach(function(el){el.classList.add("is-revealed");});
  }
  window.tmadsRevealIn=reveal;
  var seen=new WeakSet(), active=new Map(), observer=null, scheduled=false;
  var preference=window.matchMedia("(prefers-reduced-motion: reduce)");
  var selectors=[
    "[data-atlas-motion]",
    ".ga-home-metric", ".ga-home-panel",
    ".ga-atlas-path-card", ".ga-atlas-connection-card",
    ".ga-atlas-sms-status>div", ".ga-atlas-wallet .ga-wallet-summary>article",
    ".ga-atlas-ops .kpi-exec-grid>article",
    ".ga-atlas-detail .campaign-detail__metric",
    ".ga-atlas-campaigns .ga-panel",
    ".ga-atlas-help .record-list__item"
  ].join(",");
  var frames={
    reveal:[{opacity:.87,transform:"translateY(9px)"},{opacity:1,transform:"none"}],
    scale:[{opacity:.9,transform:"scale(.985)"},{opacity:1,transform:"none"}],
    split:[{opacity:.9,transform:"translateX(7px)"},{opacity:1,transform:"none"}],
    progressive:[{opacity:.8},{opacity:1}],
    cta:[{opacity:.88,transform:"translateY(5px)"},{opacity:1,transform:"none"}]
  };
  function stop(){
    active.forEach(function(animation){animation.cancel();});
    active.clear();
  }
  function enter(el){
    if(seen.has(el))return;
    seen.add(el);
    if(observer)observer.unobserve(el);
    el.dataset.atlasMotionSeen="true";
    if(preference.matches||document.hidden||!el.animate||el.contains(document.activeElement))return;
    if(el.closest("dialog, [aria-modal=true], [data-mobile-drawer], .is-syncing, [aria-busy=true]"))return;
    if(el.querySelector("dialog, [data-mobile-drawer]"))return;
    // Avoid animating sticky/fixed controls and ancestors of active animations.
    if(/^(fixed|sticky)$/.test(getComputedStyle(el).position))return;
    var nested=false;
    active.forEach(function(_,other){if(other.contains(el)||el.contains(other))nested=true;});
    if(nested||active.size>=12)return;
    var kind=el.dataset.atlasMotion|| (el.matches(".ga-home-metric,.ga-atlas-sms-status>div")?"scale":"reveal");
    if(!Object.prototype.hasOwnProperty.call(frames,kind))kind="reveal";
    var index=Array.prototype.indexOf.call(el.parentElement.children,el);
    var animation=el.animate(frames[kind],{duration:kind==="cta"?320:380,delay:Math.min(Math.max(index,0),3)*35,easing:"cubic-bezier(.2,.75,.25,1)"});
    active.set(el,animation);
    animation.onfinish=animation.oncancel=function(){active.delete(el);};
  }
  function scan(){
    scheduled=false;
    reveal(document);
    if(!document.body.classList.contains("is-app"))return;
    var main=document.getElementById("main-content");
    if(!main)return;
    document.body.dataset.atlasMotionReady="true";
    var candidates=Array.from(main.querySelectorAll(selectors)).slice(0,96);
    if(preference.matches||!("IntersectionObserver" in window)){
      candidates.forEach(function(el){seen.add(el);el.dataset.atlasMotionSeen="true";});
      return;
    }
    if(!observer)observer=new IntersectionObserver(function(entries){
      entries.forEach(function(entry){if(entry.isIntersecting)enter(entry.target);});
    },{threshold:.08});
    candidates.forEach(function(el){if(!seen.has(el))observer.observe(el);});
  }
  function boot(){if(!scheduled){scheduled=true;requestAnimationFrame(scan);}}
  if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",boot);else boot();
  document.addEventListener("alpine:initialized",boot);
  document.addEventListener("htmx:afterSettle",boot);
  document.addEventListener("focusin",function(event){
    active.forEach(function(animation,el){if(el.contains(event.target))animation.cancel();});
  });
  document.addEventListener("visibilitychange",function(){if(document.hidden)stop();});
  if(preference.addEventListener)preference.addEventListener("change",function(){
    if(preference.matches){stop();if(observer){observer.disconnect();observer=null;}}
    boot();
  });
})();
