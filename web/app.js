'use strict';

const $ = id => document.getElementById(id);
const root = document.documentElement;
const t = (zh, en) => root.lang === 'en' ? en : zh;
const show = (id, visible) => { $(id).hidden = !visible; };
const set = (id, text) => { $(id).textContent = text; };
const time = iso => new Date(iso).toLocaleTimeString('en-GB', {
  hour:'2-digit', minute:'2-digit', timeZone:'America/Toronto'
});
const dateIds = ['earliest','latest','through'];
let csrf = document.querySelector('meta[name="csrf-token"]').content;
let current, page, pageKey, formKey, pending, records, refreshing, renewal;
let busy = false, quitting = false, stopped = false, waitingForStop = false, historyVersion = 0;

// Use the service's platform, even if the browser reports a different operating system.
const windows = () => current?.platform === 'win32';
const vaultError = () => windows() ? 'Check your password and access to Windows Credential Manager.' :
  'Unlock Keychain and check your password.';
function localText(zh, en) {
  const device = windows() ? t('Windows 电脑', 'PC') : 'Mac';
  const vault = windows() ? t(' Windows 凭据管理器', 'Windows Credential Manager') : t('本机钥匙串', 'Keychain');
  return t(zh, en).replaceAll('{device}', device).replaceAll('{vault}', vault);
}

function preferences(key, value) {
  // Only appearance and language go into browser storage.
  try {
    if (value) localStorage.setItem('visy.' + key, value);
    return localStorage.getItem('visy.' + key);
  } catch { return null; }
}
root.lang = preferences('language') === 'en' ? 'en' : 'zh-CN';
root.dataset.theme = preferences('theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
const translations = Array.from(document.querySelectorAll('[data-en]'), el => [el, el.textContent]);
function translateLabels() {
  for (const [el, zh] of translations) el.textContent = localText(zh, el.dataset.en);
}
function translate() {
  document.title = t('Visy · 加拿大美签面谈助手','Visy · U.S. Visa Interviews In Canada');
  translateLabels();
  window.paintVisyIcons();
  if (current && !stopped) {
    render(current, true);
    window.drawHistory(records, current.today);
    if (page === 'account') accountHints();
    if (!$('date-error').hidden) showDateError();
  }
  window.syncVisyControls();
}
document.querySelector('[data-lang]').onclick = () => {
  root.lang = t('en','zh-CN');
  preferences('language', root.lang);
  translate();
};
document.querySelector('[data-theme-toggle]').onclick = () => {
  root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
  preferences('theme', root.dataset.theme);
  window.paintVisyIcons();
};

function warn(msg) {
  set('toast', msg);
  show('toast', !!msg);
  if (msg) $('toast').scrollIntoView({block:'nearest'});
}

async function renew() {
  const response = await fetch('/', {cache:'no-store'});
  const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
  const token = doc.querySelector('meta[name="csrf-token"]')?.content;
  if (!response.ok || !token) throw Error(t('请重新打开应用。','Please reopen the app.'));
  csrf = token;
}

async function api(path, data, retry = true) {
  const options = data === undefined ? {cache:'no-store'} : {
    method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':csrf,
      'X-Visy-Account':data.account_id || current.account_id},
    body:JSON.stringify(data)
  };
  const r = await fetch('/api/' + path, options);
  if (retry && (r.status === 401 || r.status === 403)) {
    renewal ||= renew().finally(() => { renewal = null; });
    await renewal;
    if (data === undefined) return api(path, undefined, false);
    // Never repeat a write after reconnecting.
    throw Error(t('连接已更新，请核对后重试。','Connection renewed. Check your settings and try again.'));
  }
  const result = await r.json();
  if (!r.ok) {
    const english = /钥匙串|凭据管理器/.test(result.error) ? vaultError() :
      /原账号|原申请组/.test(result.error) ? 'Reconnect the original account and group to verify the saved submission.' :
      'Check your account, dates and current status before retrying.';
    throw Error(t(result.error || '操作未完成，请重试。', english));
  }
  return result;
}

