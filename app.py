#!/usr/bin/env python3
"""Loopback-only desktop companion. No credentials in URLs, logs or browser storage."""
import argparse
import errno
import hashlib
import json
import os
import secrets
import sys
import system_support
import threading
import time
import webbrowser
from datetime import date, datetime, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen
import helper
from core import CITIES, TZ, selected_cities, validate
from engine import Worker, Stopped, normalize_time
from observations import Observations

PORT=28471
ROOT=Path(__file__).resolve().parent
DATE_FIELDS=('earliest_date','latest_date','observation_latest_date')

def receipt_owner(config):
    # A disconnected account retains its duplicate-submission lock but no login fields.
    identity=[config['email'].casefold(),str(config['schedule_id'])]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()

def discovering(config):
    return bool(config and config.get('detect_only') is True and not config.get('schedule_id'))

def validate_config(c):
    if c.get('detect_only') is True and c['auto_book'] is False and not any(c.get(k) for k in DATE_FIELDS):
        # Only validate non-date fields for read-only login. No default dates are saved.
        c=dict(c,**dict.fromkeys(DATE_FIELDS,datetime.now(TZ).date().isoformat()))
    if not all(isinstance(c.get(k),str) and c[k] for k in DATE_FIELDS):
        raise ValueError('请选择最早和最晚可接受的面签日期，以及观测截止日期。')
    validate(c)


