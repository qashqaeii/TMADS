const {test, expect} = require('@playwright/test');
const users = {
  customer: [process.env.TMADS_E2E_USERNAME, process.env.TMADS_E2E_PASSWORD],
  ops: [process.env.TMADS_E2E_OPS_USERNAME, process.env.TMADS_E2E_OPS_PASSWORD],
};
const routes = {
  customer: ['/app/','/campaigns/','/accounts/telegram-connections/','/accounts/advertiser-account/','/accounts/advertiser-account/ads/','/accounts/advertiser-assets/','/finance/wallet/','/finance/invoices/','/finance/refunds/','/finance/transactions/','/finance/wallet/topup/','/app/ad-policies/','/support/','/support/new/','/accounts/profile/','/accounts/profile/sms/','/app/notifications/'],
  ops: ['/ops/','/ops/security/','/ops/alerts/','/ops/support/','/ops/financial-center/','/ops/business-analytics/','/ops/customers/','/ops/campaigns/','/ops/remote-operations/','/ops/related-accounts/','/ops/telegram-account/','/ops/telegram-account/credentials/','/ops/funding-transfers/','/ops/refunds/','/ops/exchange-rates/','/ops/sms/','/ops/api-status/','/ops/system-health/','/ops/release-readiness/','/ops/audit/'],
};
async function login(page, credentials) {
  await page.goto('/accounts/login/');
  await page.locator('#id_username').fill(credentials[0]);
  await page.locator('#id_password').fill(credentials[1]);
  await page.locator('form button[type="submit"]').first().click();
  await expect(page.locator('.ui-shell')).toBeVisible();
}
async function assertGlobalIconSystem(page, route, requireIcons=true) {
  const result=await page.evaluate(()=>{
    const selector=[
      ".icon-shell",".ga-ws-icon",".nav-icon",".ga-symbol",".ga-page-heading-icon",
      ".ui-target-symbol",".ui-auth-symbol",".ui-empty__icon",".ui-dialog__symbol",
      ".ui-icon-button",".auth-state-icon",'[class*="__icon"]','[class*="-icon"]',
      '[class*="__glyph"]','[class*="__symbol"]'
    ].join(",");
    const nodes=Array.from(document.querySelectorAll(selector)).filter(el=>
      el.matches(".icon-shell,.ga-ws-icon") || el.querySelector("svg,.icon-shell,[data-lucide]")
    );
    const links=Array.from(document.querySelectorAll('link[rel="stylesheet"]')).map(el=>el.href);
    return {
      iconCssLast:links.length>0 && links[links.length-1].includes("gramads-icon-system.css"),
      nodes:nodes.map(el=>{
        const style=getComputedStyle(el);
        const glyph=el.matches("svg")?el:el.querySelector("svg.lucide-svg,svg.ga-ws-icon,svg");
        const rect=glyph?glyph.getBoundingClientRect():null;
        return {
          className:typeof el.className==="string"?el.className:String(el.className),
          background:style.backgroundColor,
          backgroundImage:style.backgroundImage,
          borderWidth:style.borderTopWidth,
          boxShadow:style.boxShadow,
          glyphWidth:rect?rect.width:null,
          glyphHeight:rect?rect.height:null
        };
      })
    };
  });
  expect(result.iconCssLast,route+" global icon stylesheet must be last").toBe(true);
  if(requireIcons) expect(result.nodes.length,route+" icon wrappers").toBeGreaterThan(0);
  for(const node of result.nodes){
    expect(node.background,route+" "+node.className+" background").toBe("rgba(0, 0, 0, 0)");
    expect(node.backgroundImage,route+" "+node.className+" background image").toBe("none");
    expect(node.borderWidth,route+" "+node.className+" border").toBe("0px");
    expect(node.boxShadow,route+" "+node.className+" shadow").toBe("none");
    // Closed dialogs and collapsed drawers legitimately report a zero-sized SVG.
    // Validate optical bounds only when the glyph is actually rendered.
    if(node.glyphWidth!==null && node.glyphWidth>0 && node.glyphHeight>0){
      expect(node.glyphWidth,route+" "+node.className+" glyph width").toBeLessThanOrEqual(32);
      expect(node.glyphHeight,route+" "+node.className+" glyph height").toBeLessThanOrEqual(32);
    }
  }
}
for (const role of Object.keys(routes)) {
  test(role+' workspace reference — responsive route sweep', async ({page},testInfo) => {
    test.skip(!users[role].every(Boolean),'Requires disposable local '+role+' credentials');
    test.setTimeout(600000);
    await login(page,users[role]);
    await page.emulateMedia({reducedMotion:'reduce'});
    for(const width of [320,360,375,600,768,900,901,1024,1440,1920]){
      await page.setViewportSize({width,height:900});
      for(const route of routes[role]){
        const response=await page.goto(route,{waitUntil:'domcontentloaded'});
        expect(response.status(),route).toBe(200);
        expect(new URL(page.url()).pathname,route).toBe(route);
        await expect(page.locator('body')).toHaveClass(/ga-workspace-system/);
        await assertGlobalIconSystem(page, route);
        if (role === 'ops') {
          await expect(page.locator('.ga-system-navigation')).toBeVisible();
          await expect(page.locator('.ga-customer-nav-section')).toHaveCount(0);
          await expect(page.locator('.ga-ops-premium')).toBeVisible();
          if (route === '/ops/') {
            const cards = page.locator('.ga-ops-center-metrics .kpi-exec');
            await expect(cards).toHaveCount(4);
            for (const card of await cards.all()) {
              const geometry = await card.evaluate(el => {
                const rect = node => {
                  const r = node.getBoundingClientRect();
                  return {left:r.left,right:r.right,top:r.top,bottom:r.bottom};
                };
                const intersects = (a,b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
                const cardRect = rect(el), labelRect = rect(el.querySelector('.kpi-exec__label'));
                const valueRect = rect(el.querySelector('.kpi-exec__value'));
                const iconRect = rect(el.querySelector('.kpi-exec__icon'));
                const body = el.querySelector('.kpi-exec__body');
                return {labelValue:intersects(labelRect,valueRect),iconValue:intersects(iconRect,valueRect),
                  contained:valueRect.left>=cardRect.left-1 && valueRect.right<=cardRect.right+1,
                  bodyRatio:body.getBoundingClientRect().width/el.getBoundingClientRect().width,
                  valueOverflow:el.querySelector('.kpi-exec__value').scrollWidth>el.querySelector('.kpi-exec__value').clientWidth+1};
              });
              expect(geometry.labelValue).toBe(false);
              expect(geometry.iconValue).toBe(false);
              expect(geometry.contained).toBe(true);
              expect(geometry.bodyRatio,route+" @ "+width+" KPI body").toBeGreaterThan(.55);
              expect(geometry.valueOverflow).toBe(false);
            }
          }
          if (route === '/ops/campaigns/' || route === '/ops/refunds/') {
            const actions = page.locator('.ops-filter-actions');
            await expect(actions).toBeVisible();
            expect(await actions.evaluate(el => el.parentElement.classList.contains('filter-exec__grid'))).toBe(true);
          }
          if (route === '/ops/remote-operations/' || route === '/ops/related-accounts/') {
            await expect(page.locator('.ops-queue-empty')).toBeVisible();
            await expect(page.locator('.ops-pager')).toHaveCount(0);
            const emptyHeight = (await page.locator('.ops-queue-empty').boundingBox()).height;
            expect(emptyHeight).toBeLessThan(190);
            if (route === '/ops/remote-operations/') {
              const filter = await page.locator('.ops-remote-filter').boundingBox();
              const frame = await page.locator('.page-frame').boundingBox();
              expect(filter.height).toBeLessThan(width < 800 ? 180 : 125);
              expect(filter.width).toBeGreaterThan(frame.width * .9);
            }
          }
          if (route === '/ops/api-status/' && !(await page.locator('.ops-api-account').count())) {
            const layout = await page.locator('.ops-api-layout').boundingBox();
            const capabilities = await page.locator('.ops-api-capabilities').boundingBox();
            expect(capabilities.width).toBeGreaterThan(layout.width * .95);
          }
          if (route === '/ops/exchange-rates/') {
            const columns = await page.locator('.ops-rate-metrics').evaluate(el => getComputedStyle(el).gridTemplateColumns.trim().split(' ').length);
            expect(columns).toBe(width <= 560 ? 1 : width <= 900 ? 2 : width <= 1280 ? 3 : 5);
            const metrics = page.locator('.ops-rate-metrics .kpi-exec');
            await expect(metrics).toHaveCount(5);
            for (const card of await metrics.all()) {
              const geometry = await card.evaluate(el => {
                const a=el.querySelector('.kpi-exec__label').getBoundingClientRect();
                const value=el.querySelector('.kpi-exec__value');
                const b=value.getBoundingClientRect();
                const body=el.querySelector('.kpi-exec__body');
                return {overlap:a.left<b.right && a.right>b.left && a.top<b.bottom && a.bottom>b.top,
                  valueInside:b.left>=el.getBoundingClientRect().left-1 && b.right<=el.getBoundingClientRect().right+1,
                  bodyRatio:body.getBoundingClientRect().width/el.getBoundingClientRect().width,
                  valueOverflow:value.scrollWidth>value.clientWidth+1};
              });
              expect(geometry.overlap).toBe(false);
              expect(geometry.valueInside).toBe(true);
              expect(geometry.bodyRatio).toBeGreaterThan(.55);
              expect(geometry.valueOverflow).toBe(false);
            }
          }
          if (route === '/ops/api-status/') {
            const status = page.locator('.ops-api-capabilities .ops-api-table .status').first();
            await expect(status).toBeVisible();
            expect(await status.evaluate(el => getComputedStyle(el).whiteSpace)).toBe('nowrap');
          }
          if (route === '/ops/sms/') {
            await expect(page.locator('.ops-sms-metrics .sms-kpi')).toHaveCount(4);
            await expect(page.locator('.sms-kpi__icon')).toHaveCount(4);
          }
        }
        await expect(page.locator('#main-content')).toBeVisible();
        const titleRow = page.locator('.ga-ops-premium .dash-header__title-row').first();
        const subtitle = page.locator('.ga-ops-premium .dash-header .page-sub').first();
        const titleCount = await titleRow.count();
        const subtitleCount = await subtitle.count();
        if (titleCount && subtitleCount) {
          const titleBox = await titleRow.boundingBox();
          const subtitleBox = await subtitle.boundingBox();
          expect(subtitleBox.y).toBeGreaterThanOrEqual(titleBox.y + titleBox.height - 1);
        }
        await expect(page.locator('#ui-confirmation')).toHaveCount(1);
        const overflow=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,offenders:[...document.querySelectorAll('#main-content *')].filter(el=>{const r=el.getBoundingClientRect();return r.width>0&&(r.right>innerWidth+2||r.left< -2)&&!el.closest('.table-wrap');}).slice(0,12).map(el=>({tag:el.tagName,cls:String(el.className).slice(0,160)}))}));
        expect(overflow.scroll,route+' @ '+width+' '+JSON.stringify(overflow.offenders)).toBeLessThanOrEqual(overflow.width+2);
        const css=await page.locator('body').evaluate(el=>getComputedStyle(el).getPropertyValue('--gw-radius').trim());
        expect(css).toBe('12px');
        expect(css).toBe(await page.locator('body').evaluate(el=>getComputedStyle(el).getPropertyValue('--ga-radius-card').trim()));
        if (process.env.TMADS_E2E_CAPTURE === '1') {
          await page.evaluate(()=>document.fonts.ready);
          const file=route.replace(/^\/|\/$/g,'').replaceAll('/','-')||'root';
          await page.screenshot({path:testInfo.outputPath(role+'-'+width+'-'+file+'.png'),fullPage:true,animations:'disabled'});
        }
      }
    }
  });
}
test('shared confirmation closes with Escape and never submits on cancel',async({page})=>{
  test.skip(!users.customer.every(Boolean),'Requires disposable local customer credentials');
  await login(page,users.customer);
  await page.goto('/app/');
  await page.waitForFunction(()=>window.tmadsConfirmReady===true);
  await page.evaluate(()=>{
    const form=document.createElement('form');
    form.dataset.confirmMessage='Local UI test only';
    form.dataset.confirmTitle='تأیید آزمایشی';
    form.id='gw-test-confirm';
    const button=document.createElement('button');
    button.type='submit';
    button.textContent='Local confirmation';
    form.appendChild(button);
    form.addEventListener('submit',e=>e.preventDefault());
    document.getElementById('main-content').prepend(form);
  });
  const trigger=page.locator('#gw-test-confirm button');
  await page.emulateMedia({reducedMotion:'reduce'});
  await trigger.click();
  const dialog=page.locator('#ui-confirmation');
  await expect(dialog).toBeVisible();
  expect(await dialog.evaluate(el=>getComputedStyle(el).animationName)).toBe('none');
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await dialog.getByRole('button',{name:'انصراف',exact:true}).click();
  await expect(dialog).not.toBeVisible();
  await expect(trigger).toBeFocused();
});

