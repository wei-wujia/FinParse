"""Read historical PP-Structure JSON; never run OCR or load Paddle packages."""
from html.parser import HTMLParser

class Cells(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows=[]; self.row=[]; self.cell=None
    def handle_starttag(self, tag, attrs):
        if tag=='tr': self.row=[]
        if tag in ('td','th'): self.cell={'text':'', **dict(attrs)}
    def handle_data(self, data):
        if self.cell is not None: self.cell['text']+=data
    def handle_endtag(self, tag):
        if tag in ('td','th') and self.cell is not None:
            self.row.append(self.cell); self.cell=None
        if tag=='tr': self.rows.append(self.row)

def convert(raw, page, width, height, image_size):
    raw=raw.get('res',raw)
    sx,sy=width/image_size[0],height/image_size[1]
    blocks=[]
    ocr=raw.get('overall_ocr_res',{})
    texts=ocr.get('rec_texts',[]); scores=ocr.get('rec_scores',[])
    boxes=ocr.get('rec_boxes',[])
    def box(v):
        if len(v)==4 and isinstance(v[0],(int,float)): return [v[0]*sx,v[1]*sy,v[2]*sx,v[3]*sy]
        return [min(x[0] for x in v)*sx,min(x[1] for x in v)*sy,max(x[0] for x in v)*sx,max(x[1] for x in v)*sy]
    if not len(boxes): boxes=ocr.get('rec_polys',ocr.get('dt_polys',[]))
    for i,text in enumerate(texts):
        blocks.append({'block_id':f'p{page}_ocr_line_{i+1}','page':page,'block_type':'text_line',
            'text':text,'bbox':box(boxes[i]) if i<len(boxes) else [0,0,width,height],
            'source':'ocr','engine':'PP-StructureV3','engine_version':'3.7.0',
            'confidence':scores[i] if i<len(scores) else None})
    table_failures=[]
    for ti,table in enumerate(raw.get('table_res_list',[]),1):
        html=table.get('pred_html','')
        parser=Cells(); parser.feed(html)
        if not parser.rows: table_failures.append(f'表{ti}结构恢复失败'); continue
        cell_boxes=table.get('cell_box_list',[]); ci=0; occupied={}
        for ri,row in enumerate(parser.rows,1):
            col=1
            for cell in row:
                while (ri,col) in occupied: col+=1
                rs=int(cell.get('rowspan',1)); cs=int(cell.get('colspan',1))
                for rr in range(ri,ri+rs):
                    for cc in range(col,col+cs): occupied[rr,cc]=True
                bbox=box(cell_boxes[ci]) if ci<len(cell_boxes) else [0,0,width,height]
                matching=[b['confidence'] for b in blocks if b['block_type']=='text_line' and b['confidence'] is not None
                    and bbox[0]<= (b['bbox'][0]+b['bbox'][2])/2 <=bbox[2]
                    and bbox[1]<= (b['bbox'][1]+b['bbox'][3])/2 <=bbox[3]]
                blocks.append({'block_id':f'p{page}_ocr_table_{ti}_row_{ri}_cell_{col}',
                    'page':page,'block_type':'table_cell','table_index':ti,'row':ri,'column':col,
                    'rowspan':rs,'colspan':cs,'text':cell['text'],'bbox':bbox,
                    'bbox_precision':'cell' if ci<len(cell_boxes) else 'page_fallback',
                    'source':'ocr','engine':'PP-StructureV3','engine_version':'3.7.0',
                    'confidence':min(matching) if matching else None})
                ci+=1; col+=cs
    if not texts: table_failures.append('OCR未识别文字')
    return blocks,table_failures
