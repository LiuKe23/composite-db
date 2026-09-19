import secrets
from pathlib import Path
from flask import Flask, request, session, abort, render_template
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker, scoped_session
from app.config import settings

def create_app(config=None):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=settings.SECRET_KEY or secrets.token_hex(32),
                      SQLALCHEMY_DATABASE_URI=settings.database_url,
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      MAX_CONTENT_LENGTH=11 * 1024 * 1024,
                      ATTACHMENT_ROOT=str(Path(__file__).resolve().parents[1] / 'data' / 'uploads'))
    app.config.update(config or {})
    options = {'pool_pre_ping': True, 'pool_recycle': 3600}
    if app.config['SQLALCHEMY_DATABASE_URI'].startswith('mysql'):
        options['connect_args'] = {'connect_timeout': 3}
    engine = create_engine(app.config['SQLALCHEMY_DATABASE_URI'], **options)
    app.db_session = scoped_session(sessionmaker(bind=engine))
    app.extensions['db_engine'] = engine

    @app.teardown_appcontext
    def shutdown_session(exception=None):
        app.db_session.remove()

    def csrf_token():
        if 'csrf_token' not in session:
            session['csrf_token'] = secrets.token_urlsafe(32)
        return session['csrf_token']
    app.jinja_env.globals['csrf_token'] = csrf_token

    @app.before_request
    def check_csrf():
        if request.endpoint not in {'excel.preview', 'attachment.upload'} and request.content_length and request.content_length > 64 * 1024:
            abort(413)
        if request.method == 'POST':
            token = request.form.get('csrf_token', '')
            if not token or not token.isascii() or not secrets.compare_digest(token, session.get('csrf_token', '')):
                abort(400, description='表单已过期，请刷新页面后重试。')

    @app.errorhandler(SQLAlchemyError)
    def database_error(error):
        app.db_session.rollback()
        app.logger.error('Database request failed', exc_info=True)
        return render_template('error.html', title='数据库暂时不可用',
                               message='操作未完成，请检查数据库是否启动，然后重试。'), 503

    @app.errorhandler(404)
    @app.errorhandler(400)
    @app.errorhandler(413)
    @app.errorhandler(409)
    def http_error(error):
        messages = {404: '没有找到这条记录、附件或页面。', 413: '提交内容过大。Excel 和单个附件最多10 MB，普通表单请缩短内容。'}
        return render_template('error.html', title=f'请求未完成 · {error.code}',
                               message=messages.get(error.code, error.description)), error.code

    from app.routes.home import home_bp
    from app.routes.material import material_bp
    from app.routes.query import query_bp
    from app.routes.experiment import experiment_bp
    from app.routes.excel import excel_bp
    from app.routes.analysis import analysis_bp
    from app.routes.attachment import attachment_bp
    app.register_blueprint(home_bp)
    app.register_blueprint(material_bp, url_prefix='/material')
    app.register_blueprint(query_bp, url_prefix='/query')
    app.register_blueprint(experiment_bp, url_prefix='/material/<int:material_id>')
    app.register_blueprint(excel_bp, url_prefix='/excel')
    app.register_blueprint(analysis_bp, url_prefix='/analysis')
    app.register_blueprint(attachment_bp, url_prefix='/material/<int:material_id>/damage/<int:record_id>/attachments')
    return app