test('operator Telegram account facts wrap long values without overlap', async ({page}, testInfo) => {
  test.skip(!users.ops.every(Boolean), 'Requires disposable local operator credentials');
  await login(page, users.ops);
  for (const width of [375, 768, 1440]) {
    await page.setViewportSize({width, height:900});
    await page.goto('/ops/api-status/', {waitUntil:'domcontentloaded'});
    await expect(page.locator('.ops-api-layout')).toBeVisible();
    await page.locator('.ops-api-layout').evaluate(root => {
      const panel=document.createElement('section');
      panel.className='ga-panel ops-api-account';
      const body=document.createElement('div');
      body.className='ga-panel-body ga-api-facts ops-api-facts';
      const facts=[
        ['عنوان','GramAds Central Account'],
        ['ارز','TON'],
        ['مصرف کل','0.125000 TON'],
        ['باقی‌مانده','0.00000012 TON'],
        ['بودجه تبلیغات','123456789.123456 TON'],
        ['شناسه حساب','bj4KvgRwQRW28yLry1O2MrBSH2BBvETPnewLPT8s'],
      ];
      for(const [label,value] of facts){
        const line=document.createElement('div');line.className='finance-line';
        const key=document.createElement('span');key.textContent=label;
        const val=label==='شناسه حساب'?document.createElement('code'):document.createElement('strong');
        if(label==='شناسه حساب')val.dir='ltr';
        val.textContent=value;line.append(key,val);body.append(line);
      }
      panel.append(body);root.prepend(panel);
    });
    const facts=await page.locator('.ops-api-facts .finance-line').evaluateAll(cards=>cards.map(card=>{
      const label=card.querySelector('span').getBoundingClientRect();
      const value=card.querySelector('strong,code').getBoundingClientRect();
      const box=card.getBoundingClientRect();
      return {stacked:label.bottom<=value.top+2,inside:value.left>=box.left-1&&value.right<=box.right+1,
        noOverflow:card.scrollWidth<=card.clientWidth+1};
    }));
    expect(facts).toHaveLength(6);
    for(const fact of facts){expect(fact.stacked).toBe(true);expect(fact.inside).toBe(true);expect(fact.noOverflow).toBe(true);}
    const chip=page.locator('.ops-api-capabilities .ops-api-table .status').first();
    await expect(chip).toBeVisible();
    expect(await chip.evaluate(el=>getComputedStyle(el).whiteSpace)).toBe('nowrap');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
    if(process.env.TMADS_E2E_CAPTURE==='1'){
      await page.evaluate(()=>document.fonts.ready);
      await page.screenshot({path:testInfo.outputPath('ops-api-facts-'+width+'.png'),fullPage:true,animations:'disabled'});
    }
  }
});

test('public pages inherit the global glyph-only icon system', async ({page}) => {
  for (const route of ['/','/features/','/how-it-works/','/pricing/']) {
    const response=await page.goto(route,{waitUntil:'domcontentloaded'});
    expect(response.status(),route).toBe(200);
    await assertGlobalIconSystem(page,route,false);
  }
});

test('Atlas campaign dossier and guided studio — mobile to desktop', async ({page}, testInfo) => {
  test.skip(!users.customer.every(Boolean), 'Requires disposable local customer credentials');
  test.setTimeout(120000);
  await login(page, users.customer);
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/campaigns/');
  const draft=page.locator('.campaign-title').filter({hasText:'کمپین معرفی محصول'}).first();
  await expect(draft).toBeVisible();
  const detailUrl=await draft.getAttribute('href');
  expect(detailUrl).toBeTruthy();
  for (const width of [375,768,1440]) {
    await page.setViewportSize({width,height:900});
    const response=await page.goto(detailUrl);
    expect(response.status()).toBe(200);
    await expect(page.locator('.ga-atlas-detail')).toBeVisible();
    await expect(page.locator('#campaign-panel-overview')).toBeVisible();
    for (const tab of ['analytics','creative','targeting','finance','history','overview']) {
      const button=page.locator('#campaign-tab-'+tab);
      await button.click();
      await expect(button).toHaveAttribute('aria-selected','true');
      await expect(page.locator('#campaign-panel-'+tab)).toBeVisible();
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),tab+' @ '+width).toBe(true);
      if (tab==='analytics' && process.env.TMADS_E2E_CAPTURE==='1') {
        await page.screenshot({path:testInfo.outputPath('atlas-analysis-'+width+'.png'),fullPage:true,animations:'disabled'});
      }
    }
    const menu=page.locator('details[data-disclosure-menu].campaign-detail__toolbar-item');
    await menu.locator('summary').click();
    const edit=menu.getByRole('link',{name:'ویرایش مراحل ساخت'});
    await expect(edit).toBeVisible();
    const studioUrl=await edit.getAttribute('href');
    expect(studioUrl).toBeTruthy();
    const [studio]=await Promise.all([page.waitForNavigation(),edit.click()]);
    expect(studio.status()).toBe(200);
    await expect(page.locator('.ga-atlas-studio')).toBeVisible();
    await expect(page.locator('#campaign-studio-form')).toBeVisible();
    await expect(page.locator('[aria-current="step"]')).toHaveCount(1);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),'studio @ '+width).toBe(true);
    if (process.env.TMADS_E2E_CAPTURE==='1') {
      await page.screenshot({path:testInfo.outputPath('atlas-studio-'+width+'.png'),fullPage:true,animations:'disabled'});
    }
  }
});

