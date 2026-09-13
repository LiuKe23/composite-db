import unittest
from unittest.mock import patch
from sqlalchemy.exc import OperationalError
from test_demo import DemoTests
from app.models import Material, FabricationProcess, TestCondition, MechanicalProperty, DamageCharacterization


class ExperimentTests(DemoTests):
    # Reuse isolated database fixtures without rerunning inherited test methods.
    def create_chain(self):
        mid = self.add()
        process = self.post(f'/material/{mid}/process/new', process_type='热压罐',
                            curing_temperature='180', curing_time='120')
        self.assertEqual(process.status_code, 302)
        pid = int(process.location.rsplit('/', 1)[1])
        condition = self.post(f'/material/{mid}/condition/new', process_id=str(pid), test_type='拉伸',
                              test_temperature='80', temperature_type='高温', humidity='100', test_date='2026-09-12')
        self.assertEqual(condition.status_code, 302)
        cid = int(condition.location.rsplit('/', 1)[1])
        return mid, pid, cid

    def test_complete_chain_and_temperature_sync(self):
        mid, pid, cid = self.create_chain()
        performance = self.post(f'/material/{mid}/property/new?condition_id={cid}',
                                temperature_type='高温', tensile_strength='1250', poisson_ratio='0.301',
                                test_temperature='80', condition_id='999')
        damage = self.post(f'/material/{mid}/damage/new?condition_id={cid}', failure_mode='层间分层',
                           ultrasonic_cscan_projected_area='12.50', site_image='<script>unsafe</script>')
        self.assertEqual(performance.status_code, 302)
        self.assertEqual(damage.status_code, 302)
        self.assertIn('分层', self.client.get(f'/material/{mid}').get_data(as_text=True))
        self.assertIn('&lt;script&gt;', self.client.get(damage.location).get_data(as_text=True))
        self.assertIn('力学性能 · 1 条', self.client.get(f'/material/{mid}/condition/{cid}').get_data(as_text=True))
        self.assertIn('拉伸', self.client.get(f'/material/{mid}/process/{pid}').get_data(as_text=True))
        response = self.post(f'/material/{mid}/condition/{cid}/edit', test_type='拉伸', test_temperature='100', temperature_type='高温',
                             process_id=str(pid))
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            prop = self.app.db_session.query(MechanicalProperty).one()
            self.assertEqual(prop.test_temperature, 100)
            self.assertEqual(prop.condition_id, cid)
        self.assertIn('100.00', self.client.get(performance.location).get_data(as_text=True))
        for path in (f'/material/{mid}/process/{pid}/edit', f'/material/{mid}/condition/{cid}/edit',
                     performance.location+'/edit', damage.location+'/edit'):
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.post(performance.location+'/edit', temperature_type='高温',
                                   tensile_strength='1300').status_code, 302)
        self.assertEqual(self.post(damage.location+'/edit', failure_mode='纤维屈曲/断裂').status_code, 302)
        self.assertEqual(self.post(f'/material/{mid}/process/{pid}/edit', process_type='模压').status_code, 302)

    def test_cross_material_and_invalid_links(self):
        mid, pid, cid = self.create_chain()
        other = self.add()
        response = self.post(f'/material/{other}/condition/new', test_type='拉伸', test_temperature='20', temperature_type='常温', process_id=str(pid))
        self.assertEqual(response.status_code, 400)
        self.assertIn('属于当前材料', response.get_data(as_text=True))
        for path in (f'/material/{other}/process/{pid}', f'/material/{other}/condition/{cid}/edit',
                     f'/material/{other}/property/new?condition_id={cid}',
                     f'/material/{mid}/property/new', f'/material/{mid}/unknown/new'):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.post(f'/material/{other}/condition/{cid}/delete', confirm='yes').status_code, 404)
        self.assertEqual(self.post(f'/material/{mid}/condition/new', test_type='x', test_temperature='20', temperature_type='常温',
                                   process_id='not-a-number').status_code, 400)

    def test_validation_limits_and_required_metrics(self):
        mid, pid, cid = self.create_chain()
        for data in ({'humidity':'100.01'}, {'humidity':'-1'}, {'holding_duration':'-1'}, {'loading_rate':'0'},
                     {'test_date':'2026-02-30'}, {'specimen_thickness':'NaN'}, {'specimen_thickness':'1.00001'},
                     {'specimen_thickness':'1000000'}, {'test_temperature':'-274'}):
            form = dict(test_type='KEEP-THIS', test_temperature='20', temperature_type='常温')
            form.update(data)
            response = self.post(f'/material/{mid}/condition/new', **form)
            self.assertEqual(response.status_code, 400)
            self.assertIn('KEEP-THIS', response.get_data(as_text=True))
        self.assertEqual(self.post(f'/material/{mid}/process/new').status_code, 400)
        self.assertEqual(self.post(f'/material/{mid}/property/new?condition_id={cid}', temperature_type='常温').status_code, 400)
        self.assertEqual(self.post(f'/material/{mid}/property/new?condition_id={cid}', temperature_type='bad',
                                   tensile_strength='1').status_code, 400)
        self.assertEqual(self.post(f'/material/{mid}/damage/new?condition_id={cid}', failure_mode='x',
                                   impact_energy_level='-1').status_code, 400)

    def test_deletion_guards_and_order(self):
        mid, pid, cid = self.create_chain()
        prop = self.post(f'/material/{mid}/property/new?condition_id={cid}', temperature_type='高温', tensile_strength='1')
        damage = self.post(f'/material/{mid}/damage/new?condition_id={cid}', failure_mode='层间分层')
        for path in (f'/material/{mid}/process/{pid}', f'/material/{mid}/condition/{cid}'):
            blocked = self.post(path+'/delete', confirm='yes')
            self.assertEqual(blocked.location, path)
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.post(prop.location+'/delete').status_code, 400)
        self.assertEqual(self.client.post(prop.location+'/delete', data={'confirm':'yes'}).status_code, 400)
        for path in (prop.location, damage.location, f'/material/{mid}/condition/{cid}', f'/material/{mid}/process/{pid}'):
            self.assertEqual(self.post(path+'/delete', confirm='yes').status_code, 302)
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_experiment_rollback_preserves_input(self):
        mid, pid, cid = self.create_chain()
        from sqlalchemy.orm import Session
        failure = OperationalError('test', {}, Exception('simulated'))
        with patch.object(Session, 'commit', side_effect=failure):
            result = self.post(f'/material/{mid}/condition/{cid}/edit',
                               test_type='KEEP-ON-FAILURE', test_temperature='200', temperature_type='高温', process_id=str(pid))
            self.assertEqual(result.status_code, 503)
            self.assertIn('KEEP-ON-FAILURE', result.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(self.app.db_session.get(TestCondition, cid).test_temperature, 80)

    def test_example_chain_is_atomic_and_repeatable(self):
        from scripts.seed_chain import seed_chain
        with self.app.app_context():
            self.assertTrue(seed_chain(self.app.db_session))
            self.assertFalse(seed_chain(self.app.db_session))
            for model, count in [(Material, 1), (FabricationProcess, 1), (TestCondition, 3),
                                 (MechanicalProperty, 3), (DamageCharacterization, 1)]:
                self.assertEqual(self.app.db_session.query(model).count(), count)


# Keep inherited fixture helpers, but collect only experiment-specific methods.
def load_tests(loader, tests, pattern):
    return unittest.TestSuite(ExperimentTests(name) for name in ExperimentTests.__dict__
                              if name.startswith('test_'))
