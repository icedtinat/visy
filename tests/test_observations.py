import csv
import io
import os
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
    def sample(self,days,offset=0,scopes=('2027-01',),status='ok',config=CONFIG):
        now=self.now+timedelta(minutes=offset); key=self.store.begin(config,now)
        rows=self.store.observe(key,config,list(scopes),days,now)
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
        if os.name != 'nt':
            self.assertEqual(self.store.path.stat().st_mode&0o777,0o600)
    def test_changed_target_has_separate_baseline(self):
        self.sample([date(2027,1,12)])
        other=dict(CONFIG,latest_date='2027-01-20')
        self.assertEqual(self.store.summary(other)['successful_checks'],0)

    def test_legacy_and_multi_city_samples_have_independent_baselines(self):
        day = date(2027, 1, 12)
        legacy = dict(CONFIG, city='Toronto')
        legacy.pop('cities', None)
        toronto = dict(legacy, cities=['Toronto', 'Vancouver'])
        vancouver = dict(toronto, city='Vancouver')
        self.sample([day], config=legacy)
        self.assertEqual(self.sample([], 1, config=vancouver), [])
        self.assertEqual(self.sample([day], 5, config=toronto), [])
        self.sample([day], 6, config=vancouver)
        self.sample([], 10, config=toronto)
        self.sample([], 11, status='error', config=vancouver)
        self.sample([day], 15, config=toronto)
        self.sample([], 16, config=dict(legacy, city='Ottawa'))
        self.sample([day], 21, config=dict(legacy, city='Ottawa'))

        summary = self.store.summary(toronto, self.now)
        self.assertEqual(summary['recent'], summary['changes'])
        self.assertEqual([(r['city'], r['kind']) for r in summary['changes']],
                         [('Toronto', 'reappeared'), ('Toronto', 'removed'), ('Vancouver', 'new')])
        self.assertEqual(summary['successful_checks'], 6)
        self.assertEqual(summary['failed_checks'], 1)
        self.assertEqual(summary['sample_days'], 1)
        self.assertEqual(summary['baseline_dates'], 1)
        self.assertEqual(summary['target_new_dates'], 2)
        self.assertEqual(summary['hourly'], [dict(weekday=self.now.weekday(), hour=10,
                                                  checks=6, hits=2, target_hits=2)])
        self.assertEqual(self.store.summary(legacy, self.now)['changes'], summary['changes'][:2])
        self.assertEqual(self.store.summary(dict(vancouver, cities=['Vancouver', 'Toronto']), self.now), summary)

        def exported(config):
            content = self.store.export_csv(config).lstrip('\ufeff')
            return list(csv.DictReader(io.StringIO(content)))

        rows = exported(toronto)
        self.assertEqual([(r['city'], r['observation_type']) for r in rows],
                         [('Toronto', 'baseline'), ('Vancouver', 'new'),
                          ('Toronto', 'removed'), ('Toronto', 'reappeared')])
        self.assertEqual(rows[1]['observed_at_toronto'], '2026-12-11T10:06:00-05:00')
        self.assertEqual(exported(dict(vancouver, cities=['Vancouver'])), [rows[1]])
        self.assertEqual(exported(dict(toronto, schedule_id='000456')), [])
        self.assertEqual(exported(dict(toronto, latest_date='2027-01-20')), [])

    def test_same_appointment_day_counts_once_per_city(self):
        day = date(2027, 1, 12)
        config = dict(CONFIG, city='Toronto', cities=['Toronto', 'Vancouver'])
        for city in config['cities']:
            location = dict(config, city=city)
            self.sample([], config=location)
            self.sample([day, day], 5, config=location)
            self.sample([day], 10, config=location)
        summary = self.store.summary(config, self.now)
        self.assertEqual(summary['new_dates'], 2)
        self.assertCountEqual([r['city'] for r in summary['changes']], config['cities'])
