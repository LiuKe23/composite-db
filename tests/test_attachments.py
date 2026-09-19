from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from test_excel import ExcelTests
from app.models import TestCondition, DamageCharacterization
from app.services import attachment_service as files

class AttachmentTests(ExcelTests):
    def setUp(self):
        super().setUp()
        self.folder=TemporaryDirectory(prefix='composite-attachment-test-')
        self.app.config['ATTACHMENT_ROOT']=self.folder.name
        self.mid=self.add()
        c=self.post(f'/material/{self.mid}/condition/new',test_type='冲击',test_temperature='25',temperature_type='常温')
        cid=int(c.location.rsplit('/',1)[1])
        d=self.post(f'/material/{self.mid}/damage/new?condition_id={cid}',failure_mode='层间分层')
        self.did=int(d.location.rsplit('/',1)[1])
        self.base=f'/material/{self.mid}/damage/{self.did}/attachments'
        self.damage_url=d.location

    def tearDown(self):
        super().tearDown()
        self.folder.cleanup()

    def reference(self,field='site_image'):
        with self.app.app_context(): return getattr(self.app.db_session.get(DamageCharacterization,self.did),field) or ''

    def png(self):
        stream=BytesIO();Image.new('RGB',(20,20),'blue').save(stream,format='PNG');return stream.getvalue()

    def pdf(self):
        stream=BytesIO();writer=PdfWriter();writer.add_blank_page(width=100,height=100);writer.write(stream);return stream.getvalue()

    def upload_attachment(self,field='site_image',raw=None,name='现场图片.png',expected=None,confirm='yes'):
        response=self.client.post(f'{self.base}/{field}/upload',data={'csrf_token':self.token,
            'expected':self.reference(field) if expected is None else expected,'confirm':confirm,
            'file':(BytesIO(self.png() if raw is None else raw),name)})
        response.request.environ['wsgi.input'].close()
        return response

    def test_three_types_preview_download_and_metadata(self):
        curve='时间(ms),载荷(kN)\n0,0\n1,2\n'.encode()
        for field,raw,name in [('site_image',self.png(),'中文.png'),('inspection_report',self.pdf(),'报告.pdf'),
                               ('test_curve_file',curve,'曲线.csv')]:
            self.assertEqual(self.upload_attachment(field,raw,name).status_code,302)
            response=self.client.get(f'{self.base}/{field}/file')
            self.assertEqual(response.data,raw)
            self.assertIn('attachment',response.headers['Content-Disposition'])
            self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
            response.close()
            self.assertEqual(self.client.get(f'{self.base}/{field}/preview').status_code,200)
        html=self.client.get(self.damage_url).get_data(as_text=True)
        self.assertIn('中文.png',html)
        self.assertIn('报告.pdf',html)
        self.assertIn('时间(ms)',self.client.get(f'{self.base}/test_curve_file/preview').get_data(as_text=True))
        with self.client.get(f'{self.base}/inspection_report/file?inline=1') as inline:
            self.assertIn('inline',inline.headers['Content-Disposition'])

    def test_pdf_render_and_page_bounds(self):
        self.assertEqual(self.upload_attachment('inspection_report',self.pdf(),'报告.pdf').status_code,302)
        with self.client.get(f'{self.base}/inspection_report/page/1') as response:
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.mimetype,'image/png')
            with Image.open(BytesIO(response.data)) as image:
                self.assertGreater(image.width,0)
        for suffix in ['page/0','page/2','preview?page=0','preview?page=2']:
            self.assertEqual(self.client.get(f'{self.base}/inspection_report/{suffix}').status_code,404)
        self.assertEqual(self.client.get(f'{self.base}/inspection_report/preview?page=abc').status_code,400)

    def test_replace_remove_and_delete_record_cleanup(self):
        self.upload_attachment();old=self.reference();oldpath=Path(self.folder.name)/old
        self.assertEqual(self.upload_attachment(confirm='').status_code,400)
        self.assertEqual(self.upload_attachment(expected='stale').status_code,409)
        self.assertEqual(self.upload_attachment(name='replacement.png').status_code,302)
        self.assertFalse(oldpath.exists())
        self.assertEqual(self.post(f'{self.base}/site_image/delete',expected=self.reference()).status_code,400)
        current=self.reference()
        self.assertEqual(self.post(f'{self.base}/site_image/delete',expected=current,confirm='yes').status_code,302)
        self.assertFalse((Path(self.folder.name)/current).exists())
        self.assertEqual(self.client.get(f'{self.base}/site_image/file').status_code,404)
        self.upload_attachment()
        current=self.reference()
        self.assertEqual(self.post(self.damage_url+'/delete',confirm='yes').status_code,302)
        self.assertFalse((Path(self.folder.name)/current).exists())

    def test_invalid_content_size_and_csrf(self):
        cases=[('site_image',b'fake','fake.png'),('site_image',self.png(),'x.jpg'),
               ('site_image',self.png(),'x.svg'),('inspection_report',b'%PDF-1.7\n%%EOF','x.pdf'),
               ('test_curve_file',b'\0binary','x.csv'),('test_curve_file',b'','x.csv'),
               ('test_curve_file',b'\xef\xbb\xbf','x.csv')]
        for field,raw,name in cases:
            self.assertEqual(self.upload_attachment(field,raw,name).status_code,400)
        with patch.object(files,'MAX_BYTES',10):
            self.assertEqual(self.upload_attachment().status_code,400)
        self.assertEqual(self.client.post(f'{self.base}/site_image/upload',data={}).status_code,400)
        self.assertEqual(list(Path(self.folder.name).rglob('content.*')),[])

    def test_ownership_and_no_arbitrary_file_access(self):
        other=self.add()
        self.upload_attachment()
        self.assertEqual(self.client.get(f'/material/{other}/damage/{self.did}/attachments/site_image/file').status_code,404)
        self.assertEqual(self.client.get(f'{self.base}/unknown/file').status_code,404)
        outsider=Path(self.folder.name).parent/'never-read-attachment.txt'
        with self.app.app_context():
            d=self.app.db_session.get(DamageCharacterization,self.did)
            d.test_curve_file=str(outsider);self.app.db_session.commit()
        self.assertEqual(self.client.get(f'{self.base}/test_curve_file/file').status_code,404)
        self.assertEqual(self.client.get('/static/'+self.reference()).status_code,404)
        self.assertIn('尚未上传',self.client.get(self.damage_url).get_data(as_text=True))

    def test_database_and_disk_failures_keep_previous_file(self):
        self.upload_attachment();previous=self.reference()
        failure=OperationalError('test',{},Exception('simulated'))
        with patch.object(Session,'commit',side_effect=failure):
            self.assertEqual(self.upload_attachment().status_code,503)
        self.assertEqual(self.reference(),previous)
        self.assertEqual(len(list(Path(self.folder.name).rglob('content.*'))),1)
        with patch.object(files,'stage',side_effect=OSError('disk full')):
            self.assertEqual(self.upload_attachment().status_code,503)
        self.assertEqual(self.reference(),previous)
        with patch.object(Session,'commit',side_effect=failure):
            self.assertEqual(self.post(f'{self.base}/site_image/delete',expected=previous,confirm='yes').status_code,503)
        self.assertTrue((Path(self.folder.name)/previous).exists())

    def test_form_preserves_upload_and_excel_reuses_only_owner(self):
        self.upload_attachment();previous=self.reference()
        self.assertEqual(self.post(self.damage_url+'/edit',failure_mode='基体开裂').status_code,302)
        self.assertEqual(self.reference(),previous)
        self.assertEqual(self.post(self.damage_url+'/edit',failure_mode='基体开裂',site_image='').status_code,400)
        exported=self.client.get('/excel/export').data
        self.assertEqual(self.upload(exported).status_code,200)
        self.assertEqual(self.confirm().status_code,302)
        rows=self.chain();rows['material'][0]['grade']='ATTACHMENT-OTHER'
        rows['damage'][0]['site_image']=previous
        self.assertEqual(self.upload(self.workbook(rows)).status_code,400)

    def test_curve_escape_truncation_and_missing_file(self):
        raw=('<script>alert(1)</script>,value\n'+'1,2\n'*120).encode()
        self.assertEqual(self.upload_attachment('test_curve_file',raw,'曲线.csv').status_code,302)
        page=self.client.get(f'{self.base}/test_curve_file/preview').get_data(as_text=True)
        self.assertIn('&lt;script&gt;',page)
        self.assertIn('前 100 行',page)
        self.upload_attachment()
        (Path(self.folder.name)/self.reference()).unlink()
        self.assertIn('附件文件缺失',self.client.get(self.damage_url).get_data(as_text=True))
        self.assertEqual(self.client.get(f'{self.base}/site_image/preview').status_code,404)

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(AttachmentTests(name) for name in AttachmentTests.__dict__ if name.startswith('test_'))
