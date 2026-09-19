"""Record-owned attachments outside the static tree; no filesystem paths from clients."""
import csv
import hashlib
import json
import re
import warnings
from datetime import datetime, timezone
from io import BytesIO, StringIO
from pathlib import Path
from uuid import uuid4
from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from flask import current_app

MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 20_000_000
FIELDS = {
    'test_curve_file': {'label':'试验曲线文件', 'accept':'.csv,.txt', 'extensions':{'.csv','.txt'}},
    'inspection_report': {'label':'检测报告', 'accept':'.pdf', 'extensions':{'.pdf'}},
    'site_image': {'label':'现场图片', 'accept':'.png,.jpg,.jpeg', 'extensions':{'.png','.jpg','.jpeg'}},
}
REF = re.compile(r'attachments/([1-9]\d*)/(test_curve_file|inspection_report|site_image)/([a-f0-9]{32})/content\.(csv|txt|pdf|png|jpg|jpeg)\Z')

class AttachmentProblem(ValueError):
    pass

def managed(value):
    return bool(value and value.startswith('attachments/'))

def reference_allowed(value, record, field):
    """XLSX/text forms may retain an owned reference, never assign one."""
    if not managed(value): return True
    match = REF.fullmatch(value)
    return bool(match and record is not None and int(match[1]) == record.id
                and match[2] == field and getattr(record, field) == value)

def resolve(value, record_id, field):
    match = REF.fullmatch(value or '')
    if not match or int(match[1]) != record_id or match[2] != field:
        return None
    root = Path(current_app.config['ATTACHMENT_ROOT']).resolve()
    path = (root / value).resolve()
    if not path.is_relative_to(root): return None
    # Refuse symlinked components even if they happen to point inside the root.
    candidate = root
    for part in Path(value).parts:
        candidate /= part
        if candidate.is_symlink(): return None
    return path

def curve_rows(raw, extension):
    try: decoded = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        try: decoded = raw.decode('gb18030')
        except UnicodeDecodeError: raise AttachmentProblem('曲线文件须采用 UTF-8 或 GB18030 文本编码。')
    if any(ord(c) < 32 and c not in '\r\n\t' for c in decoded):
        raise AttachmentProblem('曲线文件包含二进制或控制字符。')
    delimiter = ',' if extension == '.csv' else '\t'
    first_line = decoded.splitlines()[0] if decoded.splitlines() else ''
    if extension == '.csv' and ';' in first_line and ',' not in first_line: delimiter = ';'
    rows = []
    try:
        for row in csv.reader(StringIO(decoded), delimiter=delimiter, strict=True):
            if not any(c.strip() for c in row): continue
            if len(row)>50 or any(len(c)>2000 for c in row):
                raise AttachmentProblem('曲线文件每行最多50列，每个单元格最多2000字符。')
            rows.append(row)
            if len(rows)>100000: raise AttachmentProblem('曲线文件最多100000行。')
    except csv.Error: raise AttachmentProblem('曲线文本格式不正确。')
    if not rows: raise AttachmentProblem('曲线文件没有有效内容。')
    return rows

def validate_upload(upload, field):
    if not upload or not upload.filename: raise AttachmentProblem('请先选择附件。')
    name = upload.filename.replace('\\','/').rsplit('/',1)[-1]
    if not name or len(name)>180 or any(ord(c)<32 for c in name):
        raise AttachmentProblem('文件名不合法或超过180字符。')
    extension = Path(name).suffix.lower()
    if extension not in FIELDS[field]['extensions']:
        raise AttachmentProblem('文件格式不支持，请使用 '+FIELDS[field]['accept']+'。')
    raw = upload.stream.read(MAX_BYTES+1)
    if not raw: raise AttachmentProblem('不能上传空文件。')
    if len(raw)>MAX_BYTES: raise AttachmentProblem('附件最多10 MB。')
    if field == 'site_image':
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(BytesIO(raw)) as image:
                    expected = 'PNG' if extension=='.png' else 'JPEG'
                    if image.format != expected or image.width*image.height>MAX_PIXELS:
                        raise AttachmentProblem('图片格式与扩展名不符，或超过2000万像素。')
                    image.verify()
                with Image.open(BytesIO(raw)) as image: image.load()
        except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
            if isinstance(error, AttachmentProblem): raise
            raise AttachmentProblem('图片已损坏或无法识别，请重新导出 PNG/JPEG。')
    elif field == 'inspection_report':
        if not re.match(rb'%PDF-1\.[0-9]|%PDF-2\.0', raw) or b'%%EOF' not in raw[-2048:]:
            raise AttachmentProblem('报告不是有效的 PDF 文件，请重新导出 PDF。')
        try:
            document=PdfReader(BytesIO(raw),strict=True)
            if document.is_encrypted or not 1 <= len(document.pages) <= 1000:
                raise AttachmentProblem('PDF 须为未加密文件，且包含1～1000页。')
        except AttachmentProblem: raise
        except Exception: raise AttachmentProblem('PDF 结构无法读取，请重新导出报告。')
    else: curve_rows(raw, extension)
    return raw, name, extension

def stage(raw, name, extension, record_id, field):
    value = f'attachments/{record_id}/{field}/{uuid4().hex}/content{extension}'
    path = resolve(value, record_id, field)
    if path is None: raise AttachmentProblem('附件存储位置不可用。')
    path.parent.mkdir(parents=True,exist_ok=False)
    try:
        with path.open('xb') as file: file.write(raw)
        metadata = {'name':name,'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),
                    'uploaded_at':datetime.now(timezone.utc).isoformat()}
        with path.with_name('metadata.json').open('x',encoding='utf-8') as file:
            json.dump(metadata,file,ensure_ascii=False)
    except Exception:
        cleanup(value,record_id,field)
        raise
    return value

def cleanup(value, record_id, field):
    path=resolve(value,record_id,field)
    if path is None: return True
    try:
        path.unlink(missing_ok=True)
        path.with_name('metadata.json').unlink(missing_ok=True)
        if path.parent.exists(): path.parent.rmdir()
        return True
    except OSError:
        current_app.logger.warning('Attachment cleanup failed for damage %s / %s',record_id,field,exc_info=True)
        return False

def info(record, field):
    value=getattr(record,field)
    path=resolve(value,record.id,field)
    result=dict(field=field,**FIELDS[field],reference=value or '',available=False,name='',size=0)
    if not value: result['state']='empty'
    elif path is None: result['state']='reference'
    elif not path.is_file(): result['state']='missing'
    else:
        result.update(state='ready',available=True,name=path.name,size=path.stat().st_size)
        try:
            metadata_path=path.with_name('metadata.json')
            if metadata_path.is_symlink(): return result
            metadata=json.loads(metadata_path.read_text(encoding='utf-8'))
            result['name']=str(metadata['name'])[:180]
        except (OSError,ValueError,KeyError): pass
    return result
