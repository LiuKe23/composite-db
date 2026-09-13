"""Read-only comparisons of raw experimental measurements."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from xml.etree.ElementTree import Element, SubElement, tostring
from math import floor, ceil, log10
from sqlalchemy import Numeric
from app.models import Material, TestCondition, MechanicalProperty

METRICS = {c.name: (c.info['label'] + ('（扩展）' if c.info.get('extended') else ''), c.info['unit'])
           for c in MechanicalProperty.__table__.columns
           if isinstance(c.type, Numeric) and c.name != 'test_temperature'}
COLORS = ['#126477', '#b65328', '#6951a0', '#287343', '#a82c60', '#657025']
MAX_POINTS = 2000


def parse_filters(args, available, default_ids):
    errors = []
    metric = args.get('metric', 'tensile_strength')
    if metric not in METRICS:
        errors.append('请选择有效的性能指标。')
        metric = 'tensile_strength'
    ids = []
    for raw in args.getlist('material_id'):
        try:
            value = int(raw)
            if value not in {m.id for m in available}:
                raise ValueError
            if value not in ids:
                ids.append(value)
        except ValueError:
            errors.append('所选材料不存在，请重新选择。')
    if not args.getlist('material_id'):
        ids = default_ids
    if len(ids) > 6:
        errors.append('一次最多对比6种材料。')
    values = {'metric': metric, 'material_ids': ids, 'connect': args.get('connect') == '1',
              'test_type': args.get('test_type', '').strip()[:50],
              'test_standard': args.get('test_standard', '').strip()[:100],
              'temperature_type': args.get('temperature_type', '')}
    if values['temperature_type'] not in ('', '常温', '高温', '低温'):
        errors.append('请选择有效的温度类型。')
    for name, label in [('min_temp', '最低温度'), ('max_temp', '最高温度')]:
        raw = args.get(name, '').strip()
        values[name] = raw
        values[name + '_number'] = None
        if raw:
            try:
                number = Decimal(raw)
                if not number.is_finite() or number < Decimal('-273.15') or number > Decimal('99999.99'):
                    raise InvalidOperation
                values[name + '_number'] = number
            except InvalidOperation:
                errors.append(f'{label}应在 -273.15～99999.99℃ 范围。')
    low, high = values['min_temp_number'], values['max_temp_number']
    if low is not None and high is not None and low > high:
        errors.append('最低温度不能高于最高温度。')
    return values, errors


def measurements(db, filters):
    query = db.query(Material, TestCondition, MechanicalProperty).join(
        TestCondition, TestCondition.material_id == Material.id).join(
        MechanicalProperty, MechanicalProperty.condition_id == TestCondition.id).filter(
        Material.id.in_(filters['material_ids']))
    for name in ('test_type', 'test_standard'):
        if filters[name]:
            query = query.filter(getattr(TestCondition, name) == filters[name])
    if filters['temperature_type']:
        query = query.filter(TestCondition.temperature_type == filters['temperature_type'])
    if filters['min_temp_number'] is not None:
        query = query.filter(TestCondition.test_temperature >= filters['min_temp_number'])
    if filters['max_temp_number'] is not None:
        query = query.filter(TestCondition.test_temperature <= filters['max_temp_number'])
    records = query.order_by(Material.id, TestCondition.test_temperature, MechanicalProperty.id).limit(MAX_POINTS + 1).all()
    if len(records) > MAX_POINTS:
        return [], 0, ['记录超过2000条，请缩小筛选范围；本次未截断绘图。']
    points, missing = [], 0
    for material, condition, prop in records:
        value = getattr(prop, filters['metric'])
        if value is None or condition.test_temperature is None:
            missing += 1
            continue
        points.append(dict(material_id=material.id, grade=material.grade or '未填写牌号',
                           condition_id=condition.id, property_id=prop.id,
                           temperature=float(condition.test_temperature), value=float(value),
                           display_value=str(value), process_id=condition.process_id,
                           test_type=condition.test_type or '', test_standard=condition.test_standard or '',
                           batch=condition.test_batch or '', remarks=prop.remarks or '',
                           group=(material.id, condition.process_id, condition.test_type, condition.test_standard)))
    return points, missing, []


def chart_svg(points, metric, connect, color_map):
    if not points:
        return ''
    label, unit = METRICS[metric]
    root = Element('svg', {'xmlns': 'http://www.w3.org/2000/svg', 'viewBox': '0 0 960 480',
                           'role': 'img', 'aria-labelledby': 'chart-title chart-desc'})
    SubElement(root, 'title', {'id': 'chart-title'}).text = f'温度与{label}（{unit}）'
    SubElement(root, 'desc', {'id': 'chart-desc'}).text = '每个点代表一条原始性能记录；可点击进入详情。下方表格提供相同数据。'
    SubElement(root, 'rect', {'width': '960', 'height': '480', 'fill': '#ffffff'})
    xs = [p['temperature'] for p in points]
    ys = [p['value'] for p in points]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    xpad = (xmax - xmin) * .08 if xmax != xmin else max(abs(xmin) * .08, 1)
    ypad = (ymax - ymin) * .12 if ymax != ymin else max(abs(ymin) * .08, 1)
    xmin, xmax, ymin, ymax = xmin-xpad, xmax+xpad, ymin-ypad, ymax+ypad
    def scale(low, high):
        raw = (high-low)/5
        power = 10 ** floor(log10(raw))
        fraction = raw/power
        step = next(n for n in (1, 2, 5, 10) if n >= fraction) * power
        lower, upper = floor(low/step)*step, ceil(high/step)*step
        return lower, upper, step
    xmin, xmax, xstep = scale(xmin, xmax)
    ymin, ymax, ystep = scale(ymin, ymax)
    def xy(p):
        return 104 + (p['temperature']-xmin)/(xmax-xmin)*820, 402-(p['value']-ymin)/(ymax-ymin)*324
    def text(x, y, value, **attrs):
        SubElement(root, 'text', {'x':str(x), 'y':str(y), 'font-size':'16', 'fill':'#40566b',
                                  'font-family':'Microsoft YaHei, sans-serif', **attrs}).text = value
    text(32, 30, f'{label} ({unit})')
    for i in range(round((xmax-xmin)/xstep)+1):
        value = xmin + i*xstep
        x = 104 + (value-xmin)/(xmax-xmin)*820
        text(x, 427, format(value, '.6g'), **{'text-anchor':'middle'})
    for i in range(round((ymax-ymin)/ystep)+1):
        value = ymin + i*ystep
        y = 402 - (value-ymin)/(ymax-ymin)*324
        SubElement(root, 'line', {'x1':'104','x2':'924','y1':str(y),'y2':str(y),'stroke':'#e0e8ee'})
        text(94, y+4, format(value, '.6g'), **{'text-anchor':'end'})
    text(514, 466, '试验温度 (℃)', **{'text-anchor':'middle'})
    SubElement(root, 'path', {'d':'M104 78 V402 H924','fill':'none','stroke':'#708496'})
    if connect:
        groups = defaultdict(list)
        for p in points:
            groups[p['group']].append(p)
        for group in groups.values():
            group.sort(key=lambda p:(p['temperature'],p['property_id']))
            for first, second in zip(group, group[1:]):
                if first['temperature'] == second['temperature']:
                    continue
                x1,y1 = xy(first)
                x2,y2 = xy(second)
                SubElement(root, 'line', {'x1':str(x1),'y1':str(y1),'x2':str(x2),'y2':str(y2),
                                          'stroke':color_map[first['material_id']], 'stroke-width':'1.5',
                                          'stroke-dasharray':'5 4', 'opacity':'.7'})
    for p in points:
        x,y = xy(p)
        anchor = SubElement(root, 'a', {'href':f"/material/{p['material_id']}/property/{p['property_id']}",
                                       'aria-label':f"{p['grade']}，{p['temperature']}℃，{label}{p['display_value']}{unit}"})
        circle = SubElement(anchor, 'circle', {'class':'measurement', 'cx':str(x),'cy':str(y),'r':'6',
                                               'fill':color_map[p['material_id']], 'stroke':'#fff','stroke-width':'1.5'})
        SubElement(circle, 'title').text = f"{p['grade']} · {p['temperature']}℃ · {p['display_value']} {unit} · 工况 #{p['condition_id']} · 性能 #{p['property_id']}"
    legend_y = 502
    seen = set()
    for p in points:
        if p['material_id'] in seen:
            continue
        seen.add(p['material_id'])
        SubElement(root, 'circle', {'cx':'106', 'cy':str(legend_y-5), 'r':'5', 'fill':color_map[p['material_id']]})
        label_text = f"{p['grade']} · 材料 #{p['material_id']}"
        for offset in range(0, len(label_text), 45):
            text(120, legend_y, label_text[offset:offset+45])
            legend_y += 22
    text(104, legend_y+6, '原始记录 · 坐标自动缩放' + (' · 虚线仅辅助观察，不代表拟合' if connect else ''))
    root.set('viewBox', f'0 0 960 {legend_y+26}')
    root.find('rect').set('height', str(legend_y+26))
    return tostring(root, encoding='unicode')