function clearSecrets() {
  $('password').value = '';
  for (const id of ['email','password']) {
    show(id + '-error', false);
    $(id).removeAttribute('aria-invalid');
  }
}
window.addEventListener('pagehide', clearSecrets);
window.addEventListener('beforeunload', event => {
  // macOS handles closing in its native window. Quit App already has its own confirmation.
  if (windows() && current.running && !quitting && !stopped) {
    event.preventDefault();
    event.returnValue = true;
  }
});
function validateLoginField(id) {
  const field = $(id);
  const valid = field.validity.valid;
  const message = id === 'email' ? t('请填写有效的官网登录邮箱。','Enter a valid sign-in email address.') :
    t('请输入预约官网的账号密码。','Enter your password for the appointment website.');
  field.setAttribute('aria-invalid', String(!valid));
  set(id + '-error', valid ? '' : message);
  show(id + '-error', !valid);
  return valid;
}
function accountHints() {
  const same = current.configured && $('email').value.trim() === current.config.email;
  $('password').required = !same;
  for (const id of ['email','password']) {
    if (!$(id + '-error').hidden) validateLoginField(id);
  }
  set('account-title', current.configured ? t('更新美签官网账号','Update Your U.S. Visa Account') : t('连接你的美签官网账号','Connect Your U.S. Visa Account'));
  set('password-hint', same ? localText('留空即可继续使用{vault}里的密码。','Leave blank to use your password from {vault}.') :
    localText('保存到{vault}，用于在官网重新登录。','Saved to {vault} for signing in again on the official site.'));
}
$('email').oninput = () => {
  $('auto-ack').checked = false;
  accountHints();
};
$('password').oninput = () => {
  if (!$('password-error').hidden) validateLoginField('password');
};

function monthView(today) {
  const [year, month, day] = today.split('-').map(Number);
  const date = new Date(year, month - 1, 1);
  set('month', date.toLocaleDateString(root.lang, {year:'numeric', month:'long'}));
  const cell = text => { const span = document.createElement('span'); span.textContent = text; return span; };
  $('week').replaceChildren(...[...t('日一二三四五六','SMTWTFS')].map(cell));
  const length = new Date(year, month, 0).getDate();
  $('days').replaceChildren(...Array.from({length:length + date.getDay()}, (_,i) => {
    const n = i - date.getDay() + 1, span = cell(n > 0 ? n : '');
    if (n === day) span.className = 'today';
    return span;
  }));
}

function navigate(name) {
  if (name !== 'closed' && !current) return;
  if (!current?.configured && !['welcome','account','guide','closed'].includes(name)) name = 'welcome';
  if (name === 'account' && current.running) return;
  const guest = !current?.configured || name === 'account' || name === 'closed';
  if (page !== name) {
    clearSecrets();
    warn('');
    if (name === 'account') {
      $('email').value = current.config.email || '';
      $('auto-ack').checked = !!current.config.auto_login_ack;
      accountHints();
    } else {
      $('email').value = '';
      $('auto-ack').checked = false;
    }
    window.scrollTo(0, 0);
  }
  page = name;
  $('shell').classList.toggle('setup-shell', guest);
  show('rail', !guest);
  show('guest-logo', guest);
  show('guest-quit', !current?.configured && page !== 'closed');
  show('crumb', !guest);
  document.querySelectorAll('[data-page]').forEach(el => { el.hidden = el.id !== page; });
  document.querySelectorAll('.nav-item').forEach(el => {
    const active = el.dataset.go === page;
    el.classList.toggle('sel', active);
    if (active) { set('page-name', el.textContent); el.setAttribute('aria-current', 'page'); }
    else el.removeAttribute('aria-current');
  });
  if (page === 'welcome') monthView(current.today);
  if (page === 'guide') set('guide-next', current.configured ? t('回到主页','Go Home') : t('连接账号','Connect Account'));
  if (page === 'history') loadHistory();
}
document.querySelectorAll('[data-go]').forEach(el => el.onclick = () => navigate(el.dataset.go));
document.querySelectorAll('[data-back]').forEach(el => el.onclick = () =>
  navigate(!current.configured ? 'welcome' : page === 'account' ? 'settings' : 'home'));
