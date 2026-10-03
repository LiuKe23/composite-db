"""Create private delivery inventory and sanitized evidence from local verified artifacts."""
import ast
import csv
import io
import json
from pathlib import Path
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]


def main():
    out=ROOT/'delivery-output/validation'; out.mkdir(parents=True,exist_ok=True)
    cases=[]
    for file in sorted((ROOT/'tests').glob('test_*.py')):
        tree=ast.parse(file.read_text('utf-8-sig'))
        for node in ast.walk(tree):
            if isinstance(node,ast.FunctionDef) and node.name.startswith('test_'):
                cases.append({'id':f'TC-{len(cases)+1:03}','module':file.name,'test':node.name})
    (out/'test-inventory.json').write_text(json.dumps(cases,ensure_ascii=False,indent=2),'utf-8')
    records=[]
    for file in sorted((ROOT/'data/uploads/intake').glob('*/package.json')):
        package=json.loads(file.read_text('utf-8'))
        for record in package['records']:
            c=record['condition']
            records.append([record['id'],record.get('section',''),record.get('material_hint',''),
                            '待选择并核实已有材料编号',str(c.get('test_temperature','')),
                            '待核实并填写依据' if record.get('temperature_review') else '来源给出候选温度，仍须人工确认',
                            '材料对应关系；'+('试验温度及温度类型；' if record.get('temperature_review') else '')+'核对其余必填项和单位',
                            '未自动入库',file.parent.name])
    stream=io.StringIO(); writer=csv.writer(stream)
    writer.writerow(['来源编号','章节','材料线索','材料对应关系','候选温度℃','温度依据状态','待核实项','处理状态','报告SHA256'])
    writer.writerows(records)
    (out/'40条资料待核实清单.csv').write_text(stream.getvalue(),'utf-8-sig')
    result={'validated_at':datetime.now(timezone.utc).isoformat(),'source_records':len(records),
            'automatic_business_import':False,'test_cases':len(cases)}
    result['temperature_review']=sum(r[5]=='待核实并填写依据' for r in records)
    (out/'inventory-summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
