const fs=require('node:fs'),os=require('node:os'),path=require('node:path')
const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(),'farm-check-')),{
  channel:'chrome',headless:true,reducedMotion:'reduce',args:['--disable-background-networking']
 })
 try{
 const p=await browser.newPage()
 const errors=[]
 p.on('pageerror',e=>errors.push(e.message))
 await p.goto('http://127.0.0.1:'+(process.argv.includes('--preview')?'4174':'4173')+'/')
 await p.waitForSelector('.go')
 await p.evaluate(()=>navigator.serviceWorker.ready.then(()=>true))
 const debug=await browser.newCDPSession(p)
 assert.deepEqual((await debug.send('Page.getInstallabilityErrors')).installabilityErrors,[])
 for(const width of [320,390,768,960,1280]){
  await p.setViewportSize({width,height:800})
  for(const lang of [0,1,2]){
   await p.click('[data-action=lang]')
   await p.click('[data-action=l'+lang+']')
   for(const tab of [0,1,2,3]){
    await p.click('nav [data-action=p'+tab+']')
    await p.waitForTimeout(100)
    if(lang===0)assert(!/[\u0900-\u097f]/.test(await p.innerText('body')),'Unexpected Devanagari on English tab '+tab)
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),[width,lang,tab].join('/'))
   }
  }
 }
 await p.click('[data-action=lang]')
 await p.click('[data-action=l0]')
 await p.click('nav [data-action=p2]')
 async function ask(text, expected){
  await p.fill('#draft',text)
  const reply=p.waitForResponse(r=>r.url().endsWith('/action')&&r.request().method()==='POST')
  await p.press('#draft','Enter')
  assert.equal((await reply).status(),200)
  await p.waitForFunction(word=>document.querySelector('.msg:not(.mine)')?.innerText.includes(word),expected)
 }
 await ask('How much water do I have left?','8,000')
 await ask('and workers?','Workers')
 await ask('What should I do first on the farm?','Next step')
 await p.click('nav [data-action=p0]')
 await p.click('[data-action=problems]')
 assert.equal(await p.locator('.choices button').count(),10)
 await p.click('[data-action=issue-workers]')
 await p.waitForSelector('#amount')
 await p.click('[data-action=close]')
 await p.click('[data-action=info]')
 await p.waitForSelector('dialog article')
 await p.click('[data-action=close]')
 await browser.setOffline(true)
 await p.reload()
 await p.waitForSelector('#content [data-action=reload]')
 await browser.setOffline(false)
 await p.click('[data-action=reload]')
 await p.waitForSelector('.go')
 assert.deepEqual(errors,[])
 console.log('Passed installability, 60 layouts, inbox, offline shell and reconnection')
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
