"""Post-response contract checks; never rewrite model values or reasons."""
def check(raw):
 errors=[]
 for field,value in raw['values'].items():
  reason=raw['null_reasons'][field].strip()
  if value is None and reason.lower() in ('不适用','不适用（已有值）','null','none','无','-'):
   errors.append({'field':field,'reason':'空值使用占位或不适用理由，没有说明原文缺口','original_reason':reason})
  if len(reason)>200:
   errors.append({'field':field,'reason':'理由超过200字并包含推演，不能代替简明的字段依据','original_reason':reason})
  if value is not None and any(x in reason for x in ('此处应填null','因此event_type应为null','该字段应为null')):
   errors.append({'field':field,'reason':'非空业务值与模型自身空值理由矛盾','original_reason':reason})
 return {'valid':not errors,'errors':errors,'values_unchanged':True,'method':'响应后协议检查；非模型推理或人工裁定'}
