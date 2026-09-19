"""Regenerate the final schema and XLSX header documentation from code."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy.dialects import mysql
from app.services.excel_service import SHEETS, KEYS, model_for, columns

def generate():
    lines=['# 五表标准字段字典', '',
        '对应 4.1～4.5 数据集。数据库、页面和 Excel 共用 app/models/field_schema.py；只使用最终字段名。', '',
        '编号 M/P/C/R/D 为工作簿内标识，数据库仍以整数 id 关联。新增已有 ID 留空；复用时保留已有 ID 并校验全部业务字段及父级一致。', '',
        '类型精度及标准未明确的单位按本项目确认的实施口径执行。扩展字段显式标注；未知值留空。', '',
        '材料类别、牌号、成型工艺类型、工况的试验类型/温度/温度类型、损伤失效模式为必填；性能至少填一项指标。工况工艺关联可空，其余父级关联必填。', '',
        '温度类型只接受常温、高温、低温，不设自动分界。性能的温度与类型继承工况；输入不一致拒绝保存；编辑工况时在同一事务内同步。', '',
        '百分比填 0～100 数字；温度不低于 -273.15℃；单位随表头固定；业务日期 YYYY-MM-DD。是否防二次冲击填是、否或空（未知）。', '',
        '标准失效模式：基体开裂、界面脱粘、层间分层、纤维屈曲/断裂。多项用中文分号分隔。其他说明填备注。', '',
        '仅接受 .xlsx，10 MB，五表数据合计5000行，拒绝公式、宏、外部链接、百分比格式和错误单元格；先预览再确认，确认重新校验，全批事务。', '',
        'Excel 文件列仅携带引用，不包含实际文件。实际附件通过损伤详情上传、预览和下载；上传引用只能随原记录复用。新模板版本为 composite-db-xlsx-v2，不接受其他版本或字段别名。', '',
        '强度 MPa，模量 GPa，冲击载荷 kN，接触时间 ms，位移/厚度 mm，能量 J，比能量 J/mm，密度 g/cm³，质量 kg。失效应变和泊松比无量纲。', '',
        '创建/更新时间为系统字段，导入忽略。数据库保留 DATETIME；Excel 导出保留时间并以 yyyy-mm-dd hh:mm:ss 显示，业务试验日期使用 YYYY-MM-DD。', '']
    for index,(kind,title) in enumerate(SHEETS.items(),1):
        model=model_for(kind)
        lines += [f'## 4.{index} {title}：`{model.__tablename__}`', '',
                  '| 字段名 | 中文含义 | 数据类型 | 必填 | 单位 |', '|---|---|---|---|---|',
                  f'| 工作簿编号，不落库 | {KEYS[kind]} | 文本 | 是 | — |']
        for c in model.__table__.columns:
            system=c.name in {'id','created_at','updated_at'}
            label=c.comment or {'id':'数据库 ID','material_id':'材料编号引用','process_id':'工艺编号引用','condition_id':'工况编号引用','created_at':'创建时间','updated_at':'更新时间'}.get(c.name,c.name)
            required='系统生成' if system else '是' if not c.nullable else '否'
            if kind=='property' and c.name in {'test_temperature','temperature_type'}: required='继承工况'
            lines.append(f"| {c.name} | {label} | {c.type.compile(dialect=mysql.dialect())} | {required} | {c.info.get('unit') or '—'} |")
        lines += ['', 'Excel 第一行表头（下行以 ｜ 分列，第二行开始填数据）：', '', '```text',
                  '｜'.join(label for _,label in columns(kind)), '```', '']
    lines += ['## 关联关系', '', '```mermaid', 'erDiagram',
              '    materials ||--o{ fabrication_processes : M',
              '    materials ||--o{ test_conditions : M',
              '    fabrication_processes o|--o{ test_conditions : P',
              '    test_conditions ||--o{ mechanical_properties : C',
              '    test_conditions ||--o{ damage_characterization : C', '```', '',
              '工况填写工艺时必须属于同一材料。允许同一工况下多条性能和损伤记录，不按数值自动合并。带已有 ID 的完整导出可原样复用；不带已有 ID 的记录按新增处理，材料牌号重复会报错。', '']
    target=Path(__file__).resolve().parents[1]/'docs'/'字段字典.md'
    target.write_text('\n'.join(lines),encoding='utf-8')
    print('Final field dictionary generated.')

if __name__=='__main__': generate()
