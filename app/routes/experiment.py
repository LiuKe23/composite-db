from flask import Blueprint, current_app, request, render_template, abort, redirect, url_for, flash
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from app.models import Material, TestCondition, FabricationProcess, MechanicalProperty, DamageCharacterization
from app.services.experiment_service import KINDS, fields_for, validate, related_query, save_record, delete_record, inherit_temperature

experiment_bp = Blueprint('experiment', __name__)


def context(material_id, kind):
    if kind not in KINDS:
        abort(404)
    db = current_app.db_session
    material = db.get(Material, material_id)
    if material is None:
        abort(404)
    return db, material


def lookup(db, kind, material_id, record_id):
    record = related_query(db, kind, material_id).filter(KINDS[kind][0].id == record_id).first()
    if record is None:
        abort(404)
    return record


@experiment_bp.route('/<kind>/new', methods=['GET', 'POST'])
@experiment_bp.route('/<kind>/<int:record_id>/edit', methods=['GET', 'POST'])
def edit(material_id, kind, record_id=None):
    if kind not in KINDS:
        abort(404)
    fields = fields_for(kind)
    values = request.form if request.method == 'POST' else {}
    errors, status, condition, processes = {}, 200, None, []
    material = None
    try:
        db, material = context(material_id, kind)
        record = lookup(db, kind, material_id, record_id) if record_id is not None else KINDS[kind][0]()
        if kind in ('property', 'damage'):
            condition_id = record.condition_id if record_id else request.args.get('condition_id', type=int)
            condition = db.query(TestCondition).filter_by(id=condition_id, material_id=material_id).first()
            if condition is None:
                abort(404)
            record.condition_id = condition.id
        else:
            record.material_id = material_id
        if kind == 'condition':
            processes = db.query(FabricationProcess).filter_by(material_id=material_id).order_by(FabricationProcess.id).all()
        if request.method == 'GET':
            values = {f['name']: getattr(record, f['name'], None) for f in fields}
            if kind == 'condition' and values.get('prevent_secondary_impact') is not None:
                values['prevent_secondary_impact'] = '是' if values['prevent_secondary_impact'] else '否'
            if kind == 'condition' and record_id is None and request.args.get('process_id'):
                selected = request.args.get('process_id', type=int)
                if selected not in {p.id for p in processes}:
                    abort(404)
                values['process_id'] = selected
        else:
            data, errors = validate(kind, request.form)
            if kind == 'property':
                inherit_temperature(condition, request.form, data, errors)
            if kind == 'condition' and data.get('process_id') is not None and 'process_id' not in errors:
                if data['process_id'] not in {p.id for p in processes}:
                    errors['process_id'] = '工艺必须属于当前材料。'
            if not errors:
                save_record(db, kind, record, data, condition)
                flash(f'{KINDS[kind][1]}已保存。', 'success')
                return redirect(url_for('experiment.detail', material_id=material_id, kind=kind, record_id=record.id))
            status = 400
    except SQLAlchemyError:
        current_app.db_session.rollback()
        if request.method != 'POST':
            raise
        # Avoid accessing expired ORM objects while rendering after a database failure.
        material, condition, processes = None, None, []
        errors['_form'] = '保存失败，请检查数据库后重试。输入内容已保留。'
        status = 503
        current_app.logger.error('Experiment save failed', exc_info=True)
    return render_template('experiment/form.html', material_id=material_id, material=material,
                           kind=kind, title=KINDS[kind][1], fields=fields, values=values,
                           errors=errors, editing=record_id is not None, condition=condition,
                           processes=processes), status


@experiment_bp.get('/<kind>/<int:record_id>')
def detail(material_id, kind, record_id):
    db, material = context(material_id, kind)
    record = lookup(db, kind, material_id, record_id)
    condition = db.get(TestCondition, record.condition_id) if kind in ('property', 'damage') else None
    process = db.get(FabricationProcess, record.process_id) if kind == 'condition' and record.process_id else None
    children = {}
    if kind == 'condition':
        children = {child: db.query(model).filter_by(condition_id=record.id).order_by(model.id.desc()).all()
                    for child, model in [('property', MechanicalProperty), ('damage', DamageCharacterization)]}
    if kind == 'process':
        children['condition'] = db.query(TestCondition).filter_by(
            material_id=material_id, process_id=record.id).order_by(TestCondition.id.desc()).all()
    return render_template('experiment/detail.html', material=material, material_id=material_id,
                           kind=kind, title=KINDS[kind][1], record=record, fields=fields_for(kind),
                           condition=condition, process=process, children=children, kinds=KINDS)


@experiment_bp.post('/<kind>/<int:record_id>/delete')
def delete(material_id, kind, record_id):
    db, material = context(material_id, kind)
    record = lookup(db, kind, material_id, record_id)
    if request.form.get('confirm') != 'yes':
        abort(400, description='请先确认删除记录。')
    parent_id = record.condition_id if kind in ('property', 'damage') else None
    try:
        delete_record(db, kind, record)
        flash(f'{KINDS[kind][1]}已删除。', 'success')
    except (ValueError, IntegrityError) as error:
        db.rollback()
        flash(str(error) if isinstance(error, ValueError) else '该记录存在关联数据，不能删除。', 'error')
        return redirect(url_for('experiment.detail', material_id=material_id, kind=kind, record_id=record_id))
    if parent_id:
        return redirect(url_for('experiment.detail', material_id=material_id, kind='condition', record_id=parent_id))
    return redirect(url_for('material.detail', material_id=material_id))
