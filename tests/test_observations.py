import tempfile
import unittest
from datetime import date,datetime,timedelta
from pathlib import Path
from observations import Observations
from core import TZ
from test_helper import CONFIG

class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Observations(Path(self.tmp.name))
        self.now=datetime(2026,12,11,10,0,tzinfo=TZ)
    def tearDown(self): self.tmp.cleanup()
    def sample(self,days,offset=0,scopes=('2027-01',),status='ok'):
        now=self.now+timedelta(minutes=offset); key=self.store.begin(CONFIG,now)
        rows=self.store.observe(key,CONFIG,list(scopes),days,now)
        self.store.finish(key,status,now=now)
        return rows
    def test_zero_changes_differ_from_no_checks_today(self):
        self.sample([])
        self.assertTrue(self.store.summary(CONFIG,self.now)['checked_today'])
        self.assertFalse(self.store.summary(CONFIG,self.now+timedelta(days=1))['checked_today'])

    def test_baseline_is_not_new_release(self):
        self.assertEqual(self.sample([date(2027,1,12)])[0]['kind'],'baseline')
        summary=self.store.summary(CONFIG)
        self.assertEqual(summary['new_dates'],0);self.assertEqual(summary['baseline_dates'],1)
    def test_empty_then_new_then_unchanged(self):
        self.sample([])
        found=self.sample([date(2027,1,12)],30)
        self.assertEqual(found[0]['kind'],'new');self.assertEqual(found[0]['gap_seconds'],1800)
        self.assertEqual(self.sample([date(2027,1,12)],60),[])
        summary=self.store.summary(CONFIG)
        self.assertEqual(summary['successful_checks'],3);self.assertEqual(summary['target_new_dates'],1)
    def test_disappearance_and_reappearance(self):
        self.sample([date(2027,1,12)]);removed=self.sample([],30)
        self.assertEqual(removed[0]['kind'],'removed')
        self.assertEqual(self.store.summary(CONFIG)['new_dates'],0)
        self.assertEqual(self.sample([date(2027,1,12)],60)[0]['kind'],'reappeared')
    def test_late_year_updates_are_not_booking_hits(self):
        self.sample([],scopes=('2027-12',))
        found=self.sample([date(2027,12,20)],30,scopes=('2027-12',))
        self.assertEqual(found[0]['kind'],'new');self.assertFalse(found[0]['target'])
        summary=self.store.summary(CONFIG)
        self.assertEqual(summary['new_dates'],1);self.assertEqual(summary['target_new_dates'],0)

    def test_different_month_is_not_absence(self):
        self.sample([date(2027,1,12)])
        self.sample([],30,('2026-12',))
        self.assertEqual(self.sample([date(2027,1,12)],60),[])
    def test_failed_reads_do_not_create_false_absence(self):
        self.sample([date(2027,1,12)])
        self.sample([],30,status='error')
        self.assertEqual(self.sample([date(2027,1,12)],60),[])
        self.assertEqual(self.store.summary(CONFIG)['failed_checks'],1)
    def test_long_gap_excluded_from_hourly_hits(self):
        self.sample([]);self.sample([date(2027,1,12)],180)
        s=self.store.summary(CONFIG)
        self.assertEqual(s['new_dates'],1)
        self.assertEqual(sum(r['hits'] for r in s['hourly']),0)
    def test_duplicate_month_not_double_counted(self):
        key=self.store.begin(CONFIG,self.now)
        self.store.observe(key,CONFIG,['2027-01'],[date(2027,1,12)],self.now)
        self.assertEqual(self.store.observe(key,CONFIG,['2027-01'],[date(2027,1,12)],self.now),[])
        self.store.finish(key,'ok',now=self.now)
        self.assertEqual(self.store.summary(CONFIG)['successful_checks'],1)
    def test_csv_and_permissions(self):
        self.sample([]);self.sample([date(2027,1,12)],30)
        csv=self.store.export_csv(CONFIG)
        self.assertIn('2026-12-11T10:30:00-05:00',csv)
        self.assertIn('new,True,1800.0',csv)
        self.assertEqual(self.store.path.stat().st_mode&0o777,0o600)
    def test_changed_target_has_separate_baseline(self):
        self.sample([date(2027,1,12)])
        other=dict(CONFIG,latest_date='2027-01-20')
        self.assertEqual(self.store.summary(other)['successful_checks'],0)
