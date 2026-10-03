import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import warnings
import zipfile
from unittest.mock import patch
from scripts.verify_delivery import verify, VerificationError, sha256_file
from scripts.build_delivery import publish


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.payload=b'print("demo")\n';self.name='software/run.py'
        self.manifest={'version':'test','code_commit':'a'*40,'files':{self.name:{'bytes':len(self.payload),'sha256':hashlib.sha256(self.payload).hexdigest()}}}

    def tearDown(self):self.tmp.cleanup()

    def archive(self, extra=None, payload=None, manifest=None):
        path=self.root/'test.zip'
        with zipfile.ZipFile(path,'w') as z:
            z.writestr(self.name,self.payload if payload is None else payload)
            z.writestr('manifest.json',json.dumps(self.manifest if manifest is None else manifest))
            if extra:
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore');z.writestr(extra,b'x')
        return path

    def test_good_archive_and_external_checksum(self):
        path=self.archive();result=verify(path,sha256_file(path))
        self.assertTrue(result['external_checksum_checked']);self.assertEqual(result['files_verified'],1)

    def test_changed_payload_rejected(self):
        with self.assertRaises(VerificationError):verify(self.archive(payload=b'changed'))

    def test_wrong_external_checksum_rejected(self):
        with self.assertRaises(VerificationError):verify(self.archive(),'0'*64)

    def test_extra_file_rejected(self):
        with self.assertRaises(VerificationError):verify(self.archive(extra='software/extra.py'))

    def test_traversal_and_duplicate_names_rejected(self):
        for name in ('../escape','C:/escape','software/../escape',self.name,'SOFTWARE/RUN.PY'):
            with self.subTest(name=name),self.assertRaises(VerificationError):verify(self.archive(extra=name))

    def test_bad_manifest_rejected(self):
        for value in ({}, {'files':[]}, {'files':{self.name:{'bytes':True,'sha256':'bad'}}}):
            with self.subTest(value=value),self.assertRaises(VerificationError):verify(self.archive(manifest=value))

    def test_symlink_rejected(self):
        path=self.archive()
        info=zipfile.ZipInfo('software/link');info.external_attr=0o120777<<16
        with zipfile.ZipFile(path,'a') as z:z.writestr(info,'target')
        with self.assertRaises(VerificationError):verify(path)

    def test_publish_validates_before_final_name(self):
        source=self.root/'source';source.write_bytes(self.payload)
        target=self.root/'release.zip'
        publish({self.name:source},self.manifest,target)
        self.assertEqual(verify(target)['files_verified'],1)
        self.assertTrue(target.with_suffix('.sha256').is_file())

    def test_failed_verification_never_publishes_partial(self):
        source=self.root/'source';source.write_bytes(b'wrong')
        target=self.root/'release.zip'
        with self.assertRaises(VerificationError):publish({self.name:source},self.manifest,target)
        self.assertFalse(target.exists());self.assertFalse(target.with_suffix('.sha256').exists())
        self.assertEqual(list(self.root.glob('.delivery-*')),[])

    def test_publish_never_overwrites_existing_archive(self):
        source=self.root/'source';source.write_bytes(self.payload)
        target=self.root/'release.zip';target.write_bytes(b'KEEP')
        with self.assertRaises(FileExistsError):publish({self.name:source},self.manifest,target)
        self.assertEqual(target.read_bytes(),b'KEEP')
