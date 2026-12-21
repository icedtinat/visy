(() => {
  'use strict';

  const english = () => document.documentElement.lang === 'en';
  const text = (zh, en) => english() ? en : zh;
  const buttons = new WeakMap();
  let active = null;
  let serial = 0;

  // Keep the user's selection order. Native selectedOptions always uses DOM order.
  const cities = document.getElementById('cities');
  const locations = new Map(Array.from(cities.options, option => [option.value, option]));
  let chosen = Array.from(cities.selectedOptions, option => option.value);
  window.visyCityLabel = city => locations.get(city)?.text || city || '';
  window.getVisyCities = () => chosen.slice();
  window.setVisyCities = next => {
    chosen = [...new Set(next)].filter(city => locations.has(city));
    for (const [city, option] of locations) option.selected = chosen.includes(city);
  };

  function close(restoreFocus = false) {
    if (!active) return;
    const { menu, trigger } = active;
    active = null;
    menu.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
    if (restoreFocus) trigger.focus({ preventScroll: true });
  }

  // Stay inside the viewport. The calendar always reserves space for six weeks,
  // so changing months does not move the header out from under the pointer.
  function placeMenu() {
    if (!active) return;
    const { trigger, menu } = active;
    const rect = trigger.getBoundingClientRect();
    const edge = 12, gap = 6, width = menu.offsetWidth;
    const left = Math.max(edge, Math.min(rect.left, document.documentElement.clientWidth - width - edge));
    const below = innerHeight - rect.bottom - gap - edge, above = rect.top - gap - edge;
    const flip = below < menu.scrollHeight + 2 && above > below;
    menu.classList.toggle('above', flip);
    menu.style.left = (left - rect.left) + 'px';
    menu.style.maxHeight = Math.max(0, Math.floor(flip ? above : below)) + 'px';
    menu.style.setProperty('--origin-x', Math.min(width - 12, Math.max(12, rect.left + 18 - left)) + 'px');
  }

  window.addEventListener('resize', placeMenu);
  window.addEventListener('scroll', placeMenu, { passive: true });
  function closeOutside(event) {
    if (active && !active.wrap.contains(event.target)) close();
  }
  document.addEventListener('focusin', closeOutside);
  document.addEventListener('pointerdown', closeOutside);

  function button() {
    const node = document.createElement('button');
    node.type = 'button';
    return node;
  }

  function span(name, label) {
    const node = document.createElement('span');
    node.className = name;
    node.textContent = label;
    return node;
  }

  const pad = n => String(n).padStart(2, '0');
  const iso = (y, m, d) => String(y).padStart(4, '0') + '-' + pad(m + 1) + '-' + pad(d);
  const toDate = value => new Date(value + 'T12:00:00');

  function create(input) {
    const wrap = document.createElement('div');
    const trigger = button();
    const menu = document.createElement('div');
    const calendar = input.type === 'date';
    const multi = input.multiple;
    const value = span('', '');
    const arrow = span('chev', '');
    const label = input.labels?.[0];
    let lastState;

    wrap.className = 'picker';
    trigger.className = 'picker-trigger';
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-haspopup', calendar ? 'dialog' : 'listbox');
    menu.id = multi ? 'cities-menu' : 'picker-' + (++serial);
    if (multi) {
      trigger.id = 'cities-trigger';
      menu.setAttribute('aria-multiselectable', 'true');
      menu.setAttribute('aria-describedby', 'cities-help');
    }
    value.id = menu.id + '-value';
    trigger.setAttribute('aria-controls', menu.id);
    trigger.setAttribute('aria-describedby', multi ? value.id + ' cities-help' : value.id);
    menu.className = calendar ? 'picker-menu calendar' : 'picker-menu';
    menu.setAttribute('role', calendar ? 'dialog' : 'listbox');
    menu.hidden = true;
    trigger.append(value, arrow);
    wrap.append(trigger, menu);
    input.before(wrap);
    input.hidden = true;
    input.tabIndex = -1;
    // Retain native value, min/max, required and form semantics.
    label?.addEventListener('click', e => {
      if (wrap.contains(e.target)) return;
      e.preventDefault();
      trigger.focus();
    });
    input.addEventListener('invalid', e => {
      e.preventDefault();
      trigger.setAttribute('aria-invalid', 'true');
      if (!input.form || input === input.form.querySelector(':invalid')) trigger.focus();
    });
    input.addEventListener('change', () => sync(multi));

    function select(next) {
      close(true);
      if (input.value === next) return;
      input.value = next;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      window.syncVisyControls();
    }

    function updateCities(focused) {
      const focusCity = focused?.dataset.city || chosen[0];
      for (const item of menu.children) {
        const checked = chosen.includes(item.dataset.city);
        item.setAttribute('aria-selected', String(checked));
        item.setAttribute('aria-disabled', String(checked && chosen.length === 1));
        item.querySelector('.tick').textContent = checked ? '✓' : '';
        item.tabIndex = item.dataset.city === focusCity ? 0 : -1;
      }
    }

    function toggleCity(item) {
      if (item.getAttribute('aria-disabled') === 'true') return;
      const city = item.dataset.city;
      window.setVisyCities(chosen.includes(city) ? chosen.filter(c => c !== city) : [...chosen, city]);
      updateCities(item);
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      placeMenu();
    }

    function options() {
      menu.replaceChildren();
      for (const option of input.options) {
        const item = button();
        item.className = 'picker-option';
        item.setAttribute('role', 'option');
        item.setAttribute('aria-selected', String(option.selected));
        const tick = span('tick', option.selected ? '✓' : '');
        tick.setAttribute('aria-hidden', 'true');
        item.append(span('', option.text), tick);
        item.disabled = option.disabled;
        item.tabIndex = option.selected ? 0 : -1;
        if (multi) item.dataset.city = option.value;
        item.onclick = () => multi ? toggleCity(item) : select(option.value);
        menu.append(item);
      }
      if (multi) updateCities();
    }

    function drawMonth(month) {
      const year = month.getFullYear(), index = month.getMonth();
      const header = document.createElement('div');
      header.className = 'calendar-header';
      const title = document.createElement('strong');
      title.setAttribute('aria-live', 'polite');
      title.textContent = month.toLocaleDateString(english() ? 'en-CA' : 'zh-CN', {
        year: 'numeric', month: 'long'
      });
      function changeMonth(delta) {
        const item = button();
        item.setAttribute('aria-label', delta < 0 ? text('上个月', 'Previous Month') : text('下个月', 'Next Month'));
        item.innerHTML = '<span data-icon="circle-chevron-right"></span>';
        const next = new Date(year, index + delta, 1);
        const limit = delta < 0 ? input.min : input.max;
        if (limit) {
          const nextMonth = iso(next.getFullYear(), next.getMonth(), 1).slice(0, 7);
          item.disabled = delta < 0 ? nextMonth < limit.slice(0, 7) : nextMonth > limit.slice(0, 7);
        }
        item.onclick = () => {
          drawMonth(next);
          const arrow = menu.querySelectorAll('.calendar-header button')[delta < 0 ? 0 : 1];
          (arrow.disabled ? focusedDate() : arrow)?.focus({ preventScroll: true });
        };
        return item;
      }
      header.append(changeMonth(-1), title, changeMonth(1));
      const grid = document.createElement('div');
      grid.className = 'calendar-grid';
      for (const day of text(['日','一','二','三','四','五','六'], ['Su','Mo','Tu','We','Th','Fr','Sa'])) {
        grid.append(span('weekday', day));
      }
      const first = new Date(year, index, 1).getDay();
      const count = new Date(year, index + 1, 0).getDate();
      let current;
      for (let slot = 0; slot < 42; slot++) {
        const d = slot - first + 1;
        if (d < 1 || d > count) {
          const adjacent = span('adjacent', new Date(year, index, d).getDate());
          adjacent.setAttribute('aria-hidden', 'true');
          grid.append(adjacent);
          continue;
        }
        const day = iso(year, index, d);
        const item = button();
        item.textContent = d;
        item.setAttribute('aria-label', day);
        item.setAttribute('aria-pressed', String(day === input.value));
        item.classList.toggle('selected', day === input.value);
        item.disabled = Boolean((input.min && day < input.min) || (input.max && day > input.max));
        item.tabIndex = -1;
        if (!item.disabled && (!current || day === input.value)) current = item;
        item.onclick = () => select(day);
        grid.append(item);
      }
      if (current) current.tabIndex = 0;
      const hint = document.createElement('div');
      hint.className = 'picker-help';
      hint.textContent = text('按领馆当地日期，包含当天', 'Dates are inclusive, in local consulate time');
      menu.replaceChildren(header, grid, hint);
      window.paintVisyIcons(menu);
    }

    const focusedDate = () => menu.querySelector('.calendar-grid button[tabindex="0"]');

    function open() {
      close();
      if (calendar) {
        // Respect Toronto's server-supplied min even if this computer uses another time zone.
        let day = input.value || input.min;
        if (input.min && day < input.min) day = input.min;
        if (input.max && day > input.max) day = input.max;
        drawMonth(day ? toDate(day) : new Date());
      } else {
        options();
      }
      active = { wrap, trigger, menu };
      menu.hidden = false;
      trigger.setAttribute('aria-expanded', 'true');
      placeMenu();
      const target = focusedDate() || menu.querySelector('.picker-option[tabindex="0"]:enabled') ||
        menu.querySelector('button:enabled');
      target?.focus({ preventScroll: true });
      if (target && menu.scrollHeight > menu.clientHeight) menu.scrollTop = target.offsetTop - menu.clientHeight / 2;
    }

    trigger.onclick = () => menu.hidden ? open() : close();
    wrap.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !menu.hidden) {
        event.preventDefault();
        event.stopPropagation();
        close(true);
        return;
      }
      const delta = {
        ArrowDown: calendar ? 7 : 1, ArrowUp: calendar ? -7 : -1,
        ArrowLeft: -1, ArrowRight: 1
      }[event.key];
      const edge = multi && ['Home', 'End'].includes(event.key);
      if (!delta && !edge) return;
      event.preventDefault();
      if (menu.hidden) return open();
      if (calendar && event.target.closest('.calendar-header')) {
        if (event.key === 'ArrowDown') focusedDate()?.focus();
        return;
      }
      const items = [...menu.querySelectorAll(calendar ? '.calendar-grid button:enabled' : '.picker-option:enabled')];
      const next = edge ? (event.key === 'Home' ? 0 : items.length - 1) : items.indexOf(document.activeElement) + delta;
      if (calendar && (next < 0 || next >= items.length)) return;
      const item = items[(next + items.length) % items.length];
      for (const day of items) day.tabIndex = day === item ? 0 : -1;
      item?.focus();
    });

    function sync(keepOpen = false) {
      const disabled = input.matches(':disabled') || input.readOnly;
      const name = label?.textContent.trim() || input.getAttribute('aria-label') || input.id;
      const state = JSON.stringify([multi ? chosen : input.value, input.min, input.max, disabled,
        input.getAttribute('aria-invalid'), name, english(), calendar ? null : input.textContent]);
      if (active?.wrap === wrap && ((lastState !== state && !keepOpen) || !trigger.getClientRects().length)) close();
      if (lastState === state) return;
      lastState = state;
      trigger.disabled = disabled;
      trigger.setAttribute('aria-label', name);
      trigger.setAttribute('aria-invalid', input.getAttribute('aria-invalid') || 'false');
      menu.setAttribute('aria-label', name);
      if (calendar) {
        const glyph = span('', '');
        glyph.dataset.icon = 'calendar';
        value.className = input.value ? 'date-value' : 'date-placeholder';
        value.replaceChildren(glyph);
        if (input.value) {
          const date = toDate(input.value);
          const long = english()
            ? date.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })
            : date.getFullYear() + ' 年 ' + (date.getMonth() + 1) + ' 月 ' + date.getDate() + ' 日';
          value.append(span('date-long', long), span('date-short', input.value.replaceAll('-', '/')));
        } else {
          value.append(text('选择日期', 'Select Date'));
        }
      } else if (multi) {
        value.className = 'city-chips';
        value.replaceChildren(...chosen.map(city => span('city-chip', window.visyCityLabel(city))));
        if (!chosen.length) value.textContent = text('选择领馆', 'Choose Locations');
      } else {
        value.textContent = input.selectedOptions[0]?.text || text('请选择', 'Select');
      }
      window.paintVisyIcons(wrap);
    }
    return sync;
  }

  // Polling can update the surrounding dashboard without resetting a month being browsed.
  window.syncVisyControls = () => {
    document.querySelectorAll('input[type=date],select#interval,select#cities').forEach(input => {
      if (!buttons.has(input)) buttons.set(input, create(input));
      buttons.get(input)();
    });
  };
})();
