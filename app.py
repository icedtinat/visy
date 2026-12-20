#!/usr/bin/env python3
"""Loopback-only desktop companion. No credentials in URLs, logs or browser storage."""
import argparse
import fcntl
import json
import os
import secrets
import subprocess
import threading
import time
import webbrowser
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen
import helper
from core import TZ, validate
from engine import Worker, Stopped, ACK_TEXT
from observations import Observations

PORT=28471
ROOT=Path(__file__).resolve().parent

class Controller:
    def __init__(self):
        self.lock=threading.RLock()
        self.stop_event=threading.Event(); self.resume_event=threading.Event(); self.focus_event=threading.Event()
        self.thread=None; self.caffeine=None
        self.enabled=False
        self.last_pulse=time.time()
        self.alert_times={}
        self.info={'state':'idle','message':'连接账户后即可开始监控。','next_check':None,'last_check':None,'receipt':helper.read('submission.json'),'logs':[]}
        if self.info['receipt']:
            self.info.update(state='success' if self.info['receipt'].get('status')=='confirmed' else 'uncertain',message='发现已保存的预约记录。启动后仅核实结果，不会重复提交。')

    def update(self,**kw):
        with self.lock:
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
                self.alert('stalled','监控已超过两分钟没有响应，请查看早一点。为避免重复提交，未启动第二个任务。')
            elif self.enabled and state in ('attention','uncertain'):
                self.alert('attention',self.info['message'])

    def log(self,message):
        entry={'at':datetime.now(TZ).isoformat(),'message':message}
        with self.lock: self.info['logs']=(self.info['logs']+[entry])[-50:]
        with (helper.PRIVATE/'activity.jsonl').open('a') as f:
            os.chmod(f.name,0o600); f.write(json.dumps(entry,ensure_ascii=False)+'\n')

    def active(self): return self.thread is not None and self.thread.is_alive()

    def snapshot(self):
        with self.lock:
            c=helper.read('config.json',{})
            return {**self.info,'logs':list(self.info['logs']),'running':self.active(),
                    'configured':bool(c),'config':{k:c.get(k) for k in ('email','earliest_date','latest_date','interval_seconds','auto_login_ack')},
                    'origin':'http://127.0.0.1:'+str(PORT)}

    def configure(self,data):
        with self.lock:
            if self.active(): raise ValueError('请先暂停监控，再修改账户或日期。')
            email=str(data.get('email','')).strip()
            if len(email)>254 or not email or '@' not in email: raise ValueError('请填写有效的美签登录邮箱。')
            old=helper.read('config.json',{})
            c=json.loads((ROOT/'config.example.json').read_text())
            c.update(email=email,earliest_date=data.get('earliest_date',c['earliest_date']),
                     latest_date=data.get('latest_date',c['latest_date']),interval_seconds=int(data.get('interval_seconds',1800)),
                     auto_login_ack=data.get('auto_login_ack') is True)
            validate(c)
            password=data.get('password','')
            if not isinstance(password,str) or len(password)>4096: raise ValueError('密码格式不正确。')
            if password:
                helper.keychain().set_password(helper.SERVICE,email,password)
            elif old.get('email')!=email or not helper.keychain().get_password(helper.SERVICE,email):
                raise ValueError('首次连接或更换账户时，请输入密码。')
            helper.save('config.json',c)
            self.info.update(state='idle',message='账户已保存到本机，点击“开始监控”即可运行。')
            self.log('账户与预约偏好已保存。')

    def start(self):
        with self.lock:
            if self.active(): return
            c=helper.read('config.json')
            if not c: raise ValueError('请先保存账户。')
            validate(c)
            self.enabled=True
            self.stop_event.clear(); self.resume_event.clear(); self.focus_event.clear()
            self.update(state='connecting',message='正在打开预约窗口。',next_check=None)
            self.thread=threading.Thread(target=self._run,args=(c,),daemon=True,name='visa-browser')
            self.thread.start()

    def _run(self,c):
        lock=(helper.PRIVATE/'run.lock').open('a')
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.caffeine=subprocess.Popen(['/usr/bin/caffeinate','-i'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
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
            if helper.read('submission.json'):
                self.update(state='uncertain',message='已有提交记录，结果需要核实。不会重复预约。',receipt=helper.read('submission.json'),next_check=None)
            else:
                self.update(state='attention',message='无法启动或读取浏览器。请确认 Chrome 已安装、钥匙串已解锁，再重新启动。',next_check=None)
            self.log('运行中断，请查看状态提示。')
        finally:
            if self.caffeine:
                self.caffeine.terminate(); self.caffeine=None
            lock.close()

    def stop(self):
        with self.lock:
            self.enabled=False
            self.stop_event.set()
            helper.save('resume.json',{'active':False})
            if self.active():
                msg='正在停止；若已提交，将先核实这次结果。'
                if self.info['state'] not in ('success','uncertain'): self.info.update(message=msg)
            elif self.info['state'] not in ('success','uncertain'):
                self.info.update(state='paused',message='监控已暂停。',next_check=None)
            self.persist()

    def supervise(self,c):
        crashes=0
        recovery_due=None
        while not self.stop_event.is_set():
            before=self.info.get('last_check')
            try:
                Worker(self,c).run()
                if self.info['state'] in ('success','expired'):
                    self.enabled=False; self.persist(); return
                if self.stop_event.is_set(): raise Stopped()
                raise RuntimeError('Worker exited unexpectedly')
            except Stopped: raise
            except Exception:
                if self.stop_event.is_set(): raise Stopped()
                record=helper.read('submission.json')
                if record:
                    state='success' if record.get('status')=='confirmed' else 'uncertain'
                    self.update(state=state,message='浏览器中断，已有预约记录，请核实结果。不会重复提交。',receipt=record,next_check=None)
                    self.alert('receipt',self.info['message']); return
                if self.info['state'] in ('attention','uncertain','verifying','booking'):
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

    def restore(self):
        saved=helper.read('runtime.json',{})
        record=helper.read('submission.json')
        if record or saved.get('state') in ('attention','uncertain','verifying','booking','success','expired'):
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

    def resume(self):
        if self.active(): self.resume_event.set()
        else: self.start()

    def clear_rejected(self,data):
        with self.lock:
            if self.active(): raise ValueError('请先停止监控再处理预约记录。')
            if data.get('confirmed_not_booked') is not True: raise ValueError('必须先在官网确认没有预约成功。')
            record=helper.read('submission.json')
            if record:
                helper.save('last_submission.json',record); (helper.PRIVATE/'submission.json').unlink()
            self.info.update(receipt=None,state='paused',message='已按你的核实结果解除提交锁。可重新启动监控。')

class Server(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,controller):
        self.ctrl=controller; self.session=secrets.token_urlsafe(32); self.csrf=secrets.token_urlsafe(32)
        self.instance=secrets.token_urlsafe(16)
        super().__init__(address,Handler)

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
            html=(ROOT/'web/index.html').read_text().replace('__CSRF__',self.server.csrf)
            return self.respond(200,html,'text/html; charset=utf-8',cookie=True)
        static={'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8')}
        if self.path in static:
            name,mime=static[self.path]; return self.respond(200,(ROOT/'web'/name).read_bytes(),mime)
        if not self.authorized(): return self.respond(401,{'error':'连接已更新，请刷新应用。'})
        if self.path=='/api/status': return self.respond(200,self.server.ctrl.snapshot())
        if self.path in ('/api/observations','/api/observations.csv'):
            c=helper.read('config.json')
            if not c: return self.respond(200,{})
            store=Observations(helper.PRIVATE)
            if self.path.endswith('.csv'):
                return self.respond(200,store.export_csv(c),'text/csv; charset=utf-8')
            return self.respond(200,store.summary(c))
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
            if self.path=='/api/config': ctrl.configure(data)
            elif self.path=='/api/start': ctrl.start()
            elif self.path=='/api/stop': ctrl.stop()
            elif self.path=='/api/resume': ctrl.resume()
            elif self.path=='/api/focus':
                if not ctrl.active(): raise ValueError('预约窗口尚未打开。请先启动或核实预约。')
                ctrl.focus_event.set()
            elif self.path=='/api/resolve': ctrl.clear_rejected(data)
            elif self.path=='/api/forget':
                if ctrl.active(): raise ValueError('请先停止监控。')
                c=helper.read('config.json')
                if c:
                    helper.keychain().delete_password(helper.SERVICE,c['email'])
                    (helper.PRIVATE/'config.json').unlink()
                ctrl.update(state='idle',message='凭据已从钥匙串移除。')
            elif self.path=='/api/quit':
                ctrl.stop()
                def shutdown():
                    if ctrl.thread: ctrl.thread.join(timeout=60)
                    if not ctrl.active(): self.server.shutdown()
                threading.Thread(target=shutdown,daemon=True).start()
            else: return self.respond(404,{'error':'未找到操作。'})
            return self.respond(200,{'ok':True})
        except ValueError as e: return self.respond(400,{'error':str(e)})
        except Exception: return self.respond(500,{'error':'操作未完成。请检查钥匙串权限或本地环境后重试；密码不会写入日志。'})

def main():
    os.umask(0o077); helper.PRIVATE.mkdir(mode=0o700,exist_ok=True); os.chmod(helper.PRIVATE,0o700)
    parser=argparse.ArgumentParser(); parser.add_argument('--open',action='store_true'); args=parser.parse_args()
    lock=(helper.PRIVATE/'app.lock').open('a')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        meta=helper.read('server.json',{})
        try:
            with urlopen(f'http://127.0.0.1:{PORT}/health',timeout=2) as r: live=json.load(r)
            if live.get('instance')==meta.get('instance') and args.open: webbrowser.open(f'http://127.0.0.1:{PORT}/')
        except Exception: pass
        return
    server=Server(('127.0.0.1',PORT),Controller())
    helper.save('server.json',{'port':PORT,'pid':os.getpid(),'instance':server.instance})
    if args.open: threading.Timer(.5,lambda:webbrowser.open(f'http://127.0.0.1:{PORT}/')).start()
    print(f'本地应用：http://127.0.0.1:{PORT}/',flush=True)
    server.ctrl.restore()
    done=threading.Event()
    threading.Thread(target=server.ctrl.watchdog,args=(done,),daemon=True,name='visa-watchdog').start()
    try: server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt: server.ctrl.stop()
    finally:
        done.set()
        server.server_close(); lock.close()

if __name__=='__main__': main()