$('guide-next').onclick = () => navigate(current.configured ? 'home' : 'account');

async function loadHistory() {
  if (!current?.configured || stopped) return;
  const version = ++historyVersion;
  let result;
  try { result = await api('observations'); } catch { result = null; }
  if (version !== historyVersion || !current.configured || stopped) return;
  records = result;
  window.drawHistory(result, current.today);
}

function constraints() {
  $('latest').min = $('earliest').value || current.today;
  $('through').min = $('latest').value || $('latest').min;
  window.syncVisyControls();
}
function fillDates(s, move, editable) {
  const c = s.config;
  const key = JSON.stringify([s.account_id,c.email,c.earliest_date,c.latest_date,c.observation_latest_date,
    c.interval_seconds,c.cities,s.current_visit?.city,s.today,s.last_earlier_date,move,editable]);
  if (formKey === key) return;
  formKey = key;
  const limit = move ? s.last_earlier_date : '';
  const valid = value => value && (!editable || value >= s.today && (!limit || value <= limit));
  $('earliest').min = s.today;
  $('earliest').max = $('latest').max = limit || '';
  $('earliest').value = valid(c.earliest_date) ? c.earliest_date : '';
  $('latest').value = valid(c.latest_date) ? c.latest_date : '';
  $('through').value = c.observation_latest_date >= s.today ? c.observation_latest_date : '';
  $('interval').value = String(c.interval_seconds || 900);
  window.setVisyCities(c.cities?.length ? c.cities : [s.current_visit?.city || 'Toronto']);
  for (const id of [...dateIds, 'interval', 'cities']) $(id).disabled = !editable;
  clearDateError();
  constraints();
}
for (const id of dateIds) $(id).onchange = () => {
  if (id === 'latest' && $('through').value < $('latest').value) $('through').value = $('latest').value;
  clearDateError();
  constraints();
};

$('cities').onchange = clearDateError;

function clearDateError() {
  show('date-error', false);
  for (const id of dateIds) $(id).removeAttribute('aria-invalid');
}

function showDateError() {
  const bad = dateIds.find(id => !$(id).validity.valid);
  if (bad) {
    const msg = bad === 'through' ? t('观测截止日期不能早于最晚面签日期。','Choose a cutoff on or after your last interview date.') :
      current.state === 'existing' ? t('请从今天起选择早于原预约、先后顺序正确的日期。','Choose dates in order, from today to the day before your appointment.') :
      t('请从今天起，依次选择最早和最晚可接受日期。','Choose the first and last dates you can attend, starting today.');
    set('date-error', msg);
    show('date-error', true);
    $(bad).setAttribute('aria-invalid', 'true');
    window.syncVisyControls();
  }
  return bad;
}

function readDates() {
  constraints();
  const bad = showDateError();
  if (bad) {
    $(bad).closest('.field').querySelector('.picker-trigger')?.focus();
    return;
  }
  const cities = window.getVisyCities();
  if (!cities.length) {
    set('date-error', t('请至少选择一个领馆。', 'Choose at least one interview location.'));
    show('date-error', true);
    $('cities-trigger').focus();
    return;
  }
  return {cities, earliest_date:$('earliest').value, latest_date:$('latest').value,
    observation_latest_date:$('through').value, interval_seconds:Number($('interval').value)};
}

function review(kind, title, description, label, values = [], dates) {
  pending = {kind, dates, key:pageKey};
  set('review-title', title);
  set('review-note', description);
  set('confirm', label);
  $('values').replaceChildren(...values.map(([name, value]) => {
    const row = document.createElement('div');
    const dt = document.createElement('dt'), dd = document.createElement('dd');
    dt.textContent = name;
    dd.textContent = value;
    row.append(dt, dd);
    return row;
  }));
  show('values', !!values.length);
  show('unlock', kind === 'resolve');
  $('verified').checked = false;
  $('confirm').disabled = kind === 'resolve';
  $('review').showModal();
}
$('verified').onchange = () => { $('confirm').disabled = !$('verified').checked; };
$('cancel').onclick = () => $('review').close();
$('review').onclose = () => { pending = null; };

