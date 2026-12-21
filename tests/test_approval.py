"""Exercise the controller handoff with synthetic visits and workers only."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import app
import helper


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=patch.object(helper,'PRIVATE',Path(tmp.name))
        root.start()
        self.addCleanup(root.stop)
        today=datetime.now(app.TZ).date()
        self.day=lambda offset:(today+timedelta(days=offset)).isoformat()
        self.visit=dict(date=self.day(20),time='08:15',city='Toronto')
        self.config=dict(email='fixture@example.invalid',city='Toronto',visa_type='B2',
                         schedule_id='000123',auto_book=True,earliest_date=self.day(1),
                         latest_date=self.day(45),interval_seconds=1800)
        helper.save('config.json',self.config)
        self.ctrl=app.Controller()
        self.ctrl.enabled=True
        self.ctrl.thread=MagicMock()
        self.ctrl.thread.is_alive.return_value=True
        self.ctrl.run_config=self.config.copy()

    def offer(self,visit=None,allowed=True):
        self.ctrl.update(state='existing',message='已核对',current_visit=visit or self.visit,
                         can_reschedule=allowed)
        snapshot=self.ctrl.snapshot()
        return dict(approved=True,approval_id=snapshot['approval_id'],original=self.visit.copy(),
                    earliest_date=self.day(2),latest_date=self.day(17),interval_seconds=900)

    def test_no_approval_from_first_booking_or_session_restart(self):
        data=self.offer()
        self.assertTrue(self.ctrl.snapshot()['can_reschedule'])
        self.assertIsNone(self.ctrl.pending_move)
        self.assertNotIn(data['approval_id'],json.dumps(helper.read('runtime.json')))
        self.assertFalse(helper.read('config.json')['auto_book'])
        self.assertTrue(helper.read('config.json')['detect_only'])
        helper.save('resume.json',dict(active=True))
        other=app.Controller()
        with patch.object(other,'start') as start:
            other.restore()
            start.assert_not_called()
        with self.assertRaises(ValueError):
            other.approve_reschedule(data)

    def test_only_valid_scope_can_be_approved(self):
        data=self.offer()
        for change in (dict(observation_latest_date=self.day(16)),dict(approved=False),dict(approved=1),dict(approval_id='old'),
                       dict(original=dict(self.visit,time='12:15')),dict(earliest_date=self.day(-1)),
                       dict(schedule_id='4999'),dict(auto_book=True),
                       dict(earliest_date=self.day(19)),dict(latest_date=self.visit['date']),
                       dict(latest_date=self.day(25)),dict(interval_seconds=100),
                       dict(interval_seconds=300.0),dict(latest_date='bad')):
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.ctrl.approve_reschedule(dict(data,**change))
        self.assertIsNone(self.ctrl.pending_move)
        self.assertFalse(self.ctrl.stop_event.is_set())

    def test_missing_foreign_or_unconfirmed_original_has_no_approval(self):
        for visit,allowed in ((dict(self.visit,city='Ottawa'),True),
                              (dict(self.visit,time=None),True),
                              (dict(self.visit,date=self.day(0)),True),
                              (self.visit,False)):
            data=self.offer(visit,allowed)
            self.assertFalse(self.ctrl.info['can_reschedule'])
            with self.assertRaises(ValueError):
                self.ctrl.approve_reschedule(data)

    def test_replaced_session_or_group_cannot_be_approved(self):
        old=self.offer()
        new=self.offer()
        with self.assertRaises(ValueError):
            self.ctrl.approve_reschedule(old)
        helper.save('config.json',dict(self.config,schedule_id='0001234'))
        with self.assertRaises(ValueError):
            self.ctrl.approve_reschedule(new)

    def test_pending_or_mismatched_receipt_blocks_approval(self):
        for record in (dict(self.visit,status='submitting'),
                       dict(self.visit,status='confirmed',date=self.day(21))):
            helper.save('submission.json',record)
            data=self.offer()
            self.assertFalse(self.ctrl.info['can_reschedule'])
            with self.assertRaises(ValueError):
                self.ctrl.approve_reschedule(data)
            self.assertEqual(helper.read('submission.json'),record)

    def test_new_record_during_handoff_survives(self):
        self.ctrl.approve_reschedule(self.offer())
        record=dict(self.visit,status='submitting')
        helper.save('submission.json',record)
        with self.assertRaises(app.Stopped):
            self.ctrl._begin_reschedule()
        self.assertEqual(helper.read('submission.json'),record)

    def test_detect_only_cannot_authorize_first_booking(self):
        other=app.Controller()
        with patch('helper.keychain'):
            other.configure(dict(self.config,password='FAKE',detect_only=True))
        stored=helper.read('config.json')
        self.assertFalse(stored['auto_book'])
        self.assertTrue(stored['detect_only'])

    def test_retry_cannot_erase_unresolved_new_receipt(self):
        original=dict(self.visit,status='confirmed')
        helper.save('submission.json',original)
        pending=dict(self.visit,date=self.day(8),operation='reschedule',status='submitting')
        def run():
            if worker.call_count==1:
                self.ctrl.approve_reschedule(self.offer())
            else:
                helper.save('submission.json',pending)
                self.ctrl.stop()
            raise app.Stopped()
        with patch('app.subprocess.Popen'),patch('app.Worker') as worker:
            worker.return_value.run.side_effect=run
            self.ctrl._run(self.config)
        self.assertEqual(helper.read('submission.json'),pending)
        self.assertEqual(helper.read('reschedule_original.json'),original)

    def test_stop_withdraws_pending_approval(self):
        data=self.offer()
        self.ctrl.approve_reschedule(data)
        self.ctrl.stop()
        self.assertIsNone(self.ctrl.pending_move)
        with self.assertRaises(ValueError):
            self.ctrl.approve_reschedule(data)

    def test_handoff_rechecks_original_and_does_not_persist_approval(self):
        original=dict(self.visit,status='confirmed',time='8:15 AM')
        helper.save('submission.json',original)
        seen=[]
        def run():
            seen.append(worker.call_args.args[1])
            if len(seen)==1:
                approval=dict(self.offer(),observation_latest_date=self.day(25))
                self.ctrl.approve_reschedule(approval)
                with self.assertRaises(ValueError):
                    self.ctrl.approve_reschedule(approval)
            else:
                self.ctrl.stop()
            raise app.Stopped()
        with patch('app.subprocess.Popen'),patch('app.Worker') as worker:
            worker.return_value.run.side_effect=run
            self.ctrl._run(self.config)
        self.assertEqual(len(seen),2)
        live=seen[1]
        self.assertEqual(live['reschedule'],self.visit)
        self.assertEqual(live['schedule_id'],self.config['schedule_id'])
        self.assertEqual(live['earliest_date'],self.day(2))
        self.assertEqual(live['latest_date'],self.day(17))
        self.assertEqual(live['interval_seconds'],900)
        self.assertEqual(live['observation_latest_date'],self.day(25))
        self.assertFalse(live['auto_book'])
        self.assertNotIn('detect_only',live)
        self.assertEqual(helper.read('submission.json'),original)
        saved=helper.read('config.json')
        self.assertTrue(saved['detect_only'])
        self.assertFalse(saved['auto_book'])
        self.assertNotIn('reschedule',saved)
        self.assertFalse(self.ctrl.info['rescheduling'])
