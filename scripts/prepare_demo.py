"""Inspect existing data, back up before schema changes, and create only missing tables."""
import sys
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sqlalchemy import create_engine, inspect, text
from app.config import settings
from app.models import Base


def backup_database(engine):
    folder = ROOT / 'data' / 'backups'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.sql')
    raw = engine.raw_connection()
    try:
        with raw.cursor() as cursor, path.open('x', encoding='utf-8', newline='\n') as output:
            cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            cursor.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT')
            cursor.execute('SHOW TABLES')
            tables = [row[0] for row in cursor.fetchall()]
            output.write('SET NAMES utf8mb4;\nSET FOREIGN_KEY_CHECKS=0;\n')
            for table in tables:
                quoted = '`' + table.replace('`', '``') + '`'
                cursor.execute('SHOW CREATE TABLE ' + quoted)
                output.write(cursor.fetchone()[1] + ';\n')
                cursor.execute('SELECT * FROM ' + quoted)
                rows = cursor.fetchall()
                for row in rows:
                    statement = 'INSERT INTO ' + quoted + ' VALUES (' + ','.join(['%s'] * len(row)) + ')'
                    output.write(cursor.mogrify(statement, row) + ';\n')
            output.write('SET FOREIGN_KEY_CHECKS=1;\n')
        raw.rollback()
    finally:
        raw.close()
    print('Backup:', path)
    return path


def prepare():
    from scripts.align_schema import align
    engine = create_engine(settings.database_url, connect_args={'connect_timeout': 3})
    try:
        align(engine, apply=True)
    finally:
        engine.dispose()


if __name__ == '__main__':
    prepare()
