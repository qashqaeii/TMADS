/* Single delegated tab keyboard handler for static and replaced fragments. */
(function(){
  "use strict";
  document.addEventListener("keydown",function(event){
    if(event.defaultPrevented||event.altKey||event.ctrlKey||event.metaKey||event.shiftKey||!(event.target instanceof Element))return;
    const source=event.target.closest('[role="tab"]');
    const list=source&&source.closest('[role="tablist"]');
    if(!list||!["ArrowLeft","ArrowRight","Home","End"].includes(event.key))return;
    const tabs=Array.from(list.querySelectorAll('[role="tab"]')).filter(tab=>
      tab.closest('[role="tablist"]')===list&&!tab.disabled&&tab.getAttribute("aria-disabled")!=="true"&&tab.getClientRects().length);
    const current=tabs.indexOf(source);if(current<0)return;
    const rtl=getComputedStyle(list).direction==="rtl";
    let next=event.key==="Home"?0:event.key==="End"?tabs.length-1:(current+(event.key==="ArrowLeft"?(rtl?1:-1):(rtl?-1:1))+tabs.length)%tabs.length;
    event.preventDefault();
    tabs[next].click();
    tabs[next].focus({preventScroll:true});
    tabs[next].scrollIntoView({block:"nearest",inline:"nearest",behavior:"auto"});
  });
})();