test('Atlas finance — amount selection and seeded invoice across viewports', async ({page}, testInfo) => {
  test.skip(!users.customer.every(Boolean), 'Requires disposable local customer credentials');
  test.setTimeout(120000);
  await login(page, users.customer);
  await page.emulateMedia({reducedMotion:'reduce'});
  for (const width of [375,768,1440]) {
    await page.setViewportSize({width,height:900});
    await page.goto('/finance/wallet/topup/');
    const form=page.locator('[data-topup-form]');
    await expect(form).toBeVisible();
    const quick=form.locator('[data-amount="100000"]');
    await quick.click();
    await expect(quick).toHaveAttribute('aria-pressed','true');
    await expect(form.locator('#topup-amount')).toHaveValue('۱۰۰٬۰۰۰');
    await expect(form.locator('[data-topup-value]')).toHaveText('۱۰۰٬۰۰۰ تومان');
    await form.locator('#topup-amount').fill('۲۵۰۰۰۰');
    await expect(form.locator('[data-topup-value]')).toHaveText('۲۵۰٬۰۰۰ تومان');
    await expect(quick).toHaveAttribute('aria-pressed','false');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),'checkout @ '+width).toBe(true);
    if (process.env.TMADS_E2E_CAPTURE==='1') {
      await page.screenshot({path:testInfo.outputPath('atlas-checkout-'+width+'.png'),fullPage:true,animations:'disabled'});
    }
    // Never submit the topup form or contact any payment provider.
    await page.goto('/finance/invoices/');
    const invoice=page.getByRole('link',{name:'VISUAL-001',exact:true});
    const url=await invoice.getAttribute('href');
    expect(url).toBeTruthy();
    const response=await page.goto(url);
    expect(response.status()).toBe(200);
    await expect(page.locator('.ga-atlas-invoice-detail')).toBeVisible();
    await expect(page.locator('.ui-invoice-total')).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),'invoice @ '+width).toBe(true);
    if (process.env.TMADS_E2E_CAPTURE==='1') {
      await page.screenshot({path:testInfo.outputPath('atlas-invoice-'+width+'.png'),fullPage:true,animations:'disabled'});
    }
  }
});

test('Atlas personal workspace — avatar dialog and support conversation', async ({page}, testInfo) => {
  test.skip(!users.customer.every(Boolean), 'Requires disposable local customer credentials');
  test.setTimeout(120000);
  await login(page, users.customer);
  await page.emulateMedia({reducedMotion:'reduce'});
  for (const width of [375,768,1440]) {
    await page.setViewportSize({width,height:900});
    await page.goto('/accounts/profile/');
    const trigger=page.locator('[data-avatar-open]');
    await trigger.click();
    const dialog=page.locator('#profile-avatar-dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog.locator('input[name="avatar"]').first()).toBeAttached();
    await page.keyboard.press('Escape');
    await expect(dialog).not.toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),'profile @ '+width).toBe(true);
    if (process.env.TMADS_E2E_CAPTURE==='1') {
      await page.screenshot({path:testInfo.outputPath('atlas-profile-'+width+'.png'),fullPage:true,animations:'disabled'});
    }
    await page.goto('/support/');
    const ticket=page.locator('.record-list__item').first();
    await expect(ticket).toBeVisible();
    await ticket.click();
    await expect(page.locator('.ga-atlas-ticket-detail')).toBeVisible();
    await expect(page.locator('.chat-thread .msg-bubble').first()).toBeVisible();
    await expect(page.locator('#ticket-reply')).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),'ticket @ '+width).toBe(true);
    if (process.env.TMADS_E2E_CAPTURE==='1') {
      await page.screenshot({path:testInfo.outputPath('atlas-ticket-'+width+'.png'),fullPage:true,animations:'disabled'});
    }
  }
});

test('Atlas public experience — all pages and interactive tools on three viewports', async ({page}, testInfo) => {
  test.setTimeout(180000);
  await page.emulateMedia({reducedMotion:'reduce'});
  const publicRoutes=['/','/features/','/how-it-works/','/pricing/','/faq/','/about/','/contact/','/legal/terms/','/legal/privacy/','/legal/refund/','/legal/content-policy/'];
  for (const width of [375,768,1440]) {
    await page.setViewportSize({width,height:900});
    for (const route of publicRoutes) {
      const response=await page.goto(route,{waitUntil:'domcontentloaded'});
      expect(response.status(),route).toBe(200);
      await expect(page.locator('body')).toHaveClass(/atlas-public/);
      await expect(page.locator('main h1')).toHaveCount(1);
      await expect(page.locator('.atlas-footer-intro')).toBeVisible();
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),route+' @ '+width).toBe(true);
      if(route==='/'){
        await expect(page.locator('.atlas-path-card')).toHaveCount(2);
        await expect(page.locator('.atlas-preview-frame')).toBeVisible();
      }
      if(route==='/pricing/'){
        await expect(page.locator('[data-pr-calculator]')).toBeVisible();
        await page.locator('#pr-budget').fill('۴۰');
        await page.locator('#pr-cpm').fill('۲');
        await expect(page.locator('#pr-view-result')).toHaveText('۲۰٬۰۰۰');
      }
      if(route==='/faq/'){
        const input=page.locator('#pp-faq-query');
        await expect(input).toBeVisible();
        await input.fill('zz-no-match-atlas');
        await expect(page.locator('[data-fq-empty]')).toBeVisible();
        await page.locator('[data-fq-reset]').click();
        await expect(page.locator('[data-fq-empty]')).not.toBeVisible();
      }
      if(process.env.TMADS_E2E_CAPTURE==='1'&&['/','/pricing/','/faq/','/features/'].includes(route)){
        const name=route==='/'?'home':route.replaceAll('/','');
        await page.screenshot({path:testInfo.outputPath('atlas-public-'+name+'-'+width+'.png'),fullPage:true,animations:'disabled'});
      }
    }
  }
});

test('Atlas access — form guidance, password visibility and recovery on compact screens', async ({page}, testInfo) => {
  test.setTimeout(120000);
  await page.emulateMedia({reducedMotion:'reduce'});
  const sizes=[{width:375,height:667},{width:768,height:650},{width:1440,height:900},{width:1280,height:540}];
  for(const size of sizes){
    await page.setViewportSize(size);
    await page.goto('/accounts/login/');
    const password=page.locator('#id_password');
    const toggle=page.locator('[data-pp-password-toggle]');
    await expect(toggle).toBeVisible();
    await toggle.click();
    await expect(password).toHaveAttribute('type','text');
    await toggle.click();
    await expect(password).toHaveAttribute('type','password');
    await expect(page.locator('main .atlas-auth-form button[type="submit"]')).toBeVisible();
    await page.goto('/accounts/register/');
    await expect(page.locator('#id_username_helptext')).toBeVisible();
    await expect(page.locator('#id_password1_helptext')).toBeVisible();
    const submit=page.locator('main .atlas-auth-form button[type="submit"]');
    await submit.scrollIntoViewIfNeeded();
    await expect(submit).toBeInViewport();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),'register @ '+size.width).toBe(true);
    if(process.env.TMADS_E2E_CAPTURE==='1')await page.screenshot({path:testInfo.outputPath('atlas-register-'+size.width+'-'+size.height+'.png'),fullPage:true,animations:'disabled'});
    // No actual account creation or reset email.
    await page.goto('/accounts/password-reset/');
    await expect(page.locator('.atlas-recovery-steps [aria-current="step"]')).toContainText('ایمیل');
    await expect(page.locator('#id_email')).toBeVisible();
    await page.goto('/accounts/reset/invalid/bad-token/');
    await expect(page.locator('.atlas-auth-invalid')).toBeVisible();
    await expect(page.locator('.atlas-recovery-card a.btn-primary')).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),'recovery @ '+size.width).toBe(true);
  }
});

