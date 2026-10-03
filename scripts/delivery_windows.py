"""Local delivery commands. Never migrate/seed on start or stop unrelated services."""
import argparse
from contextlib import contextmanager
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).resolve()
sys.path.insert(0, str(ROOT))
STATE = ROOT / 'data/runtime'
CONTAINER = 'composite-delivery-mysql'
VOLUME = 'composite-delivery-mysql-data'
LABEL = 'composite.delivery.instance'


class DeliveryError(RuntimeError):
    pass


@contextmanager
def file_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    f = path.open('a+b')
    try:
        if f.seek(0, 2) == 0:
            f.write(b'0'); f.flush()
        f.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise DeliveryError('同一操作正在执行，请稍后重试。') from None
        yield
    finally:
        f.close()


def config():
    if not (ROOT / '.env').is_file():
        raise DeliveryError('缺少 .env，请先运行 Configure。')
    try:
        from app.config import settings
        if not 1 <= settings.DB_PORT <= 65535 or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', settings.DB_NAME):
            raise ValueError()
        if not settings.DB_PASSWORD or settings.DB_PASSWORD == 'replace-with-your-local-password':
            raise ValueError()
        return settings
    except Exception:
        raise DeliveryError('数据库配置无效，请核对 .env 的主机、端口、用户、密码和库名。') from None


def engine_for(settings):
    from sqlalchemy import create_engine
    return create_engine(settings.database_url, connect_args={'connect_timeout': 3}, pool_pre_ping=True)


def schema_ready(engine):
    from sqlalchemy import inspect
    from app.models import Base
    from scripts.align_schema import same_type
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            raise DeliveryError('缺少业务表，请先运行 Initialize；启动不会自动建表。')
        primary = inspector.get_pk_constraint(table.name).get('constrained_columns') or []
        if tuple(primary) != tuple(c.name for c in table.primary_key.columns):
            raise DeliveryError('数据库主键约束不完整，请停止服务并由维护人员检查。')
        actual = {c['name']: c for c in inspector.get_columns(table.name)}
        if set(actual) != set(table.columns.keys()):
            raise DeliveryError('字段版本不一致，请停止服务并由维护人员检查。启动不会自动迁移。')
        for col in table.columns:
            if not same_type(actual[col.name]['type'], col.type, engine) or actual[col.name]['nullable'] != col.nullable:
                raise DeliveryError('字段类型或必填约束不一致，请检查数据库版本。')
        expected = {(tuple(f.parent.name for f in fk.elements), fk.referred_table.name,
                     tuple(f.column.name for f in fk.elements)) for fk in table.foreign_key_constraints}
        found = {(tuple(f['constrained_columns']), f['referred_table'], tuple(f['referred_columns']))
                 for f in inspector.get_foreign_keys(table.name)}
        if not expected <= found:
            raise DeliveryError('数据库外键约束不完整，请检查数据库版本。')


def check_database(require_schema=True):
    settings = config(); engine = engine_for(settings)
    try:
        from sqlalchemy import text
        with engine.connect() as conn:
            version = str(conn.execute(text('SELECT VERSION()')).scalar())
            if not version.startswith('8.') or 'MariaDB' in version:
                raise DeliveryError('交付版本需要 MySQL 8，请核对数据库版本。')
        if require_schema:
            schema_ready(engine)
    except DeliveryError:
        raise
    except Exception:
        raise DeliveryError('数据库连接或读取失败，请检查数据库是否启动及 .env 配置。') from None
    finally:
        engine.dispose()
    return settings


def directories(settings):
    paths = [STATE, Path(settings.ATTACHMENT_ROOT) if settings.ATTACHMENT_ROOT else ROOT/'data/uploads',
             Path(settings.BACKUP_ROOT) if settings.BACKUP_ROOT else ROOT/'data/backups']
    for label, path in zip(('运行目录', '附件目录', '备份目录'), paths):
        if not path.is_absolute():
            raise DeliveryError('自定义附件和备份目录必须使用绝对路径。')
        try:
            path.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=path) as f:
                f.write(b'permission-check'); f.flush()
            if shutil.disk_usage(path).free < 512 * 1024**2:
                raise DeliveryError(f'{label}所在磁盘剩余空间不足 512 MB，请先释放空间。')
        except OSError:
            raise DeliveryError(f'{label}不可访问或不可写，请检查磁盘连接及目录权限。') from None


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if os.name == 'nt':
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(('127.0.0.1', port)); return True
        except OSError:
            return False


