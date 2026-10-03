import os
import unittest
import tempfile
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from app import create_app
from app.models import Base, Material, FabricationProcess, TestCondition
from app.services.material_service import MaterialService
from scripts.seed_demo import seed


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = os.environ.get('DEMO_TEST_DATABASE_URL', 'sqlite:///:memory:')
        parsed = make_url(cls.url)
        if parsed.get_backend_name() == 'sqlite' and cls.url != 'sqlite:///:memory:':
            raise RuntimeError('SQLite tests must use an isolated in-memory database.')
        if parsed.get_backend_name() != 'sqlite' and not (parsed.database or '').startswith('composite_demo_test_'):
            raise RuntimeError('Tests require a dedicated composite_demo_test_ database.')
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test-only', 'SQLALCHEMY_DATABASE_URI': cls.url})
        cls.engine = cls.app.extensions['db_engine']
        cls.app.logger.disabled = True

    @classmethod
    def tearDownClass(cls):
        cls.app.db_session.remove()
        Base.metadata.drop_all(cls.engine)
        cls.engine.dispose()

    def setUp(self):
        runtime=tempfile.TemporaryDirectory(prefix='composite-test-runtime-')
        self.addCleanup(runtime.cleanup)
        root=Path(runtime.name)
        self.app.config.update(WRITE_LOCK_PATH=str(root/'write.lock'),
                               ATTACHMENT_ROOT=str(root/'uploads'), BACKUP_ROOT=str(root/'backups'))
        self.app.db_session.remove()
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        self.client = self.app.test_client()
        self.client.get('/material/new')
        with self.client.session_transaction() as session:
            self.token = session['csrf_token']

    def tearDown(self):
        self.app.db_session.remove()

    def post(self, path, **data):
        return self.client.post(path, data={'csrf_token': self.token, **data})

    def add(self, **extra):
        response = self.post('/material/new', material_type='碳纤维', grade='TEST-中文', **extra)
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            return self.app.db_session.query(Material.id).order_by(Material.id.desc()).first()[0]

    def test_pages_and_crud_persist(self):
        self.assertEqual(self.client.get('/').status_code, 302)
        mid = self.add(density='1.50', fiber_volume_fraction='100.00', remarks='<script>alert(1)</script>')
        response = self.client.get(f'/material/{mid}')
        self.assertIn('TEST-中文', response.get_data(as_text=True))
        self.assertIn('&lt;script&gt;', response.get_data(as_text=True))
        self.assertEqual(self.client.get(f'/material/{mid}/edit').status_code, 200)
        self.assertEqual(self.post(f'/material/{mid}/edit', material_type='玻纤', grade='CHANGED').status_code, 302)
        # New app / session reads the same persisted database.
        if self.url != 'sqlite:///:memory:':
            other = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': self.url})
            self.assertIn('CHANGED', other.test_client().get(f'/material/{mid}').get_data(as_text=True))
            other.db_session.remove()
            other.extensions['db_engine'].dispose()
        self.assertEqual(self.post(f'/material/{mid}/delete', confirm='yes').status_code, 302)
        self.assertEqual(self.client.get(f'/material/{mid}').status_code, 404)

    def test_numeric_validation_and_preserved_input(self):
        for name, value in [('density','0'),('density','-1'),('density','NaN'),
                            ('density','Infinity'),('density','abc'),('density','10000'),
                            ('density','1.00001'),('fiber_volume_fraction','100.01'),
                            ('fiber_volume_fraction','-0.01'),('tg_temperature','-1000')]:
            with self.subTest(name=name, value=value):
                response = self.post('/material/new', material_type='CF', grade='KEEP-ME', **{name:value})
                self.assertEqual(response.status_code, 400)
                self.assertIn('KEEP-ME', response.get_data(as_text=True))
        for value in ('0', '100.00'):
            self.add(fiber_volume_fraction=value)
        self.add(tg_temperature='-50.00')

    def test_required_length_and_unknown_fields(self):
        self.assertEqual(self.post('/material/new', grade='x').status_code, 400)
        self.assertEqual(self.post('/material/new', material_type='x').status_code, 400)
        self.assertEqual(self.post('/material/new', material_type='x', grade='x'*101).status_code, 400)
        mid = self.add(id='900000', created_at='2000-01-01')
        self.assertNotEqual(mid, 900000)

    def test_csrf_confirmation_and_404(self):
        self.assertEqual(self.client.post('/material/new', data={'grade':'x'}).status_code, 400)
        self.assertEqual(self.client.post('/material/new', data={'csrf_token':'bad'}).status_code, 400)
        self.assertEqual(self.client.post('/material/new', data={'csrf_token':'中文'}).status_code, 400)
        mid = self.add()
        self.assertEqual(self.post(f'/material/{mid}/delete').status_code, 400)
        self.assertEqual(self.client.get(f'/material/{mid}/delete').status_code, 405)
        for path in ['/material/999999', '/material/999999/edit']:
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.post('/material/999999/delete', confirm='yes').status_code, 404)

    def test_filters_pagination_and_query_redirect(self):
        with self.app.app_context():
            for i in range(23):
                self.app.db_session.add(Material(material_type='CF', grade=f'MATCH-{i:02}', fiber_type='T700'))
            self.app.db_session.add(Material(material_type='GF', grade='OTHER', fiber_type='T300'))
            self.app.db_session.commit()
        url = '/material/?material_type=CF&grade=MATCH&fiber_type=T700'
        page1 = self.client.get(url).get_data(as_text=True)
        self.assertIn('23 条', page1)
        self.assertIn('page=2', page1)
        self.assertNotIn('OTHER', page1)
        self.assertEqual(page1.count('class="record"'), 20)
        self.assertEqual(self.client.get(url+'&page=2').get_data(as_text=True).count('class="record"'), 3)
        for page in ('abc', '-1', '0', '100000000000'):
            self.assertEqual(self.client.get(url+'&page='+page).status_code, 200)
        self.assertEqual(self.client.get(url+'&page=99').status_code, 302)
        self.assertIn('没有匹配', self.client.get('/material/?grade=missing').get_data(as_text=True))
        self.assertIn('没有匹配', self.client.get('/material/?grade=%25').get_data(as_text=True))
        response = self.client.get('/query/?grade=MATCH&fiber_type=T700')
        self.assertEqual(response.location, '/material/?grade=MATCH&fiber_type=T700')

    def test_related_records_block_deletion(self):
        for model in (FabricationProcess, TestCondition):
            mid = self.add()
            with self.app.app_context():
                self.app.db_session.add(model(material_id=mid, **({'process_type':'热压'} if model == FabricationProcess else {'test_type':'拉伸', 'test_temperature':25, 'temperature_type':'常温'})))
                self.app.db_session.commit()
            response = self.post(f'/material/{mid}/delete', confirm='yes')
            self.assertEqual(response.status_code, 302)
            self.assertIn('不能删除', self.client.get(response.location).get_data(as_text=True))
            self.assertEqual(self.client.get(f'/material/{mid}').status_code, 200)

    def test_database_failure_rolls_back_and_preserves_form(self):
        failure = OperationalError('test', {}, Exception('simulated'))
        from sqlalchemy.orm import Session
        with patch.object(Session, 'commit', side_effect=failure):
            response = self.post('/material/new', grade='FAILED-SAVE', material_type='CF')
            self.assertEqual(response.status_code, 503)
            self.assertIn('FAILED-SAVE', response.get_data(as_text=True))
            self.assertIn('输入内容已保留', response.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(self.app.db_session.query(Material).count(), 0)
        self.add()
        with patch.object(MaterialService, 'get_all_materials', side_effect=failure):
            self.assertEqual(self.client.get('/material/').status_code, 503)
        with patch.object(MaterialService, 'get_material_by_id', side_effect=failure):
            response = self.post('/material/1/edit', grade='KEEP-ON-DISCONNECT', material_type='CF')
            self.assertEqual(response.status_code, 503)
            self.assertIn('KEEP-ON-DISCONNECT', response.get_data(as_text=True))

    def test_seed_is_repeatable_and_preserves_existing(self):
        with self.engine.connect() as connection:
            from sqlalchemy.orm import Session
            with Session(bind=connection) as session:
                session.add(Material(grade='DEMO-CF-001', material_type='existing', remarks='keep'))
                session.commit()
                self.assertEqual(seed(session), 7)
                self.assertEqual(seed(session), 0)
                self.assertEqual(session.query(Material).count(), 8)
                self.assertEqual(session.query(Material).filter_by(grade='DEMO-CF-001').one().remarks, 'keep')


if __name__ == '__main__':
    unittest.main(verbosity=2)
