// Independent, read-only browser validation against the disposable local app.
const {test, expect} = require('@playwright/test');
const routes = {
  customer: ['/app/','/campaigns/','/accounts/telegram-connections/','/accounts/advertiser-account/','/accounts/advertiser-account/ads/','/accounts/advertiser-assets/','/finance/wallet/','/finance/invoices/','/finance/refunds/','/finance/transactions/','/finance/wallet/topup/','/app/ad-policies/','/support/','/support/new/','/accounts/profile/','/accounts/profile/sms/','/app/notifications/'],
  ops: ['/ops/','/ops/security/','/ops/alerts/','/ops/support/','/ops/financial-center/','/ops/business-analytics/','/ops/customers/','/ops/campaigns/','/ops/remote-operations/','/ops/related-accounts/','/ops/telegram-account/','/ops/telegram-account/credentials/','/ops/funding-transfers/','/ops/refunds/','/ops/exchange-rates/','/ops/sms/','/ops/api-status/','/ops/system-health/','/ops/release-readiness/','/ops/audit/'],
};
const credentials = role => role === 'ops'
  ? [process.env.TMADS_E2E_OPS_USERNAME,process.env.TMADS_E2E_OPS_PASSWORD]
  : [process.env.TMADS_E2E_USERNAME,process.env.TMADS_E2E_PASSWORD];
async function login(page, role) {
  const [user,pass] = credentials(role);
  expect(user && pass,'Provide disposable local '+role+' credentials').toBeTruthy();
  await page.goto('/accounts/login/');
  await page.locator('#id_username').fill(user);
  await page.locator('#id_password').fill(pass);
  await page.locator('form button[type=submit]').first().click();
  await expect(page.locator('[data-ga-atlas-shell]')).toBeVisible();
}
async function geometry(page) {
  return page.evaluate(() => {
    const main = document.querySelector('#main-content');
    const width = document.documentElement.clientWidth;
    return {
      width, documentWidth:document.documentElement.scrollWidth,
      mainWidth:main.clientWidth, mainScroll:main.scrollWidth,
      offenders:Array.from(main.querySelectorAll('*')).filter(el=>{
        const r=el.getBoundingClientRect();
        return r.width>0 && (r.right>width+2||r.left < -2) &&
          !el.closest('.table-wrap,.table-scroll,.ga-signature-table-region,.ga-ref-table-wrap,.campaign-table-desktop,dialog:not([open]),.sr-only');
      }).slice(0,15).map(el=>({tag:el.tagName,id:el.id,classes:typeof el.className==='string'?el.className.slice(0,160):''}))
    };
  });
}
for(const role of Object.keys(routes)) {
  test(role+' responsive route audit',async({page},testInfo)=>{
    test.setTimeout(600000);
    await login(page,role);
    await page.emulateMedia({reducedMotion:'reduce'});
    const failures=[];
    for(const width of [320,375,768,900,901,1440]) {
      await page.setViewportSize({width,height:900});
      for(const route of routes[role]) {
        const response=await page.goto(route,{waitUntil:'domcontentloaded'});
        expect.soft(response.status(),route).toBe(200);
        expect.soft(new URL(page.url()).pathname,route).toBe(route);
        await expect(page.locator('#main-content')).toBeVisible();
        const g=await geometry(page);
        if(g.documentWidth>g.width+2||g.mainScroll>g.mainWidth+2) failures.push({route,width,...g});
        expect.soft(g.documentWidth,route+' document '+width+' '+JSON.stringify(g.offenders)).toBeLessThanOrEqual(g.width+2);
        expect.soft(g.mainScroll,route+' content '+width).toBeLessThanOrEqual(g.mainWidth+2);
        if(route==='/ops/') {
          await expect(page.locator('[data-command-center] .cc-kpi')).toHaveCount(4);
          for(const card of await page.locator('.cc-kpi').all()) {
            expect.soft(await card.evaluate(el=>el.scrollWidth<=el.clientWidth+2),'KPI containment '+width).toBe(true);
          }
        }
      }
    }
    await testInfo.attach('overflow-diagnostics',{body:JSON.stringify(failures,null,2),contentType:'application/json'});
  });
}
test('mobile drawer keyboard containment and actual opener restoration',async({page})=>{
  await page.setViewportSize({width:375,height:812});
  await login(page,'customer');
  await page.goto('/app/');
  const drawer=page.locator('#app-sidebar');
  const triggers=page.locator('button[aria-controls=app-sidebar]');
  const trigger=page.locator('.ga-dashboard-mobile-nav button[aria-controls=app-sidebar]');
  await trigger.click();
  await expect(drawer).toHaveAttribute('aria-modal','true');
  await expect(drawer.locator('.sidebar-close')).toBeFocused();
  for(const button of await triggers.all()) await expect(button).toHaveAttribute('aria-expanded','true');
  await page.keyboard.press('Shift+Tab');
  expect(await drawer.evaluate(el=>el.contains(document.activeElement))).toBe(true);
  await page.keyboard.press('Escape');
  await expect(trigger).toBeFocused();
  for(const button of await triggers.all()) await expect(button).toHaveAttribute('aria-expanded','false');
  await expect(page.locator('.app-main')).not.toHaveAttribute('inert','');
  await page.setViewportSize({width:1440,height:900});
  await expect(drawer).not.toHaveAttribute('aria-modal','true');
  expect(await drawer.evaluate(el=>el.inert)).toBe(false);
});
test('confirmation stays reachable and cancellation performs no submit',async({page})=>{
  await page.setViewportSize({width:320,height:480});
  await login(page,'customer');
  await page.evaluate(()=>{
    const form=document.createElement('form');
    form.id='qa-confirm-form'; form.dataset.confirmMessage='متن آزمایشی '.repeat(120);
    form.innerHTML='<button id="qa-confirm-opener" type="submit">آزمایش</button>';
    form.addEventListener('submit',event=>{event.preventDefault();if(!document.querySelector('#ui-confirmation').open)form.dataset.submitted='true'});
    document.querySelector('#main-content').prepend(form);
  });
  await page.locator('#qa-confirm-opener').click();
  const dialog=page.locator('#ui-confirmation');
  await expect(dialog).toBeVisible();
  const rect=await dialog.boundingBox();
  expect(rect.width).toBeLessThanOrEqual(320);
  expect(rect.height).toBeLessThanOrEqual(480);
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  await expect(page.locator('#qa-confirm-opener')).toBeFocused();
  await expect(page.locator('#qa-confirm-form')).not.toHaveAttribute('data-submitted','true');
});
test('reduced motion disables sustained workspace animation and overlay blur',async({page})=>{
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.setViewportSize({width:1440,height:900});
  await login(page,'customer');
  await page.goto('/app/');
  const result=await page.evaluate(()=>{
    const shell=document.querySelector('[data-ga-atlas-shell]');
    const main=document.querySelector('#main-content');
    const css=getComputedStyle(main);
    return {blur:css.backdropFilter,animations:shell.getAnimations({subtree:true}).filter(a=>a.playState==='running'&&(a.effect?.getTiming().duration>100)).length};
  });
  expect(result.blur).toBe('none');
  expect(result.animations).toBe(0);
});