def read_state():
    try:
        return json.loads((STATE/'app.json').read_text('utf-8'))
    except (OSError, ValueError):
        return {}


def owned_process(state):
    """PID alone is insufficient: verify creation time, executable and exact command."""
    import psutil
    try:
        if not re.fullmatch('[a-f0-9]{32}', state['token']):
            return None
        p = psutil.Process(state['pid'])
        expected = [str(SCRIPT), '_serve', '--port', str(state['port']), '--token', state['token']]
        if abs(p.create_time() - state['created']) > .01 or p.cmdline()[1:] != expected:
            return None
        # Windows venv uses a redirector; the actual process executable is the base Python.
        allowed = {Path(sys.executable).resolve(), Path(getattr(sys, '_base_executable', sys.executable)).resolve()}
        if Path(p.exe()).resolve() not in allowed:
            return None
        return p
    except (KeyError, TypeError, ValueError, OSError, psutil.Error):
        return None


def health(port):
    try:
        with build_opener(ProxyHandler({})).open(f'http://127.0.0.1:{port}/material/', timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def start(port):
    with file_lock(STATE/'control.lock'):
        previous = read_state()
        if owned_process(previous):
            if not health(previous['port']):
                raise DeliveryError('本项目进程存在但页面不可用，请检查数据库后 Stop 再 Start。')
            print(f'系统已经运行：http://127.0.0.1:{previous["port"]}/material/'); return
        if not port_free(port):
            raise DeliveryError(f'端口 {port} 已被其他程序占用。未终止或接管该程序。')
        settings = check_database(); directories(settings)
        token = secrets.token_hex(16)
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        with (STATE/'app.log').open('ab') as log:
            child = subprocess.Popen([sys.executable, str(SCRIPT), '_serve', '--port', str(port), '--token', token],
                                     cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                     creationflags=flags, start_new_session=os.name != 'nt')
        for _ in range(30):
            if child.poll() is not None:
                break
            state = read_state()
            if state.get('token') == token and owned_process(state) and health(port):
                print(f'启动成功：http://127.0.0.1:{port}/material/'); return
            time.sleep(.5)
        # This Popen is the process just created by this invocation, never a guessed PID.
        if child.poll() is None:
            child.terminate(); child.wait(timeout=10)
        raise DeliveryError('启动未完成，请查看 data/runtime/app.log 并检查数据库。')


def stop():
    import psutil
    with file_lock(STATE/'control.lock'):
        state = read_state(); process = owned_process(state)
        if process is None:
            print('没有可确认归属的本项目进程，未停止其他程序。'); return
        # Exclude ongoing application writes/backup before terminating our own server.
        from app.services.maintenance import WriteLock
        with WriteLock(ROOT/'data/write.lock'):
            try:
                process.terminate(); process.wait(timeout=10)
            except psutil.NoSuchProcess:
                pass
        if read_state().get('token') == state['token']:
            (STATE/'app.json').unlink(missing_ok=True)
        print('本项目服务已停止，数据库及 Docker 保持运行，数据保留。')


def serve(port, token):
    import psutil
    from app import create_app
    with file_lock(STATE/'service.lock'):
        app = create_app()
        state = {'pid': os.getpid(), 'created': psutil.Process().create_time(), 'token': token, 'port': port}
        temp = STATE/f'app-{token}.tmp'
        temp.write_text(json.dumps(state), 'utf-8'); temp.replace(STATE/'app.json')
        # Reusing the current single-process Flask local-demo runtime; no reloader/children.
        app.run(host='127.0.0.1', port=port, debug=False, use_reloader=False)


def configure():
    destination = ROOT/'.env'
    if destination.exists():
        print('.env 已存在，未覆盖。需要变更时请手动编辑。'); return
    host = input('数据库主机 [127.0.0.1]：').strip() or '127.0.0.1'
    port = input('数据库端口 [3307]：').strip() or '3307'
    name = input('独立演示库名 [composite_demo]：').strip() or 'composite_demo'
    user = input('数据库用户 [root]：').strip() or 'root'
    password = getpass.getpass('数据库密码 [留空生成随机密码用于新容器]：') or secrets.token_hex(24)
    if not port.isdigit() or not 1 <= int(port) <= 65535 or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,63}', name):
        raise DeliveryError('端口或库名格式无效，未写入配置。')
    if any('\n' in v or '\r' in v or '\x00' in v for v in (host,user,password)):
        raise DeliveryError('配置不能包含换行或控制字符。')
    def quoted(value):
        return "'" + value.replace('\\','\\\\').replace("'","\\'") + "'"
    content = '\n'.join(f'{k}={quoted(v)}' for k,v in {
        'DB_HOST':host, 'DB_PORT':port, 'DB_USER':user, 'DB_PASSWORD':password,
        'DB_NAME':name, 'SECRET_KEY':secrets.token_hex(32)}.items())+'\n'
    with destination.open('x',encoding='utf-8') as f:
        f.write(content)
    print('已创建本机 .env。密码保存在配置中，不会显示或写入交付包。')


