import unittest,tempfile,json
from pathlib import Path
import httpx
from pipeline.stream_transport_v1610 import receive

class Stream1610(unittest.TestCase):
 def call(self,data,status=200):
  with tempfile.TemporaryDirectory() as td:
   path=Path(td)
   with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(status,content=data))) as c:
    r=receive(c,'https://example.test/chat',b'{}',{},path,'secret-key')
   raw=(path/'stream-received.ndjson').read_text() if (path/'stream-received.ndjson').exists() else ''
   return r,raw
 def chunk(self,**extra):return 'data: '+json.dumps({'model':'test-model',**extra})+'\n\n'
 def test_content_reasoning_and_usage_preserved(self):
  text=self.chunk(choices=[{'index':0,'delta':{'reasoning_content':'reason'}}])+self.chunk(choices=[{'index':0,'delta':{'content':'{"x":'},'finish_reason':None}])+self.chunk(choices=[{'index':0,'delta':{'content':'1}'},'finish_reason':'stop'}])+self.chunk(choices=[],usage={'total_tokens':7})+'data: [DONE]\n\n'
  r,raw=self.call(text.encode());d=r.json();self.assertEqual('{"x":1}',d['choices'][0]['message']['content']);self.assertEqual(7,d['usage']['total_tokens']);self.assertEqual('reason',d['choices'][0]['message']['reasoning_content']);self.assertTrue(raw)
 def test_missing_usage_is_not_invented(self):
  r,_=self.call(self.chunk(choices=[{'delta':{'content':'{}'},'finish_reason':'stop'}]).encode());self.assertIsNone(r.json()['usage'])
 def test_partial_output_has_no_stop(self):
  r,_=self.call(self.chunk(choices=[{'delta':{'content':'{'}}]).encode());self.assertIsNone(r.json()['choices'][0]['finish_reason'])
 def test_http_error_remains_http_error(self):
  r,_=self.call(b'{"error":{"code":"invalid_parameter_error"}}',400);self.assertEqual(400,r.status_code)
 def test_malformed_sse_rejected(self):
  with self.assertRaises(httpx.RemoteProtocolError):self.call(b'data: not json\n\n')
 def test_model_change_rejected(self):
  with self.assertRaises(httpx.RemoteProtocolError):self.call((self.chunk(choices=[])+ 'data: {"model":"different","choices":[]}\n\n').encode())
 def test_key_redacted_in_raw_receipt(self):
  r,raw=self.call(self.chunk(choices=[{'delta':{'content':'secret-key'}}]).encode());self.assertNotIn('secret-key',raw);self.assertIn('[REDACTED_API_KEY]',raw)
 def test_refusal_preserved(self):
  r,_=self.call(self.chunk(choices=[{'delta':{'refusal':'refused'},'finish_reason':'stop'}]).encode());self.assertEqual('refused',r.json()['choices'][0]['message']['refusal'])
 def test_complete_json_compatibility_preserves_model_and_usage(self):
  with tempfile.TemporaryDirectory() as td:
   payload={'model':'test-model','usage':{'total_tokens':3},'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}
   with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=payload))) as c:out=receive(c,'https://example.test/chat',b'{}',{},Path(td),'secret')
   self.assertEqual(payload,out.json())

if __name__=='__main__':unittest.main()
