import unittest
from decimal import Decimal
from io import BytesIO
from openpyxl import load_workbook
from test_excel import ExcelTests
from app.models import Material, FabricationProcess, TestCondition, MechanicalProperty, DamageCharacterization
from app.services.excel_service import columns, SHEETS

class StandardFieldsTests(ExcelTests):
    def standard_chain(self):
        rows = self.chain()
        rows['material'][0].update(fiber_type='碳纤维', matrix_system='环氧树脂', layup_scheme='[0/90]s',
            ply_thickness='0.1250', plate_thickness='2.0000', density='1.5800',
            fiber_volume_fraction='100', production_batch='B-202609', modification_method='颗粒增韧')
        rows['process'][0].update(post_processing='后固化', manufacturing_defects='未见明显缺陷', porosity_level='100')
        rows['condition'][0].update(boundary_constraint='四边简支', impactor_diameter='16',
            drop_weight_mass='5.5', impact_energy='20', specific_energy='10', prevent_secondary_impact='否',
            holding_duration='30', temperature_change_rate='2', specimen_thickness='2')
        rows['property'][0].update(temperature_type='', flexural_strength='950', flexural_modulus='95',
            low_velocity_impact_peak_load='6.5', contact_time='4.2', maximum_deformation='3.2',
            absorbed_energy='15', rebound_energy='5', cai_residual_strength='220', failure_displacement='4.5')
        rows['damage'][0].update(failure_mode='基体开裂；层间分层', ultrasonic_cscan_projected_area='250',
            residual_dent_depth='0.35', damage_depth='0.8', test_curve_file='curves/C1.csv',
            inspection_report='reports/C1.pdf', site_image='images/C1.jpg')
        return rows

    def test_all_new_fields_roundtrip_and_boolean_false(self):
        response = self.upload(self.workbook(self.standard_chain()))
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(self.confirm().status_code, 302)
        with self.app.app_context():
            db=self.app.db_session
            self.assertEqual(db.query(Material).one().ply_thickness, Decimal('0.1250'))
            self.assertEqual(db.query(FabricationProcess).one().porosity_level, 100)
            c=db.query(TestCondition).one()
            self.assertIs(c.prevent_secondary_impact, False)
            self.assertEqual(db.query(MechanicalProperty).one().temperature_type, '高温')
            d=db.query(DamageCharacterization).one()
            self.assertNotEqual(d.residual_dent_depth, d.damage_depth)
            self.assertEqual(d.test_curve_file, 'curves/C1.csv')
            mid,cid=c.material_id,c.id
        self.assertIn('value="否" selected', self.client.get(f'/material/{mid}/condition/{cid}/edit').get_data(as_text=True))
        raw=self.client.get('/excel/export').data
        self.assertEqual(self.upload(raw).status_code, 200)
        self.assertEqual(self.confirm().status_code, 302)
        with self.app.app_context():
            for model in [Material,FabricationProcess,TestCondition,MechanicalProperty,DamageCharacterization]:
                self.assertEqual(self.app.db_session.query(model).count(),1)
        self.assertIn('1 条数据', self.client.get('/analysis/?metric=absorbed_energy').get_data(as_text=True))

    def test_temperature_inheritance_conflicts_and_edit_sync(self):
        rows=self.standard_chain()
        rows['property'][0]['temperature_type']='低温'
        self.assertEqual(self.upload(self.workbook(rows)).status_code,400)
        rows['property'][0]['temperature_type']=''
        rows['property'][0]['test_temperature']='25'
        self.assertEqual(self.upload(self.workbook(rows)).status_code,400)
        rows['property'][0]['test_temperature']=''
        self.assertEqual(self.upload(self.workbook(rows)).status_code,200)
        self.confirm()
        with self.app.app_context():
            c=self.app.db_session.query(TestCondition).one();mid,cid=c.material_id,c.id
            rid=self.app.db_session.query(MechanicalProperty).one().id
        path=f'/material/{mid}/property/{rid}/edit'
        self.assertEqual(self.post(path,tensile_strength='3',temperature_type='低温').status_code,400)
        self.assertEqual(self.post(f'/material/{mid}/condition/{cid}/edit',test_type='拉伸',
                                  test_temperature='-40',temperature_type='低温').status_code,302)
        with self.app.app_context():
            p=self.app.db_session.get(MechanicalProperty,rid)
            self.assertEqual((p.temperature_type,p.test_temperature),('低温',-40))
        self.assertIn('1 条数据',self.client.get('/analysis/?temperature_type=低温').get_data(as_text=True))

    def test_final_enums_numbers_dates_and_number_prefixes(self):
        cases=[('material','ply_thickness','0'),('material','density','1.00001'),
               ('process','porosity_level','100.01'),('condition','temperature_type','room'),
               ('condition','temperature_type',''),('condition','prevent_secondary_impact','true'),
               ('condition','drop_weight_mass','-1'),('condition','test_date','20260913'),
               ('property','elongation_at_break','100.01'),('property','absorbed_energy','NaN'),
               ('damage','residual_dent_depth','-1'),('damage','failure_mode','自定义'),
               ('material','_key','P1'),('property','_key','R0')]
        for kind,name,value in cases:
            with self.subTest(kind=kind,name=name,value=value):
                rows=self.standard_chain();rows[kind][0][name]=value
                self.assertEqual(self.upload(self.workbook(rows)).status_code,400)

    def test_headers_match_dictionary_and_old_template_rejected(self):
        raw=self.client.get('/excel/template').data
        book=load_workbook(BytesIO(raw))
        for kind,title in SHEETS.items():
            self.assertEqual([c.value for c in book[title][1]],[label for _,label in columns(kind)])
        self.assertIn('单层厚度（mm）',[c.value for c in book['材料'][1]])
        self.assertIn('温度类型',[c.value for c in book['试验工况'][1]])
        self.assertNotIn('cai_residual_strength',DamageCharacterization.__table__.columns.keys())
        book['说明']['A1']='unsupported-version'
        out=BytesIO();book.save(out);book.close()
        self.assertEqual(self.upload(out.getvalue()).status_code,400)

def load_tests(loader, tests, pattern):
    return unittest.TestSuite(StandardFieldsTests(name) for name in StandardFieldsTests.__dict__ if name.startswith('test_'))