test('Atlas final polish — one-shot motion, accessible confirmation and passive data refresh', async ({page},testInfo) => {
  test.skip(!users.customer.every(Boolean),'Requires disposable local customer credentials');
  test.setTimeout(120000);
  await page.emulateMedia({reducedMotion:'no-preference'});
  // Intercept only the disposable server's existing refresh endpoints.
  // Simulate a slow rate request without contacting a provider.
  let releaseRate;
  const rateGate=new Promise(resolve=>{releaseRate=resolve;});
  await page.route('**/app/live/gram-rate/',async route=>{await rateGate;await route.fulfill({status:200,contentType:'text/html',body:'<span>نرخ نمونه تست</span>'});});
  await page.route('**/campaigns/live-stats/',route=>route.fulfill({status:200,contentType:'application/json',body:'{"refreshed":0}'}));
  try {
    await login(page,users.customer);
    await expect(page.locator('body')).toHaveAttribute('data-atlas-motion-ready','true');
    const overlay=page.locator('#ga-live-overlay');
    await expect(overlay).toHaveClass(/ga-live-overlay--passive/);
    await expect(overlay).toHaveClass(/is-active/);
    expect(await overlay.evaluate(el=>getComputedStyle(el).pointerEvents)).toBe('none');
    await expect(page.locator('[data-ga-live-panel][aria-busy="true"]').first()).toBeVisible();
    await expect(page.locator('.ga-next-dashboard-heading').getByRole('link',{name:'ساخت کمپین'})).toBeVisible();
    releaseRate();
    await expect(overlay).not.toHaveClass(/is-active/);
    await expect(page.locator('[data-ga-live-panel][aria-busy="true"]')).toHaveCount(0);
    const title=page.locator('.ga-next-dashboard-heading');
    await expect(title).toHaveAttribute('data-atlas-motion-seen','true');
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.goto('/accounts/telegram-connections/');
    await expect(page.locator('.ga-atlas-path-card').first()).toHaveAttribute('data-atlas-motion-seen','true');
    expect(await page.locator('.ga-atlas-path-card').first().evaluate(el=>el.getAnimations().length)).toBe(0);
    // Build an inert local form to exercise confirmation cancellation; no submission.
    await page.evaluate(()=>{
      const form=document.createElement('form');
      form.id='atlas-confirm-test';form.dataset.confirmMessage='آزمایش محلی';
      form.innerHTML='<button id="atlas-confirm-trigger" type="submit">آزمایش</button>';
      form.addEventListener('submit',e=>e.preventDefault());
      document.querySelector('#main-content').prepend(form);
    });
    const trigger=page.locator('#atlas-confirm-trigger');
    await trigger.click();
    const dialog=page.locator('#ui-confirmation');
    await expect(dialog).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).not.toBeVisible();
    await expect(trigger).toBeFocused();
    await page.evaluate(()=>document.querySelector('#atlas-confirm-test').remove());
    if(process.env.TMADS_E2E_CAPTURE==='1')await page.screenshot({path:testInfo.outputPath('atlas-final-account.png'),fullPage:true,animations:'disabled'});
  } finally {releaseRate();}
});

test('Atlas sidebar V2 — static glyph geometry, active route and mobile drawer', async ({page},testInfo) => {
  test.skip(!users.customer.every(Boolean)||!users.ops.every(Boolean),'Requires disposable local credentials');
  test.setTimeout(120000);
  await page.emulateMedia({reducedMotion:'reduce'});
  for(const role of ['customer','ops']){
    // Use a new anonymous session for each role.
    await page.context().clearCookies();
    await page.setViewportSize({width:1440,height:900});
    await login(page,users[role]);
    const route=role==='customer'?'/finance/wallet/':'/ops/remote-operations/';
    for(const width of [1440,375,320]){
      await page.setViewportSize({width,height:width===1440?900:667});
      const response=await page.goto(route);
      expect(response.status()).toBe(200);
      const sidebar=page.locator('#app-sidebar.atlas-sidebar-v2');
      const trigger=page.locator('.topbar-menu[aria-controls="app-sidebar"]');
      if(width<900){
        await trigger.click();
        await expect(sidebar).toHaveClass(/is-open/);
        await expect(sidebar.locator('.sidebar-close')).toBeFocused();
        await expect(sidebar).toHaveAttribute('role','dialog');
        await expect(sidebar).toHaveAttribute('aria-modal','true');
        await expect(trigger).toHaveAttribute('aria-expanded','true');
        expect(await page.locator('.app-main').evaluate(el=>el.inert)).toBe(true);
      }
      await expect(sidebar.locator('.sidebar-link[aria-current="page"]')).toHaveCount(1);
      await expect(sidebar.locator('.sidebar-link.active')).toHaveCount(1);
      if(role==='customer'){
        await expect(sidebar.locator('.ga-customer-nav .ga-atlas-nav-label')).toHaveCount(0);
        await expect(sidebar.locator('a[href="/accounts/profile/"]')).toHaveCount(1);
        await expect(sidebar.locator('.sidebar-foot__user')).toHaveAttribute('href','/accounts/profile/');
      }
      const metrics=await sidebar.evaluate(el=>{
        const links=[...el.querySelectorAll('.sidebar-link')];
        return {count:links.length,items:links.map(link=>{
          const glyph=link.querySelector('.atlas-nav-glyph,.ga-gram-icon');
          const box=glyph.getBoundingClientRect();
          const label=link.querySelector('.nav-label');
          const r=label.getBoundingClientRect();
          const row=link.getBoundingClientRect();
          return {width:box.width,height:box.height,expectedSize:glyph.classList.contains('ga-prism')?22:20,rowHeight:row.height,contained:r.left>=row.left-1&&r.right<=row.right+1,hidden:label.scrollWidth>label.clientWidth+1};
        })};
      });
      expect(metrics.count).toBe(role==='customer'?9:13);
      for(const item of metrics.items){
        expect(item.width).toBeCloseTo(item.expectedSize,0);
        expect(item.height).toBeCloseTo(item.expectedSize,0);
        expect(item.rowHeight).toBeGreaterThanOrEqual(width<900?44:38);
        expect(item.contained).toBe(true);
        expect(item.hidden).toBe(false);
      }
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
      if(process.env.TMADS_E2E_CAPTURE==='1')await sidebar.screenshot({path:testInfo.outputPath('atlas-sidebar-'+role+'-'+width+'.png'),animations:'disabled'});
      if(width<900){
        await page.keyboard.press('Escape');
        await expect(sidebar).not.toHaveClass(/is-open/);
        await expect(trigger).toBeFocused();
        await expect(trigger).toHaveAttribute('aria-expanded','false');
        expect(await page.locator('.app-main').evaluate(el=>el.inert)).toBe(false);
      }
    }
  }
});


test('keyboard tooltip remains described and dismissible',async({page})=>{
  test.skip(!users.customer.every(Boolean),'Requires disposable local customer credentials');
  await login(page,users.customer);
  await page.goto('/accounts/profile/');
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.evaluate(()=>{
    const b=document.createElement('button');b.id='a11y-tip-test';b.type='button';b.textContent='راهنمای آزمایشی';b.dataset.tip='توضیح آزمایشی';
    document.querySelector('#main-content').prepend(b);
  });
  const trigger=page.locator('#a11y-tip-test');
  await trigger.focus();
  const tip=page.locator('#ga-shared-tooltip');
  await expect(tip).toBeVisible();
  await expect(trigger).toHaveAttribute('aria-describedby',/ga-shared-tooltip/);
  await expect(tip).toHaveAttribute('role','tooltip');
  await page.keyboard.press('Escape');
  await expect(tip).not.toBeVisible();
  await expect(trigger).toBeFocused();
  await expect(trigger).not.toHaveAttribute('aria-describedby',/ga-shared-tooltip/);
});

test('workspace finishing layer keeps headers quiet and primary action unique',async({page})=>{
  test.skip(!users.customer.every(Boolean),'Requires disposable local customer credentials');
  await login(page,users.customer);
  await page.emulateMedia({reducedMotion:'reduce'});
  for(const width of [320,375,768,1440]){
    await page.setViewportSize({width,height:900});
    for(const route of ['/app/','/campaigns/','/finance/wallet/','/accounts/telegram-connections/']){
      await page.goto(route,{waitUntil:'domcontentloaded'});
      const heading=page.locator('#main-content :is(.ga-ref-hero,.gw-hero,.ga-ar-hero)').first();
      await expect(heading).toBeVisible();
      const visual=await heading.evaluate(el=>({bg:getComputedStyle(el).backgroundImage,canvas:getComputedStyle(document.querySelector('#main-content')).backgroundImage}));
      expect(visual.bg).toContain('linear-gradient');
      expect(visual.bg).not.toContain('url(');
      expect(visual.canvas).not.toContain('url(');
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
      if(route==='/campaigns/'){
        await expect(page.locator('.campaigns-table__tools .ga-campaign-create')).toHaveCount(0);
        await expect(page.locator('.ga-ref-hero .ga-ref-primary')).toBeVisible();
      }
      if(route==='/app/'){
        for(const card of await page.locator('.ga-ref-kpi').all()){
          const geometry=await card.evaluate(el=>{
            const value=el.querySelector('.ga-ref-kpi-value');
            return {padding:getComputedStyle(value).paddingInlineStart,overflow:value.scrollWidth>value.clientWidth+1};
          });
          expect(geometry.padding).toBe('0px');
          expect(geometry.overflow).toBe(false);
        }
      }
    }
  }
});

