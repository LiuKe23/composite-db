"""Register a reviewed JSON source extract and its originals, without DB writes."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from app.config import settings
from app.services.intake_service import register_package,IntakeProblem
from app.services.maintenance import WriteLock,MaintenanceBusy

def main():
    parser=argparse.ArgumentParser(description='登记经过人工整理的试验资料，不自动写入五表。')
    parser.add_argument('manifest',type=Path);parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--assets',type=Path,required=True)
    args=parser.parse_args()
    try:
        if args.manifest.stat().st_size>2*1024**2:raise IntakeProblem('清单最多 2 MB。')
        package=json.loads(args.manifest.read_text('utf-8'))
        with WriteLock(ROOT/'data'/'write.lock'):
            folder=register_package(package,args.report,args.assets,Path(settings.ATTACHMENT_ROOT) if settings.ATTACHMENT_ROOT else ROOT/'data'/'uploads')
        print('已登记资料，尚未入库：',folder)
        print('核对入口：http://127.0.0.1:5000/intake/')
        return 0
    except (IntakeProblem,MaintenanceBusy,OSError,ValueError) as error:
        print('登记未完成：'+str(error),file=sys.stderr);return 1

if __name__=='__main__':sys.exit(main())
