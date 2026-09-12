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
    engine = create_engine(settings.database_url, connect_args={'connect_timeout': 3})
    try:
        existing = inspect(engine).get_table_names()
        with engine.connect() as conn:
            for table in existing:
                quoted = '`' + table.replace('`', '``') + '`'
                print(table, 'rows:', conn.execute(text('SELECT COUNT(*) FROM ' + quoted)).scalar())
        widen = False
        if 'materials' in existing:
            column = next(c for c in inspect(engine).get_columns('materials')
                          if c['name'] == 'fiber_volume_fraction')
            kind = column['type']
            if (getattr(kind, 'precision', None), getattr(kind, 'scale', None)) == (4, 2):
                widen = True
            elif (getattr(kind, 'precision', None), getattr(kind, 'scale', None)) != (5, 2):
                raise RuntimeError('Unexpected fiber_volume_fraction schema; inspect manually before changing.')
        missing = set(Base.metadata.tables) - set(existing)
        if existing and (widen or missing):
            backup_database(engine)
        Base.metadata.create_all(engine)
        if widen:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE materials MODIFY COLUMN fiber_volume_fraction "
                                  "DECIMAL(5,2) NULL COMMENT '纤维体积含量(%)'"))
            print('Updated materials.fiber_volume_fraction to DECIMAL(5,2).')
        print('Schema ready. Existing rows preserved.')
    finally:
        engine.dispose()


if __name__ == '__main__':
    prepare()
