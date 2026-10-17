"""Explicit borderless financial headers and physical rows. OCR/image only."""
import re,copy
import numpy as np
from .ocr_geometry import clusters

VERSION='ocr-structure-1.6.9'
def norm(t):return re.sub(r'\s+','',t).replace('（','(').replace('）',')')
def cx(l):return (l['bbox'][0]+l['bbox'][2])/2
def cy(l):return (l['bbox'][1]+l['bbox'][3])/2
NUM=re.compile(r'^\d[\d,.，]*(?:[%％])?$')
TOKEN=re.compile(r'(?:股东名称|股东姓名|姓名|股份性质|股数[（(](?:万|亿)?股[）)]|占总股本比例|(?:增持|减持|变动)(?:方式|期间|日期|时间|均价|数量|股数|比例)(?:[（(][^）)]*[）)])?)')

def header_tokens(lines,image):
    out=[]
    for l in lines:
        text=norm(l['text']);ms=list(TOKEN.finditer(text))
        if not ms or ''.join(m[0] for m in ms)!=text:continue
        for m in ms:
            b=copy.deepcopy(l)
            if len(ms)>1:
                x,y,z,v=l['bbox'];a=x+(z-x)*m.start()/len(text);end=x+(z-x)*m.end()/len(text)
                # Approximate character range is narrowed by a nearby visible
                # whitespace gap. This is declared inferred geometry, not an
                # exact character coordinate or a fabricated OCR token.
                if image is not None:
                    gray=np.mean(image[max(0,int(y)):min(image.shape[0],int(v)+1)],axis=2) if image.ndim==3 else image[int(y):int(v)+1]
                    if gray.size:
                        ink=np.sum(gray<170,axis=0)
                        def gap(target):
                            lo=max(int(x),int(target-18));hi=min(int(z),int(target+18))
                            free=[q for q in range(lo,hi) if ink[q]==0]
                            return min(free,key=lambda q:abs(q-target)) if free else target
                        if m.start():a=gap(a)
                        if m.end()<len(text):end=gap(end)
                b['bbox']=[a,y,end,v];b['text']=m[0]
                b['token_provenance']={'original_line_index':l['line_index'],'original_text':l['text'],'normalized_char_range':[m.start(),m.end()],'coordinate_precision':'inferred_subline'}
            out.append(b)
    return out

def cell(members,bbox,row,col,method,headers=None):
    members=sorted(members,key=lambda l:(l['bbox'][1],l['bbox'][0]))
    return {'bbox':list(map(float,bbox)),'row':row,'column':col,'rowspan':1,'colspan':1,'text':''.join(l['text'] for l in members),'confidence':min((l['confidence'] for l in members),default=None),'line_indices':list(dict.fromkeys(l['line_index'] for l in members)),'bbox_precision':'inferred_cell','repair_provenance':{'method':method,'no_blank_inheritance':True,'source_tokens':[l.get('token_provenance',{'original_line_index':l['line_index']}) for l in members],'header_lines':list(dict.fromkeys(l['line_index'] for l in headers or []))}}

