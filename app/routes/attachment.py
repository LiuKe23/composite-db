from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, url_for
from io import BytesIO
from pypdf import PdfReader
import pypdfium2 as pdfium
from sqlalchemy.exc import SQLAlchemyError
from app.routes.experiment import context, lookup
from app.services.experiment_service import related_query
from app.models import DamageCharacterization
from app.services import attachment_service as files

attachment_bp = Blueprint('attachment', __name__)

def record_for(material_id, record_id, field, lock=False):
    if field not in files.FIELDS: abort(404)
    db, material = context(material_id, 'damage')
    if lock:
        record = related_query(db, 'damage', material_id).filter(DamageCharacterization.id==record_id).with_for_update().populate_existing().first()
        if record is None: abort(404)
    else: record=lookup(db,'damage',material_id,record_id)
    return db, material, record

def detail_url(material_id,record_id):
    return url_for('experiment.detail',material_id=material_id,kind='damage',record_id=record_id)+'#attachments'

def check_expected(record,field):
    if request.form.get('expected') != (getattr(record,field) or ''):
        abort(409,description='附件已发生变化，请刷新损伤详情后重试。')

@attachment_bp.post('/<field>/upload')
def upload(material_id,record_id,field):
    record_for(material_id,record_id,field)
    staged=None
    try:
        raw,name,extension=files.validate_upload(request.files.get('file'),field)
        db,_,record=record_for(material_id,record_id,field,lock=True)
        check_expected(record,field)
        previous=getattr(record,field)
        if previous and request.form.get('confirm')!='yes':
            abort(400,description='请勾选确认替换附件。')
        staged=files.stage(raw,name,extension,record_id,field)
        setattr(record,field,staged)
        db.commit()
    except files.AttachmentProblem as error:
        current_app.db_session.rollback()
        abort(400,description=str(error))
    except (SQLAlchemyError,OSError):
        current_app.db_session.rollback()
        if staged: files.cleanup(staged,record_id,field)
        current_app.logger.error('Attachment upload failed',exc_info=True)
        return render_template('error.html',title='附件未保存',message='保存失败，原附件保持不变。请检查数据库和存储后重新选择文件上传。'),503
    if not files.cleanup(previous,record_id,field):
        flash('附件已保存；原文件清理失败，请检查服务日志。','error')
    else: flash('附件已上传。','success')
    return redirect(detail_url(material_id,record_id))

@attachment_bp.post('/<field>/delete')
def delete(material_id,record_id,field):
    db,_,record=record_for(material_id,record_id,field,lock=True)
    check_expected(record,field)
    if request.form.get('confirm')!='yes': abort(400,description='请先确认删除附件。')
    previous=getattr(record,field)
    setattr(record,field,None)
    try: db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    if not files.cleanup(previous,record_id,field):
        flash('附件引用已移除；文件清理失败，请检查服务日志。','error')
    else: flash('附件已移除。','success')
    return redirect(detail_url(material_id,record_id))

@attachment_bp.get('/<field>/file')
def content(material_id,record_id,field):
    _,_,record=record_for(material_id,record_id,field)
    info=files.info(record,field)
    if not info['available']: abort(404)
    path=files.resolve(info['reference'],record_id,field)
    inline=request.args.get('inline')=='1' and field!='test_curve_file'
    mime={'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.pdf':'application/pdf',
          '.csv':'text/csv','.txt':'text/plain'}[path.suffix]
    response=send_file(path,mimetype=mime,as_attachment=not inline,download_name=info['name'],conditional=True)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Content-Security-Policy']="sandbox; default-src 'none'"
    response.headers['Cache-Control']='private, no-store'
    return response

@attachment_bp.get('/<field>/preview')
def preview(material_id,record_id,field):
    _,material,record=record_for(material_id,record_id,field)
    info=files.info(record,field)
    if not info['available']: abort(404)
    rows,total=[],0
    page,page_count=1,0
    if field=='inspection_report':
        try:
            page=int(request.args.get('page','1'))
            path=files.resolve(info['reference'],record_id,field)
            with path.open('rb') as source: page_count=len(PdfReader(source).pages)
        except (ValueError,OSError): abort(400,description='报告页码无效或文件无法读取。')
        if not 1<=page<=page_count: abort(404)
    if field=='test_curve_file':
        path=files.resolve(info['reference'],record_id,field)
        try:
            with path.open('rb') as source: raw=source.read(files.MAX_BYTES+1)
            if len(raw)>files.MAX_BYTES: raise files.AttachmentProblem('文件超过预览限制。')
            all_rows=files.curve_rows(raw,path.suffix)
            total=len(all_rows); rows=all_rows[:100]
        except (OSError,files.AttachmentProblem):
            abort(400,description='曲线文件无法预览，请重新上传有效的 CSV/TXT 文件。')
    return render_template('attachment/preview.html',material=material,record=record,attachment=info,
                           material_id=material_id,rows=rows,total=total,page=page,page_count=page_count)

@attachment_bp.get('/<field>/page/<int:page_number>')
def pdf_page(material_id,record_id,field,page_number):
    if field!='inspection_report': abort(404)
    _,_,record=record_for(material_id,record_id,field)
    info=files.info(record,field)
    if not info['available']: abort(404)
    path=files.resolve(info['reference'],record_id,field)
    output=BytesIO()
    try:
        document=pdfium.PdfDocument(str(path))
        try:
            if not 1<=page_number<=len(document): abort(404)
            page=document[page_number-1]
            try:
                width,height=page.get_size()
                scale=min(1.5,1600/max(width,height))
                bitmap=page.render(scale=scale)
                try:
                    image=bitmap.to_pil()
                    try: image.save(output,format='PNG')
                    finally: image.close()
                finally: bitmap.close()
            finally: page.close()
        finally: document.close()
    except (pdfium.PdfiumError,OSError,ValueError,ZeroDivisionError):
        abort(400,description='该 PDF 页面无法预览，请下载原报告查看。')
    output.seek(0)
    response=send_file(output,mimetype='image/png')
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Cache-Control']='private, no-store'
    return response