test('glass workspace keeps content unfiltered and respects reduced motion',async({page})=>{
  test.skip(!users.customer.every(Boolean),'Requires disposable local customer credentials');
  await login(page,users.customer);
  await page.emulateMedia({reducedMotion:'reduce'});
  for(const width of [375,1440]){
    await page.setViewportSize({width,height:900});
    await page.goto('/app/');
    await expect(page.locator('.ga-ref-kpi').first()).toBeVisible();
    const result=await page.evaluate(()=>{
      const kpi=document.querySelector('.ga-ref-kpi');
      const menu=document.querySelector('.topbar-account-menu');
      const style=getComputedStyle(kpi);
      const links=[...document.querySelectorAll('link[rel=stylesheet]')].map(e=>e.href);
      return {kpiBg:style.backgroundImage,kpiFilter:style.backdropFilter||'none',
        menuFilter:getComputedStyle(menu).backdropFilter||'none',
        hasGlass:links.some(e=>e.includes('gramads-workspace-glass.css')),
        last:links.at(-1),overflow:document.documentElement.scrollWidth>innerWidth+2};
    });
    expect(result.hasGlass).toBe(true);
    expect(result.last).toContain('gramads-icon-system.css');
    expect(result.kpiBg).toContain('linear-gradient');
    expect(result.kpiFilter).toBe('none');
    expect(result.menuFilter).toBe('none');
    expect(result.overflow).toBe(false);
  }
});

test('optical glass v2 preserves readable controls and leaf-only blur',async({page})=>{
  test.skip(!users.customer.every(Boolean),'Requires disposable local customer credentials');
  await login(page,users.customer);
  await page.setViewportSize({width:1440,height:900});
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto('/app/');
  const primary=page.locator('.ga-ref-hero .ga-ref-primary');
  await expect(primary).toBeVisible();
  expect(await primary.evaluate(el=>getComputedStyle(el).backgroundImage)).toContain('linear-gradient');
  expect(await primary.evaluate(el=>getComputedStyle(el).color)).toBe('rgb(255, 255, 255)');
  await page.locator('.topbar-account').click();
  const menu=page.locator('.topbar-account-menu');
  await expect(menu).toBeVisible();
  expect(await menu.evaluate(el=>getComputedStyle(el).backdropFilter||'none')).toBe('none');
  await page.keyboard.press('Escape');
  await expect(menu).not.toBeVisible();
  expect(await page.locator('.ga-ref-card').first().evaluate(el=>getComputedStyle(el).backdropFilter||'none')).toBe('none');
});

test('crystal material is applied on the default desktop media profile',async({page})=>{
  test.skip(!users.customer.every(Boolean),'Requires disposable local customer credentials');
  await login(page,users.customer);
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/');
  const primary=page.locator('.ga-ref-hero .ga-ref-primary');
  await expect(primary).toBeVisible();
  expect(await primary.evaluate(el=>getComputedStyle(el).backgroundImage)).toContain('radial-gradient');
  expect(await primary.evaluate(el=>getComputedStyle(el).color)).toBe('rgb(255, 255, 255)');
  const card=page.locator('.ga-ref-kpi').first();
  expect(await card.evaluate(el=>getComputedStyle(el).boxShadow)).toContain('inset');
  expect(await card.evaluate(el=>getComputedStyle(el).backdropFilter||'none')).toBe('none');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
});

test('Public homepage v2 — editorial layout, truthful pricing and accessible actions', async ({page})=>{
  await page.emulateMedia({reducedMotion:'reduce'});
  for(const width of [320,375,768,1440]){
    await page.setViewportSize({width,height:900});
    expect((await page.goto('/')).status()).toBe(200);
    await expect(page.locator('main h1')).toHaveCount(1);
    await expect(page.locator('.orbit-hero .btn-primary')).toBeVisible();
    await expect(page.locator('.orbit-hero-float')).toHaveCount(0);
    await expect(page.locator('.ga-home-price-sheet')).toBeVisible();
    await expect(page.locator('.atlas-path-card')).toHaveCount(2);
    const question=page.locator('.orbit-faq-list summary').filter({hasText:'اگر کمپین در بررسی داخلی رد شود'});
    await question.click();
    await expect(question.locator('..')).toHaveAttribute('open','');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
    const links=await page.locator('link[rel=stylesheet]').evaluateAll(nodes=>nodes.map(el=>el.href));
    expect(links.some(url=>url.includes('gramads-public-home-v2.css'))).toBe(true);
    expect(links.at(-1)).toContain('gramads-icon-system.css');
  }
});

test('homepage final polish — section navigation and editorial content',async({page})=>{
  await page.emulateMedia({reducedMotion:'reduce'});
  for(const width of [320,375,768,1440]){
    await page.setViewportSize({width,height:900});
    await page.goto('/');
    const nav=page.locator('.ga-home-journey');
    await expect(nav.getByRole('link')).toHaveCount(6);
    for(const href of await nav.getByRole('link').evaluateAll(nodes=>nodes.map(el=>el.getAttribute('href')))){
      await expect(page.locator(href)).toHaveCount(1);
    }
    await expect(page.locator('.ga-home-help')).toBeVisible();
    await expect(page.locator('.orbit-benefits .orbit-card-art')).toHaveCount(0);
    await expect(page.locator('.orbit-guide .orbit-card-art')).toHaveCount(0);
    await nav.getByRole('link',{name:'هزینه‌ها'}).click();
    await expect(page).toHaveURL(/#ga-home-pricing-title$/);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
  }
});

test('homepage art direction — distinct targeting, timeline and readable mobile layout',async({page})=>{
  await page.emulateMedia({reducedMotion:'reduce'});
  for(const width of [320,375,768,1440]){
    await page.setViewportSize({width,height:900});
    await page.goto('/');
    await expect(page.locator('.ga-art-targeting .ga-target-visual')).toHaveCount(4);
    await expect(page.locator('.ga-art-process .orbit-step')).toHaveCount(3);
    await expect(page.locator('.ga-art-manifesto')).toBeVisible();
    const card=page.locator('.orbit-benefits .orbit-mini-card').first();
    expect(await card.evaluate(el=>getComputedStyle(el).boxShadow)).toBe('none');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
  }
});

test('Features editorial bento — responsive layout and section links',async({page})=>{
  await page.emulateMedia({reducedMotion:'reduce'});
  for(const width of [320,375,768,1440]){
    await page.setViewportSize({width,height:900});
    expect((await page.goto('/features/')).status()).toBe(200);
    await expect(page.locator('main h1')).toHaveCount(1);
    await expect(page.locator('.fx-core-card')).toHaveCount(6);
    await expect(page.locator('.fx-advanced-card')).toHaveCount(4);
    await expect(page.locator('.fx-guide-card')).toHaveCount(4);
    await expect(page.locator('.fx-float')).toHaveCount(0);
    for(const href of await page.locator('.fx-section-nav a').evaluateAll(nodes=>nodes.map(el=>el.getAttribute('href')))){
      await expect(page.locator(href)).toHaveCount(1);
    }
    await page.locator('.fx-section-nav a[href="#features-advanced"]').click();
    await expect(page).toHaveURL(/#features-advanced$/);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
    const links=await page.locator('link[rel=stylesheet]').evaluateAll(nodes=>nodes.map(el=>el.href));
    expect(links.some(url=>url.includes('gramads-public-features-v2.css'))).toBe(true);
    expect(links.at(-1)).toContain('gramads-icon-system.css');
  }
});

test('feature art polish keeps the mosaic complete and sample data labelled',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,768,1440]){
  await page.setViewportSize({width,height:900});
  await page.goto('/features/');
  await expect(page.locator('.fx-sample')).toBeVisible();
  await expect(page.locator('.fx-sample')).toContainText('نمای نمونه');
  await expect(page.locator('.fx-studio-flow li')).toHaveCount(3);
  await expect(page.locator('.fx-cta-checklist li')).toHaveCount(3);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
 }
});

test('workflow journey — six steps, financial outcomes and local checklist',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/how-it-works/')).status()).toBe(200);
  await expect(page.locator('main h1')).toHaveCount(1);
  await expect(page.locator('.wf-step')).toHaveCount(6);
  await expect(page.locator('.wf-decision-grid article')).toHaveCount(2);
  await expect(page.locator('.wf-decision')).toContainText('به کیف پول بازمی‌گردد');
  await expect(page.locator('.wf-float')).toHaveCount(0);
  const checks=page.locator('[data-wf-check]');
  await expect(checks).toHaveCount(5);
  await checks.first().check();
  await expect(page.locator('[data-wf-progress] progress')).toHaveJSProperty('value',1);
  await page.locator('[data-wf-reset]').click();
  await expect(checks.first()).not.toBeChecked();
  await expect(page.locator('[data-wf-progress] progress')).toHaveJSProperty('value',0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
  const links=await page.locator('link[rel=stylesheet]').evaluateAll(nodes=>nodes.map(el=>el.href));
  expect(links.some(url=>url.includes('gramads-public-workflow-v2.css'))).toBe(true);
  expect(links.at(-1)).toContain('gramads-icon-system.css');
 }
});

