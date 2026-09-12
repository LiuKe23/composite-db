"""Create and remove only a newly generated, isolated MySQL test database."""
import os
import subprocess
import sys
import uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from app.config import settings

if __name__ == '__main__':
    name = 'composite_demo_test_' + uuid.uuid4().hex
    base_url = make_url(settings.database_url)
    engine = create_engine(base_url.set(database=None))
    created = False
    try:
        with engine.begin() as conn:
            conn.execute(text(f'CREATE DATABASE `{name}` CHARACTER SET utf8mb4'))
        created = True
        env = dict(os.environ, DEMO_TEST_DATABASE_URL=base_url.set(database=name).render_as_string(hide_password=False),
                   PYTHONIOENCODING='utf-8')
        result = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-v'],
                                cwd=Path(__file__).resolve().parents[1], env=env)
        code = result.returncode
    finally:
        if created:
            with engine.begin() as conn:
                conn.execute(text(f'DROP DATABASE `{name}`'))
        engine.dispose()
    sys.exit(code)
