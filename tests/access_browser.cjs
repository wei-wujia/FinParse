const fs=require('fs'),path=require('path');
const {chromium}=require('C:/Users/TPRT_R&D_Center001/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root=path.resolve(__dirname,'..'),out=path.join(root,'reports/access-acceptance');fs.mkdirSync(out,{recursive:true});
const session=JSON.parse(fs.readFileSync(path.join(root,'../delivery_checks/v1641-browser-session.json'),'utf8'));
const assert=(v,m)=>{if(!v)throw Error(m);};
(async()=>{
  const browser=await chromium.launch({headless:true,channel:'msedge'});
  const errors=[],bad=[],screens=[],checks=[];
  const context=await browser.newContext({viewport:{width:1366,height:768}});const page=await context.newPage();
  page.on('pageerror',e=>errors.push(e.message));
  page.on('response',r=>{if(r.status()>=500)bad.push(r.url()+':'+r.status());});
  async function login(name,password){await page.goto(session.url+'/#/quality');await page.locator('.auth-card').waitFor();await page.getByLabel('账号',{exact:true}).fill(name);await page.getByLabel('密码',{exact:true}).fill(password);await page.getByRole('button',{name:'登录',exact:true}).click();await page.waitForSelector('html.authenticated');await page.waitForSelector('#qualityOverview table');}
  async function shot(name){const file=path.join(out,name+'.png');await page.screenshot({path:file,fullPage:true});screens.push(file);}
  try{
    await login('user_a',session.password+'!');
    assert(await page.locator('#qualityScope').isHidden(),'user training switch visible');
    assert((await page.locator('#qualityOverview').innerText()).includes('上传公告概览'),'upload overview missing');
    checks.push('ordinary user sees shared upload metrics only');
    await shot('user-quality-1366');
    const userData=await page.evaluate(async()=>{const r=await fetch('/api/quality/summary?scope=training');return r.status;});assert(userData===403,'direct training quality allowed');
    for(const tab of ['待处理问题','处理记录','运行与用量']){await page.getByRole('tab',{name:tab,exact:true}).click();await page.waitForTimeout(100);}
    assert(!await page.locator('#closurePanel').count(),'user training closure exists');
    assert(!(await page.locator('#qualityUsage').innerText()).includes('开发集检索检查'),'user dev metrics leaked');
    await page.goto(session.url+'/#/process');await page.waitForSelector('#docs tr');
    const count=await page.locator('#docs button.delete-document').count();assert(count===1,'user delete buttons not restricted to own upload: '+count);checks.push('owner-only delete control');
    await page.goto(session.url+'/#/results');await page.getByRole('button',{name:'语义搜索',exact:true}).click();await page.waitForSelector('#retrievalDialog[open]');assert(await page.locator('#retrievalScope').isHidden(),'user training search switch visible');await shot('user-search');await page.getByRole('button',{name:'关闭',exact:true}).last().click();
    for(const width of [1920,1280,1024,768,375]){
      await page.setViewportSize({width,height:width===375?812:768});await page.goto(session.url+'/#/quality');await page.getByRole('tab',{name:'当前概览',exact:true}).click();await page.waitForSelector('#qualityOverview table');await page.waitForTimeout(200);
      const overflow=await page.evaluate(()=>({doc:document.documentElement.scrollWidth,view:innerWidth}));assert(overflow.doc<=overflow.view+1,'page horizontal overflow '+width+': '+JSON.stringify(overflow));await shot('user-quality-'+width);checks.push('layout '+width);
    }
    await page.setViewportSize({width:1366,height:768});await page.getByRole('button',{name:'退出',exact:true}).click();await page.locator('.auth-card').waitFor();
    assert(!await page.locator('#qualityOverview table').count(),'logout retained result DOM');
    await login('admin_fixture',session.password);await page.locator('#qualityScope').selectOption('training');await page.waitForSelector('#qualityOverview .batch-table');assert((await page.locator('#qualityOverview').innerText()).includes('处理批次记录'),'admin training records missing');await shot('admin-training');checks.push('admin upload/training switch');
    await page.getByRole('button',{name:'账号管理',exact:true}).click();await page.locator('.account-row').first().waitFor();assert(await page.locator('.account-row').count()>=3,'account management list missing');await shot('admin-accounts');await page.getByRole('button',{name:'关闭',exact:true}).last().click();
    await page.locator('#qualityScope').selectOption('uploads');await page.waitForSelector('#qualityOverview table');await shot('admin-uploads');
    const other=await context.newPage();other.on('pageerror',e=>errors.push(e.message));await other.goto(session.url+'/#/quality');await other.waitForSelector('#qualityOverview table');await other.locator('#qualityScope').selectOption('training');await other.waitForSelector('.batch-table');
    await page.getByRole('button',{name:'退出',exact:true}).click();await other.locator('.auth-card').waitFor();await login('user_b',session.password+'!');assert(!await page.locator('#closurePanel').count(),'admin training DOM remains after user login');checks.push('admin logout clears training DOM');
    await other.waitForSelector('html.authenticated');await other.waitForSelector('#qualityOverview table');assert(!await other.locator('#closurePanel').count(),'another tab retained admin training');assert(await other.locator('#qualityScope').isHidden(),'another tab kept administrator role');checks.push('logout and account changes clear every browser tab');await other.close();
    await page.keyboard.press('Tab');const focus=await page.evaluate(()=>document.activeElement.tagName);assert(focus!=='BODY','keyboard focus missing');
    assert(!errors.length,'browser errors '+errors.join(';'));assert(!bad.length,'server failures '+bad.join(';'));
    fs.writeFileSync(path.join(out,'browser.json'),JSON.stringify({passed:true,checks,screens:screens.map(p=>path.relative(root,p)),browser_errors:errors,server_errors:bad,new_model_requests:0},null,2));
    console.log(JSON.stringify({passed:true,checks:checks.length,screenshots:screens.length}));
  }finally{await browser.close();fs.writeFileSync(path.join(root,'../delivery_checks/v1641-browser-stop'),'stop');}
})().catch(e=>{console.error(e);process.exitCode=1;});
