"""Per-operation observations, invalidated by source changes; no private telemetry."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
import stat
import time

_current=ContextVar('messenger_operation',default=None)

@contextmanager
def session():
    existing=_current.get()
    if existing is not None:
        yield existing
        return
    state={'cache':{},'digests':{},'timings':{},'counts':{},'started':time.perf_counter()}
    token=_current.set(state)
    try:
        with stage('total'):
            yield state
    finally:
        state['cache'].clear() # Do not retain login or conversation data.
        state['digests'].clear()
        _current.reset(token)

def operation(fn):
    @wraps(fn)
    def run(*args,**kwargs):
        with session():
            return fn(*args,**kwargs)
    return run

@contextmanager
def stage(name):
    started=time.perf_counter()
    try:
        yield
    finally:
        s=_current.get()
        if s is not None:
            s['timings'][name]=s['timings'].get(name,0)+time.perf_counter()-started
            s['counts'][name]=s['counts'].get(name,0)+1

def metrics():
    s=_current.get()
    if s is None:return {}
    return {'seconds':{**{k:round(v,4) for k,v in s['timings'].items()},'elapsed':round(time.perf_counter()-s['started'],4)},'counts':dict(s['counts'])}

def _stamp(profile):
    # LevelDB mutations, logout/config changes and compaction invalidate the view.
    paths=[profile/'config.json']
    for folder in (profile/'Local Storage/leveldb',profile/'IndexedDB/file__0.indexeddb.leveldb'):
        paths.extend(folder.iterdir())
    blobs=profile/'IndexedDB/file__0.indexeddb.blob'
    if blobs.exists():paths.extend(blobs.rglob('*'))
    stamp=[]
    for p in paths:
        try:info=p.stat()
        except FileNotFoundError:continue
        if stat.S_ISREG(info.st_mode):
            stamp.append((str(p),info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns))
    return tuple(sorted(stamp))

def invalidate():
    s=_current.get()
    if s is not None:s['cache'].clear()

def snapshot(profile, read):
    s=_current.get()
    if s is None:return read()
    try:stamp=_stamp(profile)
    except OSError:
        s['cache'].clear()
        with stage('cache_read'):return read()
    key=str(profile); old=s['cache'].get(key)
    # This cache exists only for one operation. Every lookup checks all source
    # identities, while dispatch explicitly invalidates before its final check.
    # A wall-clock expiry was reparsing unchanged LevelDB files during UI waits.
    if old and old[0]==stamp:
        s['counts']['cache_hit']=s['counts'].get('cache_hit',0)+1
        return old[2]
    with stage('cache_read'):
        value=read()
    try:
        if stamp==_stamp(profile):s['cache'][key]=(stamp,time.monotonic(),value)
    except OSError:s['cache'].clear()
    return value

def digest(path, read):
    s=_current.get()
    if s is None:return read(path)
    p=Path(path); st=p.stat(); key=(str(p.resolve()),st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    if key not in s['digests']:
        with stage('file_hash'):s['digests'][key]=read(p)
    return s['digests'][key]
