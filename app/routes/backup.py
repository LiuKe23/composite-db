from pathlib import Path
from flask import Blueprint, current_app, render_template, request, redirect, url_for, flash, send_file, abort
from sqlalchemy.exc import SQLAlchemyError
from app.services.backup_service import create_backup, verify_backup, BackupProblem, NAME

backup_bp = Blueprint('backup', __name__)


def archive_path(name):
    if not NAME.fullmatch(name): abort(404)
    root = Path(current_app.config['BACKUP_ROOT']).resolve()
    path = root / name
    if path.is_symlink() or not path.is_file(): abort(404)
    return path


@backup_bp.get('/')
def index():
    root = Path(current_app.config['BACKUP_ROOT'])
    entries = []
    if root.exists():
        for p in sorted(root.glob('backup-*.zip'), reverse=True):
            if NAME.fullmatch(p.name) and p.is_file() and not p.is_symlink():
                entries.append({'name': p.name, 'size_mb': round(p.stat().st_size / 1024**2, 2)})
    return render_template('backup/index.html', entries=entries[:100], total=len(entries))


@backup_bp.post('/create')
def create():
    if request.form.get('confirm') != 'yes':
        abort(400, description='请确认备份期间暂停外部脚本和文件修改。')
    try:
        path, manifest = create_backup(current_app.extensions['db_engine'],
                                       current_app.config['ATTACHMENT_ROOT'], current_app.config['BACKUP_ROOT'])
        flash(f'联合备份已完成并通过校验：{sum(manifest["row_counts"].values())} 条记录。', 'success')
        if manifest['external_references']:
            flash(f'另有 {manifest["external_references"]} 个外部附件文字引用，仅保存引用；对应外部文件未打包。', 'warning')
    except BackupProblem as error:
        flash('备份未完成：' + str(error), 'error')
    except (OSError, SQLAlchemyError):
        current_app.logger.exception('Backup failed')
        flash('备份未完成：请检查数据库权限、磁盘空间及附件是否完整；没有生成成功备份。可用命令行校验定位问题。', 'error')
    return redirect(url_for('backup.index'))


@backup_bp.post('/<name>/verify')
def verify(name):
    path = archive_path(name)
    try:
        manifest, _ = verify_backup(path)
        flash(f'校验通过：{sum(manifest["row_counts"].values())} 条记录，{len(manifest["files"])-1} 个附件目录文件。', 'success')
        if manifest['external_references']:
            flash(f'{manifest["external_references"]} 个外部文字引用的文件不在备份内。', 'warning')
    except BackupProblem as error:
        flash(str(error), 'error')
    return redirect(url_for('backup.index'))


@backup_bp.get('/<name>/download')
def download(name):
    response = send_file(archive_path(name), as_attachment=True, download_name=name)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response
