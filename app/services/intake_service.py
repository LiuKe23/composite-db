"""Review immutable report extracts before creating ordinary five-table records.

Source packages live under ATTACHMENT_ROOT and are included in joint backups.
No report-specific experimental values are part of the application code.
"""
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from flask import current_app
from sqlalchemy import select
from app.models import Material, FabricationProcess, TestCondition, MechanicalProperty
from app.services.experiment_service import validate, fields_for, inherit_temperature
from app.services.backup_service import is_link

ID = re.compile(r'[A-Za-z0-9-]{1,60}\Z')
SHA = re.compile(r'[a-f0-9]{64}\Z')
ORIGIN = re.compile(r'\[source:([a-f0-9]{64}):([A-Za-z0-9-]{1,60})\]')
ASSET = re.compile(r'[A-Za-z0-9_-]{1,80}\.(?:png|jpg|jpeg)\Z')


class IntakeProblem(ValueError):
    pass


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def intake_root():
    return Path(current_app.config['ATTACHMENT_ROOT']) / 'intake'


def validate_package(package):
    if not isinstance(package, dict) or package.get('version') != 1 or not SHA.fullmatch(package.get('source_sha256','')):
        raise IntakeProblem('资料包版本或来源摘要无效。')
    for key in ('title','source_name'):
        if not isinstance(package.get(key),str) or not 1 <= len(package[key]) <= 200:
            raise IntakeProblem('资料名称缺失或过长。')
    records=package.get('records');assets=package.get('assets')
    if not isinstance(records,list) or not 1 <= len(records) <= 500 or not isinstance(assets,dict) or len(assets)>100:
        raise IntakeProblem('资料包须有 1～500 条记录，最多 100 张图片。')
    seen=set()
    for name,asset in assets.items():
        if not ASSET.fullmatch(name) or not isinstance(asset,dict) or not SHA.fullmatch(asset.get('sha256','')):
            raise IntakeProblem('资料图片名或摘要无效。')
        if not isinstance(asset.get('label'),str) or len(asset['label'])>200:raise IntakeProblem('图片说明无效。')
    for r in records:
        if not isinstance(r,dict) or not ID.fullmatch(r.get('id','')) or r['id'] in seen:
            raise IntakeProblem('试样编号无效或重复。')
        seen.add(r['id'])
        for key in ('section','group','material_hint','notes'):
            if not isinstance(r.get(key),str) or len(r[key])>1500:raise IntakeProblem('来源说明缺失或过长。')
        if type(r.get('temperature_review')) is not bool:raise IntakeProblem('必须明确温度是否待核实。')
        for kind in ('condition','property'):
            allowed={f['name'] for f in fields_for(kind)}-{'remarks','process_id'}
            data=r.get(kind)
            if not isinstance(data,dict) or not set(data)<=allowed or any(not isinstance(v,str) or len(v)>500 for v in data.values()):
                raise IntakeProblem('候选字段无效。')
        if not isinstance(r.get('images'),list) or not set(r['images'])<=set(assets):raise IntakeProblem('图片引用不存在。')
        if not isinstance(r.get('raw'),dict) or len(r['raw'])>30 or any(not isinstance(k,str) or not isinstance(v,str) or len(k)>100 or len(v)>500 for k,v in r['raw'].items()):
            raise IntakeProblem('原始结果表格式无效。')
    return package


def load_package(key):
    if not SHA.fullmatch(key):raise IntakeProblem('资料编号无效。')
    root=intake_root();folder=root/key;file=folder/'package.json'
    try:
        if any(p.exists() and is_link(p) for p in (root,folder,file)) or file.stat().st_size>2*1024**2:
            raise IntakeProblem('资料目录或文件无效。')
        raw=file.read_bytes();package=validate_package(json.loads(raw))
        if package['source_sha256']!=key:raise IntakeProblem('来源编号不一致。')
        return package,sha(raw)
    except (OSError,ValueError,TypeError,KeyError) as error:
        if isinstance(error,IntakeProblem):raise
        raise IntakeProblem('资料包缺失或损坏。') from error


def record_from(package,identifier):
    for r in package['records']:
        if r['id']==identifier:return r
    raise IntakeProblem('没有找到该试样。')


def source_marker(key,identifier):
    return f'[source:{key}:{identifier}]'


def existing_record(db,key,identifier):
    marker=source_marker(key,identifier)
    return db.query(TestCondition).filter(TestCondition.remarks.contains(marker,autoescape=True)).first()


def source_link(remarks):
    m=ORIGIN.search(remarks or '')
    return {'key':m[1],'identifier':m[2]} if m else None


def preserve_source(old,data):
    marker=ORIGIN.search(old or '')
    if marker and marker[0] not in (data.get('remarks') or ''):
        data['remarks']=marker[0]+'\n'+(data.get('remarks') or '')


