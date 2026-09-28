"""Material-scoped experimental records and field validation."""
from datetime import date
from decimal import Decimal, InvalidOperation
from sqlalchemy import Numeric, Date
from app.models import FabricationProcess, TestCondition, MechanicalProperty, DamageCharacterization

KINDS = {
    'process': (FabricationProcess, '制备工艺'),
    'condition': (TestCondition, '试验工况'),
    'property': (MechanicalProperty, '力学性能'),
    'damage': (DamageCharacterization, '损伤记录'),
}
from app.services.field_validation import describe, validate_columns

TEMPERATURE_TYPES = [(s, s) for s in ('常温', '高温', '低温')]

def fields_for(kind, include_inherited=False):
    excluded = {'id', 'material_id', 'condition_id', 'created_at', 'updated_at'}
    if kind == 'property' and not include_inherited:
        excluded.update({'test_temperature', 'temperature_type'})
    fields = []
    for col in KINDS[kind][0].__table__.columns:
        if col.name in excluded: continue
        f = describe(col)
        if col.name == 'process_id': f.update(type='process', label='工艺编号', required=False)
        fields.append(f)
    return fields

def validate(kind, form):
    return validate_data(kind, form)

def validate_data(kind, form):
    fields = fields_for(kind)
    data, errors = validate_columns(KINDS[kind][0], fields, form)
    if kind == 'property':
        if not any(data.get(f['name']) is not None for f in fields if f['type'] == 'number'):
            errors['_form'] = '请至少填写一项力学性能数值。'
    return data, errors

def inherit_temperature(condition, form, data, errors):
    for name in ('test_temperature', 'temperature_type'):
        expected = getattr(condition, name)
        supplied = form.get(name)
        if supplied is not None and str(supplied).strip():
            try:
                actual = Decimal(str(supplied)) if name == 'test_temperature' else str(supplied).strip()
                if actual != expected: errors[name] = '性能温度与温度类型必须和工况一致。'
            except InvalidOperation:
                errors[name] = '请输入有效的工况温度。'
        data[name] = expected


def related_query(db, kind, material_id):
    model = KINDS[kind][0]
    query = db.query(model)
    if kind in ('process', 'condition'):
        return query.filter(model.material_id == material_id)
    return query.join(TestCondition, model.condition_id == TestCondition.id).filter(
        TestCondition.material_id == material_id)


def save_record(db, kind, record, data, condition=None):
    try:
        from app.services.intake_service import preserve_source
        preserve_source(record.remarks, data)
        for field in fields_for(kind):
            setattr(record, field['name'], data.get(field['name']))
        if kind == 'property':
            record.test_temperature = condition.test_temperature
            record.temperature_type = condition.temperature_type
        db.add(record)
        if kind == 'condition' and record.id is not None:
            db.query(MechanicalProperty).filter_by(condition_id=record.id).update(
                {'test_temperature': record.test_temperature, 'temperature_type': record.temperature_type}, synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
        raise


def delete_record(db, kind, record):
    from app.services import attachment_service as files
    owned_files = {f:getattr(record,f) for f in files.FIELDS} if kind=='damage' else {}
    identifier = record.id
    try:
        if kind == 'process' and db.query(TestCondition.id).filter_by(process_id=record.id).first():
            raise ValueError('该工艺已被试验工况引用，不能删除。')
        if kind == 'condition':
            if (db.query(MechanicalProperty.id).filter_by(condition_id=record.id).first()
                    or db.query(DamageCharacterization.id).filter_by(condition_id=record.id).first()):
                raise ValueError('该工况已有性能或损伤记录，请先处理关联记录。')
        db.delete(record)
        db.commit()
    except Exception:
        db.rollback()
        raise
    for field, value in owned_files.items():
        files.cleanup(value,identifier,field)