test('workflow route map links point to ordered steps',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,768,1440]){
  await page.setViewportSize({width,height:900});
  await page.goto('/how-it-works/');
  const links=page.locator('.wf-route-map a');
  await expect(links).toHaveCount(6);
  for(let i=0;i<6;i++)await expect(links.nth(i)).toHaveAttribute('href','#workflow-step-'+(i+1));
  await links.nth(3).click();
  await expect(page).toHaveURL(/#workflow-step-4$/);
  await expect(page.locator('#workflow-step-4')).toBeInViewport();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
 }
});

test('Pricing premium fintech — calculator, refund guidance and mobile layout',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/pricing/')).status()).toBe(200);
  await expect(page.locator('main h1')).toHaveCount(1);
  await expect(page.locator('.pr-float')).toHaveCount(0);
  await expect(page.locator('.pr-invoice-total')).toBeVisible();
  await expect(page.locator('.pr-refund-strip')).toContainText('به کیف پول قابل استفاده بازمی‌گردد');
  await expect(page.locator('[data-pr-calculator]')).toBeVisible();
  await page.locator('#pr-budget').fill('۴۰');
  await page.locator('#pr-cpm').fill('۲');
  await expect(page.locator('#pr-view-result')).toHaveText('۲۰٬۰۰۰');
  await page.locator('#pr-cpm').fill('۰');
  await expect(page.locator('#pr-cpm')).toHaveAttribute('aria-invalid','true');
  await page.locator('[data-pr-reset]').click();
  await expect(page.locator('#pr-view-result')).toHaveText('۱۰٬۰۰۰');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
 }
});

test('pricing presets update only educational budget and reflect manual edits',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,768,1440]){
  await page.setViewportSize({width,height:900});
  await page.goto('/pricing/');
  const preset=page.locator('[data-pr-budget-preset="50"]');
  await preset.click();
  await expect(page.locator('#pr-budget')).toHaveValue('۵۰');
  await expect(page.locator('#pr-view-result')).toHaveText('۲۵٬۰۰۰');
  await expect(preset).toHaveAttribute('aria-pressed','true');
  await page.locator('#pr-budget').fill('۳۰');
  await expect(preset).toHaveAttribute('aria-pressed','false');
  await expect(page.locator('#pr-view-result')).toHaveText('۱۵٬۰۰۰');
  await page.locator('[data-pr-reset]').click();
  await expect(page.locator('[data-pr-budget-preset="20"]')).toHaveAttribute('aria-pressed','true');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
 }
});

test('pricing two modes and one indicative rate fetch',async({page})=>{
 let calls=0;
 await page.route('**/api/public/gram-rate/',async route=>{
  calls++;await route.fulfill({json:{status:'fresh',irr_per_gram:'178500',fetched_at:'2026-12-09T12:00:00Z'}});
 });
 await page.goto('/pricing/');
 await expect(page.locator('[data-pr-rate]')).toHaveText('۱۷٬۸۵۰ تومان');
 await expect(page.locator('[data-pr-toman-result]')).toHaveText('۳۵۷٬۰۰۰');
 await page.locator('input[name="pr-mode"][value="impressions"]').check();
 await expect(page.locator('#pr-budget')).toBeHidden();
 await page.locator('#pr-impressions').fill('۵۰۰۰');
 await expect(page.locator('#pr-cost-result')).toHaveText('۱۰');
 await expect(page.locator('[data-pr-toman-result]')).toHaveText('۱۷۸٬۵۰۰');
 expect(calls).toBe(1);
 await page.locator('[data-pr-reset]').click();
 await expect(page.locator('#pr-budget')).toBeVisible();
 expect(calls).toBe(1);
});
test('pricing without a rate still estimates Gram',async({page})=>{
 await page.route('**/api/public/gram-rate/',route=>route.fulfill({status:503,json:{status:'unavailable'}}));
 await page.goto('/pricing/');
 await expect(page.locator('[data-pr-rate]')).toContainText('در دسترس نیست');
 await expect(page.locator('#pr-view-result')).toHaveText('۱۰٬۰۰۰');
 await expect(page.locator('[data-pr-toman-result]')).toHaveText('—');
});

test('FAQ knowledge center — Persian search, category and direct answers',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  await page.goto('/faq/');
  await expect(page.locator('[data-fq-question]')).toHaveCount(18);
  await page.locator('[data-fq-category="finance"]').click();
  await expect(page.locator('[data-fq-group="finance"] [data-fq-question]:visible')).toHaveCount(6);
  await page.locator('#pp-faq-query').fill('عودت وجه');
  await expect(page.locator('#faq-q-17')).toBeVisible();
  await page.locator('#pp-faq-query').fill('zzzzzzz');
  await expect(page.locator('[data-fq-empty]')).toBeVisible();
  await page.locator('[data-fq-reset]').click();
  await page.locator('.fq-popular a[href="#faq-q-18"]').click();
  await expect(page.locator('#faq-q-18')).toHaveAttribute('open','');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
 }
});

test('FAQ final polish clears topic and search together',async({page})=>{
 await page.goto('/faq/');
 await page.locator('[data-fq-category="finance"]').click();
 await page.locator('#pp-faq-query').fill('عودت وجه');
 await expect(page.locator('[data-fq-selection]')).toHaveText('هزینه و پرداخت');
 await page.locator('[data-fq-clear-all]').click();
 await expect(page.locator('#pp-faq-query')).toHaveValue('');
 await expect(page.locator('[data-fq-category="all"]')).toHaveAttribute('aria-pressed','true');
 await expect(page.locator('[data-fq-question]:visible')).toHaveCount(18);
});

test('About luxury storytelling keeps independent brand and concrete commitments',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/about/')).status()).toBe(200);
  await expect(page.locator('main h1')).toHaveCount(1);
  await expect(page.locator('.ab-float')).toHaveCount(0);
  await expect(page.locator('.ab-value')).toHaveCount(3);
  await expect(page.locator('.ab-commitment-grid article')).toHaveCount(3);
  await expect(page.locator('#about-independence')).toContainText('نماینده رسمی یا بخشی از شرکت تلگرام معرفی نمی‌کند');
  await page.locator('.ab-section-nav a[href="#about-independence"]').click();
  await expect(page).toHaveURL(/#about-independence$/);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
 }
});

test('About final polish exposes all brand chapters',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 await page.goto('/about/');
 await expect(page.locator('.ab-section-nav a')).toHaveCount(4);
 await page.locator('.ab-section-nav a[href="#about-commitment"]').click();
 await expect(page).toHaveURL(/#about-commitment$/);
 await expect(page.locator('#about-commitment article')).toHaveCount(3);
});

test('Contact premium care — clear support routes and responsive preparation guide',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/contact/')).status()).toBe(200);
  await expect(page.locator('main h1')).toHaveCount(1);
  await expect(page.locator('.ct-float')).toHaveCount(0);
  await expect(page.locator('.ct-topic')).toHaveCount(3);
  await expect(page.locator('.ct-ticket-steps li')).toHaveCount(3);
  await expect(page.locator('.ct-refund-help a')).toHaveAttribute('href','/faq/#faq-q-17');
  await expect(page.locator('.ct-safety')).toContainText('اطلاعات حساس را ارسال نکنید');
  await page.locator('.ct-section-nav a[href="#contact-ticket"]').click();
  await expect(page).toHaveURL(/#contact-ticket$/);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
 }
});

test('Contact final action uses the same protected support route',async({page})=>{
 await page.goto('/contact/');
 const primary=page.locator('.ct-actions .btn-primary');
 await expect(page.locator('.ct-final-action a')).toHaveAttribute('href',await primary.getAttribute('href'));
 await expect(page.locator('.ct-final-action')).toBeVisible();
});

test('Crystal auth keeps forms reachable on short and narrow screens',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const size of [{width:320,height:568},{width:375,height:667},{width:768,height:600},{width:1440,height:900}]){
  await page.setViewportSize(size);
  for(const route of ['/accounts/login/','/accounts/register/']){
   expect((await page.goto(route)).status()).toBe(200);
   await expect(page.locator('main h1')).toHaveCount(1);
   await expect(page.locator('.ao-form-switch [aria-current="page"]')).toHaveCount(1);
   const submit=page.locator('.atlas-auth-form button[type="submit"]');
   await submit.scrollIntoViewIfNeeded();
   await expect(submit).toBeInViewport();
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
  }
 }
});

