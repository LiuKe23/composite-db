"""Delivery process safety without terminating any real application process."""
import contextlib
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from scripts import delivery_windows as service


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(prefix='composite-delivery-unit-')
        self.root=Path(self.directory.name)
        self.patches=[patch.object(service,'ROOT',self.root),patch.object(service,'STATE',self.root/'data/runtime')]
        for p in self.patches:p.start()

    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.directory.cleanup()

    def test_port_conflict_is_detected(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));sock.listen()
            self.assertFalse(service.port_free(sock.getsockname()[1]))

    def test_missing_config_has_no_driver_trace(self):
        with self.assertRaisesRegex(service.DeliveryError,'缺少'):
            service.config()

    def test_configure_preserves_existing_file(self):
        path=self.root/'.env';path.write_bytes(b'private=KEEP')
        with patch('builtins.input',side_effect=AssertionError('must not prompt')),contextlib.redirect_stdout(io.StringIO()):
            service.configure()
        self.assertEqual(path.read_bytes(),b'private=KEEP')

    def test_configure_new_file_does_not_print_secret(self):
        out=io.StringIO()
        with patch('builtins.input',side_effect=['','','','']),patch('getpass.getpass',return_value='secret$quote'),contextlib.redirect_stdout(out):
            service.configure()
        self.assertIn('secret$quote',(self.root/'.env').read_text('utf-8'))
        self.assertNotIn('secret$quote',out.getvalue())

    def test_invalid_configuration_does_not_create_env(self):
        with patch('builtins.input',side_effect=['127.0.0.1','bad-port','','']),patch('getpass.getpass',return_value='secret'):
            with self.assertRaises(service.DeliveryError):service.configure()
        self.assertFalse((self.root/'.env').exists())

    def test_stale_or_forged_pid_is_not_owned(self):
        self.assertIsNone(service.owned_process({}))
        process=MagicMock();process.create_time.return_value=100;process.cmdline.return_value=['python','other.py']
        with patch('psutil.Process',return_value=process):
            self.assertIsNone(service.owned_process({'pid':1,'created':100,'token':'a'*32,'port':5000}))
            process.terminate.assert_not_called()

    def test_valid_process_identity_requires_creation_time(self):
        process=MagicMock();process.create_time.return_value=100
        process.cmdline.return_value=[service.sys.executable,str(service.SCRIPT),'_serve','--port','5000','--token','a'*32]
        process.exe.return_value=service.sys.executable
        state={'pid':1,'created':100,'token':'a'*32,'port':5000}
        with patch('psutil.Process',return_value=process):
            self.assertIs(service.owned_process(state),process)
            process.exe.return_value=getattr(service.sys,'_base_executable',service.sys.executable)
            self.assertIs(service.owned_process(state),process)
            state['created']=99
            self.assertIsNone(service.owned_process(state))

    def test_stop_unknown_process_never_terminates(self):
        with patch.object(service,'owned_process',return_value=None),patch('psutil.Process') as process,contextlib.redirect_stdout(io.StringIO()):
            service.stop()
            process.assert_not_called()

    def test_start_reuses_healthy_owned_process(self):
        with patch.object(service,'read_state',return_value={'port':5017}),patch.object(service,'owned_process',return_value=object()),patch.object(service,'health',return_value=True),patch('subprocess.Popen') as popen,contextlib.redirect_stdout(io.StringIO()):
            service.start(5017);popen.assert_not_called()

    def test_start_refuses_external_port_without_initialization(self):
        with patch.object(service,'owned_process',return_value=None),patch.object(service,'port_free',return_value=False),patch.object(service,'check_database') as check,patch('subprocess.Popen') as popen:
            with self.assertRaisesRegex(service.DeliveryError,'其他程序'):service.start(5000)
            check.assert_not_called();popen.assert_not_called()

    def test_runtime_lock_prevents_parallel_control(self):
        with service.file_lock(self.root/'control.lock'):
            with self.assertRaises(service.DeliveryError):
                with service.file_lock(self.root/'control.lock'):pass

    def test_docker_failure_output_is_sanitized(self):
        response=MagicMock(returncode=1,stdout='',stderr='password=supersecret')
        with patch('subprocess.run',return_value=response):
            with self.assertRaises(service.DeliveryError) as caught:service.docker('info')
        self.assertNotIn('supersecret',str(caught.exception))

    def test_foreign_container_refused(self):
        settings=MagicMock(DB_HOST='127.0.0.1',DB_USER='root',DB_PASSWORD='private',DB_PORT=3307)
        response=MagicMock(returncode=0,stdout='[{}]')
        with patch.object(service,'config',return_value=settings),patch.object(service,'docker',return_value=response) as docker:
            with self.assertRaisesRegex(service.DeliveryError,'同名容器'):service.database()
        self.assertNotIn('start',[c.args[0] for c in docker.call_args_list])


if __name__=='__main__':unittest.main()