function startReview(move) {
  const dates = readDates();
  if (!dates) return;
  const v = current.current_visit;
  const rows = [[t('预约账号','Account'), current.config.email]];
  if (move) rows.push([t('当前预约（当地时间）','Current Visit (Local Time)'), [window.visyCityLabel(v.city), v.date, v.time].join(' · ')]);
  rows.push([t('预约领馆','Interview Locations'), dates.cities.map(window.visyCityLabel).join(t('、', ', '))]);
  rows.push([t('面签日期（当地时间）','Interview Dates (Local)'), dates.earliest_date + ' – ' + dates.latest_date],
    [t('观测截止日期','Check Dates Through'), dates.observation_latest_date],
    [t('检查间隔','Check Interval'), dates.interval_seconds / 60 + t(' 分钟',' min')]);
  const changeLocation = move && dates.cities.some(city => city !== v.city);
  const locationNote = changeLocation ? t('改签后，面签领馆可能会变更。', 'Your interview location may change. ') : '';
  review(move ? 'reschedule' : 'book', move ? t('找到更早的面谈时间，就自动改签吗？','Move Your Interview If An Earlier Date Opens?') : t('这些日期都方便去美签面谈吗？','Do These U.S. Visa Interview Dates Work For You?'),
    move ? locationNote + t('Visy 会尝试帮所有申请人改到范围内最早的空位，不会先取消原预约。暂停或退出后需重新授权。','Visy will try to move your group to the earliest opening in range without cancelling your appointment first. Pausing or quitting ends this approval.') :
      t('启动后，Visy 会尝试预约范围内最早的面签时间。请确保所有申请人都能前往所选的每个领馆。','Starting allows automatic booking of the earliest opening in range for your group. Check that everyone can travel to each selected location.'),
    move ? t('授权并启动','Authorize & Start') : t('启动自动预约','Start Auto-Booking'), rows, dates);
}

$('forget').onclick = () => review('forget', t('断开账号？','Disconnect Account?'),
  localText('会移除{vault}里的密码、本机账号设置和日期记录。为避免重复提交，已有提交回执会保留，需用原账号核对原申请。','This removes the password from {vault}, local settings and date history. Submission receipts are retained to prevent duplicate bookings. Reconnect the original account and group to verify them.'),
  t('断开账号','Disconnect'));
document.querySelectorAll('[data-quit]').forEach(el => el.onclick = () => review('quit',
  t('退出应用？','Quit The App?'), t('本机服务会停止，无法继续检查名额。改签需要重新授权。','This stops local checks. You will need to authorize rescheduling again.'),
  t('停止并退出','Stop & Quit')));
$('confirm').onclick = () => {
  if (!pending || busy || (pending.kind === 'resolve' && !$('verified').checked)) return;
  const {kind, dates, key} = pending;
  $('review').close();
  if (key !== pageKey) return;
  const s = current;
  if (kind === 'book') return configure({email:s.config.email,auto_book:true,detect_only:false,
    auto_login_ack:!!s.config.auto_login_ack,...dates});
  if (kind === 'reschedule') return action(kind, {...dates,approved:true,approval_id:s.approval_id,original:s.current_visit});
  return action(kind, kind === 'resolve' ? {confirmed_not_booked:true} : {});
};
$('preferences').onsubmit = event => event.preventDefault();
$('account-form').onsubmit = event => {
  event.preventDefault();
  if (busy || !current || current.running || !$('offline').hidden) return;
  accountHints();
  const invalid = ['email','password'].filter(id => !validateLoginField(id));
  if (invalid.length) { $(invalid[0]).focus(); return; }
  const data = {email:$('email').value.trim(), password:$('password').value,
    auto_login_ack:$('auto-ack').checked, auto_book:false, detect_only:true,
    interval_seconds:current.config.interval_seconds || 900};
  configure(data);
};


