"""Typed validation for the final five-table dictionary."""
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from sqlalchemy import Numeric, Date, Boolean, Enum, Text

POSITIVE = {'density', 'ply_thickness', 'plate_thickness', 'specimen_thickness',
            'loading_rate', 'impactor_diameter', 'drop_weight_mass'}
SIGNED = {'tg_temperature', 'curing_temperature', 'test_temperature', 'poisson_ratio'}
PERCENT = {'fiber_volume_fraction', 'porosity_level', 'humidity', 'elongation_at_break'}
TEMPERATURES = {'tg_temperature', 'curing_temperature', 'test_temperature'}
FAILURE_MODES = {'基体开裂', '界面脱粘', '层间分层', '纤维屈曲/断裂'}

def describe(col):
    kind, choices = 'text', []
    if isinstance(col.type, Numeric): kind = 'number'
    elif isinstance(col.type, Date): kind = 'date'
    elif isinstance(col.type, Text): kind = 'textarea'
    elif isinstance(col.type, Boolean): kind, choices = 'select', [('是', '是'), ('否', '否')]
    elif isinstance(col.type, Enum): kind, choices = 'select', [(s, s) for s in col.type.enums]
    return dict(name=col.name, label=col.comment or col.name, type=kind,
                required=not col.nullable, choices=choices,
                length=getattr(col.type, 'length', None) or 5000)

def validate_columns(model, fields, form):
    data, errors = {}, {}
    for f in fields:
        name = f['name']
        raw = form.get(name, '')
        value = '' if raw is None else str(raw).strip()
        data[name] = value or None
        if not value:
            if f['required']: errors[name] = '此项必填。'
            continue
        col = model.__table__.columns[name]
        if f['type'] == 'number':
            limit = Decimal(10) ** (col.type.precision-col.type.scale) - Decimal(10) ** -col.type.scale
            try:
                number = Decimal(value)
                if not number.is_finite() or abs(number) > limit: raise InvalidOperation
                if number != number.quantize(Decimal(10) ** -col.type.scale):
                    errors[name] = f'最多保留 {col.type.scale} 位小数。'
                elif name in POSITIVE and number <= 0: errors[name] = '必须大于 0。'
                elif name not in SIGNED and number < 0: errors[name] = '不能为负数。'
                elif name in PERCENT and number > 100: errors[name] = '必须在 0～100% 之间。'
                elif name in TEMPERATURES and number < Decimal('-273.15'):
                    errors[name] = '温度不能低于 -273.15℃。'
                data[name] = number
            except InvalidOperation:
                errors[name] = f'请输入有效数字，绝对值不能超过 {limit}。'
        elif f['type'] == 'date':
            try:
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value): raise ValueError
                data[name] = date.fromisoformat(value)
            except ValueError: errors[name] = '请输入有效日期（YYYY-MM-DD）。'
        elif f['type'] == 'process':
            if not re.fullmatch(r'[1-9]\d*', value): errors[name] = '请选择有效工艺。'
            else: data[name] = int(value)
        elif f['type'] == 'select':
            if value not in dict(f['choices']): errors[name] = '请选择有效选项。'
            elif isinstance(col.type, Boolean): data[name] = value == '是'
        elif len(value) > f['length']: errors[name] = f"最多填写 {f['length']} 个字符。"
        if name == 'failure_mode' and not set(value.split('；')) <= FAILURE_MODES:
            errors[name] = '请选择标准失效模式，多项用中文分号分隔；其他说明请填备注。'
    return data, errors
