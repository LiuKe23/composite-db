from flask import Blueprint, current_app, render_template, request, redirect, url_for, flash, abort
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from app.services.material_service import MaterialService, MaterialInUse
from app.services.material_validation import FIELDS, validate_material

material_bp = Blueprint('material', __name__)

def service():
    return MaterialService(current_app.db_session)

def find_material(material_id):
    material = service().get_material_by_id(material_id)
    if material is None:
        abort(404)
    return material

@material_bp.get('/')
def index():
    page = request.args.get('page', 1, type=int)
    if page is None or page < 1 or page > 1000000:
        page = 1
    filters = {name: request.args.get(name, '').strip()[:100]
               for name in ('material_type', 'grade', 'fiber_type')}
    materials, total = service().get_all_materials(page=page, **filters)
    pages = max(1, (total + 19) // 20)
    if page > pages:
        return redirect(url_for('material.index', page=pages, **filters))
    return render_template('material/list.html', materials=materials, total=total,
                           page=page, pages=pages, filters=filters)

@material_bp.route('/new', methods=['GET', 'POST'])
@material_bp.route('/<int:material_id>/edit', methods=['GET', 'POST'])
def edit(material_id=None):
    try:
        material = find_material(material_id) if material_id is not None else None
    except SQLAlchemyError:
        if request.method != 'POST':
            raise
        current_app.db_session.rollback()
        current_app.logger.error('Material lookup failed during save', exc_info=True)
        return render_template('material/form.html', fields=FIELDS, values=request.form,
                               errors={'_form': '保存失败，请检查数据库连接后重试；输入内容已保留。'},
                               editing=True), 503
    values = {name: getattr(material, name, None) for name, _, _ in FIELDS}
    errors, status = {}, 200
    if request.method == 'POST':
        values = request.form
        data, errors = validate_material(values)
        if not errors:
            try:
                if material is None:
                    service().create_material(data)
                else:
                    service().update_material(material_id, data)
                flash('材料已保存。', 'success')
                return redirect(url_for('material.index'))
            except SQLAlchemyError:
                current_app.db_session.rollback()
                current_app.logger.error('Material save failed', exc_info=True)
                errors['_form'] = '保存失败，请检查数据库连接后重试；输入内容已保留。'
                status = 503
        else:
            status = 400
    return render_template('material/form.html', fields=FIELDS, values=values,
                           errors=errors, editing=material_id is not None), status

@material_bp.get('/<int:material_id>')
def detail(material_id):
    from app.services.experiment_service import KINDS, related_query
    material = find_material(material_id)
    related = {kind: related_query(current_app.db_session, kind, material_id).order_by(model.id.desc()).all()
               for kind, (model, label) in KINDS.items()}
    return render_template('material/detail.html', material=material, fields=FIELDS, related=related, kinds=KINDS)

@material_bp.post('/<int:material_id>/delete')
def delete(material_id):
    find_material(material_id)
    if request.form.get('confirm') != 'yes':
        abort(400, description='请先确认删除这条材料记录。')
    try:
        service().delete_material(material_id)
        flash('材料已删除。', 'success')
        return redirect(url_for('material.index'))
    except (MaterialInUse, IntegrityError):
        current_app.db_session.rollback()
        flash('该材料已有制备工艺或试验工况，不能删除。', 'error')
        return redirect(url_for('material.detail', material_id=material_id))
