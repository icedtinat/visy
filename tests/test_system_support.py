"""Exercise the OS boundaries with temporary files and stand-ins for system services."""
import ctypes
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import app
import helper
import system_support as support


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(helper, 'PRIVATE', self.root / 'Visy'))

    def test_native_lock_collision_and_release(self):
        lock = self.root / 'app.lock'
        with support.lock_file(lock):
            with self.assertRaises(BlockingIOError):
                support.lock_file(lock)
        with support.lock_file(lock) as stream:
            self.assertFalse(stream.closed)

    def test_windows_nonblocking_lock_uses_first_byte_and_classifies_only_contention(self):
        crt = Mock(LK_NBLCK=2)
        path = self.root / 'run.lock'
        path.write_bytes(b'stale')
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, msvcrt=crt):
            with support.lock_file(path) as stream:
                crt.locking.assert_called_once_with(stream.fileno(), 2, 1)
                self.assertEqual(stream.tell(), 0)
            crt.locking.side_effect = OSError(errno.EACCES, 'busy')
            with self.assertRaises(BlockingIOError):
                support.lock_file(path)
            crt.locking.side_effect = OSError(errno.EIO, 'disk failure')
            with self.assertRaises(OSError) as error:
                support.lock_file(path)
            self.assertEqual(error.exception.errno, errno.EIO)

    def test_windows_files_and_console_free_logging(self):
        with patch.object(sys, 'platform', 'win32'), patch.object(sys, 'stdout', None):
            helper.save('sample.json', {'city': '蒙特利尔'})
            self.assertEqual(helper.read('sample.json')['city'], '蒙特利尔')
            helper.event('example', city='魁北克')
            ctrl = app.Controller()
            ctrl.log('运行中')
            self.assertEqual(ctrl.snapshot()['platform'], 'win32')
            self.assertIn('魁北克', (helper.PRIVATE/'events.jsonl').read_text(encoding='utf-8'))
            self.assertEqual(json.loads((helper.PRIVATE/'activity.jsonl').read_text(encoding='utf-8'))['message'], '运行中')
            helper.save('sample.json', {'city': '温哥华'})
            with self.assertRaises(TypeError):
                helper.save('sample.json', {'city': object()})
            self.assertEqual(helper.read('sample.json')['city'], '温哥华')
            self.assertFalse((helper.PRIVATE/'sample.json.tmp').exists())

    def test_windows_uses_profile_local_data_and_finds_machine_or_user_chrome(self):
        env = {'LOCALAPPDATA': str(self.root / '本机'), 'ProgramFiles': str(self.root / 'Apps')}
        with patch.object(sys, 'platform', 'win32'), patch.dict(os.environ, env, clear=True):
            self.assertEqual(support.private_directory(self.root), self.root/'本机'/'Visy')
            self.assertIsNone(support.chrome_path())
            for folder in ('本机', 'Apps'):
                chrome = self.root / folder / 'Google' / 'Chrome' / 'Application' / 'chrome.exe'
                chrome.parent.mkdir(parents=True)
                chrome.touch()
                self.assertEqual(support.chrome_path(), chrome)
            os.environ['LOCALAPPDATA'] = 'relative/path'
            with self.assertRaises(RuntimeError):
                support.private_directory(self.root)

    def test_windows_backend_is_local_only_and_fails_closed(self):
        module = Mock()
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, {'keyring.backends.Windows': module}):
            backend = helper.keychain()
            vault = module.WinVaultKeyring.return_value
            self.assertEqual(vault.persist, 'local machine')
            self.assertIs(backend.priority, vault.priority)
            module.WinVaultKeyring.side_effect = RuntimeError('fake backend detail')
            with self.assertRaisesRegex(RuntimeError, 'Windows 凭据管理器') as failure:
                app.Controller().configure(dict(email='example@example.invalid', detect_only=True,
                                                password='fake', auto_book=False))
            self.assertNotIn('fake', str(failure.exception))
            self.assertFalse((helper.PRIVATE / 'config.json').exists())
        with patch.object(sys, 'platform', 'unsupported'):
            with self.assertRaises(helper.Pause):
                helper.keychain()

    def test_windows_vault_replaces_a_single_target_and_forgets_it(self):
        # Exercise the pinned keyring backend, replacing only its OS calls.
        from keyring.backends import Windows

        class Missing(Exception):
            winerror, funcname = 1168, 'CredRead'

        records = {}
        def read(*, TargetName, Type):
            if TargetName not in records:
                raise Missing()
            return records[TargetName]

        def write(item, flags):
            self.assertEqual(item['Persist'], 2)
            records[item['TargetName']] = dict(item, CredentialBlob=item['CredentialBlob'].encode('utf-16'))

        cred = Mock(CRED_TYPE_GENERIC=1, CRED_PERSIST_LOCAL_MACHINE=2, CRED_PERSIST_ENTERPRISE=3)
        cred.CredRead.side_effect = read
        cred.CredWrite.side_effect = write
        cred.CredDelete.side_effect = lambda *, TargetName, Type: records.pop(TargetName)
        with patch.object(Windows, 'win32cred', cred, create=True), \
                patch.object(Windows, 'pywintypes', Mock(error=Missing), create=True), \
                patch.object(sys, 'platform', 'win32'):
            ctrl = app.Controller()
            first = 'one@example.invalid'
            second = 'two@example.invalid'
            for number, email in enumerate([first, first, first.upper(), second]):
                secret = f'测试-{number}'
                ctrl.configure(dict(email=email, password=secret, detect_only=True, auto_book=False))
                self.assertEqual(list(records), [helper.SERVICE])
                self.assertEqual(helper.keychain().get_password(helper.SERVICE, email), secret)
                self.assertEqual(cred.CredWrite.call_count, number + 1)
            self.assertIsNone(helper.keychain().get_password(helper.SERVICE, first))
            helper.keychain().delete_password(helper.SERVICE, first)
            self.assertEqual(helper.keychain().get_password(helper.SERVICE, second), secret)
            cred.CredWrite.side_effect = OSError('vault unavailable')
            with self.assertRaises(RuntimeError):
                ctrl.configure(dict(email=first, password='unused', detect_only=True, auto_book=False))
            self.assertEqual(helper.keychain().get_password(helper.SERVICE, second), secret)
            ctrl.forget()
            self.assertEqual(records, {})

    def test_windows_sleep_request_released_even_on_exception(self):
        dll = Mock()
        request = dll.kernel32.SetThreadExecutionState
        request.return_value = 0x80000000
        with patch.object(sys, 'platform', 'win32'), patch.object(ctypes, 'windll', dll, create=True):
            with self.assertRaisesRegex(RuntimeError, 'stopped'), support.keep_awake():
                raise RuntimeError('stopped')
        self.assertEqual(request.call_args_list, [call(0x80000001), call(0x80000000)])

    def test_disabled_windows_notification_cannot_abort_a_check(self):
        sound = Mock()
        sound.MessageBeep.side_effect = RuntimeError('audio disabled')
        with patch.object(sys, 'platform', 'win32'), patch.object(sys, 'stdout', None), \
                patch.dict(sys.modules, winsound=sound):
            helper.notify('请查看预约窗口')
        sound.MessageBeep.assert_called_once_with(sound.MB_ICONEXCLAMATION)


@unittest.skipUnless(sys.platform == 'win32' and os.environ.get('GITHUB_ACTIONS') == 'true'
                     and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted',
                     'Synthetic credential check only on an isolated Windows CI worker')
class HostedVaultTests(unittest.TestCase):
    def test_one_disposable_vault_entry(self):
        from uuid import uuid4
        # Never read the app's own target or any previously configured account.
        service = 'Visy-CI-' + uuid4().hex
        username = 'fixture@example.invalid'
        store = helper.keychain()
        self.assertIsNone(store.get_password(service, username))
        try:
            store.set_password(service, username, 'synthetic-first')
            self.assertEqual(store.get_password(service, username), 'synthetic-first')
            store.set_password(service, username, 'synthetic-测试')
            self.assertEqual(store.get_password(service, username), 'synthetic-测试')
        finally:
            store.delete_password(service, username)
        self.assertIsNone(store.get_password(service, username))