class Controller:
    def __init__(self):
        self.lock=threading.RLock()
        self.stop_event=threading.Event(); self.resume_event=threading.Event(); self.focus_event=threading.Event()
        self.run_config=None
        self.pending_move=None
        self.archived_receipt=False
        self.thread=None
        self.enabled=False
        self.closing=False
        self.origin=f'http://127.0.0.1:{PORT}'
        self.last_pulse=time.time()
        self.alert_times={}
        self.reset_status()

    def reset_status(self):
        self.account_id=secrets.token_urlsafe(24)
        self.alert_times.clear()
        config=helper.read('config.json')
        receipt=helper.read('submission.json') if config and not discovering(config) else None
        self.info={'state':'idle','message':'连接账户后即可开始监控。','next_check':None,'last_check':None,'receipt':receipt,'logs':[]}
        if self.info['receipt']:
            self.info.update(state='success' if self.info['receipt'].get('status')=='confirmed' else 'uncertain',message='发现已保存的预约记录。启动后仅核实结果，不会重复提交。')

    def update(self,**kw):
        with self.lock:
            if 'state' in kw:
                kw.setdefault('discovery',None)
            if kw.get('state')=='existing':
                self._offer_reschedule(kw)
            elif 'state' in kw:
                kw.update(approval_id=None,can_reschedule=False)
            self.info.update(kw)
            self.last_pulse=time.time()
            self.persist()

    def persist(self):
        with self.lock:
            helper.save('runtime.json',dict(enabled=self.enabled,updated_at=time.time(),
                heartbeat=self.last_pulse,**{k:self.info.get(k) for k in
                ('state','message','next_check','last_check')}))

    def pulse(self): self.last_pulse=time.time()

    def alert(self,key,message,interval=900):
        now=time.time()
        if now-self.alert_times.get(key,0)<interval: return
        self.alert_times[key]=now
        self.log(message)
        try: helper.notify(message)
        except Exception: self.log('系统通知未能发送，请查看应用中的故障提示。')

    def watchdog(self,done):
        while not done.wait(10):
            with self.lock:
                self.persist()
                active=self.active(); state=self.info['state']
                stale=time.time()-self.last_pulse>120
            if self.enabled and active and stale:
                self.alert('stalled','监控已超过两分钟没有响应，请查看 Visy。为避免重复提交，未启动第二个任务。')
            elif self.enabled and state in ('attention','uncertain'):
                self.alert('attention',self.info['message'])

    def log(self,message):
        entry={'at':datetime.now(TZ).isoformat(),'message':message}
        with self.lock: self.info['logs']=(self.info['logs']+[entry])[-50:]
        with (helper.PRIVATE/'activity.jsonl').open('a',encoding='utf-8') as f:
            if sys.platform!='win32': os.chmod(f.name,0o600)
            f.write(json.dumps(entry,ensure_ascii=False)+'\n')

    def active(self): return self.thread is not None and self.thread.is_alive()

    def snapshot(self):
        with self.lock:
            c=helper.read('config.json',{})
            config={k:c.get(k) for k in ('email','cities',*DATE_FIELDS,'interval_seconds','auto_login_ack','auto_book','detect_only')}
            receipt=None if discovering(c) else self.info.get('receipt')
            if receipt:
                fields=('status','city','date','time','operation','at','confirmed_at')
                public={k:receipt[k] for k in fields if k in receipt}
                if 'original' in receipt:
                    public['original']={k:receipt['original'].get(k) for k in ('city','date','time')}
                receipt=public
            return {**self.info,'receipt':receipt,'logs':list(self.info['logs']),'running':self.active(),
                    'today':datetime.now(TZ).date().isoformat(),'platform':sys.platform,
                    'configured':bool(c),'config':config,'origin':self.origin,'account_id':self.account_id}

    def forget(self):
        with self.lock:
            if self.active(): raise ValueError('请先停止监控。')
            c=helper.read('config.json')
            if c:
                if c.get('schedule_id') and helper.read('submission.json'):
                    helper.save('receipt_owner.json',receipt_owner(c))
                try:
                    keys=helper.keychain()
                    if keys.get_password(helper.SERVICE,c['email']) is not None:
                        keys.delete_password(helper.SERVICE,c['email'])
                except Exception:
                    raise RuntimeError('无法访问 Windows 凭据管理器。' if sys.platform=='win32' else '无法访问本机钥匙串。') from None
            self.enabled=False
            self.stop_event.set()
            self.pending_move=self.run_config=None
            for name in ('resume.json','config.json','activity.jsonl','events.jsonl','runtime.json',
                         'observations.sqlite3','observations.sqlite3-journal','observations.sqlite3-wal',
                         'observations.sqlite3-shm','config.json.tmp','runtime.json.tmp'):
                (helper.PRIVATE/name).unlink(missing_ok=True)
            self.reset_status()
            self.persist()

    def check_account(self,data):
        if data and 'account_id' in data and data['account_id']!=self.account_id:
            raise ValueError('账号或预约设置已变更，请刷新后重新核对。')

    def configure(self,data):
        with self.lock:
            self.check_account(data)
            if self.closing: raise ValueError('正在退出 Visy。')
            if self.active(): raise ValueError('请先暂停监控，再修改账户或日期。')
            email=str(data.get('email','')).strip()
            if len(email)>254 or not email or '@' not in email: raise ValueError('请填写有效的美签登录邮箱。')
            old=helper.read('config.json',{})
            same_account=old.get('email')==email
            schedule_id=str(data.get('schedule_id','')).strip()
            if not schedule_id and same_account:
                schedule_id=str(old.get('schedule_id','')).strip()
            detect=data.get('detect_only',False)
            same_group=same_account and schedule_id==str(old.get('schedule_id'))
            if helper.read('submission.json') and not same_group:
                owner=helper.read('receipt_owner.json')
                # Reconnecting a disconnected account can only discover the original application.
                defer_match=not schedule_id and detect is True and owner
                if (old and not discovering(old)) or (not defer_match and
                        receipt_owner(dict(email=email,schedule_id=schedule_id))!=owner):
                    raise ValueError('已有预约记录，请先使用原账号核实原申请。')
            c=json.loads((ROOT/'config.example.json').read_text(encoding='utf-8'))
            auto_book=data.get('auto_book',False)
            interval=data.get('interval_seconds',old.get('interval_seconds',900) if same_group else 900)
            if type(detect) is not bool or type(auto_book) is not bool:
                raise ValueError('预约模式不正确。')
            if type(interval) is not int or interval not in (300,900,1800,3600):
                raise ValueError('请选择每 5、15、30 或 60 分钟检查一次。')
            c.update(email=email,schedule_id=schedule_id,auto_book=auto_book,
                     interval_seconds=interval,priority_windows=[],auto_login_ack=data.get('auto_login_ack') is True)
            if 'cities' in data:
                choices=selected_cities(data)
                if 'city' in data and data['city']!=choices[0]:
                    raise ValueError('请重新核对面签地点。')
                c.update(cities=choices,city=choices[0])
            elif 'city' in data:
                choices=selected_cities(data)
                c.update(cities=choices,city=choices[0])
            elif same_group and 'cities' in old:
                choices=selected_cities(old)
                c.update(cities=choices,city=choices[0])
            elif same_group and old.get('city'):
                c['city']=old['city']
            dates={k:data.get(k) for k in DATE_FIELDS}
            if detect:
                c.update(detect_only=True,auto_book=False)
                if not any(dates.values()) and same_group:
                    dates={k:old.get(k) for k in DATE_FIELDS}
                if dates['latest_date'] and dates['observation_latest_date'] is None:
                    dates['observation_latest_date']=dates['latest_date']
            c.update(dates)
            validate_config(c)
            password=data.get('password','')
            if not isinstance(password,str) or len(password)>4096: raise ValueError('密码格式不正确。')
            if not password and not same_account:
                raise ValueError('首次连接或更换账户时，请输入密码。')
            # Credential store errors can include backend details. Never relay them to the browser.
            try:
                keys=helper.keychain()
                has_password=bool(password)
                if password:
                    keys.set_password(helper.SERVICE,email,password)
                    if old and email.casefold()!=old['email'].casefold() and keys.get_password(helper.SERVICE,old['email']) is not None:
                        keys.delete_password(helper.SERVICE,old['email'])
                else:
                    has_password=bool(keys.get_password(helper.SERVICE,email))
            except Exception:
                raise RuntimeError('无法访问 Windows 凭据管理器。' if sys.platform=='win32' else '无法访问本机钥匙串。') from None
            if not has_password:
                raise ValueError(f'{system_support.credentials_label()}中没有这个账户的密码，请重新输入。')
            self.enabled=False
            helper.save('resume.json',{'active':False})
            self.persist()
            helper.save('config.json',c)
            if same_group:
                self.account_id=secrets.token_urlsafe(24)
            else:
                self.reset_status()
            self.info.update(current_visit=None,last_earlier_date=None,next_check=None,discovery=None,
                             approval_id=None,can_reschedule=False,rescheduling=False)
            if not self.info.get('receipt'):
                self.info.update(state='idle',message='账户已保存到本机。')
            self.persist()
            self.log('账户与预约偏好已保存。')
            return self.account_id

    def bind_schedule(self,schedule_id):
        """Pin a discovered application once, before checking appointments or saved receipts."""
        with self.lock:
            config=helper.read('config.json')
            if (self.stop_event.is_set() or not self.enabled or self.closing
                    or self.pending_move or config!=self.run_config):
                raise Stopped()
            if (not discovering(config) or config.get('auto_book') is not False
                    or not isinstance(schedule_id,str) or not schedule_id.isascii() or not schedule_id.isdigit()):
                raise ValueError('请重新连接官网账号，核对申请。')
            bound=dict(config,schedule_id=schedule_id)
            validate_config(bound)
            record=helper.read('submission.json')
            if record and receipt_owner(bound)!=helper.read('receipt_owner.json'):
                raise ValueError('这份申请与本机的预约记录不符。请用原账号打开原申请。')
            helper.save('config.json',bound)
            self.run_config=bound.copy()
            self.account_id=secrets.token_urlsafe(24)
            self.info.update(receipt=record,discovery=None)
            return bound

    def start(self,data=None):
        with self.lock:
            self.check_account(data)
            if self.closing: raise ValueError('正在退出 Visy。')
            if self.active(): return
            c=helper.read('config.json')
            if not c: raise ValueError('请先保存账户。')
            if 'reschedule' in c:
                raise ValueError('请重新登录并核对原预约，再授权改签。')
            validate_config(c)
            self.enabled=True
            self.run_config=c.copy()
            self.pending_move=None
            self.stop_event.clear(); self.resume_event.clear(); self.focus_event.clear()
            self.update(state='connecting',message='正在打开预约窗口。',next_check=None,
                        current_visit=None,rescheduling=False)
            self.thread=threading.Thread(target=self._run,args=(c,),daemon=True,name='visa-browser')
            self.thread.start()

    def _run(self,c):
        lock=None
        try:
            lock=system_support.lock_file(helper.PRIVATE/'run.lock')
            with system_support.keep_awake():
                self.log('监控已启动。')
                self.supervise(c)
        except BlockingIOError:
            self.update(state='attention',message='已有另一个预约助手在运行，请关闭旧版本后重试。',next_check=None)
        except Stopped:
            with self.lock:
                if self.info['state'] not in ('success','uncertain'):
                    self.info.update(state='paused',message='监控已暂停。',next_check=None)
            self.log('监控已停止。')
        except Exception:
            if not discovering(self.run_config) and helper.read('submission.json'):
                self.update(state='uncertain',message='已有提交记录，结果需要核实。不会重复预约。',receipt=helper.read('submission.json'),next_check=None)
            else:
                store='Windows 凭据管理器可用' if sys.platform=='win32' else '钥匙串已解锁'
                self.update(state='attention',message=f'无法启动或读取浏览器。请确认 Chrome 已安装、{store}，再重新启动。',next_check=None)
            self.log('运行中断，请查看状态提示。')
        finally:
            try:
                with self.lock:
                    self.pending_move=None
                    self.run_config=None
                    self.enabled=False
                    self.info.update(approval_id=None,can_reschedule=False,rescheduling=False,discovery=None)
                    # Preserve the original unless a later submission now has its own lock.
                    if self.archived_receipt:
                        self.archived_receipt=False
                        original=self._restore_original()
                        if original:
                            self.info['receipt']=original
                    self.persist()
            finally:
                if lock: lock.close()

    def stop(self):
        with self.lock:
            self.enabled=False
            self.pending_move=None
            self.info.update(approval_id=None,can_reschedule=False)
            self.stop_event.set()
            helper.save('resume.json',{'active':False})
            if self.active():
                msg='正在停止；若已提交，将先核实这次结果。'
                if self.info['state'] not in ('success','uncertain'): self.info.update(message=msg)
            elif self.info['state'] not in ('success','uncertain'):
                self.info.update(state='paused',message='监控已暂停。',next_check=None)
            self.persist()

    def request_exit(self):
        with self.lock:
            self.closing=True
            self.stop()

    def wait_for_exit(self):
        # A submission already sent must finish its read-only verification before exit.
        if self.thread: self.thread.join()

    def supervise(self,c):
        crashes=0
        recovery_due=None
        while not self.stop_event.is_set():
            before=self.info.get('last_check')
            try:
                # A browser restart after discovery must reuse the same application.
                if discovering(c) and self.run_config and self.run_config.get('schedule_id'):
                    c=self.run_config.copy()
                Worker(self,c).run()
                if self.info['state'] in ('success','expired','unbooked'):
                    self.enabled=False; self.persist(); return
                if self.stop_event.is_set(): raise Stopped()
                raise RuntimeError('Worker exited unexpectedly')
            except Stopped:
                # Retain the process lock between detection and the approved job.
                with self.lock:
                    if not self.pending_move or not self.enabled:
                        raise
                    c=self._begin_reschedule()
                    crashes=0
                    recovery_due=None
            except Exception:
                if self.stop_event.is_set(): raise Stopped()
                record=None if discovering(self.run_config or c) else helper.read('submission.json')
                if record:
                    state='success' if record.get('status')=='confirmed' else 'uncertain'
                    self.update(state=state,message='浏览器中断，已有预约记录，请核实结果。不会重复提交。',receipt=record,next_check=None)
                    self.alert('receipt',self.info['message']); return
                if self.info['state'] in ('attention','uncertain','verifying','booking','existing'):
                    self.update(state='attention',message='需要人工核实的窗口已中断，请查看后恢复。',next_check=None)
                    self.alert('attention',self.info['message']); return
                if self.info.get('last_check')!=before:
                    crashes=0; recovery_due=None
                crashes+=1
                seconds=(5,30,60,300)[min(crashes-1,3)]
                saved_due=self.info.get('next_check')
                if self.info['state']!='recovering' and isinstance(saved_due,(int,float)) and saved_due>time.time():
                    # Preparation itself makes requests; never prepare before a rate-limit deadline.
                    if self.info['state']=='backoff': saved_due+=120
                    recovery_due=saved_due
                if recovery_due and recovery_due>time.time():
                    helper.save('resume.json',{'active':True,'next_check':recovery_due})
                self.update(state='recovering',message=f'监控意外中断，{seconds} 秒后自动重开浏览器。',next_check=time.time()+seconds)
                self.alert('interruption','监控意外中断，正在自动恢复。请保留预约窗口。')
                if crashes>=3: self.alert('recovery_failed','监控连续恢复失败，仍在自动重试；请检查电脑网络和浏览器。')
                self.recovery_wait(seconds)

    def recovery_wait(self,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.pulse()
            if self.stop_event.wait(min(5,max(0,end-time.monotonic()))): raise Stopped()
        self.pulse()

    @staticmethod
    def _restore_original():
        """Recover a confirmed receipt only for the same application and only before a new submission."""
        path=helper.PRIVATE/'submission.json'
        marker=helper.PRIVATE/'reschedule_owner.json'
        if path.exists() or not marker.exists():
            return None
        config=helper.read('config.json',{})
        if (not config.get('schedule_id') or not config.get('email')
                or config.get('detect_only') is not True or config.get('auto_book') is not False
                or helper.read(marker.name)!=receipt_owner(config)):
            return None
        original=helper.read('reschedule_original.json',{})
        if original.get('status')!='confirmed':
            return None
        (helper.PRIVATE/'reschedule_original.json').replace(path)
        marker.unlink(missing_ok=True)
        return original

    def restore(self):
        # A force quit or power loss can bypass the worker's normal cleanup.
        original=self._restore_original()
        if original:
            self.update(state='paused',message='改签已中断，请重新核对原预约。',receipt=original,next_check=None)
            return
        saved=helper.read('runtime.json',{})
        record=helper.read('submission.json')
        config=helper.read('config.json',{})
        if config.get('detect_only') or 'reschedule' in config:
            if not record or discovering(config):
                self.update(state='paused',message='请重新核对官网预约状态。',next_check=None)
            return
        if record or saved.get('state') in ('attention','uncertain','verifying','booking','success','expired','existing'):
            if saved.get('enabled') and not (record and record.get('status')=='confirmed'):
                self.enabled=True
                self.update(state='uncertain' if record else 'attention',
                    message='上次运行需要人工核实，已保留暂停状态。请查看预约窗口或记录。',next_check=None)
                self.alert('attention',self.info['message'])
            return
        if not saved.get('enabled') and not helper.read('resume.json',{}).get('active'): return
        due=saved.get('next_check')
        if isinstance(due,(int,float)) and due>time.time():
            if saved.get('state')=='backoff': due+=120
            helper.save('resume.json',{'active':True,'next_check':due})
        self.start()
        if saved.get('enabled'): self.alert('service_restart','本地监控服务已重新启动，正在自动恢复。')

    def _offer_reschedule(self,kw):
        """Tie the one-use offer to the exact configuration used to log in."""
        visit=kw.get('current_visit') or {}
        kw['approval_id']=None
        available=kw.get('can_reschedule') is True
        kw['can_reschedule']=False
        c=helper.read('config.json')
        if not c or not c.get('schedule_id') or c!=self.run_config or self.stop_event.is_set():
            return
        # Seeing an existing appointment ends any earlier first-booking authorization.
        c.update(auto_book=False,detect_only=True)
        helper.save('config.json',c)
        self.run_config=c
        if not available or visit.get('city') not in CITIES:
            return
        try:
            slot=datetime.strptime(visit['date']+' '+visit['time'],'%Y-%m-%d %H:%M')
        except (KeyError,ValueError,TypeError):
            return
        if slot.date()<=datetime.now(TZ).date():
            kw['message']='当前预约之前已经没有可选日期。'
            return
        record=helper.read('submission.json')
        if record and not self._matches_receipt(record,visit):
            kw['message']='本机记录和官网预约无法核对，请先确认预约结果。'
            return
        kw.update(approval_id=secrets.token_urlsafe(24),can_reschedule=True,
                  last_earlier_date=(slot.date()-timedelta(days=1)).isoformat())

    @staticmethod
    def _matches_receipt(record,visit):
        return (record.get('status')=='confirmed' and record.get('city')==visit['city']
                and record.get('date')==visit['date']
                and normalize_time(record.get('time') or '')==visit['time'])

    def approve_reschedule(self,data):
        with self.lock:
            visit=self.info.get('current_visit')
            expected={'approved','approval_id','original','earliest_date','latest_date','interval_seconds'}
            if (set(data)-{'observation_latest_date','cities'}!=expected or not self.enabled or not self.active() or self.stop_event.is_set()
                    or self.info['state']!='existing' or not self.info.get('can_reschedule')
                    or not self.info.get('approval_id') or data.get('approval_id')!=self.info['approval_id']
                    or data.get('approved') is not True or data.get('original')!=visit
                    or helper.read('config.json')!=self.run_config):
                raise ValueError('请重新核对当前账号和原预约后再授权。')
            try:
                first=date.fromisoformat(data['earliest_date'])
                last=date.fromisoformat(data['latest_date'])
                cutoff=date.fromisoformat(data.get('observation_latest_date',data['latest_date']))
            except (KeyError,ValueError,TypeError):
                raise ValueError('请选择最早和最晚可接受的面签日期。') from None
            if not datetime.now(TZ).date()<=first<=last<date.fromisoformat(visit['date']):
                raise ValueError('请选择从今天起、早于当前预约的日期范围。')
            if cutoff<last:
                raise ValueError('观测截止日期不能早于最晚可接受日期。')
            interval=data.get('interval_seconds')
            if type(interval) is not int or interval not in (300,900,1800,3600):
                raise ValueError('请选择每 5、15、30 或 60 分钟检查一次。')
            # Old clients can only move at the original post. A cross-city move needs explicit selection.
            choices=selected_cities(data) if 'cities' in data else [visit['city']]
            config=dict(self.run_config,cities=choices,city=choices[0],
                        earliest_date=first.isoformat(),latest_date=last.isoformat(),
                        observation_latest_date=cutoff.isoformat(),interval_seconds=interval,priority_windows=[])
            validate(config)
            record=helper.read('submission.json')
            if record and not self._matches_receipt(record,visit):
                raise ValueError('已有提交需要核实，不能启动改签。')
            self.update(state='connecting',message='正在重新核对原预约，准备监控更早日期。',next_check=None)
            self.pending_move=(config,visit.copy(),record)
            self.stop_event.set()

    def _begin_reschedule(self):
        saved,visit,record=self.pending_move
        self.pending_move=None
        if (helper.read('config.json')!=self.run_config or helper.read('submission.json')!=record
                or self.info.get('current_visit')!=visit or self.info.get('state')!='connecting'):
            raise Stopped()
        # On disk the configuration permits detection only. Approval lives in this worker.
        helper.save('config.json',saved)
        if record:
            # Save ownership before the atomic rename. Approval itself stays in memory.
            helper.save('reschedule_owner.json',receipt_owner(saved))
            (helper.PRIVATE/'submission.json').replace(helper.PRIVATE/'reschedule_original.json')
            self.archived_receipt=True
        helper.save('resume.json',{'active':False})
        self.run_config=saved
        self.account_id=secrets.token_urlsafe(24)
        self.stop_event.clear(); self.resume_event.clear(); self.focus_event.clear()
        self.update(state='connecting',message='正在核对原预约。',rescheduling=True,receipt=None,next_check=None)
        self.log('已授权自动改签，正在检查指定范围内更早的面签日期。')
        live=dict(saved,reschedule=visit)
        del live['detect_only']
        return live

    def resume(self):
        if self.active(): self.resume_event.set()
        else: self.start()

    def clear_rejected(self,data):
        with self.lock:
            if self.active(): raise ValueError('请先停止监控再处理预约记录。')
            if data.get('confirmed_not_booked') is not True: raise ValueError('必须先在官网确认没有预约成功。')
            record=helper.read('submission.json')
            if record:
                config=helper.read('config.json')
                if discovering(config) or (helper.read('receipt_owner.json') and not config):
                    raise ValueError('请先连接原账号并核对原申请。')
                if record.get('status')=='confirmed':
                    raise ValueError('已确认的预约不能解除提交保护。')
                helper.save('last_submission.json',record); (helper.PRIVATE/'submission.json').unlink()
                (helper.PRIVATE/'receipt_owner.json').unlink(missing_ok=True)
            original=self._restore_original() if record and record.get('operation')=='reschedule' else None
            self.info.update(receipt=original,state='paused',message='已按你的核实结果解除提交锁。请重新核对预约。')

class Server(ThreadingHTTPServer):
    # SO_REUSEADDR on Windows also permits other local processes to bind this port.
    allow_reuse_address=sys.platform!='win32'
    daemon_threads=True
    def __init__(self,address,controller):
        self.ctrl=controller; self.session=secrets.token_urlsafe(32); self.csrf=secrets.token_urlsafe(32)
        self.instance=secrets.token_urlsafe(16)
        super().__init__(address,Handler)
        self.ctrl.origin=f'http://127.0.0.1:{self.server_port}'

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    @property
    def origin(self): return f'http://127.0.0.1:{self.server.server_port}'

    def respond(self,code,body,kind='application/json; charset=utf-8',cookie=False):
        if isinstance(body,dict): body=json.dumps(body,ensure_ascii=False).encode()
        elif isinstance(body,str): body=body.encode()
        self.send_response(code)
        self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
        if cookie: self.send_header('Set-Cookie',f'visa_session={self.server.session}; HttpOnly; SameSite=Strict; Path=/')
        self.end_headers(); self.wfile.write(body)

    def host_ok(self): return self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}'
    def authorized(self):
        try:
            cookies=SimpleCookie(self.headers.get('Cookie',''))
            return secrets.compare_digest(cookies['visa_session'].value,self.server.session)
        except (KeyError,ValueError): return False

    def do_GET(self):
        if not self.host_ok(): return self.respond(403,{'error':'仅允许本机访问。'})
        if self.path=='/health': return self.respond(200,{'app':'toronto-visa-helper','instance':self.server.instance})
        if self.path=='/':
            if self.headers.get('Sec-Fetch-Site')=='cross-site': return self.respond(403,{'error':'请从本地应用打开。'})
            html=(ROOT/'web/index.html').read_text(encoding='utf-8').replace('__CSRF__',self.server.csrf)
            return self.respond(200,html,'text/html; charset=utf-8',cookie=True)
        static={'/'+name:(name,'text/javascript; charset=utf-8')
                for name in ('app.js','controls.js','effects.js','history.js')}
        static['/icons/visy.png']=('visy.png','image/png')
        static['/style.css']=('style.css','text/css; charset=utf-8')
        if self.path in static:
            name,mime=static[self.path]
            asset=ROOT/'web'/name
            if not asset.is_file(): return self.respond(404,{'error':'未找到文件。'})
            return self.respond(200,asset.read_bytes(),mime)
        if not self.authorized(): return self.respond(401,{'error':'连接已更新，请刷新应用。'})
        if self.path=='/api/status': return self.respond(200,self.server.ctrl.snapshot())
        if self.path in ('/api/observations','/api/observations.csv'):
            with self.server.ctrl.lock:
                c=helper.read('config.json')
                if not c or not c.get('schedule_id') or not c.get('earliest_date'): return self.respond(200,{'changes':[]})
                store=Observations(helper.PRIVATE)
                csv=self.path.endswith('.csv')
                body=store.export_csv(c) if csv else store.summary(c)
            if csv: return self.respond(200,body,'text/csv; charset=utf-8')
            return self.respond(200,body)
        return self.respond(404,{'error':'未找到页面。'})

    def do_POST(self):
        if not self.host_ok() or not self.authorized() or self.headers.get('Origin')!=self.origin or not secrets.compare_digest(self.headers.get('X-CSRF-Token',''),self.server.csrf):
            return self.respond(403,{'error':'请求验证失败，请刷新本地应用。'})
        if self.headers.get('Content-Type','').split(';')[0]!='application/json': return self.respond(415,{'error':'请求格式不支持。'})
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<=size<=16384: return self.respond(413,{'error':'请求过大。'})
            data=json.loads(self.rfile.read(size) or '{}')
            if not isinstance(data,dict): raise ValueError('请求格式不正确。')
            ctrl=self.server.ctrl
            result={'ok':True}
            # Reject stale actions across tabs before resuming, clearing a lock or forgetting a group.
            with ctrl.lock:
                version=self.headers.get('X-Visy-Account')
                if version is not None:
                    ctrl.check_account({'account_id':version})
                if self.path=='/api/config': result['account_id']=ctrl.configure(data)
                elif self.path=='/api/start': ctrl.start(data)
                elif self.path=='/api/stop': ctrl.stop()
                elif self.path=='/api/reschedule': ctrl.approve_reschedule(data)
                elif self.path=='/api/resume': ctrl.resume()
                elif self.path=='/api/focus':
                    if not ctrl.active(): raise ValueError('预约窗口尚未打开。请先启动或核实预约。')
                    ctrl.focus_event.set()
                elif self.path=='/api/resolve': ctrl.clear_rejected(data)
                elif self.path=='/api/forget': ctrl.forget()
                elif self.path=='/api/quit': ctrl.request_exit()
                else: return self.respond(404,{'error':'未找到操作。'})
            try:
                return self.respond(200,result)
            finally:
                if self.path=='/api/quit':
                    def shutdown():
                        ctrl.wait_for_exit()
                        self.server.shutdown()
                    threading.Thread(target=shutdown,daemon=True).start()
        except ValueError as e: return self.respond(400,{'error':str(e)})
        except Exception:
            store=' Windows 凭据管理器' if sys.platform=='win32' else '钥匙串'
            return self.respond(500,{'error':f'操作未完成。请检查{store}权限或本地环境后重试；密码不会写入日志。'})

