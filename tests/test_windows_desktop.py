"""Window lifecycle tests with a temporary home, no credentials and no browser session."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import app
import helper
import windows_desktop as desktop


class WindowTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(helper, 'PRIVATE', root))
        self.chrome = root / 'Chrome' / 'chrome.exe'

    def test_distinct_local_dashboard_profile(self):
        with patch('windows_desktop.subprocess.Popen') as popen:
            desktop.launch_window(self.chrome, 'http://127.0.0.1:12345')
        args = popen.call_args.args[0]
        self.assertIn('--app=http://127.0.0.1:12345/', args)
        self.assertIn(f'--user-data-dir={helper.PRIVATE / "Dashboard"}', args)
        self.assertIn('--disable-sync', args)

    def test_no_restore_before_window_and_only_once_afterwards(self):
        ctrl = desktop.WindowController()
        with patch.object(ctrl, 'restore') as restore:
            self.assertFalse(ctrl.ready.is_set())
            restore.assert_not_called()
            ctrl.snapshot()
            ctrl.snapshot()
            self.assertTrue(ctrl.ready.is_set())
            restore.assert_called_once()

    def test_window_closed_with_policy_page_still_open(self):
        ctrl = desktop.WindowController()
        proc = Mock()
        proc.poll.return_value = None
        def open_dashboard(chrome, origin):
            ctrl.snapshot()
            return proc
        windows = [{17: 'Statement', 32: 'Visy · 加拿大美签面谈助手'}, {17: 'Statement'}]
        with patch.object(desktop, 'WindowController', return_value=ctrl), \
             patch.object(app, 'local_server', lambda c: app.Server(('127.0.0.1', 0), c)), \
             patch.object(desktop, 'launch_window', side_effect=open_dashboard), \
             patch.object(desktop, 'window_titles', side_effect=windows), \
             patch.object(desktop, 'close_window') as close:
            desktop.run_window(self.chrome)
        self.assertTrue(ctrl.closing)
        self.assertFalse(ctrl.enabled)
        self.assertFalse(helper.read('resume.json')['active'])
        close.assert_called_once_with(proc)

    def test_failed_window_preserves_pending_recovery(self):
        helper.save('resume.json', {'active': True})
        with patch.object(app, 'local_server', lambda c: app.Server(('127.0.0.1', 0), c)), \
             patch.object(desktop, 'launch_window', side_effect=OSError), \
             patch.object(desktop.WindowController, 'restore') as restore:
            with self.assertRaises(OSError):
                desktop.run_window(self.chrome)
        restore.assert_not_called()
        self.assertTrue(helper.read('resume.json')['active'])
