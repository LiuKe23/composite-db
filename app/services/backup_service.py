"""Versioned five-table JSON snapshots plus attachment bytes, never executable SQL.

Call create_backup while holding the application's WriteLock. MySQL table read
locks additionally exclude database writers while the file snapshot is copied.
Restore only accepts an empty database and a new attachment directory.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from uuid import uuid4
from types import SimpleNamespace
from zipfile import ZipFile, ZIP_DEFLATED, BadZipFile
from sqlalchemy import Boolean, Date, DateTime, Enum, Integer, Numeric, String, inspect, select, text
from app.models import Base
from app.services.attachment_service import FIELDS, REF
from app.services.field_validation import describe, validate_columns

MAX_TOTAL = 2 * 1024**3
MAX_JSON = 128 * 1024**2
MAX_FILES = 100000
NAME = re.compile(r'backup-\d{8}T\d{6}Z-[a-f0-9]{12}\.zip\Z')
TABLES = list(Base.metadata.sorted_tables)


class BackupProblem(ValueError):
    pass


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def is_link(path):
    # Python 3.10 on Windows has no Path.is_junction(). Reject all reparse
    # points so a junction cannot silently include files outside uploads.
    return path.is_symlink() or bool(getattr(path.lstat(), 'st_file_attributes', 0) & 0x400)


def attachment_files(root):
    if not root.exists(): return
    for directory, folders, files in os.walk(root, followlinks=False):
        for name in folders + files:
            if is_link(Path(directory) / name):
                raise BackupProblem('附件目录包含链接，备份已取消。')
        for name in sorted(files):
            yield Path(directory) / name


def encode(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError('Unsupported snapshot value')


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, default=encode, allow_nan=False,
                      sort_keys=True, separators=(',', ':')).encode('utf-8')


def schema():
    return {t.name: [{'name': c.name, 'type': str(c.type), 'nullable': c.nullable,
                     'foreign_keys': sorted(f.target_fullname for f in c.foreign_keys)}
                    for c in t.columns] for t in TABLES}


def safe_name(name):
    p = PurePosixPath(name)
    return (isinstance(name, str) and not p.is_absolute() and '\\' not in name
            and ':' not in name and all(x not in ('', '.', '..') for x in name.split('/'))
            and not any(ord(c) < 32 for c in name))


def decode_rows(data):
    if not isinstance(data, dict) or set(data) != {t.name for t in TABLES}:
        raise BackupProblem('备份数据表集合与当前五表不一致。')
    result = {}
    for table in TABLES:
        records = data[table.name]
        if not isinstance(records, list):
            raise BackupProblem('备份记录格式错误。')
        result[table.name] = []
        ids = set()
        for record in records:
            if not isinstance(record, dict) or set(record) != set(table.c.keys()):
                raise BackupProblem('备份字段与当前版本不一致。')
            converted = {}
            for col in table.columns:
                v = record[col.name]
                try:
                    if v is None:
                        if not col.nullable: raise ValueError()
                    elif isinstance(col.type, Boolean):
                        if type(v) is not bool: raise ValueError()
                    elif isinstance(col.type, Integer):
                        if type(v) is not int: raise ValueError()
                    elif isinstance(col.type, Numeric):
                        if not isinstance(v, str): raise ValueError()
                        v = Decimal(v)
                        if not v.is_finite(): raise ValueError()
                        if v != v.quantize(Decimal(1).scaleb(-col.type.scale)): raise ValueError()
                        if abs(v) >= Decimal(10) ** (col.type.precision-col.type.scale): raise ValueError()
                    elif isinstance(col.type, DateTime):
                        v = datetime.fromisoformat(v)
                        if v.tzinfo: raise ValueError()
                    elif isinstance(col.type, Date):
                        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', v): raise ValueError()
                        v = date.fromisoformat(v)
                    elif isinstance(col.type, String):
                        if not isinstance(v, str): raise ValueError()
                        if col.type.length and len(v) > col.type.length: raise ValueError()
                        if isinstance(col.type, Enum) and v not in col.type.enums: raise ValueError()
                    converted[col.name] = v
                except (ValueError, TypeError, InvalidOperation):
                    raise BackupProblem(f'{table.name}.{col.name} 的值不符合字段类型。') from None
            identity = converted['id']
            if identity <= 0 or identity in ids:
                raise BackupProblem('备份存在重复或非法编号。')
            fields = [describe(c) for c in table.columns
                      if c.name not in {'id', 'created_at', 'updated_at'} and not c.foreign_keys]
            form = {c.name: ('是' if converted[c.name] else '否')
                    if isinstance(c.type, Boolean) and converted[c.name] is not None
                    else converted[c.name] for c in table.columns}
            _, errors = validate_columns(SimpleNamespace(__table__=table), fields, form)
            if errors:
                field_name = next(iter(errors))
                label = table.c[field_name].comment or field_name
                raise BackupProblem(f'{table.name} 编号 {identity}：{label} {errors[field_name]}')
            ids.add(identity)
            result[table.name].append(converted)
    indexed = {name: {r['id']: r for r in rows} for name, rows in result.items()}
    for table in TABLES:
        for r in result[table.name]:
            for col in table.columns:
                for fk in col.foreign_keys:
                    if r[col.name] is not None and r[col.name] not in indexed[fk.column.table.name]:
                        raise BackupProblem('备份存在断开的外键引用。')
    for r in result['test_conditions']:
        if r['process_id'] is not None and indexed['fabrication_processes'][r['process_id']]['material_id'] != r['material_id']:
            raise BackupProblem('工况引用的工艺与材料不一致。')
    for r in result['mechanical_properties']:
        c = indexed['test_conditions'][r['condition_id']]
        if any(r[key] != c[key] for key in ('test_temperature', 'temperature_type')):
            raise BackupProblem('性能与工况温度不一致。')
    return result


def verify_backup(path):
    """Read-only, bounded integrity check; return manifest and decoded records."""
    try:
        with ZipFile(path) as z:
            entries = z.infolist()
            names = [i.filename for i in entries]
            if len(entries) > MAX_FILES or len({n.casefold() for n in names}) != len(names):
                raise BackupProblem('备份文件数量过多或存在重复路径。')
            if sum(i.file_size for i in entries) > MAX_TOTAL:
                raise BackupProblem('备份解压大小超过 2 GB 上限。')
            for i in entries:
                windows_unsafe = any(part.endswith((' ', '.')) or re.match(r'(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', part) for part in i.filename.split('/'))
                if not safe_name(i.filename) or windows_unsafe or i.is_dir() or stat.S_ISLNK(i.external_attr >> 16) or i.flag_bits & 1:
                    raise BackupProblem('备份包含不安全的路径、链接或加密文件。')
            for required in ('manifest.json', 'database.json'):
                if required not in names or z.getinfo(required).file_size > MAX_JSON:
                    raise BackupProblem('缺少备份清单或数据文件，或文件超过大小限制。')
            manifest = json.loads(z.read('manifest.json'))
            if manifest.get('format') != 'composite-db-backup-v1' or manifest.get('schema') != schema():
                raise BackupProblem('备份格式或字段版本与当前软件不一致。')
            files = manifest.get('files')
            if not isinstance(files, dict) or set(files) != set(names) - {'manifest.json'}:
                raise BackupProblem('清单与实际文件集合不一致。')
            for name, info in files.items():
                if name != 'database.json' and not name.startswith('uploads/'):
                    raise BackupProblem('备份包含未声明用途的文件。')
                if info['size'] != z.getinfo(name).file_size:
                    raise BackupProblem('文件大小校验失败。')
                sha = hashlib.sha256()
                with z.open(name) as stream:
                    while chunk := stream.read(1024**2): sha.update(chunk)
                if sha.hexdigest() != info['sha256']:
                    raise BackupProblem('文件摘要校验失败，备份可能已损坏。')
            rows = decode_rows(json.loads(z.read('database.json')))
            if manifest.get('row_counts') != {k: len(v) for k, v in rows.items()}:
                raise BackupProblem('备份行数与清单不一致。')
            external = 0
            for record in rows['damage_characterization']:
                for field in FIELDS:
                    ref = record[field]
                    if not ref: continue
                    if not ref.startswith('attachments/'):
                        external += 1
                        continue
                    m = REF.fullmatch(ref)
                    if not m or int(m[1]) != record['id'] or m[2] != field:
                        raise BackupProblem('附件引用与损伤记录不匹配。')
                    name = 'uploads/' + ref
                    meta = str(PurePosixPath(name).with_name('metadata.json'))
                    if name not in files or meta not in files or files[meta]['size'] > 65536:
                        raise BackupProblem('记录引用的附件或元数据缺失。')
                    details = json.loads(z.read(meta))
                    if details.get('sha256') != files[name]['sha256'] or details.get('size') != files[name]['size']:
                        raise BackupProblem('附件内容与原始元数据摘要不一致。')
            if manifest.get('external_references') != external:
                raise BackupProblem('外部引用数量与清单不一致。')
            return manifest, rows
    except BackupProblem:
        raise
    except (BadZipFile, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError, EOFError) as error:
        raise BackupProblem('备份无法读取或结构不完整。') from error


def create_backup(engine, attachment_root, backup_root):
    root = Path(attachment_root).absolute()
    target = Path(backup_root).resolve()
    if (root.exists() and is_link(root)) or root.is_symlink() or target.is_relative_to(root.resolve()):
        raise BackupProblem('备份目录不能位于附件目录内，附件根目录不能是链接。')
    target.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime('backup-%Y%m%dT%H%M%SZ-') + uuid4().hex[:12] + '.zip'
    final = target / name
    temporary = target / (name + '.partial')
    manifest = {'format': 'composite-db-backup-v1', 'created_at': datetime.now(timezone.utc).isoformat(),
                'schema': schema(), 'files': {}, 'row_counts': {}, 'external_references': 0}
    total = 0
    try:
        with engine.connect() as conn:
            inspector = inspect(conn)
            for table in TABLES:
                if {c['name'] for c in inspector.get_columns(table.name)} != set(table.c.keys()):
                    raise BackupProblem('现有数据库字段与软件版本不一致，无法创建可恢复备份。')
            mysql = conn.dialect.name == 'mysql'
            try:
                if mysql:
                    conn.execute(text('LOCK TABLES ' + ', '.join(f'`{t.name}` READ' for t in TABLES)))
                elif conn.dialect.name == 'sqlite':
                    conn.exec_driver_sql('BEGIN IMMEDIATE')
                else:
                    raise BackupProblem('当前只支持 MySQL 和测试用 SQLite。')
                data = {t.name: [dict(row) for row in conn.execute(select(t).order_by(t.c.id)).mappings()] for t in TABLES}
                raw = json_bytes(data)
                if len(raw) > MAX_JSON: raise BackupProblem('结构化数据超过 128 MB 备份上限。')
                manifest['row_counts'] = {k: len(v) for k, v in data.items()}
                manifest['external_references'] = sum(bool(r[f] and not r[f].startswith('attachments/')) for r in data['damage_characterization'] for f in FIELDS)
                with ZipFile(temporary, 'x', compression=ZIP_DEFLATED) as z:
                    z.writestr('database.json', raw)
                    manifest['files']['database.json'] = {'size': len(raw), 'sha256': digest(raw)}
                    total += len(raw)
                    for source in attachment_files(root):
                        if not source.is_file(): raise BackupProblem('附件目录存在非普通文件。')
                        arc = 'uploads/' + source.relative_to(root).as_posix()
                        if not safe_name(arc): raise BackupProblem('附件文件名不安全。')
                        before = source.stat()
                        total += before.st_size
                        if total > MAX_TOTAL or len(manifest['files']) + 2 > MAX_FILES:
                            raise BackupProblem('备份超过 2 GB 或文件数量上限。')
                        sha = hashlib.sha256()
                        written = 0
                        with source.open('rb') as src, z.open(arc, 'w') as dest:
                            while chunk := src.read(1024**2):
                                written += len(chunk)
                                if written > before.st_size:
                                    raise BackupProblem('备份期间附件增长，请停止外部写入后重试。')
                                sha.update(chunk)
                                dest.write(chunk)
                        after = source.stat()
                        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                            raise BackupProblem('备份期间附件发生变更，请停止外部写入后重试。')
                        manifest['files'][arc] = {'size': before.st_size, 'sha256': sha.hexdigest()}
                    z.writestr('manifest.json', json_bytes(manifest))
            finally:
                if mysql: conn.execute(text('UNLOCK TABLES'))
        verify_backup(temporary)
        with temporary.open('r+b') as stream: os.fsync(stream.fileno())
        temporary.replace(final)
        return final, manifest
    finally:
        temporary.unlink(missing_ok=True)


def restore_backup(path, engine, attachment_target):
    """Restore into an empty database/new directory; never clear existing data.

    Database DDL is not transactional on MySQL. On failure a new database may
    contain empty tables; the caller must not reuse it without inspection.
    """
    target = Path(attachment_target).absolute()
    if target.exists() or target.is_symlink():
        raise BackupProblem('恢复附件目录必须是尚不存在的新目录。')
    if inspect(engine).get_table_names():
        raise BackupProblem('恢复数据库必须为空，禁止覆盖已有表。')
    # Freeze the supplied archive so validation and extraction use identical bytes.
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.composite-restore-', dir=target.parent) as work:
        snapshot = Path(work) / 'snapshot.zip'
        if Path(path).stat().st_size > MAX_TOTAL: raise BackupProblem('备份文件超过大小上限。')
        shutil.copyfile(path, snapshot)
        manifest, rows = verify_backup(snapshot)
        staging = Path(work) / 'uploads'
        staging.mkdir()
        with ZipFile(snapshot) as z:
            for name in manifest['files']:
                if name.startswith('uploads/'):
                    dest = staging / name.removeprefix('uploads/')
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(name) as src, dest.open('xb') as out: shutil.copyfileobj(src, out)
        Base.metadata.create_all(engine, checkfirst=False)
        installed = False
        try:
            with engine.begin() as conn:
                for table in TABLES:
                    if rows[table.name]: conn.execute(table.insert(), rows[table.name])
                # mkdir is exclusive; never replace a directory created by another process.
                target.mkdir()
                installed = True
                for item in staging.iterdir(): shutil.move(str(item), str(target / item.name))
        except Exception:
            if installed:
                # This exact directory was exclusively created above for this restore.
                shutil.rmtree(target)
            raise
        return manifest
