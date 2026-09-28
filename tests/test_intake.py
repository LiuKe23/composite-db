import copy,json,re,tempfile,unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from app.models import TestCondition,MechanicalProperty,Material
from app.services import intake_service as service
from app.services.backup_service import create_backup,verify_backup,restore_backup
from test_demo import DemoTests


class IntakeTests(DemoTests):
    def setUp(self):
        super().setUp()
        self.folder=tempfile.TemporaryDirectory(prefix='composite-intake-test-')
        self.app.config['ATTACHMENT_ROOT']=str(Path(self.folder.name)/'uploads')
        self.app.config['WRITE_LOCK_PATH']=str(Path(self.folder.name)/'write.lock')
        report=Path(self.folder.name)/'source.docx';report.write_bytes(b'test-source')
        asset=Path(self.folder.name)/'photo.png';Image.new('RGB',(10,10),'blue').save(asset)
        self.key=service.sha(report.read_bytes())
        record={'id':'SPEC-1','group':'test','section':'3.1','material_hint':'未核实材料',
                'notes':'原始说明 <script>x</script>','temperature_review':True,
                'condition':{'test_type':'拉伸','temperature_type':'常温'},
                'property':{'tensile_strength':'100.1234'},'raw':{'试样编号':'SPEC-1','强度 MPa':'100.1234'},'images':['photo.png']}
        self.package={'version':1,'title':'测试资料','source_name':'source.docx','source_sha256':self.key,
                      'assets':{'photo.png':{'label':'原始照片','sha256':service.sha(asset.read_bytes())}},'records':[record]}
        self.target=service.register_package(self.package,report,Path(self.folder.name),Path(self.app.config['ATTACHMENT_ROOT']))
        self.mid=self.add()
        self.base=f'/intake/{self.key}/SPEC-1'
        self.values={'material_id':str(self.mid),'reviewed':'yes','review_note':'依据试验记录核实为23℃',
                     'c_test_type':'拉伸','c_test_temperature':'23','c_temperature_type':'常温','p_tensile_strength':'100.1234'}

    def tearDown(self):
        super().tearDown();self.folder.cleanup()

    def preview_token(self):
        response=self.post(self.base+'/preview',**self.values)
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        return re.search(r'name="preview_token" value="([^"]+)"',response.get_data(as_text=True))[1]

    def count(self):
        with self.app.app_context():return self.app.db_session.query(TestCondition).count(),self.app.db_session.query(MechanicalProperty).count()

    def test_review_preview_import_source_and_duplicate_guard(self):
        self.assertEqual(self.client.get('/intake/').status_code,200)
        self.assertEqual(self.client.get('/intake/'+self.key).status_code,200)
        page=self.client.get(self.base+'/review').get_data(as_text=True)
        self.assertIn('&lt;script&gt;',page)
        token=self.preview_token();self.assertEqual(self.count(),(0,0))
        result=self.post(self.base+'/confirm',confirm='yes',preview_token=token)
        self.assertEqual(result.status_code,302)
        self.assertEqual(self.count(),(1,1))
        with self.app.app_context():
            c=self.app.db_session.query(TestCondition).one();p=self.app.db_session.query(MechanicalProperty).one()
            self.assertEqual(c.test_temperature,p.test_temperature)
            self.assertIn(service.source_marker(self.key,'SPEC-1'),c.remarks)
        self.assertEqual(self.post(self.base+'/confirm',confirm='yes',preview_token=token).status_code,409)
        self.assertIn('查看原始试样',self.client.get(result.location).get_data(as_text=True))

    def test_temperature_and_review_evidence_required(self):
        for key,value in [('c_test_temperature',''),('review_note',''),('reviewed',''),('c_test_temperature','NaN'),('c_temperature_type','高'),('p_tensile_strength','-1')]:
            with self.subTest(key=key,value=value):
                data={**self.values,key:value}
                self.assertEqual(self.post(self.base+'/preview',**data).status_code,400)
        self.assertEqual(self.count(),(0,0))

    def test_parent_changes_and_invalid_tokens_block_confirmation(self):
        token=self.preview_token()
        with self.app.app_context():
            self.app.db_session.get(Material,self.mid).grade='CHANGED';self.app.db_session.commit()
        self.assertEqual(self.post(self.base+'/confirm',confirm='yes',preview_token=token).status_code,409)
        self.assertEqual(self.post(self.base+'/confirm',confirm='yes',preview_token=token+'tamper').status_code,400)
        self.assertEqual(self.client.post(self.base+'/confirm',data={'confirm':'yes','preview_token':token}).status_code,400)
        self.assertEqual(self.count(),(0,0))

    def test_source_changes_and_expiry_block_confirmation(self):
        token=self.preview_token()
        raw=json.loads((self.target/'package.json').read_text('utf-8'));raw['records'][0]['notes']='changed'
        (self.target/'package.json').write_text(json.dumps(raw),'utf-8')
        self.assertEqual(self.post(self.base+'/confirm',confirm='yes',preview_token=token).status_code,409)
        from itsdangerous import SignatureExpired
        with patch('app.routes.intake.URLSafeTimedSerializer.loads',side_effect=SignatureExpired('expired')):
            self.assertEqual(self.post(self.base+'/confirm',confirm='yes',preview_token=token).status_code,400)

    def test_rollback_keeps_both_tables_empty(self):
        token=self.preview_token()
        with patch.object(Session,'commit',side_effect=OperationalError('test',{},Exception('test'))):
            self.assertEqual(self.post(self.base+'/confirm',confirm='yes',preview_token=token).status_code,503)
        self.assertEqual(self.count(),(0,0))
        self.assertEqual(self.post(self.base+'/confirm',confirm='yes',preview_token=token).status_code,302)

    def test_source_files_integrity_and_package_validation(self):
        with self.client.get('/intake/'+self.key+'/images/photo.png') as response:self.assertEqual(response.status_code,200)
        with self.client.get('/intake/'+self.key+'/report') as response:self.assertEqual(response.data,b'test-source')
        (self.target/'photo.png').write_bytes(b'changed')
        self.assertEqual(self.client.get('/intake/'+self.key+'/images/photo.png').status_code,404)
        package=copy.deepcopy(self.package);package['records'].append(package['records'][0])
        with self.assertRaises(service.IntakeProblem):service.validate_package(package)
        package=copy.deepcopy(self.package);package['assets']['../secret.png']={'label':'test','sha256':'a'*64}
        with self.assertRaises(service.IntakeProblem):service.validate_package(package)

    def test_source_marker_survives_normal_edit_and_backup(self):
        self.post(self.base+'/confirm',confirm='yes',preview_token=self.preview_token())
        with self.app.app_context():cid=self.app.db_session.query(TestCondition).one().id
        response=self.post(f'/material/{self.mid}/condition/{cid}/edit',test_type='拉伸',test_temperature='23',temperature_type='常温',remarks='修改补充说明')
        self.assertEqual(response.status_code,302)
        with self.app.app_context():self.assertIn(service.source_marker(self.key,'SPEC-1'),self.app.db_session.get(TestCondition,cid).remarks)
        archive,_=create_backup(self.engine,self.app.config['ATTACHMENT_ROOT'],Path(self.folder.name)/'backups')
        manifest,_=verify_backup(archive)
        self.assertIn('uploads/intake/'+self.key+'/package.json',manifest['files'])
        self.assertIn('uploads/intake/'+self.key+'/report.docx',manifest['files'])


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(IntakeTests(name) for name in IntakeTests.__dict__ if name.startswith('test_'))
