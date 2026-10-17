const test=require('node:test'),assert=require('node:assert/strict'),ui=require('../app/assets/ui-model.js');
test('generic finished boilerplate is hidden while progress and errors stay visible',()=>{
 assert.equal(ui.taskMessage({message:'批量处理结束；结果仍需业务复核',status:'completed'}),'');
 assert.equal(ui.taskMessage({message:'批量处理结束；结果仍需业务复核',status:'partial_failure'}),'');
 assert.equal(ui.taskMessage({message:'模型服务暂不可用',status:'failed'}),'模型服务暂不可用');
 assert.equal(ui.taskMessage({message:'正在解析第2页',status:'running'}),'正在解析第2页');
});
test('historical test explanations stay visible and empty finished tasks never claim waiting',()=>{
 assert.match(ui.taskMessage({task_classification:{kind:'historical_test'}}),/未执行公告抽取/);
 assert.equal(ui.taskMessage({status:'completed'}),'');assert.equal(ui.taskMessage({status:'queued'}),'等待处理');
});
test('request counts distinguish two, zero and unrecorded values',()=>{
 assert.equal(ui.modelRequestText({new_api_calls:2}),'本次模型请求：2次');
 assert.equal(ui.modelRequestText({new_api_calls:0}),'本次模型请求：0次');
 for(const value of [undefined,null,-1,'2'])assert.equal(ui.modelRequestText({new_api_calls:value}),'本次模型请求：未记录');
});
test('real responses and explicit reuse have different plain-language labels',()=>{
 assert.equal(ui.modelResponseLabel({mode:'ocr_llm_live',model_response_source:'新增真实HTTP响应'}),'本次调用取得的模型响应');
 assert.equal(ui.modelResponseLabel({mode:'ocr_llm_live',model_response_source:'已收真实响应回读；本次0HTTP'}),'复用已有模型响应');
 assert.equal(ui.modelResponseLabel({mode:'ocr_llm_live',new_api_calls:0}),'来源未记录');
});
test('incomplete receipts and file failures are retained',()=>{
 assert.equal(ui.modelResponseLabel({mode:'ocr_llm_live',model_response_source:'真实请求收件不完整；保留失败/不确定记录'}),'模型响应未完整取得；失败或待确认记录已保留');
 assert.equal(ui.artifactLabel({parsed:true,result:false}),'仅有解析原文');assert.equal(ui.artifactLabel({parsed:false,result:false}),'结果文件缺失');
});
