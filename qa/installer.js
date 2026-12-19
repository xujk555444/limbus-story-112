async (page) => {
  const base = page.url().split(/[?#]/)[0]
  if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+\//.test(base)) throw new Error('Open the local installer first')
  const engine = page.context().browser().browserType().name()
  const assert = (ok,message) => { if(!ok) throw new Error(message) }
  const url = 'https://xujk555444.github.io/limbus-story-112/LimbusStory-Direct-Compat.module'
  const expected = 'shadowrocket://install?module='+encodeURIComponent(url)
  const checkC = async (p,label) => {
    assert(await p.title()==='Google 直连 · 边狱巴士剧情大字版',label+' title')
    assert(await p.locator('#version').innerText()==='模块 V2.2C',label+' version')
    assert(await p.locator('#profile').innerText()==='边狱巴士 · 剧情大字（Google 直连）',label+' module name')
    assert((await p.locator('#intro').innerText()).includes('不解密、不转发登录'),label+' login disclosure')
    assert(await p.locator('a[href^="shadowrocket:"]').count()===1,label+' extra install links')
    assert(await p.locator('#open-shadowrocket').getAttribute('href')===expected,label+' button')
    assert(await p.locator('#install-label').innerText()==='用小火箭安装 C 版',label+' button label')
    assert(await p.locator('#module').inputValue()===url,label+' manual link')
    assert(await p.locator('#save-module[download]').getAttribute('href')===url,label+' offline download')
  }
  // Record only the final OS handoff in this local preview. Never open a native app during QA.
  const instrument = async route => {
    if (route.request().resourceType()!=='document') return route.continue()
    const res = await route.fetch()
    const html = await res.text()
    const call = 'location.href = link.href;'
    assert(html.split(call).length === 2, 'unexpected handoff implementation')
    await route.fulfill({response:res, body:html.replace(call,'(window.launches ||= []).push(link.href);')})
  }
  await page.route(base+'**',instrument)
  const errors = []
  page.on('pageerror', err=>errors.push(err.message))
  const out = []
  await page.goto(base)
  await checkC(page,'default')
  assert(!await page.evaluate(()=>window.launches),'default page must wait for a tap')
  for (const [width,height] of [[320,568],[375,667],[390,844],[430,932],[568,320],[844,390]]) {
    await page.setViewportSize({width,height})
    for(const scale of [100,200]) {
      const result=await page.evaluate((scale)=>{
        document.documentElement.style.fontSize=scale+'%'
        const all=Array.from(document.querySelectorAll('details'))
        all.forEach(d=>d.open=false)
        const manual=document.querySelector('#manual summary').getBoundingClientRect().bottom
        const cta=document.querySelector('.go').getBoundingClientRect().bottom
        all.forEach(d=>d.open=true)
        const fields=Array.from(document.querySelectorAll('summary,.go,#copy'))
        return {width:innerWidth, scale, overflow:document.documentElement.scrollWidth-innerWidth, tapMinimum:Math.floor(Math.min(...fields.map(e=>e.getBoundingClientRect().height))), cta:Math.round(cta), manual:Math.round(manual)}
      },scale)
      assert(result.overflow<=1, JSON.stringify(result))
      assert(result.tapMinimum>=44,'target too small')
      if (scale===100 && height>width) assert(result.manual<=height,'manual off first screen')
      if (scale===200 && width===320) await page.screenshot({path:engine+'-large.png',scale:'css'})
      out.push(result)
    }
  }
  await page.setViewportSize({width:320,height:568})
  await page.goto(base+'?check=copy')
  const manual=page.locator('#manual summary')
  await manual.click()
  const field=page.getByRole('textbox',{name:'模块下载地址'})
  const copy=page.getByRole('button',{name:'复制模块地址'})
  const status=page.getByRole('status')
  assert(await field.inputValue()===url,'field')
  await page.evaluate(()=>Object.defineProperty(navigator, 'clipboard',{configurable:true, value:{writeText:async value=>{window.copied=value}}}))
  await copy.click()
  assert(await page.evaluate(()=>window.copied)===url && (await status.innerText()).includes('已复制'),'clipboard text')
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw new Error('denied')}}}))
  await copy.click()
  assert((await status.innerText()).includes('长按'),'fallback missing')
  assert(await field.inputValue()===url && await field.evaluate(f=>document.activeElement===f && f.selectionStart===0 && f.selectionEnd===f.value.length),'incomplete selection')
  await page.screenshot({path:engine+'-fallback.png',scale:'css',fullPage:true})
  await page.goto(base+'?check=old#setup')
  assert(await page.locator('.go').isVisible(),'setup hides install')
  assert(await page.locator('#create').count()===0,'old workflow')
  for(const summary of await page.locator('summary').all()){
    await summary.click()
    assert(await summary.evaluate(el=>el.parentElement.open),'summary does not open')
    await summary.click()
  }
  const queries = ['compat','1','apple','native']
  for(const query of queries){
    await page.goto(base+'?install='+query)
    const launches=await page.evaluate(()=>window.launches)
    assert(launches?.length===1&&launches[0]===expected,query+' auto handoff')
    await checkC(page,query)
    assert(await page.locator('#manual summary').evaluate(e=>e.getBoundingClientRect().bottom<=innerHeight),query+' manual below fold')
    if(query==='compat'){
      await page.setViewportSize({width:390,height:844})
      await page.screenshot({path:engine+'-compat.png',scale:'css',fullPage:true})
      await page.setViewportSize({width:320,height:568})
    }
    await manual.click()
    await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async value=>{window.copied=value}}}))
    await copy.click()
    assert(await page.evaluate(()=>window.copied)===url,query+' clipboard')
    await page.evaluate(()=>document.documentElement.style.fontSize='200%')
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),query+' large type overflow')
  }
  const changeHash = hash => page.evaluate(value=>new Promise(resolve=>{
    window.addEventListener('hashchange',()=>resolve(window.launches || []),{once:true})
    location.hash=value
  }),hash)
  await page.goto(base+'#install')
  await checkC(page,'#install')
  const initial=await page.evaluate(()=>window.launches)
  assert(initial?.length===1 && initial[0]===expected,'bookmark handoff')
  assert((await changeHash('#setup')).length===1,'unrelated hash handoff')
  const repeated=await changeHash('#install')
  assert(repeated.length===2 && repeated[1]===expected,'same-document bookmark handoff')
  const rejected = [
    '?install=https://example.org/untrusted.module', '?install=', '?install=compat&install=apple',
    '?install=compat&install=compat', '?install=unknown&install=compat', '?install=compat&other=1',
    '?install=1#setup', '?install=compat#install', '?install=unknown#install', '?other=1'
  ]
  for(const query of rejected){
    await page.goto(base+query)
    assert(!await page.evaluate(()=>window.launches),query+' must not launch')
    await checkC(page,query)
  }
  assert((await changeHash('#install')).length===0,'unknown query with hashchange must not launch')
  await page.setViewportSize({width:390,height:844})
  await page.goto(base)
  await page.unroute(base+'**',instrument)
  assert(!errors.length,errors.join(';'))
  const noJS=await (async (page) => {
   const browser=page.context().browser()
   const c=await browser.newContext({javaScriptEnabled:false,viewport:{width:320,height:568},isMobile:true,hasTouch:true})
   const p=await c.newPage()
   try {
     for(const query of ['', '?install=compat', '?install=1']){
       await p.goto(base+query)
       await checkC(p,'no-js '+query)
       await p.locator('#manual summary').click()
       assert(await p.locator('#module').isVisible() && !await p.locator('#copy').isVisible(),'no-js fallback')
     }
     return 'no-js manual OK'
   } finally { await c.close() }
  })(page)
  return {engine, noJS, cases:out.length, handoffs:queries.length, bookmark:'initial + hashchange', rejected:rejected.length, maxOverflow:Math.max(...out.map(x=>x.overflow)), smallestTarget:Math.min(...out.map(x=>x.tapMinimum)), portrait:out.filter(x=>x.scale===100&&x.width<=430), clipboard:'stub success+denial', oldLink:'install visible',errors}
}