def asset_path(key,name):
    package,_=load_package(key)
    if name not in package['assets']:raise IntakeProblem('图片不存在。')
    p=intake_root()/key/name
    try:
        if is_link(p) or p.stat().st_size>10*1024**2 or sha(p.read_bytes())!=package['assets'][name]['sha256']:
            raise IntakeProblem('来源图片校验失败。')
    except OSError as error:raise IntakeProblem('来源图片缺失。') from error
    return p


def make_plan(db,key,identifier,form):
    package,revision=load_package(key);record=record_from(package,identifier)
    if existing_record(db,key,identifier):raise IntakeProblem('这条试样已导入，请查看已有工况，不要重复新增。')
    try:mid=int(form.get('material_id',''))
    except (TypeError,ValueError):raise IntakeProblem('请选择对应的已有材料。') from None
    material=db.get(Material,mid)
    if material is None:raise IntakeProblem('所选材料不存在。')
    if form.get('reviewed')!='yes':raise IntakeProblem('请核对原始表格与材料对应关系后勾选确认。')
    reason=str(form.get('review_note','')).strip()
    if len(reason)>1000:raise IntakeProblem('核实依据最多 1000 字。')
    original_temp=record['condition'].get('test_temperature','')
    if (record['temperature_review'] or str(form.get('c_test_temperature','')).strip()!=original_temp) and not reason:
        raise IntakeProblem('温度待核实或已修改，请填写核实依据，不能直接使用默认室温。')
    result={}
    for kind,prefix in (('condition','c_'),('property','p_')):
        values={f['name']:form.get(prefix+f['name'],'') for f in fields_for(kind) if f['name']!='remarks'}
        data,errors=validate(kind,values)
        if errors:
            labels={f['name']:f['label'] for f in fields_for(kind)}
            raise IntakeProblem('；'.join(f'{labels.get(k,k)}：{v}' for k,v in errors.items()))
        result[kind]=data
    process=result['condition'].get('process_id')
    if process is not None:
        obj=db.get(FabricationProcess,process)
        if obj is None or obj.material_id!=mid:raise IntakeProblem('工艺必须属于所选材料。')
    marker=source_marker(key,identifier)
    provenance=f'{marker}\n来源：{package["source_name"]}；章节：{record["section"]}；原试样：{identifier}\n原始说明：{record["notes"]}\n核实依据：{reason or "按原报告核对"}'
    result['condition']['remarks']=provenance
    result['property']['remarks']=provenance
    result['condition']['material_id']=mid
    condition=TestCondition(**result['condition'])
    inherit_temperature(condition,{},result['property'],{})
    # Reject confirmation when selected parent records or source package changed.
    parent={c.name:str(getattr(material,c.name)) for c in Material.__table__.columns}
    if process is not None:parent['process']={c.name:str(getattr(obj,c.name)) for c in FabricationProcess.__table__.columns}
    encoded=json.dumps({'data':result,'revision':revision,'parent':parent},ensure_ascii=False,sort_keys=True,default=str).encode()
    return {'record':record,'package':package,'material':material,'data':result,'fingerprint':sha(encoded)}


def import_plan(db,plan):
    try:
        c=TestCondition(**plan['data']['condition']);db.add(c);db.flush()
        r=MechanicalProperty(condition_id=c.id,**plan['data']['property']);db.add(r);db.flush()
        identity=(c.material_id,c.id,r.id)
        db.commit()
        return identity
    except Exception:
        db.rollback();raise


def register_package(package,report,assets,root):
    """CLI-only registration, does not write any business table."""
    validate_package(package)
    if report.stat().st_size>100*1024**2 or sha(report.read_bytes())!=package['source_sha256']:
        raise IntakeProblem('原报告文件与来源摘要不一致或超过 100 MB。')
    raw=json.dumps(package,ensure_ascii=False,indent=2).encode('utf-8')
    if len(raw)>2*1024**2:raise IntakeProblem('资料清单最多 2 MB。')
    root=Path(root)/'intake';root.mkdir(parents=True,exist_ok=True)
    target=root/package['source_sha256']
    if target.exists():raise IntakeProblem('该报告已有资料包，不覆盖原资料。')
    with tempfile.TemporaryDirectory(prefix='.intake-',dir=root) as work:
        stage=Path(work)/'bundle';stage.mkdir()
        (stage/'package.json').write_bytes(raw)
        shutil.copyfile(report,stage/'report.docx')
        from PIL import Image
        for name,info in package['assets'].items():
            p=assets/name
            if is_link(p) or p.stat().st_size>10*1024**2:raise IntakeProblem('资料图片超限或为链接。')
            content=p.read_bytes()
            if sha(content)!=info['sha256']:raise IntakeProblem('资料图片摘要不一致。')
            with Image.open(p) as im:
                if im.format not in ('PNG','JPEG') or im.width*im.height>20_000_000:raise IntakeProblem('资料图片格式不支持。')
                im.verify()
            (stage/name).write_bytes(content)
        # Directory name is a full SHA-256; never merge with an existing package.
        stage.rename(target)
    return target
