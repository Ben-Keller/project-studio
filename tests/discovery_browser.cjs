// Exercise review with a fictional catalog. No link request reaches the live directory.
module.exports = async function(page, base, assert) {
  const original = page.viewportSize();
  const endpoint = base+'/api/directory';
  const data = {
    roots:['Documents','Desktop'], visited:87, skipped:0, truncated:false,
    projects:[{code:'Atlas',title:'Atlas'}],
    rows:[
      {id:'a',name:'Editor',path:'Documents/Atlas/Editor',evidence:['Git'],linkable:true,
        match:'Atlas',reason:'Inside project',dismissed:false},
      {id:'b',name:'Sky Map',path:'Documents/Sky Map',evidence:['Brief.md'],linkable:true,match:'',dismissed:false},
      {id:'c',name:'Study',path:'Desktop/Study',evidence:['Website'],linkable:false,match:'',dismissed:false}
    ]
  };
  const links=[];
  const handler=async route=>{
    const body=route.request().postDataJSON();
    if (body?.action!=='discover') return route.fallback();
    const row=data.rows.find(r=>r.id===body.id);
    if (body.op==='scan') return route.fulfill({json:data});
    if (body.op==='link') {
      links.push(body);
      data.rows=data.rows.filter(r=>r!==row);
    } else if (row) row.dismissed=body.op==='dismiss';
    return route.fulfill({json:{ok:true}});
  };
  const scans=[];
  const track=req=>{if(req.url()===endpoint && req.postDataJSON()?.action==='discover')scans.push(req.postDataJSON().op)};
  page.on('request',track);
  await page.goto(base+'/directory?view=discover');
  page.off('request',track);
  assert.deepEqual(scans,[]);
  await page.locator('#rescan').click();
  await page.getByText('Discovery is off for this profile.',{exact:true}).waitFor();
  await page.route(endpoint,handler);
  try {
    await page.locator('#rescan').click();
    const rows=page.locator('#discoverRows tr');
    const rowButton=(name,action)=>rows.filter({hasText:name}).getByRole('button',{name:action,exact:true});
    const filter=name=>page.locator('.discovery [data-filter="'+name+'"]').click();
    await rows.nth(2).waitFor();
    assert.ok((await rows.first().boundingBox()).height<=37);
    await filter('outside');
    assert.equal(await rows.count(),1);
    await rowButton('Study','Details').click();
    assert.equal(await page.locator('#saveFolder').isVisible(),false);
    await page.locator('#cancelReview').click();
    await rowButton('Study','Dismiss').click();
    await page.getByText('Study hidden. Restore it under Dismissed.').waitFor();
    await filter('dismissed');
    await rowButton('Study','Restore').click();
    await page.getByText('Study restored.').waitFor();
    await filter('matches');
    assert.equal(await rows.count(),1);
    await rowButton('Editor','Review').click();
    assert.equal(await page.locator('#destination').inputValue(),'Atlas');
    await page.locator('#saveFolder').click();
    await page.locator('#discoverStatus a[href="/directory?project=Atlas"]').waitFor();
    assert.equal(links[0].member,true);
    assert.equal(links[0].id,'a');
    await filter('pending');
    await page.setViewportSize({width:390,height:840});
    await page.locator('#findFolder').fill('Sky');
    assert.equal(await rows.count(),1);
    await rowButton('Sky Map','Review').click();
    assert.equal(await page.locator('#folderCode').inputValue(),'SKY-MAP');
    await page.locator('#folderOrg').fill('Team');
    await page.locator('#saveFolder').click();
    await page.locator('#discoverStatus a[href="/directory?project=SKY-MAP"]').waitFor();
    assert.equal(links[1].member,false);
    assert.equal(links[1].organization,'Team');
    assert.equal(links.length,2);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
  } finally {
    await page.unroute(endpoint,handler);
    if (original) await page.setViewportSize(original);
  }
};