test('Crystal registration preserves native password controls and help',async({page})=>{
 await page.setViewportSize({width:320,height:568});
 await page.goto('/accounts/register/');
 await expect(page.locator('#id_username')).toHaveAttribute('minlength','6');
 await expect(page.locator('#id_mobile')).toHaveAttribute('autocomplete','tel');
 await expect(page.locator('#id_password1')).toHaveAttribute('type','password');
 const toggle=page.locator('button[aria-controls="id_password1"]');
 await toggle.click();
 await expect(page.locator('#id_password1')).toHaveAttribute('type','text');
 await toggle.click();
 await expect(page.locator('#id_password1')).toHaveAttribute('type','password');
 await expect(page.locator('.pp-register-terms')).toBeVisible();
});

test('Crystal recovery pages preserve neutral and invalid-link states',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:600});
  for(const [route,stage] of [['/accounts/password-reset/',1],['/accounts/password-reset/done/',2],['/accounts/reset/invalid/invalid/',3],['/accounts/reset/complete/',4]]){
   expect((await page.goto(route)).status()).toBe(200);
   await expect(page.locator('main h1')).toHaveCount(1);
   await expect(page.locator('.atlas-recovery-steps li').nth(stage-1)).toHaveAttribute('aria-current','step');
   const action=page.locator('.atlas-recovery-card .btn-primary');
   await action.scrollIntoViewIfNeeded();
   await expect(action).toBeInViewport();
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
   if(stage===2)await expect(page.locator('.atlas-recovery-card')).toContainText('اگر ایمیل واردشده');
   if(stage===3){await expect(page.locator('.atlas-auth-invalid')).toBeVisible();await expect(page.locator('input[type=password]')).toHaveCount(0);}
  }
 }
});

test('Legal editorial pages preserve native document and navigation',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,768,1440]){
  await page.setViewportSize({width,height:800});
  for(const path of ['/legal/terms/','/legal/privacy/','/legal/refund/','/legal/content-policy/']){
   expect((await page.goto(path)).status()).toBe(200);
   await expect(page.locator('.lg-tabs [aria-current="page"]')).toHaveCount(1);
   await expect(page.locator('#legal-document')).toBeVisible();
   await expect(page.locator('.lg-notice')).toContainText('در مرحله بررسی حقوقی');
   await expect(page.locator('[data-legal-print]')).toBeVisible();
   const links=page.locator('[data-legal-section-link]');
   for(const link of await links.all()){const href=await link.getAttribute('href');await expect(page.locator(href)).toHaveCount(1);}
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
   await page.emulateMedia({media:'print'});
   await expect(page.locator('#legal-document')).toBeVisible();
   await expect(page.locator('.lg-sidebar')).toBeHidden();
   await expect(page.locator('.lg-document-actions')).toBeHidden();
   await page.emulateMedia({media:'screen'});
  }
 }
});

test('Public final audit: invalid CPM never shows a valid-looking total',async({page})=>{
 await page.route('**/api/public/gram-rate/',route=>route.fulfill({json:{status:'fresh',irr_per_gram:'178500',fetched_at:'2026-12-10T06:00:00Z'}}));
 await page.goto('/pricing/');
 await expect(page.locator('[data-pr-toman-result]')).toHaveText('۳۵۷٬۰۰۰');
 await page.locator('#pr-cpm').fill('۰');
 await expect(page.locator('[data-pr-toman-result]')).toHaveText('—');
 await expect(page.locator('#pr-view-result')).toHaveText('—');
 await page.locator('#pr-cpm').fill('۲');
 await expect(page.locator('[data-pr-toman-result]')).toHaveText('۳۵۷٬۰۰۰');
});