def local_server(controller):
    try:
        return Server(('127.0.0.1',PORT),controller)
    except OSError as error:
        if error.errno!=errno.EADDRINUSE and getattr(error,'winerror',None)!=10048: raise
        return Server(('127.0.0.1',PORT+1),controller)

def main():
    os.umask(0o077); helper.ensure_private()
    parser=argparse.ArgumentParser(); parser.add_argument('--open',action='store_true'); args=parser.parse_args()
    try: lock=system_support.lock_file(helper.PRIVATE/'app.lock')
    except BlockingIOError:
        meta=helper.read('server.json',{})
        port=meta.get('port',PORT)
        if port not in (PORT,PORT+1) or not meta.get('instance'): return
        origin=f'http://127.0.0.1:{port}'
        try:
            with urlopen(origin+'/health',timeout=2) as r: live=json.load(r)
            if live.get('instance')==meta['instance'] and args.open: webbrowser.open(origin+'/')
        except Exception: pass
        return
    server=local_server(Controller())
    helper.save('server.json',{'port':server.server_port,'pid':os.getpid(),'instance':server.instance})
    url=server.ctrl.origin+'/'
    if args.open: threading.Timer(.5,lambda:webbrowser.open(url)).start()
    helper.console(f'Visy: {url}')
    server.ctrl.restore()
    done=threading.Event()
    threading.Thread(target=server.ctrl.watchdog,args=(done,),daemon=True,name='visa-watchdog').start()
    try: server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt: server.ctrl.request_exit()
    finally:
        done.set()
        server.ctrl.wait_for_exit()
        server.server_close(); lock.close()

if __name__=='__main__': main()
