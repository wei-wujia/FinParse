"""Bounded process-local SHA reuse, invalidated by a complete file identity.

No persisted guess is trusted after restart. Every first read hashes the file;
atomic replacement, size/time/identity changes invalidate it. Hashing checks the
identity again after reading so a concurrent write cannot populate the cache.
"""
import hashlib
import copy
import json
import os
import threading
from collections import OrderedDict
from pathlib import Path

_lock = threading.RLock()
_cache = OrderedDict()
_json_cache = OrderedDict()
_limit = 8192


def identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def sha(path):
    path = Path(os.path.abspath(path))
    with _lock:
        for _ in range(3):
            before = identity(path)
            item = _cache.get(path)
            if item and item[0] == before:
                _cache.move_to_end(path)
                return item[1]
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(chunk)
            if identity(path) != before:
                continue
            value = digest.hexdigest()
            _cache[path] = before, value
            _cache.move_to_end(path)
            if len(_cache) > _limit:
                _cache.popitem(last=False)
            return value
    raise RuntimeError('文件在校验期间持续变化，拒绝使用缓存：' + str(path))


def read(path):
    path = Path(os.path.abspath(path))
    with _lock:
        for _ in range(3):
            before = identity(path)
            item = _json_cache.get(path)
            if item and item[0] == before:
                _json_cache.move_to_end(path)
                return copy.deepcopy(item[1])
            value = json.loads(path.read_text(encoding='utf-8-sig'))
            if identity(path) != before:
                continue
            _json_cache[path] = before, value
            _json_cache.move_to_end(path)
            if len(_json_cache) > _limit:
                _json_cache.popitem(last=False)
            return copy.deepcopy(value)
    raise RuntimeError('文件在读取期间持续变化，拒绝使用缓存：' + str(path))
