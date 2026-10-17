"""Recover dropped native PDF glyphs strictly inside an existing cell box."""
import copy
import pdfplumber
from collections import defaultdict

def recover(doc,pdf):
    out=copy.deepcopy(doc);trace=[]
    with pdfplumber.open(pdf) as src:
        for p,original in zip(out['pages'],src.pages):
            cells=[b for b in p['blocks'] if b.get('block_type')=='table_cell' and b.get('source','native')=='native']
            replacements={}
            for c in cells:
                if c.get('text','').strip():continue
                box=c['bbox'];chars=[x for x in original.chars if box[0]+.15<(x['x0']+x['x1'])/2<box[2]-.15 and box[1]+.15<(x['top']+x['bottom'])/2<box[3]-.15 and x['text'].strip()]
                if not chars:continue
                # Overlapping larger merged cells already owning these glyphs
                # are not holes; never copy their content into an empty row.
                owner=[b for b in cells if b['text'].strip() and all(b['bbox'][0]<=(x['x0']+x['x1'])/2<=b['bbox'][2] and b['bbox'][1]<=(x['top']+x['bottom'])/2<=b['bbox'][3] for x in chars)]
                if owner:continue
                text=''.join(x['text'] for x in sorted(chars,key=lambda x:(round(x['top']/3),x['x0'])))
                b=copy.deepcopy(c);b.update(block_id=c['block_id']+'_native_glyphs',text=text,source='native_geometry_recovery')
                b['provenance']={'original_block':copy.deepcopy(c),'method':'既有格内PDF字符中心严格覆盖；无邻格或空白继承','pdf_sha256':doc['source_sha256'],'char_boxes':[[x['x0'],x['top'],x['x1'],x['bottom']] for x in chars]}
                replacements[c['block_id']]=b;trace.append({'page':p['page'],'original_block_id':c['block_id'],'recovered_block_id':b['block_id'],'text':text,'bbox':box})
            p['blocks']=[replacements.get(b['block_id'],b) for b in p['blocks']]
            # A visibly open merged cell can disappear from pdfplumber at a
            # page break. Restore geometry only, never its business text.
            if p['page']<=1:continue
            previous=out['pages'][p['page']-2]
            before=defaultdict(list);after=defaultdict(list)
            for b in previous['blocks']:
                if b['block_type']=='table_cell':before[b['table_index']].append(b)
            for b in p['blocks']:
                if b['block_type']=='table_cell':after[b['table_index']].append(b)
            if not before or not after:continue
            prior=before[max(before)];current=after[min(after)]
            left=min(b['bbox'][0] for b in current);top=min(b['bbox'][1] for b in current);bottom=max(b['bbox'][3] for b in current)
            if max(b['bbox'][3] for b in prior)<previous['height']*.82 or top>p['height']*.20:continue
            prior_left=min(b['bbox'][0] for b in prior)
            if left-prior_left<10:continue
            verts=[e for e in original.edges if e.get('orientation')=='v' and abs(e['x0']-prior_left)<=.8 and e['top']<=top+1 and e['bottom']>=bottom-1]
            floors=[e for e in original.edges if e.get('orientation')=='h' and abs(e['top']-bottom)<=.8 and e['x0']<=prior_left+.8 and e['x1']>=left-.8]
            inner=[e for e in original.edges if e.get('orientation')=='h' and top+.8<e['top']<bottom-.8 and e['x0']<left-.8]
            priors=[b for b in prior if abs(b['bbox'][0]-prior_left)<=.8 and abs(b['bbox'][2]-left)<=.8]
            if not (len(verts)==1 and floors and not inner and priors):continue
            # Existing columns may have been renumbered after the missing cell.
            for b in current:b['column']+=1
            b={'block_id':f"p{p['page']}_table_{min(after)}_open_edge_cell",'page':p['page'],'block_type':'table_cell','table_index':min(after),'row':min(b['row'] for b in current),'column':1,'rowspan':len({b['row'] for b in current}),'colspan':1,'bbox':[prior_left,top,left,bottom],'text':'','source':'native_geometry_recovery','confidence':None,'engine':'pdfplumber','open_continuation_edge':True,
              'provenance':{'method':'相邻页82%/20%＋同列左右边界＋可见左竖线和底横线＋无中间横线；只恢复空格几何','pdf_sha256':doc['source_sha256'],'previous_page':previous['page'],'previous_column_ids':[x['block_id'] for x in priors],'vertical_edges':[{k:e[k] for k in ('x0','x1','top','bottom')} for e in verts],'bottom_edges':[{k:e[k] for k in ('x0','x1','top','bottom')} for e in floors]}}
            p['blocks'].append(b);trace.append({'page':p['page'],'recovered_block_id':b['block_id'],'text':'','bbox':b['bbox'],'geometry_only':True,'proof':b['provenance']})
    out['native_cell_recovery']={'version':'1.6.5','changes':trace,'original_native_blocks_retained':True};return out
