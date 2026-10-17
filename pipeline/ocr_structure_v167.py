"""Conservative OCR geometry repair, using image/OCR geometry only."""
import copy,re,math
import cv2
import numpy as np

VERSION='ocr-geometry-1.6.7'
NUM=re.compile(r'^[\d,.，%％]+$')
def norm(s):return re.sub(r'\s+','',s)

def skew_matrix(boxes,width,height):
    angles=[]
    for b in boxes:
        p=np.asarray(b)
        if p.shape!=(4,2):continue
        dx,dy=p[1]-p[0]
        if dx>80:
            angle=math.degrees(math.atan2(dy,dx))
            if abs(angle)<=6:angles.append(angle)
    if len(angles)<6:return None,None
    angle=float(np.median(angles));mad=float(np.median(np.abs(np.array(angles)-angle)))
    if not .5<=abs(angle)<=5 or mad>.7:return None,{'accepted':False,'angle':angle,'mad':mad,'line_count':len(angles)}
    return cv2.getRotationMatrix2D((width/2,height/2),angle,1),{'accepted':True,'angle':angle,'mad':mad,'line_count':len(angles)}

def inverse_box(box,matrix):
    inv=cv2.invertAffineTransform(matrix);x,y,z,v=box
    ps=np.array([[x,y,1],[z,y,1],[z,v,1],[x,v,1]])@inv.T
    return [float(ps[:,0].min()),float(ps[:,1].min()),float(ps[:,0].max()),float(ps[:,1].max())]

def split_header_cells(tables,lines):
    """Separate a visible header and numeric OCR line inside one broken cell.
    This never splits a token, invents a value, or interprets a blank as merge.
    """
    by={x['line_index']:x for x in lines};out=copy.deepcopy(tables);changes=[]
    for t in out:
        splits={}
        for index,c in enumerate(t['cells']):
            members=[by[i] for i in c['line_indices'] if i in by]
            nums=[l for l in members if NUM.fullmatch(norm(l['text'])) and re.search(r'\d',l['text'])]
            heads=[l for l in members if re.search('股数|数量|比例|均价',l['text'])]
            rest=[l for l in members if l not in nums and l not in heads]
            if len(nums)==len(heads)==1 and all(re.fullmatch(r'[（()%％）)]{1,5}',norm(l['text'])) for l in rest):
                header=sorted(heads+rest,key=lambda l:l['bbox'][1]);end=max(l['bbox'][3] for l in header)
                if end<nums[0]['bbox'][1]:splits[index]=(header,nums[0],end)
        # One shared header/data separator across the same horizontal band.
        cut=(max(s[2] for s in splits.values())+min(s[1]['bbox'][1] for s in splits.values()))/2 if splits else None
        cells=[];changed=False
        for index,c in enumerate(t['cells']):
            if index in splits:
                hs,num,end=splits[index];mid=cut if end<cut<num['bbox'][1] else (end+num['bbox'][1])/2
                for members,top,bottom in [(hs,c['bbox'][1],mid),([num],mid,c['bbox'][3])]:
                    cells.append({**c,'bbox':[c['bbox'][0],top,c['bbox'][2],bottom],'text':''.join(l['text'] for l in members),'confidence':min(l['confidence'] for l in members),'line_indices':[l['line_index'] for l in members],'repair_provenance':{'method':'separated_header_and_number','original_cell':copy.deepcopy(c)}})
                changes.append({'method':'separated_header_and_number','original_bbox':c['bbox'],'line_indices':c['line_indices']});changed=True
            else:cells.append(c)
        if changed:
            from .ocr_geometry import clusters
            ys=clusters([y for c in cells for y in (c['bbox'][1],c['bbox'][3])],3)
            for c in cells:
                a=min(range(len(ys)),key=lambda i:abs(ys[i]-c['bbox'][1]));z=min(range(len(ys)),key=lambda i:abs(ys[i]-c['bbox'][3]))
                c['row']=a+1;c['rowspan']=max(1,z-a)
            t['cells']=cells;t['method']+=';split_header_number_by_line_geometry'
    return out,changes

