"""Provider wire subset, preserving the complete local evidence contract."""
import json

WIRE_UNSUPPORTED={'uniqueItems','contains','minContains','maxContains','allOf','if','then','else'}

def subset(schema):
    if isinstance(schema,list):return [subset(x) for x in schema]
    if isinstance(schema,dict):
        return {k:({name:subset(value) for name,value in v.items()} if k=='properties' else subset(v))
                for k,v in schema.items() if k not in WIRE_UNSUPPORTED}
    return schema

def apply(body,response_format):
    if body['response_format']['type']=='json_schema':
        full=response_format['json_schema']['schema'];wire=subset(full)
        body['response_format']['json_schema']['schema']=wire
        if wire!=full:
            body['messages'].append({'role':'user','content':'接口Schema使用兼容子集；仍须符合下列完整本地JSON Schema，重复引用及条件不符合会被拒绝：'+json.dumps(full,ensure_ascii=False,separators=(',',':'))})
    return body
