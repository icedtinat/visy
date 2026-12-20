'use strict';
const $=id=>document.getElementById(id);
let csrf=document.querySelector('meta[name="csrf-token"]').content;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let current=null,editing=false,formReady=false,busy=false,quitting=false,lastRender="";
const timefmt=new Intl.DateTimeFormat('zh-CN',{timeZone:'America/Toronto',hour:'2-digit',minute:'2-digit',hour12:false});
function toast(msg,error=false){$('toast').textContent=msg;$('toast').classList.toggle('error',error);$('toast').hidden=false;}
let reconnecting=null,connectionLost=false;
async function renewSession(){
  if(!reconnecting)reconnecting=(async()=>{
    const r=await fetch('/',{credentials:'same-origin',cache:'no-store'});
    if(!r.ok)throw Error('本地助手暂未响应');
    const doc=new DOMParser().parseFromString(await r.text(),'text/html');
    const token=doc.querySelector('meta[name="csrf-token"]')?.content;
    if(!token)throw Error('本地连接验证失败');
    csrf=token;
  })().finally(()=>{reconnecting=null;});
  return reconnecting;
}
async function api(path,data,retry=true){
  const r=await fetch('/api/'+path,{method:data===undefined?'GET':'POST',credentials:'same-origin',headers:data===undefined?{}:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:data===undefined?undefined:JSON.stringify(data)});
  if(retry&&(r.status===401||r.status===403)){
    await renewSession();
    if(data===undefined)return api(path,undefined,false);
    throw Error('本地连接已恢复，请再点击一次。');
  }
  const value=await r.json();if(!r.ok)throw Error(value.error||'请求未完成');return value;
}
async function action(name,data={}){if(busy)return;busy=true;try{await api(name,data);$('toast').hidden=true;await refresh();}catch(e){toast(e.message,true);}finally{busy=false;}}
function btn(action,label,primary=false){return `<button class="btn ${primary?'primary':''}" data-action="${action}">${label}</button>`;}
function facts(c){return `<div class="facts"><div><label>领馆</label><strong>Toronto · 多伦多</strong></div><div><label>签证</label><strong>B2</strong></div><div><label>最晚面签</label><strong>${esc(c.latest_date||'2027-01-31')}</strong></div></div>`;}
function showForm(s){$('setup').hidden=false;$('dashboard').hidden=true;if(!formReady){const c=s.config||{};$('email').value=c.email||'';$('password').value='';$('earliest').value=c.earliest_date||'2026-12-11';$('latest').value=c.latest_date||'2027-01-31';$('interval').value=c.interval_seconds||1800;$('auto-ack').checked=!!c.auto_login_ack;$('password').required=!s.configured;$('form-title').textContent=s.configured?'账户与预约偏好':'把等位置这件事，交给它。';$('password-hint').textContent=s.configured?'留空保留已保存的密码；填写新密码将更新钥匙串。':'密码只发送给本机服务，并存入 macOS 钥匙串。';$('save').textContent=s.configured?'保存并恢复监控':'保存账户并开始监控';$('cancel-edit').hidden=!s.configured;$('forget').hidden=!s.configured;formReady=true;}$('save').disabled=busy||s.running;}
function render(s){current=s;const fingerprint=JSON.stringify({s,editing});if(fingerprint===lastRender){tick();return;}lastRender=fingerprint;$('connection').textContent=['attention','uncertain','verifying'].includes(s.state)?'本机运行 · 监控等待处理':s.running?'本机运行 · 监控已启动':'本机运行 · 监控未启动';$('nav-settings').classList.toggle('nav-active',editing);$('nav-home').classList.toggle('nav-active',!editing);if(!s.configured||editing){showForm(s);return;}$('setup').hidden=true;$('dashboard').hidden=false;const state=s.state,c=s.config;let html='<div class="eyebrow">TORONTO / B2</div>';let actions='';
if(state==='success'){html+='<div class="bigicon">✓</div><h1>约到了，监控已停止。</h1><p>官网已确认匹配的日期、时间和领馆。</p>';}else if(state==='uncertain'||state==='verifying'){html+='<h1>先核实这次预约的结果</h1><p>'+esc(s.message)+'</p>';}else if(state==='booking'){html+='<h1>找到位置，正在自动预约</h1><p>'+esc(s.message)+'</p>';}else if(state==='reconnecting'){html+='<h1>登录过期，正在自动恢复</h1><p>'+esc(s.message)+'</p><ul class="steps"><li><b>✓</b>识别会话过期</li><li><b>◌</b>从钥匙串读取凭据并重新登录</li><li><b>○</b>恢复多伦多日历检查</li></ul>';}else if(state==='attention'){html+='<h1>这一步，需要你处理</h1><div class="callout amber">'+esc(s.message)+'</div><p>在预约窗口完成登录后会自动恢复。其他问题处理完可点“已处理，继续”。</p>';}else if(state==='expired'){html+='<h1>目标日期范围已结束</h1><p>已停止监控，没有自动扩大日期或城市范围。</p>';}else if(state==='paused'||state==='idle'){html+='<h1>准备好时，继续找位置。</h1><p>'+esc(s.message)+'</p><div class="hero"><div class="state">Ⅱ　监控未运行</div><h2>随时开始</h2>'+facts(c)+'</div>';}else if(state==='recovering'){html+='<h1>监控中断，正在自动恢复</h1><p>'+esc(s.message)+'</p><div class="hero"><div class="state">自动恢复中</div><h2><span id="countdown">—</span><small>后重开浏览器</small></h2>'+facts(c)+'</div>';}else if(state==='retrying'){html+='<h1>页面加载未完成，正在自动重试</h1><p>'+esc(s.message)+'</p><div class="hero"><div class="state">◷　短暂重试等待</div><h2><span id="countdown">—</span><small>后再次尝试</small></h2>'+facts(c)+'</div>';}else if(state==='backoff'){html+='<h1>'+(/网站|限流/.test(s.message)?'网站繁忙，先等一会儿':'连接暂时中断，稍后重试')+'</h1><p>'+esc(s.message)+'</p><div class="hero"><div class="state">◷　退避等待中</div><h2><span id="countdown">—</span><small>后再次尝试</small></h2>'+facts(c)+'</div>';}else if(state==='monitoring'||state==='scheduled'){html+='<h1>正在为你寻找更早的日期</h1><div class="hero"><div class="state"><span class="dot"></span>'+ (state==='scheduled'?'等待检查 · 届时自动登录':'监控中 · 登录有效') +'</div><h2><span id="countdown">—</span><small>后再次检查</small></h2><p>'+esc(s.message)+'</p>'+facts(c)+'</div>';}else{html+='<h1>正在检查你的预约账户</h1><p>'+esc(s.message)+'</p><ul class="steps"><li><b>◌</b>连接官方预约网站</li><li><b>○</b>检查多伦多面签日期</li></ul>'+facts(c);}
if(s.receipt){const r=s.receipt;html+=`<div class="receipt"><header>${state==='success'?'官网确认的预约':'已保存的提交记录 · 尚待核实'}</header><h2>${esc(r.date)}</h2><p>${esc(r.time)} · ${esc(r.city)} · 多伦多时间</p></div>`;}
if(state==='success'){actions=btn(s.running?'focus':'resume','查看／核实官网预约',true)+(s.running?btn('stop','关闭预约窗口'):'');}
else if(['uncertain','verifying'].includes(state)){actions=btn('resume','重新核实',true)+(s.running?btn('focus','打开官网窗口')+btn('stop','停止核实'):btn('resolve','已确认未预约，解除提交锁'));}
else if(state==='attention'){actions=s.running?btn('focus','打开预约窗口',true)+btn('resume','已处理，继续')+btn('stop','暂停监控'):btn('start','重新启动',true)+btn('settings','更新账户');}
else if(state==='booking'){actions='<span class="note">正在提交并核实，普通确认会自动完成。</span>';}
else if(state==='expired'){actions=btn('settings','修改日期范围',true);}
else{actions=s.running?btn('stop','暂停监控')+btn('focus','查看预约窗口'):btn('start','开始监控',true)+btn('settings','账户与偏好');}
html+='<div class="actions">'+actions+'</div>';html+='<div class="timeline"><h3>最近动态</h3>'+(s.logs.length?s.logs.slice(-7).reverse().map(l=>`<div class="row"><time>${esc(timefmt.format(new Date(l.at)))}</time><span>${esc(l.message)}</span></div>`).join(''):'<div class="activity-empty">启动后，检查与预约进展会显示在这里。</div>')+'</div>';
$('dashboard').innerHTML=html;tick();}
function tick(){const el=$('countdown');if(el&&current?.next_check){let n=Math.max(0,Math.ceil(current.next_check-Date.now()/1000));el.textContent=n>=3600?`${Math.floor(n/3600)}:${String(Math.floor(n%3600/60)).padStart(2,'0')}:${String(n%60).padStart(2,'0')}`:`${Math.floor(n/60)}:${String(n%60).padStart(2,'0')}`;}}
async function refresh(){try{const s=await api('status');if(connectionLost){connectionLost=false;$('toast').hidden=true;lastRender='';}render(s);}catch(e){connectionLost=true;$('connection').textContent=quitting?'应用已退出':'正在重新连接本地服务';if(!quitting)toast('正在自动重连本地助手；连接恢复后会自动更新监控状态。',true);}}
async function settings(){if(current?.running){await action('stop');toast('正在暂停监控。停止后即可保存修改。');}editing=true;formReady=false;render(current);}
$('nav-settings').onclick=settings;$('nav-home').onclick=()=>{editing=false;render(current);};$('cancel-edit').onclick=()=>{editing=false;render(current);};
$('dashboard').addEventListener('click',async e=>{const b=e.target.closest('[data-action]');if(!b)return;const cmd=b.dataset.action;if(cmd==='settings')return settings();if(cmd==='resolve'){$('resolve-check').checked=false;$('resolve-confirm').disabled=true;return $('resolve-dialog').showModal();}await action(cmd);});
$('account-form').addEventListener('submit',async e=>{e.preventDefault();if(busy)return;busy=true;$('save').disabled=true;toast('正在保存到本机钥匙串。若 macOS 弹出权限提示，请在本机处理。');try{const data={email:$('email').value,password:$('password').value,earliest_date:$('earliest').value,latest_date:$('latest').value,interval_seconds:Number($('interval').value),auto_login_ack:$('auto-ack').checked};await api('config',data);$('password').value='';data.password='';editing=false;formReady=false;await api('start',{});$('toast').hidden=true;await refresh();}catch(err){toast(err.message,true);}finally{busy=false;$('save').disabled=!!current?.running;}});
$('forget').onclick=async()=>{if(!confirm('从本机钥匙串移除这个助手保存的密码？'))return;await action('forget');editing=false;formReady=false;await refresh();};
$('resolve-check').onchange=()=>{$('resolve-confirm').disabled=!$('resolve-check').checked;};$('resolve-cancel').onclick=()=>$('resolve-dialog').close();$('resolve-confirm').onclick=async()=>{if(!$('resolve-check').checked)return;await action('resolve',{confirmed_not_booked:true});$('resolve-dialog').close();};
$('quit').onclick=async()=>{if(current?.running&&!confirm('退出应用将停止监控。若预约已提交，会先核实结果。确定退出？'))return;try{await api('quit',{});quitting=true;toast('正在退出应用。之后可双击“早一点.app”重新打开。');}catch(e){toast(e.message,true);}};
setInterval(()=>{if(!quitting)refresh();},2000);setInterval(tick,1000);refresh();

