"""Final dataset dictionary shared by models, forms and XLSX headers.

Precision and unspecified units are the project's agreed implementation choices.
"""
from sqlalchemy import Column, Integer, String, Text, Numeric, Date, Boolean, Enum

def field(name, label, type_, required=False, unit='', extended=False):
    suffix = '，扩展' if extended and unit else '扩展' if extended else ''
    caption = label + (f'（{unit}{suffix}）' if unit or suffix else '')
    return name, Column(type_, nullable=not required, comment=caption,
                        info={'label': label, 'unit': unit, 'extended': extended})

def temperature_enum():
    return Enum('常温', '高温', '低温', name='temperature_type_values',
                create_constraint=True, validate_strings=True)

MATERIAL_FIELDS = [
    field('material_type', '材料类别', String(50), True),
    field('fiber_type', '纤维类型', String(100)),
    field('matrix_system', '基体体系', String(100)),
    field('fiber_volume_fraction', '纤维体积分数', Numeric(5,2), unit='%'),
    field('layup_scheme', '铺层方案', String(255)),
    field('ply_thickness', '单层厚度', Numeric(10,4), unit='mm'),
    field('plate_thickness', '板厚', Numeric(10,4), unit='mm'),
    field('density', '密度', Numeric(8,4), unit='g/cm³'),
    field('tg_temperature', '玻璃化转变温度 Tg', Numeric(7,2), unit='℃'),
    field('production_batch', '生产批次', String(100)),
    field('modification_method', '改性方式', String(255)),
    field('grade', '牌号', String(100), True, extended=True),
    field('supplier', '供应商', String(100), extended=True),
]
PROCESS_FIELDS = [
    field('process_type', '成型工艺类型', String(50), True),
    field('curing_temperature', '固化温度', Numeric(7,2), unit='℃'),
    field('curing_time', '固化时间', Numeric(10,2), unit='min'),
    field('heating_rate', '升温速率', Numeric(8,3), unit='℃/min'),
    field('cooling_rate', '降温速率', Numeric(8,3), unit='℃/min'),
    field('post_processing', '后处理工艺', String(500)),
    field('manufacturing_defects', '成型缺陷记录', Text),
    field('porosity_level', '孔隙率水平', Numeric(5,2), unit='%'),
    field('curing_pressure', '固化压力', Numeric(10,3), unit='MPa', extended=True),
    field('vacuum_level', '真空度', Numeric(12,2), unit='Pa', extended=True),
]
CONDITION_FIELDS = [
    field('test_type', '试验类型', String(50), True),
    field('test_temperature', '试验温度', Numeric(7,2), True, '℃'),
    field('temperature_type', '温度类型', temperature_enum(), True),
    field('holding_duration', '保温时长', Numeric(10,2), unit='min'),
    field('temperature_change_rate', '温变速率', Numeric(8,3), unit='℃/min'),
    field('humidity', '环境湿度', Numeric(5,2), unit='%'),
    field('test_standard', '试验标准', String(100)),
    field('specimen_size', '试样尺寸', String(100), unit='mm'),
    field('loading_rate', '加载速率', Numeric(10,3), unit='mm/min'),
    field('boundary_constraint', '边界约束方式', String(255)),
    field('impactor_diameter', '冲头直径', Numeric(10,3), unit='mm'),
    field('drop_weight_mass', '落锤质量', Numeric(10,4), unit='kg'),
    field('impact_energy', '冲击能量', Numeric(12,4), unit='J'),
    field('specific_energy', '比能量', Numeric(12,4), unit='J/mm'),
    field('prevent_secondary_impact', '是否防二次冲击', Boolean(create_constraint=True)),
    field('specimen_thickness', '试样厚度', Numeric(10,4), unit='mm', extended=True),
    field('test_batch', '试验批次', String(50), extended=True),
    field('test_date', '试验日期', Date, extended=True),
    field('operator', '试验人员', String(50), extended=True),
]
PROPERTY_FIELDS = [field('temperature_type', '温度类型', temperature_enum(), True)] + [
    field(name, label, Numeric(5,2) if name == 'elongation_at_break' else Numeric(12,4), unit=unit)
    for name, label, unit in [
        ('tensile_strength', '拉伸强度', 'MPa'), ('tensile_modulus', '拉伸模量', 'GPa'),
        ('compressive_strength', '压缩强度', 'MPa'), ('compressive_modulus', '压缩模量', 'GPa'),
        ('flexural_strength', '弯曲强度', 'MPa'), ('flexural_modulus', '弯曲模量', 'GPa'),
        ('elongation_at_break', '断裂伸长率', '%'),
        ('low_velocity_impact_peak_load', '低速冲击峰值载荷', 'kN'),
        ('contact_time', '接触时间', 'ms'), ('maximum_deformation', '最大变形', 'mm'),
        ('absorbed_energy', '吸收能量', 'J'), ('rebound_energy', '回弹能量', 'J'),
        ('cai_residual_strength', '冲击后压缩 CAI 剩余强度', 'MPa'),
        ('failure_displacement', '失效位移', 'mm'),
    ]
] + [
    field('test_temperature', '试验温度', Numeric(7,2), True, '℃', True),
    field('shear_strength', '剪切强度', Numeric(12,4), unit='MPa', extended=True),
    field('shear_modulus', '剪切模量', Numeric(12,4), unit='GPa', extended=True),
    field('poisson_ratio', '泊松比', Numeric(8,5), unit='无量纲', extended=True),
    field('failure_strain', '失效应变', Numeric(12,6), unit='无量纲', extended=True),
    field('specific_impact_energy', '冲击比能量', Numeric(12,4), unit='J/mm', extended=True),
]
DAMAGE_FIELDS = [
    field('failure_mode', '失效模式分类', String(255), True),
    field('ultrasonic_cscan_projected_area', '超声 C 扫损伤投影面积', Numeric(12,4), unit='mm²'),
    field('residual_dent_depth', '残余凹坑深度', Numeric(10,4), unit='mm'),
    field('test_curve_file', '试验曲线文件', String(255)),
    field('inspection_report', '检测报告', String(255)),
    field('site_image', '现场图片', String(255)),
    field('damage_depth', '损伤深度', Numeric(10,4), unit='mm', extended=True),
    field('failure_location', '失效位置', String(100), extended=True),
    field('impact_energy_level', '冲击能量级别', Numeric(12,4), unit='J', extended=True),
]
