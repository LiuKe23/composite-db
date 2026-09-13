"""One-time, backed-up MySQL DDL alignment; no runtime field aliases.

Run while the application is stopped. Preflight and SQL plan are read-only unless
--apply is provided. MySQL DDL commits independently; the backup is mandatory.
"""
import argparse
import json
import sys
from pathlib import Path
from datetime import datetime
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, inspect, text, Numeric, Boolean, Enum
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateColumn
from app.config import settings
from app.models import Base
from scripts.prepare_demo import backup_database

# Only this DDL migration knows the previous physical schema.
RENAMES = {
    'materials': {'fiber_model':'fiber_type', 'resin_type':'matrix_system', 'layup_method':'layup_scheme'},
    'test_conditions': {'holding_time':'holding_duration', 'temperature_rate':'temperature_change_rate'},
    'mechanical_properties': {'impact_energy':'specific_impact_energy'},
    'damage_characterization': {'cscan_damage_area':'ultrasonic_cscan_projected_area',
                                'microscopy_image_path':'site_image', 'test_report_path':'inspection_report'},
}
CATEGORIES = {'room':'常温', 'high':'高温', 'low':'低温', '常温':'常温', '高温':'高温', '低温':'低温'}

def column_sql(col):
    # text() performs the driver escaping; avoid percent escaping twice.
    return str(CreateColumn(col).compile(dialect=mysql.dialect(paramstyle='named')))

def same_type(actual, expected, engine):
    if isinstance(expected, Enum): return getattr(actual, 'enums', None) == expected.enums
    if isinstance(expected, Boolean): return isinstance(actual, mysql.TINYINT) and actual.display_width == 1
    if isinstance(expected, Numeric):
        return isinstance(actual, Numeric) and (actual.precision, actual.scale) == (expected.precision, expected.scale)
    return str(actual.compile(dialect=engine.dialect)) == str(expected.compile(dialect=engine.dialect))

def plan_alignment(engine):
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    plans, conditions, categories = [], {}, {}
    with engine.connect() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing: continue
            names = {c['name'] for c in inspector.get_columns(table.name)}
            unknown = names - set(table.columns.keys()) - set(RENAMES.get(table.name, {}))
            allowed = {'cai_residual_strength'} if table.name == 'damage_characterization' else set()
            if unknown - allowed: raise RuntimeError(f'{table.name}: unexpected columns; inspect before migration.')
            for source, target in RENAMES.get(table.name, {}).items():
                if source in names and target in names: raise RuntimeError(f'{table.name}: ambiguous field state.')
            if table.name == 'damage_characterization' and 'cai_residual_strength' in names:
                if conn.execute(text('SELECT COUNT(*) FROM damage_characterization WHERE cai_residual_strength IS NOT NULL')).scalar():
                    raise RuntimeError('CAI values need an explicit performance-record allocation before migration.')
            inverse = {target: source for source, target in RENAMES.get(table.name, {}).items()}
            for col in table.columns:
                if col.name in {'id', 'created_at', 'updated_at'} or col.nullable: continue
                if col.name == 'temperature_type': continue
                source = col.name if col.name in names else inverse.get(col.name)
                if source in names:
                    if conn.execute(text(f'SELECT COUNT(*) FROM `{table.name}` WHERE `{source}` IS NULL')).scalar():
                        raise RuntimeError(f'{table.name}.{col.name}: required values are missing.')
        if 'test_conditions' in existing:
            names = {c['name'] for c in inspector.get_columns('test_conditions')}
            cols = 'id, temperature_type' if 'temperature_type' in names else 'id'
            for row in conn.execute(text('SELECT '+cols+' FROM test_conditions')).mappings():
                conditions[row['id']] = CATEGORIES.get(row.get('temperature_type'))
        if 'mechanical_properties' in existing:
            for row in conn.execute(text('SELECT condition_id, temperature_type FROM mechanical_properties')).mappings():
                value = CATEGORIES.get(row['temperature_type'])
                if not value: raise RuntimeError('A performance record has no valid temperature category.')
                categories.setdefault(row['condition_id'], set()).add(value)
        for cid, category in conditions.items():
            values = categories.get(cid, set())
            if category:
                if values and values != {category}: raise RuntimeError('Temperature categories conflict within a condition.')
            elif len(values) == 1:
                conditions[cid] = next(iter(values))
            else: raise RuntimeError(f'Condition #{cid}: temperature category must be explicitly specified; no threshold is inferred.')
    for table in Base.metadata.sorted_tables:
        if table.name not in existing: continue
        columns = {c['name']:c for c in inspector.get_columns(table.name)}
        inverse = {target:source for source,target in RENAMES.get(table.name, {}).items()}
        for col in table.columns:
            if col.name in {'id', 'created_at', 'updated_at'}: continue
            target = column_sql(col)
            source = inverse.get(col.name)
            if source in columns:
                plans.append(f'ALTER TABLE `{table.name}` CHANGE COLUMN `{source}` {target}')
            elif col.name not in columns:
                if col.name == 'temperature_type':
                    plans.append(f'ALTER TABLE `{table.name}` ADD COLUMN temperature_type VARCHAR(20) NULL')
                else: plans.append(f'ALTER TABLE `{table.name}` ADD COLUMN {target}')
            else:
                current = columns[col.name]
                same = same_type(current['type'], col.type, engine) and current['nullable'] == col.nullable and (current.get('comment') or None) == col.comment
                if not same and col.name != 'temperature_type':
                    plans.append(f'ALTER TABLE `{table.name}` MODIFY COLUMN {target}')
        if table.name == 'damage_characterization' and 'cai_residual_strength' in columns:
            plans.append('ALTER TABLE damage_characterization DROP COLUMN cai_residual_strength')
    return plans, conditions

