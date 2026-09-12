from decimal import Decimal, InvalidOperation

FIELDS = [
    ('material_type', '材料类别', 50), ('grade', '牌号', 100),
    ('fiber_model', '纤维型号', 100), ('resin_type', '基体树脂', 100),
    ('layup_method', '铺层方式', 100), ('density', '密度 (g/cm³)', None),
    ('tg_temperature', '玻璃化转变温度 (°C)', None),
    ('fiber_volume_fraction', '纤维体积含量 (%)', None),
    ('supplier', '供应商', 100), ('remarks', '备注', 5000),
]

def validate_material(form):
    data, errors = {}, {}
    for name, label, length in FIELDS:
        value = form.get(name, '').strip()
        data[name] = value or None
        if name in ('material_type', 'grade') and not value:
            errors[name] = f'请填写{label}。'
        if length and len(value) > length:
            errors[name] = f'最多填写 {length} 个字符。'
        if length is None and value:
            try:
                number = Decimal(value)
                if not number.is_finite() or abs(number) > Decimal('999.99'):
                    raise InvalidOperation
                if number != number.quantize(Decimal('0.01')):
                    errors[name] = '最多保留两位小数。'
                elif name == 'density' and number <= 0:
                    errors[name] = '密度必须大于 0。'
                elif name == 'fiber_volume_fraction' and not 0 <= number <= 100:
                    errors[name] = '纤维体积含量必须在 0～100% 之间。'
                data[name] = number
            except InvalidOperation:
                errors[name] = '请输入有效数字，范围为 -999.99～999.99。'
    return data, errors