function dashboardTitle(s, canMove, ready, moving, changed) {
  switch (s.state) {
    case 'success':
      return changed ? t('你的美签面谈已经改到更早的日期了','Your U.S. Visa Interview Has Moved Up')
        : t('你的美签面谈约好了','Your U.S. Visa Interview Is Booked');
    case 'existing':
      return canMove ? t('美签面签改期','Reschedule Your U.S. Visa Interview')
        : t('先核对已有的美签面谈预约','Check Your Existing U.S. Visa Interview');
    case 'attention':
      if (s.discovery === 'multiple') return t('请选择要办理的美签申请','Choose Your Visa Application');
      if (s.discovery === 'missing') return t('请在官网打开你的美签申请','Open Your Visa Application');
      return t('需要你到美签官网确认一下','Check Your Account On The Visa Website');
    case 'uncertain':
      return t('美签预约结果待核实','Verify Your Interview Booking');
    case 'verifying':
      return t('正在向官网核实面谈预约结果','Checking Your Booking With The Visa Website');
    case 'booking':
      return s.rescheduling ? t('找到更早的空位，正在申请改签','Requesting An Earlier Interview')
        : t('找到合适的空位，正在申请预约','Requesting An Interview In Your Date Range');
    case 'expired':
      return t('上次选的日期已过，重新选一段时间吧','Choose New Interview Dates');
    case 'reconnecting':
      return t('正在登录你的美签官网账号','Signing In To Your U.S. Visa Account');
    case 'paused':
      return s.config.detect_only ? t('核对美签面谈预约','Check Your U.S. Visa Interview')
        : t('美签面签预约','U.S. Visa Interview Booking');
  }
  if (ready) return t('美签面签预约','U.S. Visa Interview Booking');
  if (moving) return t('正在帮你找更早的美签面谈时间','Looking For An Earlier U.S. Visa Interview');
  if (!s.running || s.config.detect_only) return t('查看你的美签面谈预约','Check Your U.S. Visa Interview Status');
  return t('正在帮你找合适的美签面谈时间','Looking For A U.S. Visa Interview That Fits');
}

