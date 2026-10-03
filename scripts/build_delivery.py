"""Build a local release archive using explicit source allowlists; never publish."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

ROOT=Path(__file__).resolve().parents[1]
VERSION='2026.10.02-rc1'


def source_files(root):
    for name in ('app','scripts','tests'):
        for p in sorted((root/name).rglob('*')):
            if p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts and p.suffix in {'.py','.html','.css','.js'}:
                yield p
    for name in ('README.md','requirements.txt','requirements.lock.txt','.env.example','manage.ps1','run.py','.gitignore'):
        yield root/name
    for name in ('Windows交付说明.md','字段字典.md','测试资料包说明.md'):
        yield root/'docs'/name


def build(documents, output):
    files={f'software/{p.relative_to(ROOT).as_posix()}':p for p in source_files(ROOT)}
    for p in sorted(documents.iterdir()):
        if p.is_file() and p.suffix in {'.docx','.pptx','.md'} and not p.name.startswith('~$'):
            files['documents/'+p.name]=p
    evidence=ROOT/'delivery-output/validation'
    for p in sorted(evidence.iterdir()):
        if p.is_file() and p.suffix in {'.json','.csv','.log'}:
            files['validation/'+p.name]=p
    commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    manifest={'version':VERSION,'date':'2026-10-03','code_commit':commit,'baseline':'005192f',
              'status':'local verification complete; recipient acceptance pending',
              'distribution':'controlled local handover; no automatic GitHub publication',
              'excluded':['.env','database backups','original source report package','virtual environment','runtime state'],
              'files':{name:{'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size} for name,p in files.items()}}
    output.parent.mkdir(parents=True,exist_ok=True)
    if output.exists(): raise FileExistsError('Output exists; choose a new release name')
    with zipfile.ZipFile(output,'x',zipfile.ZIP_DEFLATED) as z:
        for name,p in files.items(): z.write(p,name)
        z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
    with zipfile.ZipFile(output) as z:
        assert z.testzip() is None
        for name,item in manifest['files'].items():
            assert hashlib.sha256(z.read(name)).hexdigest()==item['sha256']
        assert not any(n.endswith('/.env') or '~$' in n or '/data/uploads/' in n for n in z.namelist())
    digest=hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix('.sha256').write_text(digest+'  '+output.name+'\n','utf-8')
    print(json.dumps({'archive':str(output),'sha256':digest,'files':len(files)},ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--documents',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();build(args.documents,args.output)