test('Management crystal phase 1: overview preserves live queues and anchor navigation',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 await page.emulateMedia({reducedMotion:'reduce'});
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-center.ga-ops-crystal')).toBeVisible();
  await expect(page.locator('.ga-ops-center-metrics .kpi-exec')).toHaveCount(4);
  await expect(page.locator('.ga-ops-queue .ga-queue-item')).toHaveCount(4);
  await expect(page.locator('.ops-center-jump a')).toHaveCount(4);
  await page.locator('.ops-center-jump a[href="#ops-treasury"]').click();
  await expect(page).toHaveURL(/#ops-treasury$/);
  expect(await page.locator('.ga-ops-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 2: campaign filters and local table overflow',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/campaigns/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-campaign-crystal')).toBeVisible();
  await expect(page.locator('#ops-campaign-status')).toHaveValue('pending_review');
  await page.locator('#ops-campaign-search').fill('qa-no-such-campaign');
  await page.locator('.ops-filter-actions button').click();
  await expect(page.locator('#ops-campaign-search')).toHaveValue('qa-no-such-campaign');
  await page.locator('.ops-campaign-shortcuts a').last().click();
  await expect(page.locator('#ops-campaign-status')).toHaveValue('all');
  await expect(page.locator('#ops-campaign-search')).toHaveValue('qa-no-such-campaign');
  expect(await page.locator('.ga-ops-campaign-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 3: review dossier navigation and responsive layout',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 await page.goto('/ops/campaigns/?status=all');
 const link=page.locator('.data-table a[href^="/ops/campaigns/"]').first();
 test.skip(!(await link.count()),'No disposable campaign available');
 const route=await link.getAttribute('href');
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto(route)).status()).toBe(200);
  await expect(page.locator('.ga-ops-review-crystal')).toBeVisible();
  await expect(page.locator('.ops-review-stage')).toHaveCount(3);
  await page.locator('.ops-dossier-nav a[href="#ops-review-decisions"]').click();
  await expect(page).toHaveURL(/#ops-review-decisions$/);
  expect(await page.locator('.ga-ops-review-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 4: remote queue shortcuts preserve status filters',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/remote-operations/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-remote-crystal')).toBeVisible();
  await expect(page.locator('#remote-status')).toHaveValue('pending');
  await page.locator('.ops-remote-shortcuts a[href="?status=uncertain"]').click();
  await expect(page.locator('#remote-status')).toHaveValue('uncertain');
  await expect(page.locator('button[name="decision"][value="execute"]')).toHaveCount(0);
  await page.locator('.ops-remote-shortcuts a[href="?status=all"]').click();
  await expect(page.locator('#remote-status')).toHaveValue('all');
  expect(await page.locator('.ga-ops-remote-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 5: related account filters retain search',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/related-accounts/?q=qa-no-such-account')).status()).toBe(200);
  await expect(page.locator('.ga-ops-accounts-crystal')).toBeVisible();
  await page.locator('.ops-account-shortcuts a').nth(1).click();
  await expect(page.locator('#ops-account-status')).toHaveValue('uncertain');
  await expect(page.locator('#ops-account-query')).toHaveValue('qa-no-such-account');
  await expect(page.locator('button[name="action"][value="execute"]')).toHaveCount(0);
  expect(await page.locator('.ga-ops-accounts-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 6: report selection is read-only and responsive',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/telegram-account/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-analytics-crystal')).toBeVisible();
  await expect(page.locator('.ops-report-tabs a')).toHaveCount(7);
  await page.locator('.ops-report-tabs a[href="?section=stats"]').click();
  await expect(page.locator('#report-interval')).toBeVisible();
  await expect(page.locator('.ops-report-empty')).toBeVisible();
  await expect(page.locator('.ops-analytics-summary')).toHaveCount(0);
  expect(await page.locator('.ga-ops-analytics-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 7: credential center stays private and responsive',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/telegram-account/credentials/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-api-crystal')).toBeVisible();
  await expect(page.locator('.ops-api-identity')).toBeVisible();
  await expect(page.locator('.ops-api-registration')).toBeVisible();
  const field=page.locator('#platform-api-token');
  if(await field.count()){
   await expect(field).toHaveAttribute('type','password');
   await expect(field).toHaveValue('');
  }else await expect(page.locator('.ops-api-registration .ui-studio-warning')).toBeVisible();
  expect(await page.locator('.ga-ops-api-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 8: funding reconciliation filters and responsive layout',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/funding-transfers/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-funding-crystal')).toBeVisible();
  await expect(page.locator('#fund-status')).toHaveValue('uncertain');
  await page.locator('.ops-funding-shortcuts a[href="?status=completed"]').click();
  await expect(page.locator('#fund-status')).toHaveValue('completed');
  await expect(page.locator('input[name="action"][value="reconcile"]')).toHaveCount(0);
  expect(await page.locator('.ga-ops-funding-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 9: refund filters retain search and empty state',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/refunds/?q=qa-no-such-refund')).status()).toBe(200);
  await expect(page.locator('.ga-ops-refunds-crystal')).toBeVisible();
  await page.locator('.ops-refund-shortcuts a').nth(1).click();
  await expect(page.locator('#ops-refund-status')).toHaveValue('review');
  await expect(page.locator('#ops-refund-query')).toHaveValue('qa-no-such-refund');
  await expect(page.locator('.ops-refund-empty')).toBeVisible();
  await expect(page.locator('input[name="refund_id"]')).toHaveCount(0);
  expect(await page.locator('.ga-ops-refunds-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 10: rate center separates effective pricing from market',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/exchange-rates/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-rates-crystal')).toBeVisible();
  await expect(page.locator('.ops-rate-effective')).toBeVisible();
  await expect(page.locator('#markup-percent')).toHaveAttribute('max','100');
  await expect(page.locator('#manual-rate')).toHaveAttribute('min','1');
  expect(await page.locator('.ga-ops-rates-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 11: SMS report filters and private read-only layout',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/sms/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-sms-crystal')).toBeVisible();
  await expect(page.locator('.ops-sms-metrics .sms-kpi')).toHaveCount(4);
  await expect(page.locator('#sms-provider')).toBeVisible();
  await page.locator('.ops-sms-shortcuts a').nth(1).click();
  await expect(page.locator('#sms-status')).toHaveValue('unknown');
  await expect(page.locator('.sms-log li[data-sms-state]:not([data-sms-state="unknown"])')).toHaveCount(0);
  expect(await page.locator('.ga-ops-sms-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 12: API health capability filters and responsive layout',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/api-status/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-health-crystal')).toBeVisible();
  await expect(page.locator('.ops-api-signal')).toHaveCount(3);
  await page.locator('#api-capability-state').selectOption('unverified');
  await page.locator('.ops-health-filter button').click();
  await expect(page.locator('#api-capability-state')).toHaveValue('unverified');
  await expect(page.locator('tr[data-capability-state]:not([data-capability-state="unverified"])')).toHaveCount(0);
  expect(await page.locator('.ga-ops-health-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management crystal phase 13: readiness and audit responsive governance',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/release-readiness/')).status()).toBe(200);
  await expect(page.locator('.ga-ops-governance-crystal')).toBeVisible();
  await expect(page.locator('[data-release-state="pending"]').first()).toBeVisible();
  expect(await page.locator('.ga-ops-governance-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
  expect((await page.goto('/ops/audit/?q=qa-no-such-event')).status()).toBe(200);
  await page.locator('.ops-audit-shortcuts a').nth(1).click();
  await expect(page.locator('#audit-entity')).toHaveValue('campaign');
  await expect(page.locator('#audit-search')).toHaveValue('qa-no-such-event');
  expect(await page.locator('.ga-ops-governance-crystal').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('Management final layer is scoped and loads before icon reset',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const route of routes.ops){
  await page.goto(route);
  await expect(page.locator('body')).toHaveClass(/ga-ops-final-shell/);
  const links=await page.locator('link[rel=stylesheet]').evaluateAll(nodes=>nodes.map(n=>n.href));
  expect(links.findIndex(x=>x.includes('gramads-ops-final.css'))).toBeGreaterThan(links.findIndex(x=>x.includes('gramads-workspace-glass.css')));
  expect(links.at(-1)).toContain('gramads-icon-system.css');
 }
});

test('manager switches between independent workspaces without logout',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await page.setViewportSize({width:1440,height:900});
 await login(page,users.ops);
 await expect(page).toHaveURL(/\/app\/$/);
 await expect(page.locator('#app-sidebar .ga-customer-nav-section').first()).toBeVisible();
 await expect(page.locator('#app-sidebar .ga-system-navigation')).toHaveCount(0);
 await page.locator('[data-workspace-switch="management"]').click();
 await expect(page).toHaveURL(/\/ops\/$/);
 await expect(page.locator('#app-sidebar .ga-system-navigation')).toBeVisible();
 await expect(page.locator('#app-sidebar .ga-customer-nav-section')).toHaveCount(0);
 await expect(page.locator('#app-sidebar .sidebar-foot__balance')).toHaveCount(0);
 await page.locator('[data-workspace-switch="customer"]').click();
 await expect(page).toHaveURL(/\/app\/$/);
});

test('customer center directory is responsive and scoped to management', async ({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
   await page.setViewportSize({width,height:900});
   expect((await page.goto('/ops/customers/')).status()).toBe(200);
   await expect(page.locator('.ga-customer-center')).toBeVisible();
   await expect(page.locator('#app-sidebar .ga-customer-nav-section')).toHaveCount(0);
   await page.locator('#customer-query').fill('qa-no-such-customer');
   await page.locator('.customer-filter button').click();
   await expect(page.locator('#customer-query')).toHaveValue('qa-no-such-customer');
   expect(await page.locator('.ga-customer-center').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('business analytics period controls and responsive layout',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/business-analytics/?days=7')).status()).toBe(200);
  await expect(page.locator('.business-kpis article')).toHaveCount(4);
  await expect(page.locator('.business-bars').first().locator('span')).toHaveCount(7);
  await page.locator('.business-period a[href="?days=30"]').click();
  await expect(page.locator('.business-bars').first().locator('span')).toHaveCount(30);
  expect(await page.locator('.ga-business-center').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('financial center supports responsive read-only reconciliation views',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/financial-center/?days=7')).status()).toBe(200);
  await expect(page.locator('.financial-kpis article')).toHaveCount(4);
  await page.locator('.financial-tabs a[href*="tab=wallet_flags"]').click();
  await expect(page.locator('.financial-tabs a[aria-current=page]')).toContainText('مغایرت مانده');
  expect(await page.locator('.ga-financial-center').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('support inbox is minimal and responsive',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/support/')).status()).toBe(200);
  await expect(page.locator('.support-inbox-summary a')).toHaveCount(4);
  await page.locator('#support-query').fill('qa-no-such-ticket');
  await page.locator('.support-search button').click();
  await expect(page.locator('.support-empty')).toBeVisible();
  expect(await page.locator('.ga-support-center').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('management alerts filters and responsive list',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/alerts/')).status()).toBe(200);
  await page.locator('.alert-filters a[href="?group=finance"]').click();
  await expect(page.locator('.alert-filters a[aria-current=page]')).toHaveText('مالی');
  expect(await page.locator('.ga-alert-center').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});

test('security center filters and responsive layout',async({page})=>{
 test.skip(!users.ops.every(Boolean),'Requires disposable operator credentials');
 await login(page,users.ops);
 for(const width of [320,375,768,1440]){
  await page.setViewportSize({width,height:900});
  expect((await page.goto('/ops/security/')).status()).toBe(200);
  await expect(page.locator('.security-summary a')).toHaveCount(4);
  await page.locator('#security-scope').selectOption('manager');
  await page.locator('.security-filter button').click();
  await expect(page.locator('#security-scope')).toHaveValue('manager');
  expect(await page.locator('.ga-security-center').evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
 }
});


test('Phase 09: one delegated keyboard action per press, including dynamically inserted tabs', async ({page}) => {
  await page.goto('/accounts/login/');
  await page.evaluate(() => {
    const list=document.createElement('div');
    list.id='phase09-tab-fixture';list.dir='rtl';
    list.setAttribute('role','tablist');list.setAttribute('data-ga-keyboard-tabs','');
    for(let i=0;i<4;i++){
      const b=document.createElement('button');b.type='button';b.setAttribute('role','tab');
      b.textContent='Tab '+i;b.dataset.clicks='0';
      b.addEventListener('click',()=>b.dataset.clicks=String(Number(b.dataset.clicks)+1));
      if(i===1)b.setAttribute('aria-disabled','true');
      if(i===3)b.hidden=true;
      list.append(b);
    }
    document.body.append(list);
  });
  const tabs=page.locator('#phase09-tab-fixture [role="tab"]');
  await tabs.nth(0).focus();
  await tabs.nth(0).press('ArrowLeft');
  await expect(tabs.nth(2)).toBeFocused();
  await expect(tabs.nth(2)).toHaveAttribute('data-clicks','1');
  await tabs.nth(2).press('Home');
  await expect(tabs.nth(0)).toBeFocused();
  await expect(tabs.nth(0)).toHaveAttribute('data-clicks','1');
});

test('Phase 09: system health is reachable from the management sidebar on mobile', async ({page}) => {
  test.skip(!users.ops.every(Boolean),'Requires disposable local manager credentials');
  await page.setViewportSize({width:360,height:740});
  await login(page,users.ops);
  await page.goto('/ops/system-health/');
  await expect(page.locator('.ga-system-health')).toBeVisible();
  const trigger=page.locator('[aria-controls="app-sidebar"]');
  await trigger.click();
  await expect(page.locator('#app-sidebar')).toHaveAttribute('aria-modal','true');
  const link=page.locator('#app-sidebar a[href="/ops/system-health/"]');
  await expect(link).toHaveAttribute('aria-current','page');
  await link.scrollIntoViewIfNeeded();
  await expect(link).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(trigger).toHaveAttribute('aria-expanded','false');
  await expect(trigger).toBeFocused();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2)).toBe(true);
});