def align(engine, apply=False):
    plans, conditions = plan_alignment(engine)
    # Compute the final enum definitions after values have been normalized.
    enums = []
    inspector = inspect(engine)
    for name in ('test_conditions', 'mechanical_properties'):
        if name not in inspector.get_table_names(): continue
        col = Base.metadata.tables[name].c.temperature_type
        current = next((c for c in inspector.get_columns(name) if c['name']=='temperature_type'), None)
        if current is None or not same_type(current['type'], col.type, engine) or current['nullable'] or current.get('comment') != col.comment:
            enums.append(f'ALTER TABLE `{name}` MODIFY COLUMN '+column_sql(col))
    if not plans and not enums and set(Base.metadata.tables) <= set(inspector.get_table_names()):
        print('Schema already aligned; no changes.')
        return
    print('DDL statements:', len(plans)+len(enums))
    print('Final tables:', ', '.join(Base.metadata.tables))
    if not apply:
        print('Preflight passed. Use --apply with the application stopped.')
        return
    backup = backup_database(engine)
    plan_file = backup.with_suffix('.plan.json')
    plan_file.write_text(json.dumps({'ddl':plans+enums,'conditions':conditions},ensure_ascii=False,indent=2),encoding='utf-8')
    Base.metadata.create_all(engine)
    for sql in plans:
        with engine.begin() as conn: conn.execute(text(sql))
    with engine.begin() as conn:
        for cid, category in conditions.items():
            conn.execute(text('UPDATE test_conditions SET temperature_type=:category WHERE id=:cid'), {'cid':cid,'category':category})
        conn.execute(text('UPDATE mechanical_properties p JOIN test_conditions c ON p.condition_id=c.id SET p.temperature_type=c.temperature_type, p.test_temperature=c.test_temperature'))
        # Normalize only the known, explicitly marked example description.
        conn.execute(text('UPDATE damage_characterization SET failure_mode=:mode WHERE failure_mode=:sample AND remarks LIKE :marker'),
                     {'mode':'纤维屈曲/断裂；层间分层','sample':'纤维断裂伴局部分层','marker':'%演示用途，非实验实测%'})
    for sql in enums:
        with engine.begin() as conn: conn.execute(text(sql))
    verify = inspect(engine)
    for table in Base.metadata.sorted_tables:
        actual = {c['name'] for c in verify.get_columns(table.name)}
        if actual != set(table.columns.keys()): raise RuntimeError(f'{table.name}: final column verification failed.')
    print('Schema aligned. Existing IDs and parent relationships retained. Backup:', backup)

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    engine=create_engine(settings.database_url)
    try: align(engine,args.apply)
    finally: engine.dispose()
