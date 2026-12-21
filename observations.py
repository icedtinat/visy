"""Local sampling history. A discovery is not a consulate's release timestamp."""
import csv
import hashlib
import io
import json
import os
import sqlite3
import uuid
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from core import TZ, eligible, selected_cities


def context_key(config):
    payload={k:config[k] for k in ('schedule_id','city','earliest_date','latest_date')}
    return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()[:24]


def _selected_contexts(config):
    # Keep each city's baseline independent, including pre-multiselect history.
    cities = {context_key(dict(config, city=city)): city for city in selected_cities(config)}
    return cities, ','.join('?' for _ in cities)


class Observations:
    def __init__(self,root):
        self.path=root/'observations.sqlite3'
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        with closing(self.connect()) as db, db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS attempts (
              id TEXT PRIMARY KEY, context TEXT NOT NULL, started TEXT NOT NULL,
              ended TEXT, status TEXT NOT NULL, reason TEXT);
            CREATE INDEX IF NOT EXISTS attempts_context ON attempts(context,started);
            CREATE TABLE IF NOT EXISTS snapshots (
              attempt TEXT NOT NULL, context TEXT NOT NULL, scope TEXT NOT NULL,
              observed TEXT NOT NULL, dates TEXT NOT NULL, PRIMARY KEY(attempt,scope));
            CREATE INDEX IF NOT EXISTS snapshots_scope ON snapshots(context,scope,observed);
            CREATE TABLE IF NOT EXISTS discoveries (
              attempt TEXT NOT NULL, context TEXT NOT NULL, day TEXT NOT NULL,
              observed TEXT NOT NULL, after_observation TEXT, kind TEXT NOT NULL,
              target INTEGER NOT NULL, gap_seconds REAL,
              PRIMARY KEY(attempt,day));
            ''')
        if os.name != 'nt':
            os.chmod(self.path,0o600)

    def connect(self):
        db=sqlite3.connect(self.path,timeout=0.25)
        db.row_factory=sqlite3.Row
        return db

    def begin(self,c,now=None):
        key=uuid.uuid4().hex
        stamp=(now or datetime.now(TZ)).astimezone(TZ).isoformat()
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO attempts VALUES (?,?,?,?,?,?)',(key,context_key(c),stamp,None,'checking',None))
        return key

    def observe(self,attempt,c,scopes,days,now=None):
        now=(now or datetime.now(TZ)).astimezone(TZ); stamp=now.isoformat(); context=context_key(c)
        days=sorted(set(days)); target=set(eligible(days,c,now.date())); discovered=[]
        with closing(self.connect()) as db, db:
            for scope in sorted(set(scopes)):
                visible=[d.isoformat() for d in days if d.isoformat().startswith(scope+'-')]
                if db.execute('SELECT 1 FROM snapshots WHERE attempt=? AND scope=?',(attempt,scope)).fetchone():
                    continue # Overlapping calendar pages must not double-count a sample.
                prev=db.execute("SELECT s.* FROM snapshots s JOIN attempts a ON a.id=s.attempt WHERE s.context=? AND s.scope=? AND a.status='ok' ORDER BY s.observed DESC LIMIT 1",(context,scope)).fetchone()
                old=set(json.loads(prev['dates'])) if prev else set()
                for day in sorted(set(visible)-old):
                    was_seen=db.execute("SELECT 1 FROM discoveries d JOIN attempts a ON a.id=d.attempt WHERE d.context=? AND d.day=? AND a.status='ok' LIMIT 1",(context,day)).fetchone()
                    kind=('reappeared' if was_seen else 'new') if prev else 'baseline'
                    gap=(now-datetime.fromisoformat(prev['observed'])).total_seconds() if prev else None
                    row=dict(city=c['city'],day=day,observed=stamp,after_observation=prev['observed'] if prev else None,
                             kind=kind,target=any(d.isoformat()==day for d in target),gap_seconds=gap)
                    db.execute('INSERT OR IGNORE INTO discoveries VALUES (?,?,?,?,?,?,?,?)',
                               (attempt,context,day,stamp,row['after_observation'],kind,int(row['target']),gap))
                    discovered.append(row)
                for day in sorted(old-set(visible)):
                    gap=(now-datetime.fromisoformat(prev['observed'])).total_seconds()
                    row=dict(city=c['city'],day=day,observed=stamp,after_observation=prev['observed'],kind='removed',
                             target=c['earliest_date']<=day<=c['latest_date'],gap_seconds=gap)
                    db.execute('INSERT OR IGNORE INTO discoveries VALUES (?,?,?,?,?,?,?,?)',
                               (attempt,context,day,stamp,row['after_observation'],'removed',int(row['target']),gap))
                    discovered.append(row)
                db.execute('INSERT INTO snapshots VALUES (?,?,?,?,?)',(attempt,context,scope,stamp,json.dumps(visible)))
        return discovered

    def finish(self,attempt,status,reason=None,now=None):
        if status not in ('ok','error','interrupted'): raise ValueError('Invalid observation status')
        with closing(self.connect()) as db, db:
            db.execute('UPDATE attempts SET ended=?,status=?,reason=? WHERE id=?',
                       ((now or datetime.now(TZ)).astimezone(TZ).isoformat(),status,reason,attempt))

    def summary(self,c,now=None):
        cities, placeholders = _selected_contexts(c)
        with closing(self.connect()) as db, db:
            attempts = db.execute(f'''SELECT * FROM attempts WHERE context IN ({placeholders})
                                      ORDER BY julianday(started), started''', tuple(cities)).fetchall()
            found = db.execute(f'''SELECT * FROM discoveries WHERE context IN ({placeholders})
                                   ORDER BY julianday(observed) DESC, observed DESC, day, context''',
                               tuple(cities)).fetchall()
        completed={a['id'] for a in attempts if a['status']=='ok'}
        found=[r for r in found if r['attempt'] in completed]
        today=(now or datetime.now(TZ)).astimezone(TZ).date()
        start=(today-timedelta(days=6)).isoformat()
        # Public rows contain no internal attempt or account keys.
        events=[dict(city=cities[r['context']],day=r['day'],observed=r['observed'],kind=r['kind'],target=bool(r['target']))
                for r in found if r['kind'] in ('new','reappeared','removed')]
        changes=[r for r in events if start<=r['observed'][:10]<=today.isoformat()]
        by_attempt=defaultdict(list)
        for row in found: by_attempt[row['attempt']].append(row)
        buckets=defaultdict(lambda:dict(checks=0,hits=0,target_hits=0))
        sampled=set(); good=0
        for a in attempts:
            if a['status']!='ok': continue
            dt=datetime.fromisoformat(a['started']).astimezone(TZ); sampled.add(dt.date().isoformat()); good+=1
            bucket=buckets[(dt.weekday(),dt.hour)]; bucket['checks']+=1
            new=[r for r in by_attempt[a['id']] if r['kind'] in ('new','reappeared') and r['gap_seconds'] is not None and r['gap_seconds']<=7200]
            bucket['hits']+=bool(new); bucket['target_hits']+=any(r['target'] for r in new)
        hourly=[dict(weekday=d,hour=h,**v) for (d,h),v in sorted(buckets.items())]
        return dict(successful_checks=good,failed_checks=sum(a['status']=='error' for a in attempts),
                    checked_today=today.isoformat() in sampled,sample_days=len(sampled),first_observation=attempts[0]['started'] if attempts else None,
                    new_dates=sum(r['kind'] in ('new','reappeared') for r in found),
                    target_new_dates=sum(r['kind'] in ('new','reappeared') and r['target'] for r in found),
                    baseline_dates=sum(r['kind']=='baseline' for r in found),
                    recent=events[:12],changes=changes,hourly=hourly,
                    sufficient=good>=100 and len(sampled)>=14)

    def export_csv(self,c):
        cities, placeholders = _selected_contexts(c)
        out=io.StringIO(); w=csv.writer(out)
        w.writerow(['observed_at_toronto','previous_observation_at','appointment_date','observation_type','matches_target','observation_gap_seconds','city'])
        with closing(self.connect()) as db, db:
            for r in db.execute(f'''SELECT d.* FROM discoveries d JOIN attempts a ON a.id=d.attempt
                                    WHERE d.context IN ({placeholders}) AND a.status='ok'
                                    ORDER BY julianday(d.observed), d.observed, d.day, d.context''', tuple(cities)):
                w.writerow([r['observed'],r['after_observation'] or '',r['day'],r['kind'],bool(r['target']),r['gap_seconds'] if r['gap_seconds'] is not None else '',cities[r['context']]])
        return '\ufeff'+out.getvalue()
