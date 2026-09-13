from io import BytesIO
import unittest
from unittest.mock import patch
from openpyxl import load_workbook
from sqlalchemy.exc import OperationalError
from test_demo import DemoTests
from app.models import Material, FabricationProcess, TestCondition, MechanicalProperty, DamageCharacterization
from app.services.excel_service import make_workbook, columns, SHEETS
from scripts.seed_chain import seed_chain


class ExcelTests(DemoTests):
    def workbook(self, data):
        book = load_workbook(BytesIO(make_workbook()))
        for kind, rows in data.items():
            for row in rows:
                book[SHEETS[kind]].append([row.get(name) for name, _ in columns(kind)])
        output = BytesIO()
        book.save(output)
        book.close()
        return output.getvalue()

    def upload(self, raw):
        response = self.client.post('/excel/preview', data={
            'csrf_token': self.token, 'file': (BytesIO(raw), 'import.xlsx')})
        response.request.environ['wsgi.input'].close()
        return response

    def confirm(self, token=None):
        if token is None:
            with self.client.session_transaction() as session:
                token = session['excel_pending']
        return self.post('/excel/confirm', token=token, confirm='yes')

    def chain(self):
        return {
            'material': [{'_key':'M1', 'grade':'EXCEL-中文', 'material_type':'复合材料', 'density':'1.6'}],
            'process': [{'_key':'P1', '_material':'M1', 'process_type':'热压罐'}],
            'condition': [{'_key':'C1', '_material':'M1', '_process':'P1', 'test_type':'拉伸',
                           'test_temperature':'80', 'temperature_type':'高温', 'humidity':'100', 'test_date':'2026-09-13'}],
            'property': [{'_key':'R1', '_condition':'C1', 'temperature_type':'高温', 'tensile_strength':'1250.50'}],
            'damage': [{'_key':'D1', '_condition':'C1', 'failure_mode':'层间分层'}]}

    def test_preview_confirmation_and_complete_import(self):
        response = self.upload(self.workbook(self.chain()))
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(self.app.db_session.query(Material).count(), 0)
        with self.client.session_transaction() as session:
            token = session['excel_pending']
        self.assertEqual(self.confirm(token).status_code, 302)
        self.assertEqual(self.confirm(token).status_code, 400)
        with self.app.app_context():
            for model in (Material, FabricationProcess, TestCondition, MechanicalProperty, DamageCharacterization):
                self.assertEqual(self.app.db_session.query(model).count(), 1)
            condition = self.app.db_session.query(TestCondition).one()
            prop = self.app.db_session.query(MechanicalProperty).one()
            self.assertEqual(condition.humidity, 100)
            self.assertEqual(prop.condition_id, condition.id)
            self.assertEqual(prop.test_temperature, 80)
        # New rows with existing grades are not duplicated.
        self.assertEqual(self.upload(self.workbook(self.chain())).status_code, 400)

    def test_export_roundtrip_reuse_and_append(self):
        with self.app.app_context():
            seed_chain(self.app.db_session)
        result = self.client.get('/excel/export')
        self.assertEqual(result.status_code, 200)
        self.assertIn('attachment', result.headers['Content-Disposition'])
        self.assertEqual(self.upload(result.data).status_code, 200)
        self.assertEqual(self.confirm().status_code, 302)
        book = load_workbook(BytesIO(result.data))
        condition_key = book['试验工况']['A2'].value
        row = {'_key':'R999', '_condition':condition_key, 'temperature_type':'常温', 'shear_strength':80}
        book['力学性能'].append([row.get(name) for name, _ in columns('property')])
        output = BytesIO()
        book.save(output)
        book.close()
        self.assertEqual(self.upload(output.getvalue()).status_code, 200)
        self.assertEqual(self.confirm().status_code, 302)
        with self.app.app_context():
            self.assertEqual(self.app.db_session.query(Material).count(), 1)
            self.assertEqual(self.app.db_session.query(MechanicalProperty).count(), 4)

    def test_export_filters_include_all_children_and_escape_formulas(self):
        with self.app.app_context():
            seed_chain(self.app.db_session)
            other = Material(grade='OTHER', material_type='other', remarks='=HYPERLINK("bad")')
            self.app.db_session.add(other)
            self.app.db_session.commit()
            mid = other.id
        raw = self.client.get('/excel/export?grade=DEMO-CHAIN').data
        book = load_workbook(BytesIO(raw))
        self.assertEqual(book['材料'].max_row, 2)
        self.assertEqual(book['试验工况'].max_row, 4)
        self.assertEqual(book['力学性能'].max_row, 4)
        book.close()
        raw = self.client.get(f'/excel/export?material_id={mid}').data
        book = load_workbook(BytesIO(raw))
        column = [n for n, _ in columns('material')].index('remarks') + 1
        self.assertEqual(book['材料'].cell(2, column).data_type, 's')
        self.assertTrue(book['材料'].cell(2, column).value.startswith('='))
        book.close()
        self.assertEqual(self.client.get('/excel/export?material_id=bad').status_code, 404)

    def test_bad_links_formulas_duplicate_keys_and_validation(self):
        cases = []
        data = self.chain()
        data['condition'][0]['_process'] = 'missing'
        cases.append(data)
        data = self.chain()
        data['material'].append(dict(data['material'][0]))
        cases.append(data)
        data = self.chain()
        data['condition'][0]['humidity'] = '101'
        cases.append(data)
        data = self.chain()
        data['property'][0]['tensile_strength'] = '=1+1'
        cases.append(data)
        data = self.chain()
        data['property'][0]['test_temperature'] = '79'
        cases.append(data)
        data = self.chain()
        data['material'].append({'_key':'M2','grade':'SECOND','material_type':'CF'})
        data['condition'][0]['_material'] = 'M2'
        cases.append(data)
        for data in cases:
            response = self.upload(self.workbook(data))
            self.assertEqual(response.status_code, 400, response.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(self.app.db_session.query(Material).count(), 0)
        self.assertEqual(self.upload(b'not an excel file').status_code, 400)
        self.assertEqual(self.upload(make_workbook()).status_code, 400)
        book = load_workbook(BytesIO(self.workbook(self.chain())))
        col = [name for name, _ in columns('condition')].index('humidity') + 1
        book['试验工况'].cell(2, col, 0.5).number_format = '0%'
        output = BytesIO()
        book.save(output)
        book.close()
        self.assertEqual(self.upload(output.getvalue()).status_code, 400)

    def test_conflict_after_preview_is_revalidated(self):
        raw = self.workbook(self.chain())
        self.assertEqual(self.upload(raw).status_code, 200)
        with self.app.app_context():
            self.app.db_session.add(Material(grade='EXCEL-中文', material_type='user-change'))
            self.app.db_session.commit()
        self.assertEqual(self.confirm().status_code, 400)
        with self.app.app_context():
            self.assertEqual(self.app.db_session.query(Material).count(), 1)
            self.assertEqual(self.app.db_session.query(TestCondition).count(), 0)
        exported = self.client.get('/excel/export').data
        self.assertEqual(self.upload(exported).status_code, 200)
        with self.app.app_context():
            self.app.db_session.query(Material).one().material_type = 'changed-again'
            self.app.db_session.commit()
        self.assertEqual(self.confirm().status_code, 400)

    def test_failed_write_rolls_back_and_can_retry(self):
        self.assertEqual(self.upload(self.workbook(self.chain())).status_code, 200)
        from sqlalchemy.orm import Session
        error = OperationalError('test', {}, Exception('simulated'))
        with patch.object(Session, 'commit', side_effect=error):
            self.assertEqual(self.confirm().status_code, 503)
        with self.app.app_context():
            for model in (Material, FabricationProcess, TestCondition, MechanicalProperty, DamageCharacterization):
                self.assertEqual(self.app.db_session.query(model).count(), 0)
        self.assertEqual(self.confirm().status_code, 302)

    def test_template_headers_upload_limit_and_session_isolation(self):
        response = self.client.get('/excel/template')
        book = load_workbook(BytesIO(response.data))
        self.assertEqual(len(book.sheetnames), 6)
        for kind, title in SHEETS.items():
            self.assertEqual([c.value for c in book[title][1]], [label for _, label in columns(kind)])
        book.close()
        self.assertEqual(self.upload(b'x' * (10*1024*1024+1)).status_code, 400)
        self.assertEqual(self.upload(self.workbook(self.chain())).status_code, 200)
        with self.client.session_transaction() as session:
            token = session['excel_pending']
        stranger = self.app.test_client()
        stranger.get('/excel/')
        with stranger.session_transaction() as session:
            csrf = session['csrf_token']
        self.assertEqual(stranger.post('/excel/confirm', data={
            'csrf_token':csrf, 'token':token, 'confirm':'yes'}).status_code, 400)
        from app.routes.excel import pending
        pending[token]['created'] -= 1801
        self.assertEqual(self.confirm(token).status_code, 400)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(ExcelTests(name) for name in ExcelTests.__dict__ if name.startswith('test_'))