def docker(*args, required=True):
    try:
        result = subprocess.run(['docker', *args], capture_output=True, text=True, encoding='utf-8',
                                errors='replace', timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        raise DeliveryError('Docker 不可用或操作超时，请检查 Docker Desktop。') from None
    if required and result.returncode:
        raise DeliveryError('Docker 操作未完成，请检查引擎、网络、容器名称及端口；未删除任何容器或卷。')
    return result


def database():
    settings = config()
    if settings.DB_HOST not in ('localhost','127.0.0.1') or settings.DB_USER != 'root':
        raise DeliveryError('自动创建容器仅支持本机 root 配置；已有数据库请跳过 Database 并执行 Check。')
    if any(c in settings.DB_PASSWORD for c in '\r\n\x00'):
        raise DeliveryError('新容器密码不能含换行或空字符。')
    docker('info','--format','{{.ServerVersion}}')
    with file_lock(STATE/'control.lock'):
        existing = docker('container','inspect',CONTAINER,required=False)
        statefile = STATE/'docker.json'
        if existing.returncode == 0:
            try:
                state = json.loads(statefile.read_text('utf-8')); item = json.loads(existing.stdout)[0]
                env = dict(s.split('=',1) for s in item['Config']['Env'] if '=' in s)
                same = (state['id']==item['Id'] and item['Config']['Labels'].get(LABEL)==state['token']
                        and item['HostConfig']['PortBindings'].get('3306/tcp')==[{'HostIp':'127.0.0.1','HostPort':str(settings.DB_PORT)}]
                        and env.get('MYSQL_DATABASE')==settings.DB_NAME and env.get('MYSQL_ROOT_PASSWORD')==settings.DB_PASSWORD
                        and any(m.get('Name')==VOLUME and m.get('Destination')=='/var/lib/mysql' for m in item['Mounts']))
            except (OSError, ValueError, KeyError, TypeError):
                same = False
            if not same:
                raise DeliveryError('存在同名容器但无法确认归属或配置不一致，未接管。请由维护人员检查。')
            docker('start',CONTAINER)
        else:
            if statefile.exists():
                raise DeliveryError('登记的容器已缺失，请检查原数据卷；不会自动创建替代实例。')
            if not port_free(settings.DB_PORT):
                raise DeliveryError('数据库端口已占用。已有数据库可直接检查；不会接管或停止其他实例。')
            if docker('volume','inspect',VOLUME,required=False).returncode == 0:
                raise DeliveryError('同名数据卷已经存在，未复用。请由维护人员检查原数据。')
            token = secrets.token_hex(16)
            print('正在准备独立 MySQL 8 容器，首次下载镜像可能需要几分钟。',flush=True)
            docker('pull','mysql:8.0')
            docker('volume','create','--label',f'{LABEL}={token}',VOLUME)
            with tempfile.TemporaryDirectory(prefix='composite-db-env-') as tmp:
                envfile = Path(tmp)/'mysql.env'
                envfile.write_text(f'MYSQL_ROOT_PASSWORD={settings.DB_PASSWORD}\nMYSQL_DATABASE={settings.DB_NAME}\n','utf-8')
                result = docker('run','-d','--name',CONTAINER,'--label',f'{LABEL}={token}',
                                '--restart','unless-stopped','--env-file',str(envfile),
                                '-p',f'127.0.0.1:{settings.DB_PORT}:3306','-v',f'{VOLUME}:/var/lib/mysql','mysql:8.0')
            statefile.write_text(json.dumps({'id':result.stdout.strip(),'token':token}), 'utf-8')
        for i in range(60):
            try:
                check_database(False); print('MySQL 已就绪。下一步执行 Initialize。'); return
            except DeliveryError:
                if i % 15 == 0:
                    print('等待 MySQL 初始化……',flush=True)
                time.sleep(2)
        raise DeliveryError('MySQL 尚未就绪，请稍后执行 Check；容器与数据卷均已保留。')


def initialize(seed=False):
    from sqlalchemy import inspect
    from app.models import Base
    from app.services.maintenance import WriteLock
    settings = check_database(False)
    with file_lock(STATE/'control.lock'), WriteLock(ROOT/'data/write.lock'):
        if owned_process(read_state()):
            raise DeliveryError('请先 Stop，再执行初始化或显式演示数据导入。')
        engine = engine_for(settings)
        try:
            tables = inspect(engine).get_table_names()
            if not tables and not seed:
                Base.metadata.create_all(engine); print('空库五表已创建。未自动导入示例。')
            else:
                schema_ready(engine)
                if not seed:
                    print('表结构已就绪，未修改任何现有表或记录。')
            if seed:
                from sqlalchemy.orm import Session
                from scripts.seed_demo import seed as seed_materials
                from scripts.seed_chain import seed_chain
                with engine.connect() as conn, Session(bind=conn) as db:
                    seed_materials(db); seed_chain(db)
                print('演示数据已检查，所有新增示例均标记为非实验实测。')
        finally:
            engine.dispose()


def check(port):
    if sys.version_info[:2] != (3,10):
        raise DeliveryError('本次交付验证使用 Python 3.10，请选择相同版本。')
    result = docker('info','--format','{{.ServerVersion}}',required=False) if shutil.which('docker') else None
    print('Docker：可用' if result and result.returncode==0 else 'Docker：未就绪；已有独立 MySQL 服务时可不使用 Docker。')
    settings = check_database(); directories(settings)
    state = read_state()
    if not port_free(port) and not (owned_process(state) and state.get('port')==port):
        raise DeliveryError(f'数据库与目录检查通过，但端口 {port} 已被其他程序占用。')
    print('Python 3.10、MySQL 8、五表结构、目录读写和应用端口检查通过。')


def main():
    parser = argparse.ArgumentParser(description='Windows 本机交付管理，不覆盖现有数据。')
    parser.add_argument('action',choices=['configure','database','initialize','demo-data','check','start','stop','status','_serve'])
    parser.add_argument('--port',type=int,default=5000)
    parser.add_argument('--token',default='')
    args = parser.parse_args()
    try:
        if not 1024 <= args.port <= 65535:
            raise DeliveryError('应用端口须在 1024～65535 之间。')
        if args.action=='configure': configure()
        elif args.action=='database': database()
        elif args.action=='initialize': initialize()
        elif args.action=='demo-data': initialize(True)
        elif args.action=='check': check(args.port)
        elif args.action=='start': start(args.port)
        elif args.action=='stop': stop()
        elif args.action=='status':
            state = read_state()
            if owned_process(state):
                print(f'本项目正在运行，页面{"正常" if health(state["port"]) else "不可用"}：http://127.0.0.1:{state["port"]}/material/')
            else: print('本管理工具未启动服务。其他方式启动的进程不会被接管。')
        elif args.action=='_serve':
            if not re.fullmatch('[a-f0-9]{32}',args.token): raise DeliveryError('服务启动标识无效。')
            serve(args.port,args.token)
        return 0
    except DeliveryError as error:
        print(f'未完成：{error}',file=sys.stderr); return 1
    except KeyboardInterrupt:
        print('操作已取消。',file=sys.stderr); return 1
    except Exception:
        # Do not print config validation exceptions or driver strings containing credentials.
        print('未完成：操作失败或资源忙，请检查数据库、目录权限及运行状态。未输出配置凭据。',file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