def borderless_tables(lines,existing,image_size,image=None):
    tokens=header_tokens(lines,image);out=[];w,h=image_size
    # Trading rows have explicit named subject and 4+ distinct semantic columns.
    for y in clusters([cy(l) for l in tokens],16):
        hs=sorted([l for l in tokens if abs(cy(l)-y)<=16],key=cx)
        if len(hs)<4 or norm(hs[0]['text']) not in ('姓名','股东名称','股东姓名'):continue
        if not any(re.search('增持|减持|变动',l['text']) for l in hs):continue
        if any(t['bbox'][1]<=y<=t['bbox'][1]+t['bbox'][3] for t in existing):continue
        centers=[cx(l) for l in hs]
        if min(b-a for a,b in zip(centers,centers[1:]))<28:continue
        top=min(l['bbox'][1] for l in hs);start=max(l['bbox'][3] for l in hs)
        after=[l for l in lines if l['bbox'][1]>=start-2]
        boundary=min((l['bbox'][1] for l in after if re.match(r'^(?:[一二三四五六七八九十]+[、.]|\d+[、.](?=[\u4e00-\u9fff])|上述|注[:：])',norm(l['text']))),default=start+180)
        body=[l for l in after if l['bbox'][3]<=boundary+2]
        bounds=[max(0,hs[0]['bbox'][0]-15)]+[(a+b)/2 for a,b in zip(centers,centers[1:])]+[min(w,max([hs[-1]['bbox'][2]]+[l['bbox'][2] for l in body])+12)]
        anchors=sorted([l for l in body if bounds[0]<=cx(l)<bounds[1] and re.fullmatch(r'[\u4e00-\u9fffA-Za-z（）()]{2,40}',norm(l['text']))],key=cy)
        if not anchors:continue
        header_bottom=(start+min(l['bbox'][1] for l in body))/2
        cells=[cell([l],[bounds[i],top,bounds[i+1],header_bottom],1,i+1,'explicit_header',hs) for i,l in enumerate(hs)]
        valid=True
        for ri,a in enumerate(anchors):
            rt=header_bottom if ri==0 else (anchors[ri-1]['bbox'][3]+a['bbox'][1])/2
            rb=(a['bbox'][3]+anchors[ri+1]['bbox'][1])/2 if ri+1<len(anchors) else boundary
            row=[]
            for ci in range(len(hs)):
                members=[l for l in body if bounds[ci]<=cx(l)<bounds[ci+1] and rt<=cy(l)<rb]
                row.append(cell(members,[bounds[ci],rt,bounds[ci+1],rb],ri+2,ci+1,'named_physical_row',hs))
            if sum(bool(NUM.fullmatch(norm(c['text']))) for c in row)<2:valid=False;break
            cells+=row
        if valid:out.append({'bbox':[bounds[0],top,bounds[-1]-bounds[0],boundary-top],'cells':cells,'method':'borderless_explicit_trade_headers','uncertain_merges_not_inherited':True})
    # Hierarchical before/after holdings: both explicit group headings and
    # their quantity/ratio leaves are required. Do not guess merged subjects.
    parents=[l for l in lines if re.fullmatch(r'本次(?:增持|减持|变动)?[前后](?:持有股份|持股数量|持股情况)',norm(l['text']))]
    for before in parents:
        if '前' not in before['text']:continue
        afters=[l for l in parents if '后' in l['text'] and abs(cy(l)-cy(before))<20 and cx(l)>cx(before)]
        if len(afters)!=1:continue
        after=afters[0];y=cy(before)
        if any(t['bbox'][1]<=y<=t['bbox'][1]+t['bbox'][3] for t in existing):continue
        leaves=sorted([l for l in tokens if re.fullmatch(r'股数\((?:万|亿)?股\)|占总股本比例',norm(l['text'])) and 0<cy(l)-y<100],key=cx)
        if len(leaves)!=4:continue
        if not (cx(leaves[0])<cx(before)<cx(leaves[1]) and cx(leaves[2])<cx(after)<cx(leaves[3])):continue
        unitlines=[l for l in lines if re.fullmatch(r'\([%％]\)',norm(l['text'])) and y<cy(l)<y+130]
        properties=[l for l in tokens if norm(l['text'])=='股份性质' and abs(cy(l)-y)<100 and cx(l)<cx(leaves[0])]
        if len(properties)!=1:continue
        start=max(l['bbox'][3] for l in leaves+unitlines+[properties[0]])
        candidates=[l for l in lines if l['bbox'][1]>start-4]
        boundary=min((l['bbox'][1] for l in candidates if re.match(r'^(?:注[:：]|[一二三四五六七八九十]+[、.]|\d+[、.](?=[\u4e00-\u9fff]))',norm(l['text'])) or len(l['text'])>30),default=start+240)
        body=[l for l in candidates if cy(l)<boundary]
        numeric=[l for l in body if NUM.fullmatch(norm(l['text']))]
        bands=clusters([cy(l) for l in numeric],18)
        centers=[cx(properties[0])]+[cx(l) for l in leaves]
        bounds=[max(0,properties[0]['bbox'][0]-70)]+[(a+b)/2 for a,b in zip(centers,centers[1:])]+[min(w,max([leaves[-1]['bbox'][2]]+[l['bbox'][2] for l in numeric])+12)]
        nameparts=[l for l in lines if norm(l['text']) in ('股东','名称','股东名称','姓名') and cy(l)>y-20 and cy(l)<start and cx(l)<bounds[0]]
        if not nameparts:continue
        bounds=[max(0,min(l['bbox'][0] for l in nameparts)-15)]+bounds
        top=min(before['bbox'][1],after['bbox'][1],min(l['bbox'][1] for l in nameparts));hb=(start+min(l['bbox'][1] for l in numeric))/2 if numeric else start
        cells=[cell(nameparts,[bounds[0],top,bounds[1],hb],1,1,'unmerged_subject_header')]
        cells.append(cell([properties[0]],[bounds[1],top,bounds[2],hb],1,2,'holdings_property_header'))
        for j,l in enumerate(leaves):
            parent=before if j<2 else after
            units=[u for u in unitlines if abs(cx(u)-cx(l))<45]
            cells.append(cell([parent,l]+units,[bounds[j+2],top,bounds[j+3],hb],1,j+3,'explicit_before_after_leaf_header'))
        valid=True
        for ri,band in enumerate(bands):
            nums=[l for l in numeric if abs(cy(l)-band)<18]
            if len(nums)!=4:valid=False;break
            rt=hb if ri==0 else (bands[ri-1]+band)/2;rb=(band+bands[ri+1])/2 if ri+1<len(bands) else boundary
            for ci in range(6):
                members=[l for l in body if bounds[ci]<=cx(l)<bounds[ci+1] and rt<=cy(l)<rb]
                cells.append(cell(members,[bounds[ci],rt,bounds[ci+1],rb],ri+2,ci+1,'physical_numeric_row_no_merge',leaves))
        if valid and bands:out.append({'bbox':[bounds[0],top,bounds[-1]-bounds[0],boundary-top],'cells':cells,'method':'borderless_explicit_holding_hierarchy','uncertain_merges_not_inherited':True,'review_flags':['无框姓名格无法仅凭空白证明跨行合并；未继承姓名']})
    return out