def borderless_tables(lines,existing,image_size):
    """Recover only explicit 4+ column transaction headers and aligned rows.
    No free-form paragraph is treated as a table, and no blank-cell inheritance.
    """
    from .ocr_geometry import clusters
    headers=[l for l in lines if re.fullmatch(r'(?:股东名称|股东姓名|姓名|(?:增持|减持|变动)(?:方式|期间|日期|时间|均价|数量|股数|比例)(?:[（(][^）)]*[）)])?)',norm(l['text']))]
    groups=[]
    for y in clusters([(l['bbox'][1]+l['bbox'][3])/2 for l in headers],16):
        hs=sorted([l for l in headers if abs((l['bbox'][1]+l['bbox'][3])/2-y)<=16],key=lambda l:l['bbox'][0])
        if len(hs)<4 or norm(hs[0]['text']) not in ('股东名称','股东姓名','姓名'):continue
        centers=[(l['bbox'][0]+l['bbox'][2])/2 for l in hs]
        if min(b-a for a,b in zip(centers,centers[1:]))<35:continue
        if any(t['bbox'][1]<=y<=t['bbox'][1]+t['bbox'][3] for t in existing):continue
        after=sorted([l for l in lines if l['bbox'][1]>max(h['bbox'][3] for h in hs)],key=lambda l:l['bbox'][1])
        boundary=min((l['bbox'][1] for l in after if re.match(r'^(?:[一二三四五六七八九十]+[、.]|\d+[、.](?=[\u4e00-\u9fff])|上述|注[:：])',norm(l['text'])) or l['bbox'][2]-l['bbox'][0]>image_size[0]*.55 and len(l['text'])>24),default=max(h['bbox'][3] for h in hs)+180)
        body=[l for l in after if l['bbox'][3]<=boundary+2]
        bounds=[min(hs[0]['bbox'][0]-10,min((l['bbox'][0] for l in body),default=hs[0]['bbox'][0]))]+[(a+b)/2 for a,b in zip(centers,centers[1:])]+[max(hs[-1]['bbox'][2]+10,max((l['bbox'][2] for l in body),default=hs[-1]['bbox'][2]))]
        anchors=[l for l in body if bounds[0]<=(l['bbox'][0]+l['bbox'][2])/2<bounds[1] and re.fullmatch(r'[\u4e00-\u9fffA-Za-z（）()]{2,40}',norm(l['text']))]
        anchors.sort(key=lambda l:l['bbox'][1])
        if not anchors:continue
        cells=[];header_bottom=(max(h['bbox'][3] for h in hs)+min(l['bbox'][1] for l in body))/2
        for i,h in enumerate(hs):cells.append({'bbox':[bounds[i],min(x['bbox'][1] for x in hs),bounds[i+1],header_bottom],'row':1,'column':i+1,'rowspan':1,'colspan':1,'text':h['text'],'confidence':h['confidence'],'line_indices':[h['line_index']],'bbox_precision':'inferred_cell','repair_provenance':{'method':'explicit_header_cluster'}})
        valid=True
        for ri,a in enumerate(anchors,2):
            top=header_bottom if ri==2 else (anchors[ri-3]['bbox'][3]+a['bbox'][1])/2
            bottom=(a['bbox'][3]+anchors[ri-1]['bbox'][1])/2 if ri-1<len(anchors) else boundary
            row=[]
            for ci in range(len(hs)):
                members=[l for l in body if bounds[ci]<=(l['bbox'][0]+l['bbox'][2])/2<bounds[ci+1] and top<=(l['bbox'][1]+l['bbox'][3])/2<bottom]
                members.sort(key=lambda l:l['bbox'][1]);text=''.join(l['text'] for l in members)
                row.append({'bbox':[bounds[ci],top,bounds[ci+1],bottom],'row':ri,'column':ci+1,'rowspan':1,'colspan':1,'text':text,'confidence':min((l['confidence'] for l in members),default=None),'line_indices':[l['line_index'] for l in members],'bbox_precision':'inferred_cell','repair_provenance':{'method':'header_column_and_named_row_alignment','header_lines':[h['line_index'] for h in hs],'no_blank_inheritance':True}})
            if sum(bool(NUM.fullmatch(norm(c['text']))) for c in row)<2:valid=False;break
            cells+=row
        if valid:
            top=min(h['bbox'][1] for h in hs);groups.append({'bbox':[bounds[0],top,bounds[-1]-bounds[0],boundary-top],'cells':cells,'method':'explicit_borderless_header_and_named_rows','uncertain_merges_not_inherited':True})
    return groups