// A worker may be waiting for verification or a one-time approval, not monitoring.
function homeState(s) {
  const c = s.config, state = s.state;
  const existing = state === 'existing';
  const canMove = existing && s.running && s.can_reschedule && s.approval_id && s.current_visit && s.last_earlier_date;
  const ready = !s.running && !s.receipt && (state === 'unbooked' ||
    (!c.detect_only && ['idle','expired','paused'].includes(state)));
  const active = s.running && !existing && (s.rescheduling || !c.detect_only);
  const editable = !!(canMove || ready);
  const changed = s.receipt?.operation === 'reschedule';
  const moving = existing || s.rescheduling || (state === 'success' && changed);
  const receipt = ['success','verifying','uncertain'].includes(state) ? s.receipt : null;
  const visit = receipt || s.current_visit;
  show('visit', !!visit);
  set('visit-label', receipt && state !== 'success' ? t('待确认的美签面谈时间','Interview Time Awaiting Confirmation') :
    state === 'success' ? t('官网已确认','Confirmed Appointment') : t('你原定的美签面谈时间','Your Current U.S. Visa Interview'));
  set('visit-date', visit ? [visit.date, visit.time].filter(Boolean).join(' · ') +
    (visit.time ? t('（当地时间）', ' local time') : '') : '');
  set('visit-city', window.visyCityLabel(visit?.city));
  set('home-title', dashboardTitle(s, canMove, ready, moving, changed));

  const pause = t('暂停监控','Pause Monitoring');
  const verify = t('重新核对预约','Check Appointment');
  const focus = t('打开官网窗口','View Appointment Window');
  const close = t('关闭官网窗口','Close Appointment Window');
  const retry = ['recovering','retrying','backoff'].includes(state);
  const counting = !!(s.running && s.next_check && (retry || ['monitoring','scheduled'].includes(state)));
  const phase = {
    connecting:t('正在核对预约状态','Checking Account'), checking:t('正在查看可约日期','Checking For Openings'),
    scheduled:t('已安排检查','Check Scheduled'), monitoring:t('监控中','Monitoring'),
    reconnecting:t('正在登录官网','Signing In'), recovering:t('正在恢复监控','Restoring Session'),
    retrying:t('稍后重试','Retrying'), backoff:t('等待重试','Waiting To Retry'),
    attention:t('需要你处理','Action Needed'), uncertain:t('预约结果待核实','Result Unclear'),
    verifying:t('正在核实结果','Verifying Result'), booking:s.rescheduling ? t('正在改签','Rescheduling') : t('正在预约','Booking'),
    success:changed ? t('改签成功','Rescheduled') : t('预约成功','Appointment Confirmed'),
    existing:canMove ? t('等待授权改签','Awaiting Your Approval') : t('已有预约，暂不能改签','Booked · Change Unavailable'), unbooked:t('还没有预约','No Appointment Yet'),
    paused:t('监控已暂停','Monitoring Paused'), expired:t('日期范围已过','Date Range Ended'),
    idle:t('等待启动','Ready To Start')
  };
  const secondaries = [];
  let key = s.running ? 'stop' : 'start';
  let label = s.running ? pause : verify;
  let detail = '';
  if (ready || canMove) {
    key = canMove ? 'move' : 'book';
    label = canMove ? t('启动自动改签','Start Auto-Rescheduling') : t('启动自动预约','Start Auto-Booking');
    detail = canMove ? t('选好领馆和日期。官网允许跨馆改签时，Visy 也能帮你改到其他所选领馆，不会先取消原预约。','Choose locations and dates. Visy can move your interview to another selected location if the site allows it. It won’t cancel your appointment first.') :
      t('选好领馆、日期和检查间隔。启动后，Visy 会尝试为所有申请人预约所选领馆中最早的空位。','Choose locations, dates and a check interval. Visy will try to book the earliest opening in range across the locations you select.');
    if (canMove) secondaries.push(['focus',focus],['stop',t('保留原预约并关闭窗口','Keep Appointment And Close Window')]);
  } else if (existing) {
    detail = t(s.message || '原预约已保留，请在官网核对。','The original appointment is unchanged. Check the location, date and time on the official site.');
    if (s.running) { key = 'focus'; label = focus; secondaries.push(['stop',close]); }
  } else if (state === 'success') {
    key = s.running ? 'resume' : 'start';
    label = t('查找更早日期','Look For Earlier Dates');
    const old = changed && receipt?.original;
    const prior = old ? t('原预约为 ','Previously booked for ') + [window.visyCityLabel(old.city), old.date, old.time].filter(Boolean).join(' · ') + t('（当地时间）。',' local time. ') : '';
    detail = prior + t('监控已停止。再次核对预约后，可以设置更早的日期范围。','Monitoring has stopped. Recheck the appointment to choose earlier dates.');
    if (s.running) secondaries.push(['focus',focus],['stop',close]);
  } else if (state === 'uncertain' || state === 'verifying') {
    detail = t('已暂停自动提交。请先在官网核对本次预约结果。','Automatic submissions are locked. Check the official site before continuing.');
    key = s.running && state === 'verifying' ? 'focus' : 'resume';
    label = key === 'focus' ? focus : t('重新核实','Verify Again');
    if (s.running) {
      if (key !== 'focus') secondaries.push(['focus',focus]);
      secondaries.push(['stop',t('停止核实','Stop Verification')]);
    } else if (s.receipt && s.receipt.status !== 'confirmed') {
      secondaries.push(['resolve',t('确认未成功，解除提交锁','Unlock After Checking')]);
    }
  } else if (state === 'attention') {
    detail = s.discovery === 'multiple' ?
      t('这个账号下有多份申请。请在官网窗口打开要办理的那份，再回到这里点「继续」。',
        'This account has several applications. Open the one you want in the official window, then return here and select Continue.') :
      s.discovery === 'missing' ?
      t('还没找到可以办理的申请。请在官网窗口完成登录，打开对应的申请，再回到这里点「继续」。',
        'No application found yet. Finish signing in and open your application in the official window, then return here and select Continue.') :
      /钥匙串|凭据管理器/.test(s.message) ? t(s.message, vaultError()) :
      localText(s.message || '请在官网窗口核对登录和预约状态。', !s.running ?
      'Check your browser, sign-in details and {vault}, then reconnect.' :
      'Open the appointment window. Check sign-in, verification prompts and appointment details before continuing.');
    if (s.running) {
      key = 'focus'; label = focus;
      secondaries.push(['resume',s.discovery ? t('继续','Continue') : t('已处理，继续','Done, Continue')],['stop',s.discovery ? t('停止检查','Stop Checking') : pause]);
    } else if (!c.detect_only && !s.receipt) {
      key = 'redetect'; label = verify;
    }
  } else if (state === 'booking') {
    key = null;
    detail = t('正在提交并核实结果，请保持官网窗口打开。','Leave the appointment window open while your submission is verified.');
  } else if (s.running && c.detect_only && !s.rescheduling) {
    detail = t('正在查找你的申请并核对预约状态。这一步不会预约或改签。','Finding your application and checking its status. This won’t book or change an appointment.');
    label = t('停止检查','Stop Checking');
  } else if (!s.running && c.detect_only) {
    detail = t('请重新核对官网状态。改签需要重新授权。','Check your status again. Rescheduling requires fresh approval.');
  }
  if (!s.running && key === 'start' && !c.detect_only && !s.receipt) key = 'redetect';
  if (!s.running) waitingForStop = false;
  set('check-label', counting ? (retry ? t('下次重试','Retry In') : t('下一次检查','Next Check')) :
    t('预约状态','Appointment Status'));
  set('status', waitingForStop ? t('正在停止','Stopping') : phase[state] || t('请核对预约状态','Check Your Status'));
  show('status', !counting || waitingForStop);
  show('countdown', counting && !waitingForStop);
  set('last-check', s.last_check ? t('上次检查 ','Last check ') + (s.last_check.startsWith(s.today) ? '' : s.last_check.slice(0,10) + ' ') + time(s.last_check) : '');
  set('detail', detail);
  show('detail', !!detail);
  show('monitor', !!key);
  set('monitor', label);
  $('monitor').disabled = busy || waitingForStop || !$('offline').hidden;
  $('monitor').onclick = () => run(key);
  $('extra').replaceChildren(...secondaries.map(([id, text]) => {
    const el = document.createElement('button');
    el.className = 'link';
    el.textContent = text;
    el.disabled = busy || waitingForStop;
    el.onclick = () => run(id);
    return el;
  }));
  show('extra', !!secondaries.length);
  show('status-info', !!detail || !!secondaries.length);
  show('preferences', editable || (active && !!c.earliest_date && !['uncertain','verifying','success'].includes(state)));
  fillDates(s, moving, editable);
  tick();
}

