"""Conservative layout context for isolated ownership diagrams and seal noise."""
import copy,re
import cv2,numpy as np
VERSION='ocr-context-1.6.9'
def layout_context(result,page_text,image):
    out=copy.deepcopy(result);lines=out.get('lines',[])
    text=''.join(x['text'] for x in lines);caption=re.sub(r'\s+','',page_text)
    percent=[x for x in lines if re.fullmatch(r'\d+(?:\.\d+)?[%％]',x['text'].strip())]
    nodes=[x for x in lines if re.search(r'(?:有限公司|管理委员会)$',x['text'].strip())]
    headers=any(x in text for x in ('股数','股东名称','质押数量','变动数量','金额','本次变动'))
    if re.search(r'股权控制关系(?:如下|如下图)|股权结构(?:如下|如下图)',caption) and len(percent)>=3 and len(nodes)>=4 and not headers:
        out['layout_assessment']={'kind':'ownership_diagram','caption':caption,'numeric_labels':[x['line_index'] for x in percent],'nodes':[x['line_index'] for x in nodes],'discarded_table_hypotheses':out['tables'],'reason':'明确股权关系图标题、多个公司框与百分比连接标签；保留全部OCR原文，不解释为交易表或继承持股值'}
        out['tables']=[];out['table_suspected']=False
        for x in lines:x['layout_kind']='ownership_diagram'
    # A red glyph on a signature-only page is retained as seal transcription,
    # never silently used as a share/ratio/date. Multi-digit values and table
    # numbers are always checked; colour alone never excludes business values.
    signature=bool(re.search(r'本页无正文|签署日期|签署页|签字页',caption+text))
    if signature:
        im=cv2.imdecode(np.frombuffer(image.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
        for x in lines:
            if not re.fullmatch(r'\d',x['text'].strip()):continue
            b=x['bbox'];cx=(b[0]+b[2])/2;cy=(b[1]+b[3])/2
            if any(c['bbox'][0]<=cx<=c['bbox'][2] and c['bbox'][1]<=cy<=c['bbox'][3] for t in out['tables'] for c in t['cells']):continue
            crop=im[max(0,int(b[1])):min(im.shape[0],int(b[3])+1),max(0,int(b[0])):min(im.shape[1],int(b[2])+1)]
            if not crop.size:continue
            blue,green,red=[crop[:,:,i].astype(float) for i in range(3)]
            ink=np.minimum.reduce([blue,green,red])<210;colored=(red-green>35)&(red-blue>35)&ink
            ratio=float(colored.sum()/max(1,ink.sum()))
            if ink.sum()>=12 and ratio>=.9:
                x['decorative_number']={'kind':'red_seal_fragment','ink_pixels':int(ink.sum()),'red_ink_ratio':ratio,'signature_context':True,'reason':'签署页孤立单字数字的墨迹几乎全为红章；原识别保留，不属于业务关键数字','original_text':x['text'],'original_confidence':x['confidence']}
    return out
