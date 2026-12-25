// Simulated responses isolate view behavior from the user's catalog and running services.
module.exports = async function checksBrowser(page, base, assert) {
  const endpoint=base+'/api/directory', size=page.viewportSize();
  const checked='2026-12-10T16:00:00Z', compared='2026-12-09T16:00:00Z';
  const row=(code,change)=>{
    const cells=Object.fromEntries(['folders','launch','response','info','media','git']
      .map(key=>[key,{state:'skip',notes:[]}]));
    cells.response={state:'idle',notes:[{slug:'reader',state:'idle',text:'Stopped.'}]};
    return {code,name:code,organization:'Lab',status:'pass',cells,change,changes:change?['Issue resolved.']:[],
      cards:[{name:'Reader',slug:'reader',kind:'apps',last_ok:compared,assertion:'title'}]};
  };
  const report={checked,compared,mode:'functional',rows:[row('ATLAS','fixed'),row('SITE','')],
    responses:{idle:2},totals:{projects:2,folders:2,repos:0,apps:2,links:0,planned:0,
      passed:2,failed:0,review:0,changed:1,assertions:1}};
  const runs=[];
  const route=async handler=>{
    const body=handler.request().postDataJSON();
    if(body.action==='checks-last') return handler.fulfill({json:report});
    if(body.action!=='checks') return handler.fallback();
    runs.push(body);
    return handler.fulfill({json:{...report,mode:body.mode}});
  };
  await page.route(endpoint,route);
  try {
    const lines=page.locator('#checkRows .check-line'), menu=page.locator('#checkFilter');
    await page.goto(base+'/directory?view=checks&changed=1');
    await lines.first().waitFor();
    assert.equal(await lines.count(),1);
    await lines.first().click();
    assert.match(await page.locator('.check-detail').innerText(),/Last verified/);
    assert.equal(await page.getByRole('link',{name:'Open project',exact:true}).getAttribute('href'),
      '/directory?view=project&project=ATLAS');
    await menu.selectOption('fixed');
    await menu.selectOption('save');
    await page.locator('#presetName').fill('Recoveries');
    await page.locator('#presetSave').click();
    await page.goto(base+'/directory?view=checks&project=SITE');
    await lines.first().waitFor();
    assert.match(await lines.first().innerText(),/SITE/);
    await menu.selectOption({label:'Recoveries'});
    assert.match(await lines.first().innerText(),/ATLAS/);
    assert.equal(await lines.count(),1);
    await menu.selectOption('remove');
    await page.locator('#presetSave').click();
    assert.equal(await menu.locator('option[value="view-0"]').count(),0);
    assert.equal(runs.length,0);
    for (const mode of ['quick','full','functional']) {
      await page.locator('[data-check-mode='+mode+']').click();
      assert.equal(await page.locator('#includeWeb').isDisabled(),mode==='quick');
      await page.locator('#runChecks').click();
      await page.locator('#runChecks:enabled').waitFor();
      assert.deepEqual(runs.at(-1),{action:'checks',external:false,mode});
    }
    await page.setViewportSize({width:390,height:840});
    assert.ok(await page.locator('#checks').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  } finally {
    await page.unroute(endpoint,route);
    if(size) await page.setViewportSize(size);
  }
};
