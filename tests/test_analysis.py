import unittest
from test_demo import DemoTests
from app.models import Material, TestCondition, MechanicalProperty
from app.services.analysis_service import chart_svg
from scripts.seed_chain import seed_chain

class AnalysisTests(DemoTests):
    def seed(self):
        with self.app.app_context():
            seed_chain(self.app.db_session)
            return self.app.db_session.query(Material).filter_by(grade='DEMO-CHAIN-001').one().id

    def test_default_chart_traceability_and_download(self):
        mid = self.seed()
        response = self.client.get('/analysis/')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('3 条数据', html)
        self.assertIn('<svg', html)
        self.assertIn(f'/material/{mid}/property/', html)
        self.assertNotIn('stroke-dasharray', html)
        linked = self.client.get('/analysis/?connect=1').get_data(as_text=True)
        self.assertIn('stroke-dasharray', linked)
        svg = self.client.get('/analysis/?download=svg')
        self.assertEqual(svg.mimetype, 'image/svg+xml')
        self.assertIn('attachment', svg.headers['Content-Disposition'])
        self.assertIn('DEMO-CHAIN-001', svg.get_data(as_text=True))

    def test_bounds_categories_and_empty_metric(self):
        self.seed()
        for query in ('min_temp=0&max_temp=30', 'temperature_type=低温', 'test_type=拉伸&max_temp=-40'):
            html = self.client.get('/analysis/?'+query).get_data(as_text=True)
            self.assertIn('1 条数据', html)
        html = self.client.get('/analysis/?metric=shear_strength').get_data(as_text=True)
        self.assertIn('没有可绘制', html)
        self.assertIn('缺失值跳过 3 条', html)
        self.assertNotIn('<svg', html)
        self.assertIn('没有可绘制', self.client.get('/analysis/?test_standard=missing').get_data(as_text=True))

    def test_invalid_filters(self):
        self.seed()
        for query in ('metric=unknown', 'min_temp=NaN', 'max_temp=Infinity', 'min_temp=20&max_temp=0',
                      'min_temp=-274', 'material_id=99999', 'material_id=invalid', 'temperature_type=unknown'):
            self.assertEqual(self.client.get('/analysis/?'+query).status_code, 400)

    def test_multi_material_zero_duplicates_escape_and_authoritative_temperature(self):
        mid = self.seed()
        with self.app.app_context():
            material = Material(grade='<script>alert(1)</script>', material_type='CF')
            self.app.db_session.add(material)
            self.app.db_session.flush()
            other = material.id
            condition = TestCondition(material_id=other, test_type='拉伸', temperature_type='常温', test_temperature=25)
            self.app.db_session.add(condition)
            self.app.db_session.flush()
            self.app.db_session.add_all([
                MechanicalProperty(condition_id=condition.id, temperature_type='常温', tensile_strength=0, test_temperature=900),
                MechanicalProperty(condition_id=condition.id, temperature_type='常温', tensile_strength=12, test_temperature=25)])
            self.app.db_session.commit()
        response = self.client.get(f'/analysis/?material_id={mid}&material_id={other}')
        html = response.get_data(as_text=True)
        self.assertIn('5 条数据', html)
        self.assertIn('0.00', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertNotIn('900.0', html)
        self.assertEqual(html.count('class="measurement"'), 5)

    def test_single_point_and_material_limit(self):
        mid = self.seed()
        result = self.client.get(f'/analysis/?material_id={mid}&min_temp=25&max_temp=25').get_data(as_text=True)
        self.assertIn('<circle', result)
        self.assertNotIn('nan', result.lower())
        with self.app.app_context():
            for i in range(6):
                self.app.db_session.add(Material(grade=f'OTHER-{i}', material_type='CF'))
            self.app.db_session.commit()
            ids = [m.id for m in self.app.db_session.query(Material)]
        query = '&'.join(f'material_id={i}' for i in ids)
        self.assertEqual(self.client.get('/analysis/?'+query).status_code, 400)

    def test_limit_and_negative_metric(self):
        from unittest.mock import patch
        self.seed()
        with patch('app.services.analysis_service.MAX_POINTS', 1):
            response = self.client.get('/analysis/')
            self.assertEqual(response.status_code, 400)
            self.assertNotIn('<svg', response.get_data(as_text=True))
        with self.app.app_context():
            self.app.db_session.query(MechanicalProperty).first().poisson_ratio = -0.1
            self.app.db_session.commit()
        response = self.client.get('/analysis/?metric=poisson_ratio')
        self.assertEqual(response.status_code, 200)
        self.assertIn('-0.100', response.get_data(as_text=True))

def load_tests(loader, tests, pattern):
    return unittest.TestSuite(AnalysisTests(name) for name in AnalysisTests.__dict__ if name.startswith('test_'))
