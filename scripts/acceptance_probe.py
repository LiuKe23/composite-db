"""Isolated MySQL deployment and sequential HTTP performance evidence. No business writes."""
import json
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run():
    from sqlalchemy import create_engine, text, select, func
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import Session
    from app.config import settings
    from app.models import Material
    import psutil
    url = make_url(settings.database_url)
    name = 'composite_demo_test_delivery_' + uuid.uuid4().hex
    admin = create_engine(url.set(database=None))
    created = False
    result = {'validated_at': datetime.now(timezone.utc).isoformat(), 'python': platform.python_version(), 'os': platform.platform(),
              'logical_cpus': os.cpu_count(), 'ram_gb': round(psutil.virtual_memory().total/1024**3,1),
              'scope': 'local isolated MySQL; sequential HTTP; recipient computer not tested', 'checks': []}
    with tempfile.TemporaryDirectory(prefix='composite-acceptance-') as tmp:
        root = Path(tmp)
        for folder in ('app','scripts'):
            shutil.copytree(ROOT/folder,root/folder,ignore=shutil.ignore_patterns('__pycache__'))
        values = {'DB_HOST':settings.DB_HOST,'DB_PORT':str(settings.DB_PORT),'DB_USER':settings.DB_USER,
                  'DB_PASSWORD':settings.DB_PASSWORD,'DB_NAME':name,'SECRET_KEY':uuid.uuid4().hex}
        def quote(v): return "'"+v.replace('\\','\\\\').replace("'","\\'")+"'"
        (root/'.env').write_text('\n'.join(k+'='+quote(v) for k,v in values.items()),'utf-8')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        for key in values: env.pop(key,None)
        def command(action, expected=0):
            p=subprocess.run([sys.executable,str(root/'scripts/delivery_windows.py'),action,'--port',str(port)],
                             cwd=root,env=env,capture_output=True,encoding='utf-8',timeout=90)
            if p.returncode != expected: raise RuntimeError(action+': '+p.stdout+p.stderr)
            assert settings.DB_PASSWORD not in (p.stdout+p.stderr)
            return p
        target=None
        try:
            with admin.begin() as conn:
                result['mysql']=conn.execute(text('SELECT VERSION()')).scalar()
                conn.execute(text(f'CREATE DATABASE `{name}` CHARACTER SET utf8mb4'))
            created=True
            command('initialize'); command('demo-data'); command('demo-data')
            target=create_engine(url.set(database=name))
            with target.connect() as conn: assert conn.scalar(select(func.count()).select_from(Material))==9
            result['checks'].append('empty schema initialization and repeatable demo seed 9 materials')
            with Session(target) as db:
                db.add_all(Material(material_type='性能测试 非实验实测',grade=f'BENCH-{i:04}',remarks='临时测试数据') for i in range(1000))
                db.commit()
            command('check'); command('start')
            state=json.loads((root/'data/runtime/app.json').read_text())
            command('start'); assert state==json.loads((root/'data/runtime/app.json').read_text())
            result['checks'].append('duplicate start reuses same process')
            opener=build_opener(ProxyHandler({}))
            samples=[]
            paths=['/material/','/material/?grade=BENCH-09','/material/1','/analysis/','/excel/template']
            for path in paths:
                for _ in range(3):
                    with opener.open(f'http://127.0.0.1:{port}'+path,timeout=30) as r: r.read()
                times=[]; size=0
                for _ in range(30):
                    start=time.perf_counter()
                    with opener.open(f'http://127.0.0.1:{port}'+path,timeout=30) as r:
                        assert r.status==200; size=len(r.read())
                    times.append((time.perf_counter()-start)*1000)
                samples.append({'path':path,'requests':30,'errors':0,'median_ms':round(statistics.median(times),2),
                                'p95_ms':round(sorted(times)[28],2),'max_ms':round(max(times),2),'response_bytes':size})
            result['performance']={'material_rows':1009,'concurrency':1,'warmup_per_path':3,'samples':samples,
                                   'acceptance_threshold':'No contractual latency target; measurements only'}
            command('stop'); command('stop'); command('start')
            with target.connect() as conn: assert conn.scalar(select(func.count()).select_from(Material))==1009
            result['checks'].append('stop restart preserves 1009 rows; repeated stop harmless')
            command('stop')
            with socket.socket() as blocker:
                blocker.bind(('127.0.0.1',port)); blocker.listen()
                command('start',1)
                assert blocker.fileno()!=-1
            result['checks'].append('foreign occupied port refused without stopping its owner')
            result['result']='PASS'
        finally:
            command('stop')
            if target: target.dispose()
            if created:
                with admin.begin() as conn: conn.execute(text(f'DROP DATABASE `{name}`'))
            admin.dispose()
    return result


if __name__=='__main__':
    result=run()
    output=ROOT/'delivery-output/validation/deployment-performance.json'
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