function run(key) {
  if (busy || !$('offline').hidden) return;
  if (key === 'book' || key === 'move') return startReview(key === 'move');
  if (key === 'resolve') return review('resolve', t('解除提交保护？','Unlock Submissions?'),
    t('如果官网已经预约成功，请保留提交保护。','Keep the lock if the appointment was booked.'),
    t('解除提交锁','Unlock'));
  if (key === 'redetect') return configure({email:current.config.email,auto_book:false,detect_only:true,
    auto_login_ack:!!current.config.auto_login_ack,interval_seconds:current.config.interval_seconds});
  if (key) action(key, key === 'start' ? {account_id:current.account_id} : {});
}

function tick() {
  if (!current?.next_check || $('countdown').hidden) return;
  const n = Math.max(0, Math.ceil(current.next_check - Date.now() / 1000));
  const pad = num => String(num).padStart(2, '0');
  set('countdown', (n >= 3600 ? pad(Math.floor(n/3600)) + ':' : '') + pad(Math.floor(n/60)%60) + ':' + pad(n%60));
}

function render(s, force = false) {
  const previous = current;
  const accountChanged = !previous || previous.configured !== s.configured ||
    previous.account_id !== s.account_id || previous.config.email !== s.config.email;
  const nextKey = JSON.stringify([s.platform, s.state, s.config, s.running, s.approval_id, s.current_visit, s.receipt,
    s.rescheduling, s.message, s.discovery, s.today, s.account_id, s.last_check, s.next_check]);
  current = s;
  if (s.platform !== previous?.platform) translateLabels();
  if (!force && pageKey === nextKey) { tick(); return; }
  if (pending && pending.key !== nextKey && $('review').open) {
    $('review').close();
    warn(t('预约状态有变化，请重新核对。','Your status changed. Review the details again.'));
  }
  pageKey = nextKey;
  if (accountChanged) {
    if (!s.configured) {
      window.setVisyCities([]);
      for (const id of [...dateIds, 'interval']) $(id).value = '';
      for (const id of ['visit-date','visit-city','last-check','detail']) set(id, '');
      window.syncVisyControls();
    }
    formKey = null;
    records = undefined;
    historyVersion++;
    window.drawHistory({}, s.today);
    set('signed-in', s.config.email || '');
    $('values').replaceChildren();
  }
  if (s.configured) {
    homeState(s);
    $('edit').disabled = $('forget').disabled = !!s.running || busy;
    set('account-note', s.running ? t('请先在主页暂停监控或关闭官网窗口，再更新或断开账号。','Pause checks or close the appointment window from Home before changing the account.') :
      localText('密码由{vault}保管。更新账号后会重新检查预约状态。','Your password is in {vault}. Updating the account starts a new status check.'));
    if (accountChanged || s.last_check !== previous?.last_check || s.today !== previous?.today) loadHistory();
  }
  if (accountChanged || (page === 'account' && s.running)) navigate(s.configured ? 'home' : 'welcome');
  else if (force || previous?.today !== s.today) navigate(page);
}

