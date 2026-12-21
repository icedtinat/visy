(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const t = (zh, en) => document.documentElement.lang === 'en' ? en : zh;
  const el = (tag, name = '', value = '') => {
    const node = document.createElement(tag);
    node.className = name;
    node.textContent = value;
    return node;
  };
  const pad = n => String(n).padStart(2, '0');
  const openings = rows => rows.filter(r => r.kind === 'new' || r.kind === 'reappeared').length;
  const shortDay = date => date.slice(5).replace('-', '/');
  const dateLabel = (day, full = false) => new Date(day + 'T12:00:00Z').toLocaleDateString(
    t('zh-CN', 'en-US'), { timeZone: 'UTC', month: 'short', day: 'numeric', year: full ? 'numeric' : undefined }
  );
  function labels() {
    return { new: t('新增日期', 'New'), reappeared: t('再次可约', 'Reopened'), removed: t('不再可约', 'Unavailable') };
  }

  function table(rows, today, compact) {
    const kinds = labels();
    const table = el('table', compact ? 'latest-changes' : '');
    table.setAttribute('aria-label', compact ? t('最近更新', 'Latest Changes') : t('当天的面签日期变化', 'Changes That Day'));
    const headings = [t('发现时间', 'Time Seen'), t('领馆', 'Consulate'), t('面签日期', 'Interview Date'), t('变化', 'Change')];
    if (!compact) headings.push(t('符合预约条件', 'Matches Settings'));
    const head = table.createTHead().insertRow();
    for (const name of headings) head.append(el('th', '', name));
    const body = table.createTBody();
    for (const { observed, day, kind, target, city } of rows) {
      const row = body.insertRow();
      row.className = 'update';
      const earlier = compact && !observed.startsWith(today);
      const time = (earlier ? shortDay(observed.slice(0,10)) + ' ' : '') + observed.slice(11,16);
      row.insertCell().textContent = time;
      row.insertCell().textContent = window.visyCityLabel(city || 'Toronto');
      row.insertCell().textContent = dateLabel(day, !compact || day.slice(0,4) !== today.slice(0,4));
      row.insertCell().textContent = kinds[kind];
      if (!compact) row.insertCell().textContent = target ? t('是', 'Yes') : t('否', 'No');
    }
    return table;
  }

  function bar(count, max, label, description, clickable) {
    const item = el(clickable ? 'button' : 'div', 'history-bar');
    const track = el('span', 'bar-track');
    const fill = el('span', 'column');
    fill.style.height = (count / max * 100) + '%';
    if (count) fill.append(el('b', '', count));
    track.append(fill);
    item.append(track, el('span', clickable ? 'day-label' : 'hour-label', label));
    if (clickable) item.type = 'button';
    else item.setAttribute('role', 'img');
    item.title = description + t('，新增和再次可约 ', ' · New and reopened ') + count;
    item.setAttribute('aria-label', item.title);
    return item;
  }

  window.drawHistory = (data, today) => {
    const filter = byId('day-filter');
    const rows = data?.changes || [];
    const ready = Boolean(data?.successful_checks || rows.length);
    const empty = !data ? t('暂时无法读取日期记录。', 'Date history is unavailable.')
      : !ready ? t('第一次检查后，会在这里显示记录。', 'History will appear after the first check.')
      : t('过去七天没有记录到变化。', 'No changes recorded in the past seven days.');
    const note = message => el('p', 'muted history-note', message);
    byId('export').hidden = !(rows.length || data?.baseline_dates || data?.recent?.length);
    byId('latest-changes').replaceChildren(rows.length ? table(rows.slice(0, 3), today, true) : note(empty));
    filter.hidden = !ready;
    if (!ready) {
      filter.onchange = null;
      filter.replaceChildren();
      byId('weekly').replaceChildren(note(empty));
      byId('daily').replaceChildren(note(data
        ? t('开始监控后，可以看到今天新增、重新开放和关闭的日期数。', 'Start monitoring to see how many dates opened, reopened or closed today.')
        : empty));
      byId('hours').replaceChildren(note(data
        ? t('发现变化后，这里会按小时显示。', 'Changes will appear here by hour.')
        : empty));
      byId('changes').replaceChildren();
      return;
    }

    // The API already reports Toronto local timestamps. Keep those wall-clock
    // dates and hours even if the browser or the user's computer is elsewhere.
    const days = Array.from({ length: 7 }, (_, i) => {
      const d = new Date(today + 'T12:00:00Z');
      d.setUTCDate(d.getUTCDate() + i - 6);
      const day = d.toISOString().slice(0, 10);
      return { day, events: rows.filter(r => r.observed.startsWith(day)) };
    });
    const daily = el('dl', 'daily-counts');
    for (const [kind, label] of Object.entries(labels())) {
      const block = el('div');
      block.append(el('dt', '', label), el('dd', '', days[6].events.filter(r => r.kind === kind).length));
      daily.append(block);
    }
    byId('daily').replaceChildren(data.checked_today === false && !days[6].events.length
      ? note(t('今天还没有完成检查。', 'No checks have finished today.')) : daily);

    // The first option follows Toronto's current day. Keep a chosen past day if still in range.
    const selected = filter.selectedIndex > 0 ? filter.value : null;
    filter.setAttribute('aria-label', t('查看哪一天', 'Select Day'));
    filter.replaceChildren(...days.map(({ day }) => new Option(dateLabel(day), day)).reverse());
    if (days.some(d => d.day === selected)) filter.value = selected;
    const weekly = byId('weekly');
    const counts = days.map(d => openings(d.events));
    const max = Math.max(1, ...counts);
    weekly.replaceChildren(...days.map(({ day }, i) => {
      const item = bar(counts[i], max, day === today ? t('今天', 'Today') : shortDay(day), dateLabel(day), true);
      item.onclick = () => { filter.value = day; showDay(); };
      return item;
    }));

    function showDay() {
      const index = days.findIndex(d => d.day === filter.value);
      Array.from(weekly.children).forEach((item, i) => item.setAttribute('aria-pressed', String(i === index)));
      const events = days[index].events;
      const hours = byId('hours');
      const changes = byId('changes');
      changes.replaceChildren();
      if (!events.length) {
        hours.replaceChildren(note(t('这一天没有记录到变化。', 'No changes recorded on this day.')));
        return;
      }
      const hourly = el('div', 'hourly whole-day');
      const bins = Array.from({ length: 24 }, (_, h) => openings(events.filter(r => Number(r.observed.slice(11,13)) === h)));
      const peak = Math.max(1, ...bins);
      bins.forEach((count, h) => hourly.append(bar(count, peak, pad(h), pad(h) + ':00', false)));
      hours.replaceChildren(note(t('每小时新增和再次可约的日期数', 'New and reopened dates per hour')), hourly);
      changes.className = 'records';
      changes.append(table(events, today, false));
    }
    filter.onchange = showDay;
    showDay();
  };
})();
