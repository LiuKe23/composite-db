"""Portable XLSX import/export for the application (no desktop runtime required)."""
from io import BytesIO
import re
from types import SimpleNamespace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zipfile import ZipFile, BadZipFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from sqlalchemy import Numeric, Date
from app.models import Material
from app.services.material_validation import FIELDS, validate_material
from app.services.experiment_service import KINDS, fields_for, validate, related_query, inherit_temperature
from app.services import attachment_service as files

MAX_ROWS = 5000
MAX_BYTES = 10 * 1024 * 1024
SHEETS = {'material': '材料', 'process': '制备工艺', 'condition': '试验工况',
          'property': '力学性能', 'damage': '损伤记录'}
KEYS = {'material': '材料编号', 'process': '工艺编号', 'condition': '工况编号',
        'property': '性能编号', 'damage': '损伤编号'}
PREFIXES = {'material': 'M', 'process': 'P', 'condition': 'C', 'property': 'R', 'damage': 'D'}
VERSION = 'composite-db-xlsx-v2'
TIME_COLUMNS = [('created_at', '创建时间'), ('updated_at', '更新时间')]


class ImportProblem(ValueError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__('工作簿校验失败')


def model_for(kind):
    return Material if kind == 'material' else KINDS[kind][0]


def business_fields(kind):
    if kind == 'material':
        return [(name, label) for name, label, _ in FIELDS]
    excluded = {'process_id'} | ({'test_temperature'} if kind == 'property' else set())
    return [(f['name'], f['label']) for f in fields_for(kind, include_inherited=True) if f['name'] not in excluded]


def columns(kind):
    result = [('_key', KEYS[kind])]
    if kind in ('process', 'condition'):
        result.append(('_material', '材料编号'))
    if kind == 'condition':
        result.append(('_process', '工艺编号'))
    if kind in ('property', 'damage'):
        result.append(('_condition', '工况编号'))
    result.append(('_existing', '已有材料ID' if kind == 'material' else '已有记录ID'))
    result += business_fields(kind)
    if kind == 'property':
        index = next(i for i, (name, _) in enumerate(result) if name == 'shear_strength')
        result.insert(index, ('test_temperature', '试验温度（℃，扩展）'))
    return result + TIME_COLUMNS


def text_value(value):
    if value is None:
        return ''
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_rows(raw):
    if len(raw) > MAX_BYTES:
        raise ImportProblem(['文件超过 10 MB。'])
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 1000 or sum(e.file_size for e in entries) > 80 * 1024 * 1024:
                raise ImportProblem(['工作簿解压后过大。'])
            if any('vbaProject' in e.filename or 'externalLinks/' in e.filename for e in entries):
                raise ImportProblem(['不支持宏或外部链接，请另存为普通 .xlsx。'])
        workbook = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    except ImportProblem:
        raise
    except Exception:
        raise ImportProblem(['无法读取文件，请上传未加密的标准 .xlsx 工作簿。'])
    errors, result, count = [], {}, 0
    try:
        if '说明' not in workbook.sheetnames or workbook['说明']['A1'].value != VERSION:
            raise ImportProblem(['模板版本不匹配。请下载标准模板，或使用本系统导出的工作簿。'])
        for title in workbook.sheetnames:
            if title not in {'说明', *SHEETS.values()}:
                errors.append(f'不支持工作表“{title}”，请移除额外工作表。')
        for kind, title in SHEETS.items():
            if title not in workbook.sheetnames:
                errors.append(f'缺少“{title}”工作表。没有数据时请保留表头。')
                continue
            sheet = workbook[title]
            expected = [label for _, label in columns(kind)]
            if sheet.max_row > MAX_ROWS + 1 or sheet.max_column > len(expected):
                raise ImportProblem([f'{title}：超过行数或列数限制。'])
            header = [text_value(c.value) for c in next(sheet.iter_rows(min_row=1, max_row=1, max_col=len(expected)))]
            if header != expected:
                errors.append(f'{title}：表头与标准模板不一致，请勿重命名或调整列顺序。')
                continue
            records = []
            for row_number, cells in enumerate(sheet.iter_rows(min_row=2, max_col=len(expected)), 2):
                if all(cell.value is None for cell in cells):
                    continue
                count += 1
                if count > MAX_ROWS:
                    raise ImportProblem([f'单次最多导入 {MAX_ROWS} 行数据（五张表合计）。'])
                if any(cell.data_type in ('f', 'e') for cell in cells):
                    errors.append(f'{title} 第 {row_number} 行：不接受公式或 Excel 错误值，请粘贴为数值。')
                    continue
                if any(isinstance(cell.value, bool) for cell in cells):
                    errors.append(f'{title} 第 {row_number} 行：不接受布尔值。')
                    continue
                if any(cell.value is not None and '%' in (cell.number_format or '') for cell in cells):
                    errors.append(f'{title} 第 {row_number} 行：请取消百分比格式并填写0～100数值，例如50。')
                    continue
                records.append((row_number, {name: text_value(cell.value)
                                            for (name, _), cell in zip(columns(kind), cells)}))
            result[kind] = records
        if errors:
            raise ImportProblem(errors[:100])
        if count == 0:
            raise ImportProblem(['工作簿没有数据，请在模板第二行开始填写。'])
        return result
    except ImportProblem:
        raise
    except Exception:
        raise ImportProblem(['工作簿内容无法解析，请用 Excel 另存为普通 .xlsx 后重试。'])
    finally:
        workbook.close()


def build_plan(db, rows):
    """Validate all rows and current database values before any write."""
    plan, maps, errors = [], {kind: {} for kind in SHEETS}, []
    seen_ids, grades = set(), set()
    for kind, title in SHEETS.items():
        labels = dict(business_fields(kind))
        for row_number, row in rows[kind]:
            location = f'{title} 第 {row_number} 行'
            key = row['_key']
            if not re.fullmatch(PREFIXES[kind] + r'[1-9]\d*', key):
                errors.append(f'{location}：编号必须使用本表字母前缀和正整数，例如 M1、P1、C1、R1、D1。')
                continue
            if key in maps[kind]:
                errors.append(f'{location}：编号 {key} 重复。')
                continue
            data, invalid = validate_material(row) if kind == 'material' else validate(kind, row)
            for field, message in invalid.items():
                errors.append(f'{location} · {labels.get(field, "数据")}：{message}')
            parents = {}
            for field, parent_kind, required in (
                    ('_material', 'material', kind in ('process', 'condition')),
                    ('_process', 'process', False),
                    ('_condition', 'condition', kind in ('property', 'damage'))):
                if field not in row:
                    continue
                reference = row[field]
                if reference:
                    if reference not in maps[parent_kind]:
                        errors.append(f'{location}：关联编号 {reference} 不存在或父行无效。')
                    else:
                        parents[parent_kind] = maps[parent_kind][reference]
                elif required:
                    errors.append(f'{location}：{KEYS[parent_kind]}必填。')
            if kind == 'condition' and 'process' in parents and 'material' in parents:
                if parents['process']['parents'].get('material') is not parents['material']:
                    errors.append(f'{location}：工艺与工况必须属于同一材料。')
            if kind == 'property' and 'condition' in parents:
                temperature_errors = {}
                inherit_temperature(SimpleNamespace(**parents['condition']['data']), row, data, temperature_errors)
                errors.extend(f'{location}：{message}' for message in temperature_errors.values())
            existing = None
            if row['_existing']:
                try:
                    identifier = int(row['_existing'])
                    if identifier <= 0:
                        raise ValueError
                    if (kind, identifier) in seen_ids:
                        errors.append(f'{location}：已有记录 ID 重复引用。')
                    seen_ids.add((kind, identifier))
                    existing = db.get(model_for(kind), identifier)
                    if existing is None:
                        errors.append(f'{location}：已有 ID {identifier} 不存在。')
                except ValueError:
                    errors.append(f'{location}：已有 ID 必须为正整数。')
            if kind == 'damage':
                for field in files.FIELDS:
                    if not files.reference_allowed(data.get(field), existing, field):
                        errors.append(f'{location}：上传附件引用只能随原有记录原样复用；新记录请导入后重新上传文件。')
            if kind == 'material':
                grade = data.get('grade')
                normalized_grade = grade.casefold() if grade else grade
                if normalized_grade in grades:
                    errors.append(f'{location}：文件中的材料牌号重复。')
                grades.add(normalized_grade)
                if existing is None and grade and db.query(Material.id).filter_by(grade=grade).first():
                    errors.append(f'{location}：牌号已存在。请先导出该材料，用原行和已有材料ID复用。')
            if existing is not None and not invalid:
                changed = [labels.get(name, name) for name, value in data.items()
                           if name != 'process_id' and getattr(existing, name) != value]
                for parent_kind, field in [('material', 'material_id'), ('process', 'process_id'), ('condition', 'condition_id')]:
                    if not hasattr(existing, field):
                        continue
                    parent = parents.get(parent_kind)
                    expected = parent['existing'].id if parent and parent['existing'] is not None else None
                    if (parent and parent['existing'] is None) or getattr(existing, field) != expected:
                        changed.append('所属' + SHEETS[parent_kind])
                if changed:
                    errors.append(f'{location}：已有记录内容冲突（{", ".join(changed)}），请在页面修改或重新导出。')
            item = dict(kind=kind, key=key, row=row_number, data=data, parents=parents, existing=existing)
            maps[kind][key] = item
            plan.append(item)
    if errors:
        raise ImportProblem(errors[:100])
    return plan


def import_plan(db, plan):
    try:
        for item in plan:
            if item['existing'] is not None:
                item['record'] = item['existing']
                continue
            data = dict(item['data'])
            for parent_kind, field in [('material', 'material_id'), ('process', 'process_id'), ('condition', 'condition_id')]:
                if parent_kind in item['parents']:
                    data[field] = item['parents'][parent_kind]['record'].id
            record = model_for(item['kind'])(**data)
            db.add(record)
            db.flush()
            item['record'] = record
        db.commit()
    except Exception:
        db.rollback()
        raise


def summarize(plan):
    return [dict(title=title, new=sum(i['kind'] == kind and i['existing'] is None for i in plan),
                 reused=sum(i['kind'] == kind and i['existing'] is not None for i in plan))
            for kind, title in SHEETS.items()]


def make_workbook(records=None):
    workbook = Workbook()
    info = workbook.active
    info.title = '说明'
    instructions = [
        [VERSION, '复合材料数据库 · 导入与导出'],
        ['填写规则', '请保留五张数据表及第一行表头，从第二行填写。空白表可保留。'],
        ['编号关联', '本表编号在该表唯一；材料编号、工艺编号、工况编号引用对应表的编号。'],
        ['新增记录', '已有ID留空。材料牌号不可与系统已有材料重复。'],
        ['必填字段', '每行本表编号必填。材料：类别、牌号；工艺：类型；工况：材料编号、试验类型、温度、温度类型；性能：工况编号和至少一项数值；损伤：工况编号、失效模式。'],
        ['编号示例', '材料表M1；工艺表P1引用M1；工况表C1引用M1和P1；性能表R1、损伤表D1引用C1。'],
        ['复用已有记录', '先从系统导出，保留已有ID及原数据；新增子记录时新增一行并清空该行已有ID。'],
        ['不覆盖数据', '已有ID只能原样复用，内容不一致会报错。导入前预览，确认时再次校验。'],
        ['迁移到新数据库', '若要将导出文件导入另一数据库，请清空所有已有ID列；保留本表编号和关联编号。'],
        ['温度', '性能温度继承工况；填写时须与工况一致。温度类型只填常温、高温、低温；性能温度和类型继承工况，填写时须一致。'],
        ['数值与单位', '按表头单位填写；百分比填 0～100 的数值，例如湿度 50，不填 0.5 或 50%。'],
        ['日期', '试验日期可用 Excel 日期或 YYYY-MM-DD；创建/更新时间仅供导出参考，导入时忽略。'],
        ['文件限制', '只接受 .xlsx，无公式、宏和外部链接；最多10 MB，五张表合计5000行。'],
        ['选项与文件', '是否防二次冲击填是、否或留空；文件列只保存引用，不自动上传文件。'],
        ['失效模式', '基体开裂；界面脱粘；层间分层；纤维屈曲/断裂。多项用中文分号分隔。'],
        ['来源', '导出值来自本地数据库；演示数据按记录备注标注，不代表实验实测。'],
    ]
    for row in instructions:
        info.append(row)
    info.column_dimensions['A'].width = 28
    info.column_dimensions['B'].width = 100
    for row in info:
        for cell in row:
            cell.alignment = Alignment(vertical='top', wrap_text=True)
        info.row_dimensions[row[0].row].height = 34
    records = records or {}
    for kind, title in SHEETS.items():
        sheet = workbook.create_sheet(title)
        cols = columns(kind)
        sheet.append([label for name, label in cols])
        for record in records.get(kind, []):
            row = []
            for name, _ in cols:
                if name == '_key':
                    value = PREFIXES[kind] + str(record.id)
                elif name == '_existing':
                    value = record.id
                elif name == '_material':
                    value = 'M' + str(record.material_id)
                elif name == '_process':
                    value = 'P' + str(record.process_id) if record.process_id else None
                elif name == '_condition':
                    value = 'C' + str(record.condition_id)
                else:
                    value = getattr(record, name)
                if isinstance(value, bool): value = '是' if value else '否'
                row.append(float(value) if isinstance(value, Decimal) else value)
            sheet.append(row)
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = 's'  # Keep leading '=' literal; never generate spreadsheet formulas.
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
        for index, (name, label) in enumerate(cols, 1):
            sheet.column_dimensions[get_column_letter(index)].width = 24 if len(label) < 15 else 32
            if name in ('remarks', 'site_image', 'inspection_report'):
                sheet.column_dimensions[get_column_letter(index)].width = 48
            col = model_for(kind).__table__.columns.get(name)
            for row_number in range(2, sheet.max_row + 1):
                cell = sheet.cell(row_number, index)
                cell.alignment = Alignment(vertical='top', wrap_text=True)
                if col is not None and isinstance(col.type, Numeric):
                    cell.number_format = '0.' + '0' * col.type.scale
                elif isinstance(cell.value, datetime):
                    cell.number_format = 'yyyy-mm-dd hh:mm:ss'
                elif isinstance(cell.value, date):
                    cell.number_format = 'yyyy-mm-dd'
        sheet.row_dimensions[1].height = 42
    for sheet in workbook:
        for cell in sheet[1]:
            cell.fill = PatternFill('solid', fgColor='126477')
            cell.font = Font(name='Microsoft YaHei', bold=True, color='FFFFFF')
            cell.alignment = Alignment(vertical='center', wrap_text=True)
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def export_records(db, material_id=None, filters=None):
    query = db.query(Material)
    if material_id is not None:
        query = query.filter(Material.id == material_id)
    for name, value in (filters or {}).items():
        if name in ('material_type', 'grade', 'fiber_type') and value:
            query = query.filter(getattr(Material, name).contains(value, autoescape=True))
    materials = query.order_by(Material.id).limit(MAX_ROWS + 1).all()
    ids = [m.id for m in materials]
    from app.models import TestCondition
    records = {'material': materials}
    total = len(materials)
    for kind in ('process', 'condition', 'property', 'damage'):
        model = model_for(kind)
        query = db.query(model)
        if kind in ('process', 'condition'):
            query = query.filter(model.material_id.in_(ids))
        else:
            query = query.join(TestCondition, model.condition_id == TestCondition.id).filter(TestCondition.material_id.in_(ids))
        records[kind] = query.order_by(model.id).limit(MAX_ROWS + 1).all()
        total += len(records[kind])
    if total > MAX_ROWS:
        raise ImportProblem(['导出超过5000行，请缩小材料筛选范围。'])
    return records
