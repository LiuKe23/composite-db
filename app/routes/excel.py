from io import BytesIO
import secrets
import time
from threading import RLock
from flask import Blueprint, current_app, request, session, render_template, send_file, redirect, url_for, flash, abort
from sqlalchemy.exc import SQLAlchemyError
from app.services.excel_service import (MAX_BYTES, SHEETS, ImportProblem, read_rows, build_plan,
                                        import_plan, summarize, make_workbook, export_records)
from app.models import Material

excel_bp = Blueprint('excel', __name__)
# Local single-process demo: bounded, expiring memory, never expose uploads as static files.
pending = {}
import_lock = RLock()


def expire_pending():
    now = time.monotonic()
    for token in list(pending):
        if now - pending[token]['created'] > 1800:
            del pending[token]


def workbook_response(raw, filename):
    response = send_file(BytesIO(raw), as_attachment=True, download_name=filename,
                        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response.headers['Cache-Control'] = 'no-store'
    return response


@excel_bp.get('/')
def index():
    return render_template('excel/index.html')


@excel_bp.get('/template')
def template():
    return workbook_response(make_workbook(), 'composite-import-template.xlsx')


@excel_bp.get('/export')
def export():
    material_id = None
    if 'material_id' in request.args:
        material_id = request.args.get('material_id', type=int)
        if not material_id or current_app.db_session.get(Material, material_id) is None:
            abort(404)
    filters = {name: request.args.get(name, '').strip()[:100] for name in ('material_type', 'grade', 'fiber_type')}
    try:
        records = export_records(current_app.db_session, material_id, filters)
        return workbook_response(make_workbook(records), 'composite-records.xlsx')
    except ImportProblem as error:
        return render_template('excel/index.html', errors=error.errors), 400


@excel_bp.post('/preview')
def preview():
    upload = request.files.get('file')
    if not upload or not upload.filename or not upload.filename.lower().endswith('.xlsx'):
        return render_template('excel/index.html', errors=['请选择 .xlsx 文件。']), 400
    raw = upload.read(MAX_BYTES + 1)
    upload.close()
    try:
        rows = read_rows(raw)
        plan = build_plan(current_app.db_session, rows)
        summary = summarize(plan)
        sample = [dict(sheet=SHEETS[i['kind']], key=i['key'], action='复用' if i['existing'] is not None else '新增',
                       description=i['data'].get('grade') or i['data'].get('process_type')
                       or i['data'].get('test_type') or i['data'].get('failure_mode')
                       or i['data'].get('temperature_type') or '') for i in plan[:20]]
    except ImportProblem as error:
        return render_template('excel/index.html', errors=error.errors), 400
    finally:
        current_app.db_session.rollback()  # Preview is always read-only.
    with import_lock:
        expire_pending()
        old = session.pop('excel_pending', None)
        if old:
            pending.pop(old, None)
        if len(pending) >= 8:
            return render_template('excel/index.html', errors=['待导入文件过多，请稍后重试。']), 503
        token = secrets.token_urlsafe(32)
        pending[token] = dict(raw=raw, created=time.monotonic())
        session['excel_pending'] = token
    return render_template('excel/preview.html', summary=summary, sample=sample, filename=upload.filename, token=token)


@excel_bp.post('/confirm')
def confirm():
    token = request.form.get('token', '')
    if not token or token != session.get('excel_pending'):
        abort(400, description='导入预览已失效，请重新上传并校验。')
    if request.form.get('confirm') != 'yes':
        abort(400, description='请确认本次导入。')
    with import_lock:
        expire_pending()
        cached = pending.get(token)
        if not cached:
            abort(400, description='预览已过期、已完成或服务已重启，请重新上传。')
        db = current_app.db_session
        try:
            plan = build_plan(db, read_rows(cached['raw']))
            summary = summarize(plan)
            import_plan(db, plan)
        except ImportProblem as error:
            db.rollback()
            pending.pop(token, None)
            session.pop('excel_pending', None)
            return render_template('excel/index.html', errors=error.errors), 400
        except SQLAlchemyError:
            db.rollback()
            current_app.logger.error('Excel import failed', exc_info=True)
            return render_template('excel/preview.html', summary=None, token=token, filename='已校验工作簿',
                                   error='数据库写入失败，本批次已回滚。可重试确认，或重新上传。'), 503
        pending.pop(token, None)
        session.pop('excel_pending', None)
    added = sum(s['new'] for s in summary)
    reused = sum(s['reused'] for s in summary)
    flash(f'Excel 导入完成：新增 {added} 条，复用 {reused} 条已有记录。', 'success')
    return redirect(url_for('material.index'))
