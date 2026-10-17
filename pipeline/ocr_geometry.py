"""Recover ruled table cells from visible lines, retaining independent source rows."""
import re
import cv2
import numpy as np


def clusters(values, tolerance=6):
    groups=[]
    for value in sorted(values):
        if groups and abs(value-sum(groups[-1])/len(groups[-1])) <= tolerance: groups[-1].append(value)
        else: groups.append([value])
    return [round(sum(group)/len(group), 2) for group in groups]


def recover_tables(image, lines):
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY) if image.ndim==3 else image
    h,w=gray.shape
    bw=cv2.adaptiveThreshold(gray,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,31,10)
    horizontal=cv2.morphologyEx(bw,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(max(25,w//35),1)))
    vertical=cv2.morphologyEx(bw,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,max(25,h//55))))
    grid=cv2.dilate(horizontal|vertical,np.ones((3,3),np.uint8))
    # Open-sided financial tables still expose their horizontal line endpoints.
    # Close only the outer perimeter of a connected ruled grid, never internal rows.
    inferred=[]
    components,_=cv2.findContours(grid,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    for contour in components:
        x,y,cw,ch=cv2.boundingRect(contour)
        if cw<w*.35 or ch<30:continue
        roi=horizontal[y:y+ch,x:x+cw]
        long_rows=np.where(np.count_nonzero(roi,axis=1)>cw*.75)[0]
        if len(clusters(long_rows,3))<2:continue
        internal=vertical[y:y+ch,x+8:x+cw-8]
        if len(clusters(np.where(np.count_nonzero(internal,axis=0)>ch*.4)[0],3))<2:continue
        left=np.count_nonzero(np.any(grid[y:y+ch,x:x+4]>0,axis=1))/ch
        right=np.count_nonzero(np.any(grid[y:y+ch,x+cw-4:x+cw]>0,axis=1))/ch
        if min(left,right)<.7:
            cv2.rectangle(grid,(x+1,y+1),(x+cw-2,y+ch-2),255,2)
            inferred.append([x,y,x+cw,y+ch])
    contours,hierarchy=cv2.findContours(grid,cv2.RETR_CCOMP,cv2.CHAIN_APPROX_SIMPLE)
    tables=[]
    if hierarchy is not None:
        for index,entry in enumerate(hierarchy[0]):
            if entry[3] != -1: continue
            cells=[]
            for ci,child in enumerate(hierarchy[0]):
                if child[3] != index: continue
                x,y,cw,ch=cv2.boundingRect(contours[ci])
                if cw>=15 and ch>=10: cells.append([x,y,x+cw,y+ch])
            if len(cells)<3: continue
            xs=clusters([v for c in cells for v in (c[0],c[2])])
            ys=clusters([v for c in cells for v in (c[1],c[3])])
            if len(xs)<4: continue
            recovered=[]
            for box in sorted(cells,key=lambda b:(b[1],b[0])):
                left,right=[min(range(len(xs)),key=lambda i:abs(xs[i]-v)) for v in (box[0],box[2])]
                top,bottom=[min(range(len(ys)),key=lambda i:abs(ys[i]-v)) for v in (box[1],box[3])]
                if right<=left or bottom<=top: continue
                members=[line for line in lines if box[0]-3<=(line['bbox'][0]+line['bbox'][2])/2<=box[2]+3
                         and box[1]-3<=(line['bbox'][1]+line['bbox'][3])/2<=box[3]+3]
                members.sort(key=lambda b:(round(b['bbox'][1]/8),b['bbox'][0]))
                recovered.append({'bbox':box,'row':top+1,'column':left+1,'rowspan':bottom-top,'colspan':right-left,
                    'text':''.join(x['text'] for x in members),'confidence':min((x['confidence'] for x in members),default=None),
                    'line_indices':[x['line_index'] for x in members],'bbox_precision':'cell'})
            if recovered:
                rect=cv2.boundingRect(contours[index]);cx,cy,cw,ch=rect
                inferred_border=any(abs(cx-b[0])<6 and abs(cy-b[1])<6 for b in inferred)
                tables.append({'bbox':rect,'cells':recovered,'method':'visible_ruled_grid_with_inferred_outer_border' if inferred_border else 'visible_ruled_grid'})
    tables.sort(key=lambda t:(t['bbox'][1],t['bbox'][0]))
    # Missing visible grid is not proof of absence of a table.
    text=''.join(x['text'] for x in lines)
    suspected=sum(word in text for word in ('股东名称','质权人','质押股数','质押数量','解除日期','占公司总股本'))>=2
    return tables, bool(suspected and not tables)


def remap_box(box, region, image_size):
    x0,y0,x1,y1=region; sx=(x1-x0)/image_size[0]; sy=(y1-y0)/image_size[1]
    return [x0+box[0]*sx,y0+box[1]*sy,x0+box[2]*sx,y0+box[3]*sy]


def is_key_number(text):
    return bool(re.search(r'\d',text))
