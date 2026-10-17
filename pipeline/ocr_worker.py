"""File-protocol OCR worker. No web server or language model runs in this process."""
import argparse
import importlib.metadata
import json
from pathlib import Path
import time
import traceback
import psutil
from .common import ROOT, read, write
from .ocr_config import validate


class Measured:
    def __init__(self, target, key, timings): self.target,self.key,self.timings=target,key,timings
    def __getattr__(self, key): return getattr(self.target,key)
    def __call__(self,*args,**kwargs):
        from collections.abc import Iterator
        start=time.monotonic()
        result=self.target(*args,**kwargs)
        if isinstance(result,Iterator): result=iter(list(result))
        self.timings[self.key]=self.timings.get(self.key,0)+time.monotonic()-start
        return result


class Engine:
    def __init__(self,cfg):
        validate(cfg)
        import cv2
        self.cfg=cfg; self.times={}
        cv2.setNumThreads(cfg['cpu_threads'])
        self.versions={p:importlib.metadata.version(p) for p in ['numpy','pillow']}
        start=time.monotonic()
        from rapidocr import RapidOCR, OCRVersion, ModelType, EngineType
        self.versions.update({p:importlib.metadata.version(p) for p in ['rapidocr','onnxruntime']})
        self.model=RapidOCR(params={
            'Det.engine_type':EngineType.ONNXRUNTIME,'Rec.engine_type':EngineType.ONNXRUNTIME,
            'Cls.engine_type':EngineType.ONNXRUNTIME,
            'Global.use_cls':False,'Global.text_score':0.3,'Global.max_side_len':3200,
            'Global.model_root_dir':str(ROOT/'models/onnx/auxiliary'),
            'EngineConfig.onnxruntime.intra_op_num_threads':cfg['cpu_threads'],
            'EngineConfig.onnxruntime.inter_op_num_threads':1,
            'EngineConfig.onnxruntime.use_cuda':False,
            'Det.model_path':str(ROOT/cfg['models']['det']),
            'Det.ocr_version':OCRVersion.PPOCRV5,'Det.model_type':ModelType.MOBILE,
            'Det.limit_side_len':1536,'Det.limit_type':'max',
            'Rec.model_path':str(ROOT/cfg['models']['rec']),
            'Rec.rec_keys_path':str(ROOT/cfg['models']['dict']),
            'Rec.ocr_version':OCRVersion.PPOCRV5,'Rec.model_type':ModelType.MOBILE,
            'Rec.rec_batch_num':6})
        for attr,key in [('text_det','text_detection_seconds'),('text_rec','text_recognition_seconds')]:
            if hasattr(self.model,attr): setattr(self.model,attr,Measured(getattr(self.model,attr),key,self.times))
        self.load_seconds=time.monotonic()-start

    def predict(self,image,out):
        import cv2
        import numpy as np
        from .ocr_geometry import recover_tables
        self.times.clear(); start=time.monotonic()
        array=cv2.imdecode(np.fromfile(image,dtype=np.uint8),cv2.IMREAD_COLOR)
        if array is None: raise ValueError('Image cannot be decoded')
        lines=[]; raw_path=None
        small_padding=24 if min(array.shape[:2])<64 else 0
        input_array=cv2.copyMakeBorder(array,small_padding,small_padding,small_padding,small_padding,cv2.BORDER_CONSTANT,value=(255,255,255)) if small_padding else array
        result=self.model(input_array,use_cls=False)
        if small_padding and result.boxes is not None:
            result.boxes=np.asarray(result.boxes,dtype=float)-small_padding
            result.boxes[:,:,0]=np.clip(result.boxes[:,:,0],0,array.shape[1])
            result.boxes[:,:,1]=np.clip(result.boxes[:,:,1],0,array.shape[0])
        from .ocr_structure_v167 import skew_matrix,inverse_box,split_header_cells
        from .ocr_structure_v169 import borderless_tables,VERSION
        original_size=[array.shape[1],array.shape[0]]
        matrix,skew=skew_matrix(result.boxes if result.boxes is not None else [],*original_size)
        if matrix is not None:
            write(out/'before-deskew.json',{'boxes':np.asarray(result.boxes).tolist(),'texts':list(result.txts),'scores':[float(x) for x in result.scores],'skew':skew})
            array=cv2.warpAffine(array,matrix,tuple(original_size),borderValue=(255,255,255))
            result=self.model(array,use_cls=False)
        boxes=result.boxes if result.boxes is not None else []
        for i,(box,text,score) in enumerate(zip(boxes,result.txts if result.txts is not None else [],result.scores if result.scores is not None else [])):
            points=np.asarray(box)
            lines.append({'line_index':i,'text':str(text),'confidence':float(score),
                'bbox':[float(points[:,0].min()),float(points[:,1].min()),float(points[:,0].max()),float(points[:,1].max())]})
        raw={'boxes':np.asarray(boxes).tolist(),'texts':[x['text'] for x in lines],
             'scores':[x['confidence'] for x in lines]}
        raw_path=out/'raw.json'; write(raw_path,raw)
        self.times['ocr_total_seconds']=time.monotonic()-start
        table_start=time.monotonic(); tables,suspected=recover_tables(array,lines)
        tables,repairs=split_header_cells(tables,lines)
        extra=borderless_tables(lines,tables,original_size,array);tables+=extra
        if extra:suspected=False
        if matrix is not None:
            for l in lines:l['deskew_bbox']=l['bbox'];l['bbox']=inverse_box(l['bbox'],matrix)
            for t in tables:
                x,y,w,h=t['bbox'];z=inverse_box([x,y,x+w,y+h],matrix);t['bbox']=[z[0],z[1],z[2]-z[0],z[3]-z[1]]
                for c in t['cells']:
                    c['deskew_bbox']=c['bbox'];c['bbox']=inverse_box(c['bbox'],matrix)
        self.times['grid_recovery_seconds']=time.monotonic()-table_start
        learned_tables=False  # Kept for JSON compatibility; ruled-grid recovery is used here.
        return {'status':'recognized' if lines else 'partial_failure','lines':lines,'tables':tables,
            'table_suspected':suspected,'learned_tables':learned_tables,
            'image_size':[array.shape[1],array.shape[0]],'timings':dict(self.times),
            'geometry_repair':{'version':VERSION,'deskew':skew,'matrix':matrix.tolist() if matrix is not None else None,'coordinates':'original input image','small_region_padding_pixels':small_padding,'cell_repairs':repairs,'borderless_tables':len(extra),'raw_before_deskew':'before-deskew.json' if matrix is not None else None},
            'engine':self.cfg['engine'],'raw_path':str(raw_path.relative_to(ROOT)),
            'elapsed_seconds':time.monotonic()-start,'versions':self.versions}


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--job-dir',required=True); args=parser.parse_args()
    folder=Path(args.job_dir); cfg=read(folder/'config.json')
    parent=read(folder/'session.json')
    try:
        validate(cfg)
        engine=Engine(cfg)
        write(folder/'ready.json',{'status':'ready','load_seconds':engine.load_seconds,'versions':engine.versions,
                                  'effective_config':cfg})
    except Exception as exc:
        traceback.print_exc(); write(folder/'ready.json',{'status':'failed','error':f'{type(exc).__name__}: {exc}'}); return
    seen=set()
    while True:
        try:
            if psutil.Process(parent['parent_pid']).create_time()!=parent['parent_created']:return
        except psutil.NoSuchProcess:return
        for path in sorted(folder.glob('*.request.json')):
            if path.name in seen: continue
            seen.add(path.name); req=read(path); output=folder/req['id']; output.mkdir()
            try:
                image=Path(req['image']).resolve()
                if not image.is_relative_to(ROOT.resolve()): raise ValueError('Input image outside workspace')
                result=engine.predict(image,output)
            except Exception as exc:
                traceback.print_exc(); result={'status':'failed','error':f'{type(exc).__name__}: {exc}'}
            write(folder/f"{req['id']}.response.json",result)
        time.sleep(.08)


if __name__=='__main__': main()
