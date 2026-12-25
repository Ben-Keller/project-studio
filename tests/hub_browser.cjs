// Exercise the packaged workspace UI with a synthetic Directory entry only.
module.exports = async function hubBrowser(page, base, assert) {
  const url=base+'/api/directory';
  const size=page.viewportSize();
  const stamp='2026-11-10T16:00:00Z';
  const project='WORKSPACE-TEST';
  const app={slug:'workspace-site',name:'Example Atlas',kind:'apps'};
  const peer={code:'RESEARCH',title:'Research programme'};
  const fixture={
    project_code:project,title:'Regional Atlas',organization:'Research',lifecycle:'Active',
    revision:'first',handoff:'Read <b>carefully</b>.',working_path:'Synthetic',deliverables_folder:'Deliverables',
    folders:[{id:'local',name:'Atlas',path:'Atlas',repo:true},{id:'drafts',name:'Drafts',path:'Atlas/Drafts',missing:true}],
    active:[{agent:'claude',started:stamp}],projects:[peer],related:[],relation_revision:'v1',
    recent:[{name:'index.html',folder:'Atlas',at:stamp}],latest:[{name:'Atlas.docx',at:stamp}],
    checks:{status:'review',mode:'quick',issues:['Review the cards'],changes:['Metadata changed.'],checked:stamp,
      cards:[{...app,runtime:{state:'unknown',text:'Response disabled'},last_ok:stamp}]},
    apps:[app],milestones:[{id:'D01',title:'Overview',status:'Open',due:'2027-01-04'}],warnings:[]
  };
  const actions=[], errors=[];
  const onError=error=>errors.push(error.message);
  const route=async handler=>{
    const body=handler.request().postDataJSON();
    if(body?.action!=='workspace' || body.project!==project)return handler.fallback();
    actions.push(body);
    if(body.op==='handoff'){
      if(body.revision!==fixture.revision || body.text==='Simulate a collision')return handler.fulfill({status:409, json:{}});
      fixture.handoff=body.text;
      fixture.revision='second';
      return handler.fulfill({json:{saved:true,revision:fixture.revision}});
    }
    if(body.op==='relate'){
      fixture.projects=body.kind==='remove'?[peer]:[];
      fixture.related=body.kind==='remove'?[]:[{...peer,kind:body.kind}];
      fixture.relation_revision+='x';
      return handler.fulfill({json:{ok:true}});
    }
    return handler.fulfill({json:fixture});
  };
  page.on('pageerror',onError);
  await page.route(url,route);
  try {
    await page.goto(base+'/directory?view=project&project='+project);
    await page.locator('#hubContent').waitFor();
    assert.equal(actions[0].op,'saved');
    await page.locator('#hubRefresh').click();
    await page.locator('#hubContent').waitFor();
    assert.equal(actions[1].op,'read');
    assert.equal(await page.locator('#hubTitle').innerText(),fixture.title);
    assert.equal(await page.locator('[data-hub-folder]').count(),2);
    assert.equal(await page.locator('[data-hub-folder="drafts"] button').count(),0);
    assert.equal(await page.locator('#hubHandoff b').count(),0);
    assert.equal(await page.locator('#hubHandoff').innerText(),fixture.handoff);
    assert.match(await page.locator('#hubChecks').innerText(),/Review the cards/);
    assert.match(await page.locator('#hubApps').innerText(),/Example Atlas/);
    assert.match(await page.locator('#hubActions a').first().getAttribute('href'),/edit=project%3AWORKSPACE-TEST/);
    assert.match(await page.locator('#hubDeliverables').innerText(),/Atlas.docx/);
    await page.locator('#hubEdit').click();
    await page.locator('#hubNote').fill('Check the map legend');
    await page.locator('#hubEditor [type=submit]').click();
    await page.getByText('Check the map legend',{exact:true}).first().waitFor();
    assert.equal(fixture.handoff,'Check the map legend');
    await page.locator('#hubEdit').click();
    await page.locator('#hubNote').fill('Simulate a collision');
    await page.locator('#hubEditor [type=submit]').click();
    await page.locator('#hubNoteStatus').waitFor();
    assert.equal(await page.locator('#hubNote').inputValue(),'Simulate a collision');
    await page.locator('#hubCancel').click();
    await page.locator('#hubAdd').click();
    await page.locator('#hubKind').selectOption('needs');
    await page.locator('#hubLinker [type=submit]').click();
    await page.locator('#hubRelations a').waitFor();
    assert.match(await page.locator('#hubRelations').innerText(),/Depends on/);
    assert.equal(actions.find(body=>body.op==='relate').peer,peer.code);
    for(const width of [1280,390]) {
      await page.setViewportSize({width,height:850});
      assert.ok(await page.locator('#hub').evaluate(el=>el.scrollWidth<=el.clientWidth+1),'Workspace overflows at '+width);
    }
    await page.locator('#hubRelations button').click();
    await page.locator('#hubRelations a').waitFor({state:'detached'});
    assert.deepEqual(errors,[]);
  } finally {
    await page.unroute(url,route);
    page.off('pageerror',onError);
    if(size)await page.setViewportSize(size);
  }
};
