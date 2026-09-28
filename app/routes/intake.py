from pathlib import Path
from flask import Blueprint, current_app, render_template, request, redirect, url_for, flash, abort, send_file
from itsdangerous import URLSafeTimedSerializer, BadSignature
from sqlalchemy.exc import SQLAlchemyError
from app.models import Material, FabricationProcess, TestCondition
from app.services import intake_service as service
from app.services.experiment_service import fields_for

intake_bp=Blueprint('intake',__name__)


def signer():
    return URLSafeTimedSerializer(current_app.secret_key,salt='report-intake-v1')


def load(key,identifier=None):
    try:
        package,_=service.load_package(key)
        return package,service.record_from(package,identifier) if identifier else None
    except service.IntakeProblem as error:abort(404,description=str(error))


@intake_bp.get('/')
def index():
    packages=[];problems=0
    root=service.intake_root()
    for folder in sorted(root.iterdir()) if root.exists() else []:
        if not service.SHA.fullmatch(folder.name):continue
        try:
            package,_=service.load_package(folder.name);packages.append(package)
        except service.IntakeProblem:problems+=1
    return render_template('intake/index.html',packages=packages,problems=problems)


@intake_bp.get('/<key>')
def detail(key):
    package,_=load(key)
    rows=current_app.db_session.query(TestCondition).filter(TestCondition.remarks.contains('[source:'+key+':',autoescape=True)).all()
    imported={service.source_link(r.remarks)['identifier']:r for r in rows if service.source_link(r.remarks)}
    return render_template('intake/detail.html',package=package,imported=imported)


def context(key,identifier,values=None,error=None):
    package,record=load(key,identifier)
    if values is None:
        values={prefix+k:v for kind,prefix in [('condition','c_'),('property','p_')] for k,v in record[kind].items()}
    db=current_app.db_session
    return dict(package=package,record=record,values=values,error=error,
                materials=db.query(Material).order_by(Material.id).all(),
                processes=db.query(FabricationProcess).order_by(FabricationProcess.material_id).all(),
                groups=[('condition','c_','试验工况',fields_for('condition')),('property','p_','力学性能',fields_for('property'))],
                existing=service.existing_record(db,key,identifier))


@intake_bp.get('/<key>/<identifier>/review')
def review(key,identifier):
    return render_template('intake/review.html',**context(key,identifier))


@intake_bp.post('/<key>/<identifier>/preview')
def preview(key,identifier):
    values={k:v for k,v in request.form.items() if k!='csrf_token'}
    try:
        plan=service.make_plan(current_app.db_session,key,identifier,values)
        token=signer().dumps({'key':key,'identifier':identifier,'values':values,'fingerprint':plan['fingerprint']})
        return render_template('intake/preview.html',plan=plan,token=token,values=values,key=key,identifier=identifier,
                               groups=[('condition','试验工况',fields_for('condition')),('property','力学性能',fields_for('property',True))])
    except service.IntakeProblem as error:
        return render_template('intake/review.html',**context(key,identifier,values,str(error))),400


@intake_bp.post('/<key>/<identifier>/confirm')
def confirm(key,identifier):
    if request.form.get('confirm')!='yes':abort(400,description='请确认预览内容后再导入。')
    try:
        payload=signer().loads(request.form.get('preview_token',''),max_age=1800)
        if payload['key']!=key or payload['identifier']!=identifier:raise BadSignature('mismatch')
    except (BadSignature,KeyError,TypeError):abort(400,description='预览已失效，请重新核对并预览。')
    try:
        plan=service.make_plan(current_app.db_session,key,identifier,payload['values'])
        if plan['fingerprint']!=payload['fingerprint']:
            raise service.IntakeProblem('资料或所选材料、工艺已变化，请重新预览。')
        mid,cid,rid=service.import_plan(current_app.db_session,plan)
    except service.IntakeProblem as error:abort(409,description=str(error))
    except SQLAlchemyError:
        current_app.db_session.rollback()
        current_app.logger.exception('Report intake failed')
        return render_template('error.html',title='导入未完成',message='数据库保存失败，工况和性能已回滚。可返回预览页重试。'),503
    flash(f'试样已导入：工况 C{cid}、性能 R{rid}。原报告、图片及核实依据可通过来源入口查看。','success')
    return redirect(url_for('experiment.detail',material_id=mid,kind='condition',record_id=cid))


@intake_bp.get('/<key>/images/<name>')
def image(key,name):
    try:path=service.asset_path(key,name)
    except service.IntakeProblem as error:abort(404,description=str(error))
    response=send_file(path)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Cache-Control']='no-store'
    return response


@intake_bp.get('/<key>/report')
def report(key):
    package,_=load(key);path=service.intake_root()/key/'report.docx'
    try:
        if service.is_link(path) or path.stat().st_size>100*1024**2 or service.sha(path.read_bytes())!=key:
            abort(404,description='原报告校验失败。')
    except OSError:abort(404,description='原报告缺失。')
    response=send_file(path,as_attachment=True,download_name=package['source_name'])
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    return response
