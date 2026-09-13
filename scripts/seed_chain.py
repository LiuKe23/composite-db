"""Add one clearly marked example chain without changing existing records."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.config import settings
from app.models import Material, FabricationProcess, TestCondition, MechanicalProperty, DamageCharacterization

MARKER = '完整链路演示用途，非实验实测'


def seed_chain(db):
    try:
        material = db.query(Material).filter_by(grade='DEMO-CHAIN-001').first()
        if material is not None:
            # Never silently reuse a user-created material or repair edited sample data.
            print('DEMO-CHAIN-001 already exists; no records changed.')
            return False
        material = Material(grade='DEMO-CHAIN-001', material_type='碳纤维复合材料', fiber_type='碳纤维',
                            matrix_system='环氧树脂', layup_scheme='[0/90]s', density='1.60', remarks=MARKER)
        db.add(material)
        db.flush()
        process = FabricationProcess(material_id=material.id, process_type='热压罐',
                                     curing_temperature=180, curing_time=120, curing_pressure='0.6', remarks=MARKER)
        db.add(process)
        db.flush()
        for index, (temperature, category, strength) in enumerate([(25, '常温', 1200), (80, '高温', 1050), (-40, '低温', 1250)], 1):
            condition = TestCondition(material_id=material.id, process_id=process.id, test_type='拉伸',
                                      test_temperature=temperature, temperature_type=category, test_batch=f'DEMO-CHAIN-{index}',
                                      holding_duration=30, humidity=50, specimen_thickness=2, remarks=MARKER)
            db.add(condition)
            db.flush()
            db.add(MechanicalProperty(condition_id=condition.id, temperature_type=category,
                                      test_temperature=temperature, tensile_strength=strength,
                                      tensile_modulus=130, poisson_ratio='0.300', remarks=MARKER))
            if index == 1:
                db.add(DamageCharacterization(condition_id=condition.id, failure_mode='纤维屈曲/断裂；层间分层',
                                              failure_location='试样中部', ultrasonic_cscan_projected_area='12.50', remarks=MARKER))
        db.commit()
        print('Created chain: 1 material, 1 process, 3 conditions, 3 properties, 1 damage record.')
        return True
    except Exception:
        db.rollback()
        raise


if __name__ == '__main__':
    engine = create_engine(settings.database_url)
    with Session(engine) as session:
        seed_chain(session)
    engine.dispose()
