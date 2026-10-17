"""Supported OCR contract: local ONNX Runtime CPU, without backend fallback."""

def validate(cfg):
    if cfg.get('engine') != 'onnx_mobile':
        raise ValueError('当前版本只支持 onnx_mobile；旧 OCR 后端已停用')
    if cfg.get('device') != 'cpu':
        raise ValueError('当前版本只支持本地 CPU OCR')
    if cfg.get('fallback_engine', 'disabled') != 'disabled':
        raise ValueError('OCR 后端降级已停用；表格恢复失败须保留部分失败状态')
    if cfg.get('enable_mkldnn', False) is not False:
        raise ValueError('当前 ONNX CPU 配置不支持旧 MKLDNN 开关')
    if 'paddle_root' in cfg or 'fallback_python' in cfg:
        raise ValueError('旧后端环境配置已停用，请使用当前 ONNX CPU 配置')
    if type(cfg.get('cpu_threads')) is not int or cfg['cpu_threads'] < 1:
        raise ValueError('cpu_threads 必须为正整数')
    return cfg

