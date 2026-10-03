import json
import tempfile
import unittest
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED
from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError
from app.models import Base, Material, MechanicalProperty
from app.services import backup_service as backup
from app.services.maintenance import WriteLock
from test_attachments import AttachmentTests


class BackupTests(AttachmentTests):
    def setUp(self):
        super().setUp()
        self.backups = tempfile.TemporaryDirectory(prefix='composite-backups-test-')
        self.app.config['BACKUP_ROOT'] = self.backups.name
        self.app.config['WRITE_LOCK_PATH'] = str(Path(self.backups.name)/'write.lock')

    def tearDown(self):
        super().tearDown()
        self.backups.cleanup()

    def snapshot(self):
        with WriteLock(self.app.config['WRITE_LOCK_PATH']):
            return backup.create_backup(self.engine, self.folder.name, self.backups.name)[0]

    def rewrite(self, archive, mutate):
        with ZipFile(archive) as z: files = {name: z.read(name) for name in z.namelist()}
        mutate(files)
        new = Path(self.backups.name)/'changed.zip'
        with ZipFile(new,'w',ZIP_DEFLATED) as z:
            for name, raw in files.items():z.writestr(name,raw)
        return new

    def test_roundtrip_all_tables_ids_and_attachment_bytes(self):
        self.upload_attachment()
        self.upload_attachment('inspection_report',self.pdf(),'报告.pdf')
        self.upload_attachment('test_curve_file',b'time,load\n0,1','curve.csv')
        with self.app.app_context():
            from app.models import DamageCharacterization, FabricationProcess, TestCondition
            cid = self.app.db_session.get(DamageCharacterization,self.did).condition_id
            process=FabricationProcess(material_id=self.mid,process_type='模压')
            self.app.db_session.add(process);self.app.db_session.flush()
            self.app.db_session.get(TestCondition,cid).process_id=process.id
            self.app.db_session.commit()
        self.post(f'/material/{self.mid}/property/new?condition_id={cid}', tensile_strength='123.4567')
        archive=self.snapshot()
        manifest, rows=backup.verify_backup(archive)
        self.assertEqual(len(rows['mechanical_properties']),1)
        with tempfile.TemporaryDirectory() as root:
            engine=create_engine('sqlite:///'+str(Path(root)/'restore.db'))
            target=Path(root)/'uploads'
            try:
                backup.restore_backup(archive,engine,target)
                with engine.connect() as conn:
                    for table in Base.metadata.sorted_tables:
                        actual=[dict(r) for r in conn.execute(select(table).order_by(table.c.id)).mappings()]
                        self.assertEqual(actual,rows[table.name])
                self.assertEqual((target/self.reference()).read_bytes(),self.png())
                with self.assertRaises(backup.BackupProblem):backup.restore_backup(archive,engine,Path(root)/'other')
            finally:engine.dispose()

    def test_missing_attachment_fails_without_partial_archive(self):
        self.upload_attachment()
        (Path(self.folder.name)/self.reference()).unlink()
        with self.assertRaises(backup.BackupProblem):self.snapshot()
        self.assertEqual(list(Path(self.backups.name).glob('*.zip*')),[])

    def test_tampered_payload_rejected(self):
        archive=self.snapshot()
        bad=self.rewrite(archive,lambda files: files.update({'database.json':b'{}'}))
        with self.assertRaises(backup.BackupProblem):backup.verify_backup(bad)

    def change_records(self, archive, mutate):
        def rewrite(files):
            data=json.loads(files['database.json']);mutate(data)
            files['database.json']=backup.json_bytes(data)
            manifest=json.loads(files['manifest.json'])
            manifest['files']['database.json']={'size':len(files['database.json']),'sha256':backup.digest(files['database.json'])}
            files['manifest.json']=backup.json_bytes(manifest)
        return self.rewrite(archive,rewrite)

    def test_business_invalid_values_rejected_even_with_correct_digest(self):
        archive=self.snapshot()
        cases=[('materials','density','0.0000'),('materials','fiber_volume_fraction','100.01'),
               ('materials','grade','  '),('test_conditions','test_temperature','-273.16'),
               ('test_conditions','humidity','-0.01'),('test_conditions','impact_energy','-1.0000'),
               ('damage_characterization','failure_mode','非标准分类')]
        for table,field,value in cases:
            with self.subTest(field=field):
                bad=self.change_records(archive,lambda data:data[table][0].update({field:value}))
                with self.assertRaises(backup.BackupProblem):backup.verify_backup(bad)

    def test_business_boundaries_and_false_boolean_preserved(self):
        archive=self.snapshot()
        def change(data):
            data['materials'][0].update(fiber_volume_fraction='100.00',density='0.0001')
            data['test_conditions'][0].update(test_temperature='-273.15',temperature_type='低温',
                                            humidity='0.00',prevent_secondary_impact=False)
        valid=self.change_records(archive,change)
        _,rows=backup.verify_backup(valid)
        self.assertEqual(str(rows['materials'][0]['fiber_volume_fraction']),'100.00')
        self.assertIs(rows['test_conditions'][0]['prevent_secondary_impact'],False)

    def test_business_invalid_backup_refused_before_creating_tables(self):
        from sqlalchemy import inspect
        bad=self.change_records(self.snapshot(),lambda data:data['materials'][0].update(density='-1.0000'))
        with tempfile.TemporaryDirectory() as root:
            engine=create_engine('sqlite:///'+str(Path(root)/'restore.db'))
            target=Path(root)/'uploads'
            try:
                with self.assertRaises(backup.BackupProblem):backup.restore_backup(bad,engine,target)
                self.assertEqual(inspect(engine).get_table_names(),[])
                self.assertFalse(target.exists())
            finally:engine.dispose()

    def test_traversal_and_unexpected_files_rejected(self):
        archive=self.snapshot()
        for name in ('../escape','uploads/../../escape','uploads/CON.txt','extra.sql'):
            bad=self.rewrite(archive,lambda files:files.update({name:b'bad'}))
            with self.subTest(name=name),self.assertRaises(backup.BackupProblem):backup.verify_backup(bad)

    def test_schema_and_relationship_corruption_rejected(self):
        archive=self.snapshot()
        def mutate(files):
            data=json.loads(files['database.json'])
            data['test_conditions'][0]['material_id']=999999
            files['database.json']=backup.json_bytes(data)
            manifest=json.loads(files['manifest.json'])
            manifest['files']['database.json']={'size':len(files['database.json']),'sha256':backup.digest(files['database.json'])}
            files['manifest.json']=backup.json_bytes(manifest)
        bad=self.rewrite(archive,mutate)
        with self.assertRaisesRegex(backup.BackupProblem,'外键'):backup.verify_backup(bad)
        bad=self.rewrite(archive,lambda files:files.update({'manifest.json':b'{"format":"other"}'}))
        with self.assertRaises(backup.BackupProblem):backup.verify_backup(bad)

    def test_restore_failure_rolls_back_and_preserves_existing_directory(self):
        archive=self.snapshot()
        with tempfile.TemporaryDirectory() as root:
            engine=create_engine('sqlite:///'+str(Path(root)/'restore.db'))
            try:
                target=Path(root)/'existing';target.mkdir();(target/'keep').write_text('keep')
                with self.assertRaises(backup.BackupProblem):backup.restore_backup(archive,engine,target)
                self.assertEqual((target/'keep').read_text(),'keep')
                from sqlalchemy.engine import Connection
                original=Connection.execute
                def fail(conn,statement,*args,**kwargs):
                    if getattr(statement,'is_insert',False):raise OperationalError('test',{},Exception('test'))
                    return original(conn,statement,*args,**kwargs)
                with patch.object(Connection,'execute',fail),self.assertRaises(OperationalError):
                    backup.restore_backup(archive,engine,Path(root)/'new')
                with engine.connect() as conn:self.assertEqual(conn.execute(select(Material)).all(),[])
                self.assertFalse((Path(root)/'new').exists())
            finally:engine.dispose()

    def test_page_create_verify_download_csrf_and_busy_lock(self):
        self.assertEqual(self.client.get('/backup/').status_code,200)
        self.assertEqual(self.client.post('/backup/create',data={'confirm':'yes'}).status_code,400)
        with WriteLock(self.app.config['WRITE_LOCK_PATH']):
            self.assertEqual(self.post('/backup/create',confirm='yes').status_code,503)
            self.assertEqual(self.post('/material/new',material_type='test',grade='blocked').status_code,503)
            self.assertEqual(self.client.get('/material/').status_code,200)
        self.assertEqual(self.post('/backup/create',confirm='yes').status_code,302)
        archives=list(Path(self.backups.name).glob('backup-*.zip'));self.assertEqual(len(archives),1)
        name=archives[0].name
        self.assertEqual(self.post('/backup/'+name+'/verify').status_code,302)
        with self.client.get('/backup/'+name+'/download') as response:
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.data,archives[0].read_bytes())
        self.assertEqual(self.client.get('/backup/not-a-backup/download').status_code,404)

    def test_file_corruption_detected_against_attachment_metadata(self):
        self.upload_attachment()
        (Path(self.folder.name)/self.reference()).write_bytes(b'changed')
        with self.assertRaisesRegex(backup.BackupProblem,'摘要'):self.snapshot()

    def test_backup_io_failure_never_publishes_partial(self):
        with patch.object(backup,'verify_backup',side_effect=backup.BackupProblem('test')):
            self.assertEqual(self.post('/backup/create',confirm='yes').status_code,302)
        self.assertEqual(list(Path(self.backups.name).glob('*.zip*')),[])
        self.assertIn('备份未完成',self.client.get('/backup/').get_data(as_text=True))

    def test_write_lock_is_visible_to_another_process_and_released(self):
        code = ('import sys; from app.services.maintenance import WriteLock, MaintenanceBusy\n'
                'try:\n with WriteLock(sys.argv[1]): pass\n'
                'except MaintenanceBusy: sys.exit(7)\n')
        command=[sys.executable,'-B','-c',code,self.app.config['WRITE_LOCK_PATH']]
        with WriteLock(self.app.config['WRITE_LOCK_PATH']):
            self.assertEqual(subprocess.run(command,capture_output=True).returncode,7)
        self.assertEqual(subprocess.run(command,capture_output=True).returncode,0)

    def test_external_reference_is_reported_not_fetched(self):
        with self.app.app_context():
            from app.models import DamageCharacterization
            self.app.db_session.get(DamageCharacterization,self.did).inspection_report='外部报告.pdf'
            self.app.db_session.commit()
        manifest,_=backup.verify_backup(self.snapshot())
        self.assertEqual(manifest['external_references'],1)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(BackupTests(name) for name in BackupTests.__dict__ if name.startswith('test_'))
