"""Bailian transport. Live requests require an explicit free-tier preflight."""
import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .common import CONFIG, ROOT, now, write, read, sha

MODEL = 'qwen3.7-flash-2026-07-15'
FREE_CODE = 'AllocationQuota.FreeTierOnly'


class ModelApiError(RuntimeError):
    def __init__(self, message, status_code=None, code=None, *, request_id=None, send_state=None, retryable=None):
        super().__init__(message)
        self.status_code, self.code = status_code, code
        self.request_id, self.send_state, self.retryable = request_id, send_state, retryable


class FreeTierExhausted(ModelApiError):
    pass


def error_code(response):
    try:
        payload=response.json()
        return payload.get('code') or (payload.get('error') or {}).get('code') or ''
    except (ValueError, AttributeError):
        return ''


class BailianClient:
    def __init__(self, config=None, transport=None, environ=None, root=None):
        self.config = config if config is not None else CONFIG['llm']
        self.transport = transport
        self.environ = environ if environ is not None else os.environ
        self.root = Path(root) if root is not None else ROOT

    def preflight(self):
        c, env = self.config, self.environ
        reasons = []
        if not c.get('enabled') or c.get('mode') != 'live': reasons.append('真实API开关未开启')
        if c.get('free_only') is not True: reasons.append('本版本仅允许免费额度模式')
        if c.get('model') != MODEL: reasons.append('模型快照不符合固定版本')
        endpoint = env.get(c.get('base_url_env', 'BAILIAN_BASE_URL'), '')
        trial=self.root/'config/真实验收范围_v1.3.6.json'
        if not trial.exists():trial=self.root/'config/真实验收范围_v1.3.5.json'
        if trial.exists() and read(trial).get('approved_base_url')!=endpoint:reasons.append('业务空间地址与本版冻结授权不一致')
        parsed = urlparse(endpoint)
        if (parsed.scheme != 'https' or not parsed.hostname or
            not re.fullmatch(r'[a-zA-Z0-9-]+\.cn-beijing\.maas\.aliyuncs\.com', parsed.hostname) or
            parsed.path.rstrip('/') != '/compatible-mode/v1' or parsed.port or
            parsed.username or parsed.password or parsed.query or parsed.fragment):
            reasons.append('需配置北京地域业务空间的官方HTTPS Base URL')
        if not env.get(c.get('api_key_env', 'DASHSCOPE_API_KEY')): reasons.append('未配置API Key环境变量')
        if env.get('BAILIAN_FREE_TIER_CONFIRMED') != '1': reasons.append('尚未确认百炼控制台已开启免费额度用完即停')
        try:
            quota = int(env.get('BAILIAN_FREE_TOKENS_REMAINING', ''))
            if quota <= 0: raise ValueError()
        except ValueError:
            quota = 0
            reasons.append('未填写该模型在控制台显示的剩余免费Token')
        quota_source='原用户报告额度基准；不是当前控制台余额'
        snapshot=self.root/'config/已核验免费额度快照.json'
        if snapshot.exists():
            try:
                s=read(snapshot);proof=(self.root/s['evidence_file']).resolve()
                if (s['model']!=MODEL or s['base_url']!=endpoint or s['free_stop_enabled'] is not True or
                    not proof.is_relative_to(self.root.resolve()) or sha(proof)!=s['evidence_sha256'] or
                    type(s['remaining_tokens'])!=int or s['remaining_tokens']<0 or type(s['known_actual_at_snapshot'])!=int or
                    s['known_actual_at_snapshot']<0 or s['observed_at']<'2026-09-28'):
                    raise ValueError('核验字段或来源证据不符')
                if s.get('budget_mode')=='incremental_after_control_snapshot':
                    # A fresh account balance starts an additional-consumption window.
                    # All prior uncertain rows still occupy the ledger; none are released.
                    if type(s['effective_ledger_at_snapshot'])!=int or s['effective_ledger_at_snapshot']!=s['known_actual_at_snapshot']+s['uncertain_reserved_at_snapshot']:raise ValueError('追加预算历史占用锚点不一致')
                    quota=s['remaining_tokens']+s['effective_ledger_at_snapshot']
                    quota_source='已核验快照 '+s['observed_at']+'；追加预算起点，原历史占用未清除'
                else:
                    quota=s['remaining_tokens']+s['known_actual_at_snapshot']
                    quota_source='已核验快照 '+s['observed_at']+'；历史不确定预留仍扣除'
                reasons=[r for r in reasons if r!='未填写该模型在控制台显示的剩余免费Token']
            except Exception:reasons.append('本地额度快照无法核验；停止真实请求')
        try:
            expiry_value=read(snapshot)['expiry'] if snapshot.exists() and '已核验快照' in quota_source else env.get('BAILIAN_FREE_QUOTA_EXPIRY', '')
            expiry = date.fromisoformat(expiry_value)
            if expiry < date.today(): reasons.append('该模型免费额度已过期')
        except ValueError:
            reasons.append('未填写该模型免费额度到期日')
        if (self.root/'runs/free_tier_halt.json').exists(): reasons.append('免费额度耗尽后已锁定真实调用')
        spent=0
        dbpath=self.root/'runs/free_token_ledger.sqlite'
        if dbpath.exists():
            with closing(sqlite3.connect(dbpath)) as db:
                spent=db.execute("SELECT COALESCE(SUM(CASE WHEN state='completed' AND actual_tokens IS NOT NULL THEN actual_tokens ELSE reserved_tokens END),0) FROM requests").fetchone()[0]
        return {'ready': not reasons, 'reasons': reasons, 'model': MODEL,
                'region': 'cn-beijing', 'reported_free_tokens':read(snapshot)['remaining_tokens'] if snapshot.exists() and '已核验快照' in quota_source else quota,
                'budget_ceiling_tokens':quota,
                'quota_source':quota_source,'local_effective_tokens':spent,'local_conservative_remaining':max(0,quota-spent),
                'reported_control_balance':read(snapshot)['remaining_tokens'] if snapshot.exists() and '已核验快照' in quota_source else None,
                'budget_ceiling_is_account_total':False,
                'local_reservation_limit_enforced':c.get('enforce_local_reservation_limit',True),
                'local_balance_is_blocking':c.get('enforce_local_reservation_limit',True),
                'key_present': bool(env.get(c.get('api_key_env', 'DASHSCOPE_API_KEY')))}

    def _reserve(self, tokens, quota):
        dbpath = self.root/'runs/free_token_ledger.sqlite'
        dbpath.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(dbpath)) as db:
            with db:
                db.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, time TEXT, model TEXT, reserved_tokens INTEGER, actual_tokens INTEGER, state TEXT)')
                db.execute('BEGIN IMMEDIATE')
                spent = db.execute('''SELECT COALESCE(SUM(
                    CASE WHEN state='completed' AND actual_tokens IS NOT NULL
                         THEN actual_tokens ELSE reserved_tokens END),0) FROM requests''').fetchone()[0]
                if self.config.get('enforce_local_reservation_limit',True) and spent + tokens > quota:
                    raise PermissionError('本地Token占用与本次预留超过手动确认的免费额度，停止请求')
                request_id = uuid.uuid4().hex
                db.execute('INSERT INTO requests VALUES (?,?,?,?,?,?)', (request_id, now(), MODEL, tokens, None, 'uncertain'))
        return request_id

    def _finish(self, request_id, usage, state):
        actual = None
        if isinstance(usage, dict):
            actual = int(usage.get('total_tokens') or
                         (int(usage.get('prompt_tokens') or 0) + int(usage.get('completion_tokens') or 0)))
        with closing(sqlite3.connect(self.root/'runs/free_token_ledger.sqlite')) as db:
            with db:
                db.execute('UPDATE requests SET actual_tokens=?,state=? WHERE id=?', (actual, state, request_id))

    def build_body(self, messages, response_format):
        return {'model': MODEL, 'messages': messages, 'response_format': response_format,
                'max_tokens': self.config['max_output_tokens'], 'temperature': 0,
                'enable_thinking': False, 'stream': False}

    def request(self, messages, response_format, batch=False):
        status = self.preflight()
        if not status['ready']: raise PermissionError('；'.join(status['reasons']))
        c = self.config
        endpoint = self.environ[c['base_url_env']].rstrip('/')+'/chat/completions'
        body = self.build_body(messages, response_format)
        compact = c.get('compact_transport',False)
        encoded = json.dumps(body, ensure_ascii=False, **({'separators':(',',':')} if compact else {})).encode('utf-8')
        if len(encoded) > c['max_input_tokens']:
            raise ValueError('请求超过保守输入预算，禁止静默截断')
        reserve = len(encoded) + int(c['max_output_tokens'])
        transport_start=time.monotonic()
        for attempt in range(c['max_retries']+1):
            request_id = self._reserve(reserve, status['budget_ceiling_tokens'])
            try:
                with httpx.Client(timeout=c['timeout_seconds'], transport=self.transport, follow_redirects=False) as client:
                    headers={'Authorization':'Bearer '+self.environ[c['api_key_env']]}
                    if compact:
                        headers['Content-Type']='application/json'
                        response = client.post(endpoint, content=encoded, headers=headers)
                    else:response = client.post(endpoint, json=body, headers=headers)
                # Persist received HTTP content before parsing/usage/schema validation.
                key=self.environ[c['api_key_env']]
                safe_body=response.text.replace(key,'[REDACTED_API_KEY]') if key else response.text
                write(self.root/'runs/http_transport'/request_id/'response.json',{'time':now(),'status_code':response.status_code,'request_id':request_id,'body':safe_body,'credential_redacted':safe_body!=response.text})
                if response.status_code == 403:
                    code = error_code(response)
                    if code == FREE_CODE:
                        write(self.root/'runs/free_tier_halt.json', {'time':now(), 'model':MODEL, 'code':code})
                        self._finish(request_id, None, 'free_exhausted')
                        raise FreeTierExhausted('百炼免费额度已用尽；后续真实调用已锁定', 403, code)
                if response.status_code in (429,500,502,503,504) and attempt < c['max_retries']:
                    self._finish(request_id, None, f'http_{response.status_code}_retry')
                    time.sleep(min(2**attempt, 8)); continue
                if response.status_code >= 400:
                    self._finish(request_id, None, f'http_{response.status_code}')
                    code = error_code(response)
                    raise ModelApiError(f'百炼请求失败：HTTP {response.status_code}，错误码 {code or "未知"}', response.status_code, code)
                data = response.json()
                if data.get('model') and data['model'] != MODEL: raise ModelApiError('实际模型与固定快照不一致')
                choice = data['choices'][0]
                if choice.get('finish_reason') != 'stop' or choice['message'].get('refusal'):
                    raise ModelApiError('模型拒答或响应被截断')
                usage = data.get('usage')
                if not isinstance(usage,dict) or not isinstance(usage.get('total_tokens'),int) or usage['total_tokens']<=0:
                    raise ModelApiError('服务未返回可信Token用量；保留不确定预留，不能记为零消耗')
                self._finish(request_id, usage, 'completed')
                return {'text':choice['message']['content'], 'usage':usage,
                        'model':data.get('model', MODEL), 'reserved_tokens':reserve,
                        'request_id':request_id, 'attempts':attempt+1,
                        'transport_seconds':round(time.monotonic()-transport_start,3)}
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, httpx.DecodingError) as exc:
                token_key=self.environ.get(c['api_key_env'],'')
                safe_error=str(exc).replace(token_key,'[REDACTED_API_KEY]') if token_key else str(exc)
                write(self.root/'runs/http_transport'/request_id/'error.json',{'time':now(),'request_id':request_id,'exception_type':type(exc).__name__,'message':safe_error[:1200],'timeout_seconds':c['timeout_seconds'],'elapsed_seconds':round(time.monotonic()-transport_start,3),'server_receipt':'unknown','token_reservation_retained':True,'model_result_received':False})
                if attempt == c['max_retries']:
                    raise ModelApiError('模型连接失败或超时；Token预留仍计入本地上限') from None
                time.sleep(min(2**attempt, 8))
        raise ModelApiError('模型请求失败')
