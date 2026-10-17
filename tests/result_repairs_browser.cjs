const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const {chromium}=require('C:/Users/TPRT_R&D_Center001/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const fixture=JSON.parse(fs.readFileSync('D:/finance_ai/delivery_checks/repair-browser-session.json','utf8'));
const output='D:/finance_ai/release-history/hotfix-v1641-result-repairs';
const cases=[['upload-a99019d8cab7753624fc','2026-10-17T083147603195+0000-6a026b40'],['upload-e4d6f4c6170ff8265ddd','2026-10-17T083235973070+0000-556d55f9']];
(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge'}),context=await browser.newContext({viewport:{width:1366,height:900}}),page=await context.newPage();
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(fixture.url);await page.locator('input[name=username]').fill('user_a');await page.locator('input[name=password]').fill(fixture.password+'!');
 await page.getByRole('button',{name:'登录',exact:true}).click();await page.waitForURL('**/#/process');await page.waitForFunction(()=>window.FinAuth?.user?.username==='user_a');
 const newRuns=[];
 for(const [aid,rid] of cases){
  await page.goto(fixture.url+'/#/results?'+new URLSearchParams({doc:aid,run:rid}));
  await page.locator('#reviewRepairButton').click();const d=page.locator('.repair-dialog');await d.getByRole('button',{name:'自动修复并复检',exact:true}).waitFor();
  await d.getByRole('button',{name:'自动修复并复检',exact:true}).click();await d.getByRole('link',{name:'查看修正结果'}).waitFor({timeout:20000});
  assert.match(await d.locator('.repair-message').innerText(),/完整检查通过/);newRuns.push(new URL(await d.getByRole('link',{name:'查看修正结果'}).getAttribute('href'),fixture.url).hash);
  await d.getByRole('button',{name:'关闭',exact:true}).click();
 }
 await page.goto(fixture.url+'/'+newRuns[0]);await page.locator('#reviewRepairButton').click();const d=page.locator('.repair-dialog');await d.getByLabel('修正说明',{exact:true}).waitFor();
 assert.equal(await d.getByLabel('事件类型',{exact:true}).inputValue(),'补充质押');
 await d.getByLabel('本次股数（股）',{exact:true}).fill('12345');await d.getByLabel('修正说明',{exact:true}).fill('隔离验收：验证错误数值无法通过');
 await d.getByRole('button',{name:'检查修改',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.repair-message')?.textContent.includes('检查未通过'));
 assert.match(await d.locator('.repair-issues').innerText(),/原文|证据|字段/);
 await page.screenshot({path:path.join(output,'manual-repair-1366.png'),fullPage:false});
 for(const width of [1024,768,375]){await page.setViewportSize({width,height:900});await page.waitForTimeout(150);const box=await d.evaluate(e=>({w:e.clientWidth,s:e.scrollWidth}));assert.ok(box.s<=box.w+2,JSON.stringify({width,...box}));await page.screenshot({path:path.join(output,'manual-repair-'+width+'.png'),fullPage:false});}
 await page.setViewportSize({width:1366,height:900});await d.getByRole('button',{name:'保存修正记录',exact:true}).click();await d.getByRole('link',{name:'查看修正结果'}).waitFor();assert.match(await d.locator('.repair-message').innerText(),/仍有问题/);
 const failedLink=await d.getByRole('link',{name:'查看修正结果'}).getAttribute('href');await d.getByRole('link',{name:'查看修正结果'}).click();await page.locator('#reviewRepairButton').click();
 await page.locator('.repair-dialog').getByLabel('本次股数（股）',{exact:true}).fill('10000');await page.locator('.repair-dialog').getByLabel('修正说明',{exact:true}).fill('隔离验收：依据原交易数量修正为10000股');
 await page.locator('.repair-dialog').getByRole('button',{name:'检查修改',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.repair-message')?.textContent.includes('检查通过，可以保存'));
 await page.locator('.repair-dialog').getByRole('button',{name:'保存修正记录',exact:true}).click();await page.locator('.repair-dialog').getByRole('link',{name:'查看修正结果'}).waitFor();assert.match(await page.locator('.repair-message').innerText(),/完整检查通过/);
 await page.locator('.repair-dialog').getByRole('button',{name:'关闭',exact:true}).click();
 await page.goto(fixture.url+'/#/quality');await page.getByRole('tab',{name:'待处理问题',exact:true}).click();
 await page.waitForTimeout(1200);
 const me=await page.evaluate(async()=>fetch('/api/auth/me').then(r=>r.json()));
 const audit=await page.evaluate(async()=>fetch('/api/audit').then(r=>r.json()));assert.ok(audit.rows.some(r=>r.action==='result_manual_repair'||r.action==='result_auto_repair'));
 assert.equal(errors.length,0,errors.join('\n'));
 fs.writeFileSync(path.join(output,'browser-check.json'),JSON.stringify({passed:true,checks:['two_actual_cases_auto_pass','manual_invalid_remains_failed','manual_source_supported_correction_pass','desktop_and_narrow_layout','source_and_event_editor','shared_audit'],widths:[1366,1024,768,375],errors},null,2));
 console.log('Browser acceptance passed');await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
