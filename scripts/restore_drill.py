"""Repeatable read/backup/restore verification against a generated disposable MySQL DB."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def run(archive=None):
    from sqlalchemy import create_engine, text, select
    from sqlalchemy.engine import make_url
    from app import create_app
    from app.config import settings
    from app.services.backup_service import create_backup, verify_backup, restore_backup, TABLES
    from app.services.maintenance import WriteLock
    from app.services.attachment_service import FIELDS
    url = make_url(settings.database_url)
    source = create_engine(url)
    admin = create_engine(url.set(database=None))
    created = False; target_engine = None; app = None
    name = 'composite_demo_test_restore_' + uuid4().hex
    try:
        if archive is None:
            with WriteLock(ROOT/'data/write.lock'):
                archive,_ = create_backup(source,Path(settings.ATTACHMENT_ROOT) if settings.ATTACHMENT_ROOT else ROOT/'data/uploads',
                                         Path(settings.BACKUP_ROOT) if settings.BACKUP_ROOT else ROOT/'data/backups')
        manifest,expected = verify_backup(archive)
        with admin.begin() as conn:
            conn.execute(text(f'CREATE DATABASE `{name}` CHARACTER SET utf8mb4'))
        created = True
        target_engine = create_engine(url.set(database=name))
        with tempfile.TemporaryDirectory(prefix='composite-delivery-restore-') as work:
            target = Path(work)/'uploads'
            restore_backup(archive,target_engine,target)
            with target_engine.connect() as conn:
                for table in TABLES:
                    rows = [dict(r) for r in conn.execute(select(table).order_by(table.c.id)).mappings()]
                    if rows != expected[table.name]:
                        raise RuntimeError('restored rows differ')
            files = 0
            for path,entry in manifest['files'].items():
                if path.startswith('uploads/'):
                    content = (target/path.removeprefix('uploads/')).read_bytes()
                    if hashlib.sha256(content).hexdigest()!=entry['sha256']:
                        raise RuntimeError('restored file differs')
                    files += 1
            app = create_app({'TESTING':True,'SQLALCHEMY_DATABASE_URI':url.set(database=name).render_as_string(hide_password=False),
                              'ATTACHMENT_ROOT':str(target),'WRITE_LOCK_PATH':str(Path(work)/'write.lock')})
            client = app.test_client()
            if client.get('/material/').status_code != 200: raise RuntimeError('material page failed')
            indexed = {r['id']:r for r in expected['test_conditions']}
            previews = 0
            for record in expected['damage_characterization']:
                mid = indexed[record['condition_id']]['material_id']
                for field in FIELDS:
                    if record[field] and record[field].startswith('attachments/'):
                        base = f'/material/{mid}/damage/{record["id"]}/attachments/{field}'
                        with client.get(base+'/preview') as response:
                            if response.status_code!=200: raise RuntimeError('preview failed')
                        with client.get(base+'/file') as response:
                            if response.data!=(target/record[field]).read_bytes(): raise RuntimeError('download differs')
                        previews += 1
            packages = images = records = 0
            for file in sorted((target/'intake').glob('*/package.json')):
                package = json.loads(file.read_text('utf-8')); key = file.parent.name
                if client.get(f'/intake/{key}').status_code!=200: raise RuntimeError('package page failed')
                with client.get(f'/intake/{key}/report') as response:
                    if response.status_code!=200 or hashlib.sha256(response.data).hexdigest()!=key:
                        raise RuntimeError('source report differs')
                for image,info in package['assets'].items():
                    with client.get(f'/intake/{key}/images/{image}') as response:
                        if response.status_code!=200 or hashlib.sha256(response.data).hexdigest()!=info['sha256']:
                            raise RuntimeError('source image differs')
                    images += 1
                for r in package['records']:
                    if client.get(f'/intake/{key}/{r["id"]}/review').status_code!=200:
                        raise RuntimeError('review page failed')
                    records += 1
                packages += 1
            return {'result':'PASS','validated_at':datetime.now(timezone.utc).isoformat(),
                    'archive_name':archive.name,'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),
                    'row_counts':manifest['row_counts'],'files_verified':files,'managed_attachment_previews':previews,
                    'source_packages':packages,'source_images':images,'source_review_pages':records,
                    'target':'new isolated MySQL database and temporary attachment directory',
                    'business_database_overwritten':False}
    finally:
        if app:
            app.db_session.remove(); app.extensions['db_engine'].dispose()
        if target_engine: target_engine.dispose()
        if created:
            assert name.startswith('composite_demo_test_restore_') and name != settings.DB_NAME
            with admin.begin() as conn: conn.execute(text(f'DROP DATABASE `{name}`'))
        admin.dispose(); source.dispose()


if __name__=='__main__':
    parser = argparse.ArgumentParser(description='联合备份恢复演练，保留备份，仅清理本次新建的测试库及临时目录。')
    parser.add_argument('--archive',type=Path)
    parser.add_argument('--result',required=True,type=Path)
    args = parser.parse_args()
    try:
        result=run(args.archive)
        args.result.parent.mkdir(parents=True,exist_ok=True)
        args.result.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except Exception:
        print('恢复演练失败。请检查数据库、备份和文件权限；未打印配置凭据。',file=sys.stderr)
        sys.exit(1)
