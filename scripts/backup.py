"""Create, verify or restore a joint database/attachment snapshot."""
import argparse
import json
import re
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from app.config import settings
from app.services.backup_service import create_backup, verify_backup, restore_backup, BackupProblem
from app.services.maintenance import WriteLock, MaintenanceBusy


def main():
    parser = argparse.ArgumentParser(description='五表与附件联合备份；恢复只创建新数据库，不覆盖已有数据。')
    sub = parser.add_subparsers(dest='command', required=True)
    create = sub.add_parser('create')
    create.add_argument('--uploads', type=Path, default=Path(settings.ATTACHMENT_ROOT) if settings.ATTACHMENT_ROOT else ROOT/'data'/'uploads')
    create.add_argument('--output', type=Path, default=Path(settings.BACKUP_ROOT) if settings.BACKUP_ROOT else ROOT/'data'/'backups')
    verify = sub.add_parser('verify')
    verify.add_argument('archive', type=Path)
    restore = sub.add_parser('restore')
    restore.add_argument('archive', type=Path)
    restore.add_argument('--database', required=True, help='尚不存在的新 MySQL 数据库名')
    restore.add_argument('--uploads', type=Path, required=True, help='尚不存在的新附件目录')
    args = parser.parse_args()
    engines = []
    try:
        if args.command == 'verify':
            manifest, _ = verify_backup(args.archive)
        elif args.command == 'create':
            engine = create_engine(settings.database_url)
            engines.append(engine)
            with WriteLock(ROOT/'data'/'write.lock'):
                archive, manifest = create_backup(engine, args.uploads, args.output)
            print('备份文件：', archive)
        else:
            if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', args.database) or args.database.lower() == settings.DB_NAME.lower():
                raise BackupProblem('恢复目标必须是不同于当前库的新名称，只允许字母、数字和下划线。')
            if args.uploads.exists() or args.uploads.is_symlink():
                raise BackupProblem('恢复附件目录必须尚不存在。')
            verify_backup(args.archive)
            url = make_url(settings.database_url)
            admin = create_engine(url.set(database=None))
            engines.append(admin)
            # No IF NOT EXISTS: an existing database, including an empty one, is refused.
            with admin.begin() as conn:
                conn.execute(text(f'CREATE DATABASE `{args.database}` CHARACTER SET utf8mb4'))
            print('已创建独立恢复库：', args.database)
            restored = create_engine(url.set(database=args.database))
            engines.append(restored)
            manifest = restore_backup(args.archive, restored, args.uploads)
            print('已恢复到新数据库和新附件目录，当前业务配置未改变。')
            print('恢复附件目录：', args.uploads.resolve())
        print(json.dumps({'status':'ok', 'row_counts':manifest['row_counts'],
                          'files':len(manifest['files'])-1,
                          'external_references':manifest['external_references']}, ensure_ascii=False, indent=2))
        return 0
    except (BackupProblem, MaintenanceBusy) as error:
        print('操作未完成：' + str(error), file=sys.stderr)
        return 1
    except (OSError, SQLAlchemyError):
        print('操作未完成：请检查数据库连接、权限、目标是否已存在和磁盘空间。若恢复已建库，可能保留空表，请检查后改用新目标重试。当前业务库未被覆盖。', file=sys.stderr)
        return 1
    finally:
        for engine in engines: engine.dispose()


if __name__ == '__main__':
    sys.exit(main())
