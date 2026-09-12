"""Explicit, repeatable sample import; never called on application startup."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from app.config import settings
from app.models import Material

MARKER = '演示用途，非实验实测'
SAMPLES = [
    ('DEMO-CF-001', '碳纤维复合材料', 'T300', '环氧树脂', '[0/90]s', '1.55', '120', '55'),
    ('DEMO-CF-002', '碳纤维复合材料', 'T700', '环氧树脂', '[0/±45/90]s', '1.60', '150', '60'),
    ('DEMO-CF-003', '碳纤维复合材料', 'T800', '双马来酰亚胺', '[0]8', '1.62', '220', '62'),
    ('DEMO-GF-001', '玻璃纤维复合材料', 'E-glass', '环氧树脂', '[0/90]s', '1.95', '110', '50'),
    ('DEMO-GF-002', '玻璃纤维复合材料', 'S-glass', '乙烯基酯', '[±45]s', '2.00', '100', '52'),
    ('DEMO-AF-001', '芳纶纤维复合材料', 'Aramid-49', '环氧树脂', '[0/90]s', '1.35', '125', '55'),
    ('DEMO-CF-004', '碳纤维复合材料', 'T700', 'PEEK', '[0/90]s', '1.58', '143', '58'),
    ('DEMO-HY-001', '混杂纤维复合材料', 'T300/E-glass', '环氧树脂', '[C/G]s', '1.75', '120', '56'),
]


def seed(session):
    added = 0
    locked = False
    try:
        if session.bind.dialect.name == 'mysql':
            locked = session.execute(text("SELECT GET_LOCK('composite_demo_seed', 10)")).scalar() == 1
            if not locked:
                raise RuntimeError('Another sample import is running.')
        for grade, kind, fiber, resin, layup, density, tg, fraction in SAMPLES:
            if session.query(Material.id).filter_by(grade=grade).first():
                continue
            session.add(Material(grade=grade, material_type=kind, fiber_model=fiber,
                                 resin_type=resin, layup_method=layup, density=density,
                                 tg_temperature=tg, fiber_volume_fraction=fraction,
                                 supplier='演示供应商', remarks=MARKER))
            added += 1
        session.flush()
        # The caller commits while retaining this connection and its named lock.
        session.commit()
        return added
    except Exception:
        session.rollback()
        raise
    finally:
        if locked:
            session.execute(text("SELECT RELEASE_LOCK('composite_demo_seed')"))
            session.rollback()


if __name__ == '__main__':
    engine = create_engine(settings.database_url)
    # An explicitly held connection keeps GET_LOCK / RELEASE_LOCK on the same connection.
    with engine.connect() as connection, Session(bind=connection) as session:
        print('Added sample rows:', seed(session))
    engine.dispose()
