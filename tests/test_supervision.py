import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from datetime import datetime
import app
import helper
from core import next_aligned_check, TZ
from test_helper import CONFIG


class SupervisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.private=patch.object(helper,'PRIVATE',Path(self.tmp.name)); self.private.start()
        self.ctrl=app.Controller(); self.ctrl.enabled=True
        self.ctrl.recovery_wait=MagicMock()
        self.notify=patch('helper.notify'); self.notifications=self.notify.start()

    def tearDown(self):
        self.notify.stop(); self.private.stop(); self.tmp.cleanup()

    def test_browser_crash_restarts_and_notifies(self):
        def recovered(): self.ctrl.update(state='expired')
        with patch('app.Worker') as worker:
            worker.return_value.run.side_effect=[RuntimeError('closed'),recovered]
            # Mock side-effect callables in a list are returned, so use an explicit runner.
            calls=[]
            def run():
                calls.append(1)
                if len(calls)==1: raise RuntimeError('closed')
                recovered()
            worker.return_value.run.side_effect=run
            self.ctrl.supervise(CONFIG)
        self.assertEqual(len(calls),2)
        self.ctrl.recovery_wait.assert_called_once_with(5)
        self.notifications.assert_called_once()
        self.assertFalse(helper.read('runtime.json')['enabled'])

    def test_manual_stop_never_restarts(self):
        self.ctrl.stop()
        with patch('app.Worker') as worker: self.ctrl.supervise(CONFIG)
        worker.assert_not_called()
        self.assertFalse(helper.read('runtime.json')['enabled'])
        self.assertFalse(helper.read('resume.json')['active'])

    def test_pending_submission_never_relaunches(self):
        helper.save('submission.json',{'status':'submitting'})
        with patch('app.Worker') as worker:
            worker.return_value.run.side_effect=RuntimeError('closed')
            self.ctrl.supervise(CONFIG)
            self.assertEqual(worker.call_count,1)
        self.assertEqual(self.ctrl.info['state'],'uncertain')
        self.ctrl.recovery_wait.assert_not_called()

    def test_validation_pause_never_relaunches(self):
        self.ctrl.update(state='attention')
        with patch('app.Worker') as worker:
            worker.return_value.run.side_effect=RuntimeError('closed')
            self.ctrl.supervise(CONFIG)
            self.assertEqual(worker.call_count,1)
        self.ctrl.recovery_wait.assert_not_called()

    def test_limit_deadline_survives_repeated_browser_crashes(self):
        due=time.time()+3600; self.ctrl.update(state='backoff',next_check=due)
        calls=[]
        def run():
            calls.append(1)
            if len(calls)<3: raise RuntimeError('closed')
            self.assertEqual(helper.read('resume.json')['next_check'],due+120)
            self.ctrl.update(state='expired')
        with patch('app.Worker') as worker:
            worker.return_value.run.side_effect=run; self.ctrl.supervise(CONFIG)
        self.assertEqual(len(calls),3)
        self.notifications.assert_called_once()

    def test_restart_restores_only_enabled_safe_state(self):
        due=time.time()+3600
        helper.save('runtime.json',dict(enabled=True,state='backoff',next_check=due))
        with patch.object(self.ctrl,'start') as start:
            self.ctrl.restore(); start.assert_called_once()
        self.assertEqual(helper.read('resume.json')['next_check'],due+120)
        helper.save('runtime.json',dict(enabled=True,state='attention'))
        with patch.object(self.ctrl,'start') as start:
            self.ctrl.restore(); start.assert_not_called()

    def test_five_minute_weekdays_and_half_hour_weekends(self):
        c=dict(CONFIG,priority_windows=[dict(weekdays=list(range(5)),start='00:00',end='00:00',interval_seconds=300)])
        for day,minute in [(14,5),(19,30)]:
            now=datetime(2026,12,day,9,1,tzinfo=TZ)
            result=datetime.fromtimestamp(next_aligned_check(c,now),TZ)
            self.assertEqual(result.minute,minute)