const observationTime=new Intl.DateTimeFormat('zh-CN',{timeZone:'America/Toronto',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
async function loadObservations(){
  if(quitting)return;
  try{
    const s=await api('observations');const panel=$('observations');
    if(s.successful_checks===undefined){panel.hidden=true;return;}
    panel.hidden=false;
    const recent=(s.recent||[]).slice(0,8);
    const kinds={baseline:'初始记录',new:'新出现',reappeared:'再次出现',removed:'已消失'};
    const weekdays=['周一','周二','周三','周四','周五','周六','周日'];
    const rows=(s.hourly||[]).filter(h=>h.checks>=3).sort((a,b)=>b.target_hits/b.checks-a.target_hits/a.checks || b.hits/b.checks-a.hits/a.checks).slice(0,8);
    panel.innerHTML='<h2>名额观测记录</h2><p class="note">观测至 2027-12-31；仅预约 2027-02-15（含）以前。记录的是本机发现时间，初次读取不算新放号。</p>'+`<div class="facts"><div><label>成功检查</label><strong>${s.successful_checks} 次</strong></div><div><label>覆盖天数</label><strong>${s.sample_days} 天</strong></div><div><label>新出现的日期</label><strong>${s.new_dates}</strong></div><div><label>符合目标的新日期</label><strong>${s.target_new_dates}</strong></div></div>`+
    '<div class="note">'+(s.sufficient?'已有跨日样本，可初步比较发现比例；仍不能据此保证放号时刻。':'样本仍少，暂不推断重点时段。首次看到的日期不计入新增统计。')+'</div>'+
    (recent.length?'<table><thead><tr><th>发现时间（多伦多）</th><th>面签日期</th><th>观测</th></tr></thead><tbody>'+recent.map(r=>`<tr><td>${esc(observationTime.format(new Date(r.observed)))}</td><td>${esc(r.day)}${r.target?' · 符合目标':''}</td><td>${esc(kinds[r.kind])}${r.gap_seconds>7200?' · 间隔较长':''}</td></tr>`).join('')+'</tbody></table>':'<div class="activity-empty">记录已启用，等待下一次日历检查。没有观察到名额时也会记录检查次数。</div>')+
    '<details><summary>按星期和小时查看样本</summary><p class="note">每行至少 3 次成功检查；分母是该时段的检查次数。超过 2 小时的观测间隔不计入时段发现率。</p>'+
    (rows.length?'<table><thead><tr><th>当地时段</th><th>检查次数</th><th>发现新日期的检查</th><th>发现目标日期的检查</th></tr></thead><tbody>'+rows.map(r=>`<tr><td>${weekdays[r.weekday]} ${String(r.hour).padStart(2,'0')}:00</td><td>${r.checks}</td><td>${r.hits}/${r.checks}</td><td>${r.target_hits}/${r.checks}</td></tr>`).join('')+'</tbody></table>':'<p class="note">还没有达到展示所需的时段样本。</p>')+'</details><a href="/api/observations.csv" download="toronto-observations.csv">下载名额观测记录 CSV ↗</a>';
  }catch(e){/* Monitoring stays independent of statistics display. */}
}
loadObservations();setInterval(loadObservations,30000);