async function refresh() {
  if (stopped || busy || refreshing) return;
  refreshing = (async () => {
    try {
      const s = await api('status');
      if (stopped || busy) return;
      const lost = !$('offline').hidden;
      show('offline', false);
      render(s, lost);
    } catch (error) {
      if (error instanceof ReferenceError || error instanceof RangeError) throw error;
      show('offline', true);
      $('review').close();
      $('monitor').disabled = true;
    }
  })().finally(() => { refreshing = null; });
  return refreshing;
}

function configure(data) {
  return action('config', {...data, account_id:current.account_id});
}

async function action(name, data) {
  if (busy || stopped || !$('offline').hidden) return;
  busy = true;
  quitting = name === 'quit';
  warn('');
  $('connect').disabled = $('monitor').disabled = true;
  if (name === 'config' && page === 'account') {
    $('connect').setAttribute('aria-busy','true');
    $('connect').firstElementChild.textContent = t('正在连接…','Connecting…');
  }
  let error = '';
  try {
    await refreshing;
    const result = await api(name, data);
    if (name === 'config') {
      clearSecrets();
      await api('start', {account_id:result.account_id});
    } else if (name === 'stop') {
      waitingForStop = true;
    } else if (name === 'quit') {
      stopped = true;
      clearSecrets();
      navigate('closed');
    }
  } catch (e) {
    error = e instanceof TypeError ? t('连接中断。请先核对状态，再决定是否重试。','Connection interrupted. Check the current status before retrying.') : e.message;
  } finally {
    busy = false;
    quitting = false;
    $('connect').disabled = false;
    $('connect').removeAttribute('aria-busy');
    $('connect').firstElementChild.textContent = t('连接并检查','Connect & Check');
    $('monitor').disabled = waitingForStop;
    await refresh();
    if (error) warn(error);
  }
}

window.setupVisyEffects();
translate();
refresh();
setInterval(refresh, 1800);
setInterval(tick, 1000);
setInterval(loadHistory, 30000);
