// Staff notes: shared by everyone who signs in, saved in the database, shown newest first.
// Names are chosen from a list (or typed) and are not verified. Only the chosen name is remembered in this browser.
var Notes = (function () {
  'use strict';
  var state = { loaded: false, error: '', byId: {}, names: [] };
  var open = {}, drafts = {}, confirming = {}, busy = {}, errors = {};
  var who = ''; try { who = localStorage.getItem('sb_staff_name') || ''; } catch (e) { who = ''; }
  function saveWho() { try { localStorage.setItem('sb_staff_name', who); } catch (e) { /* storage blocked: the name just is not remembered */ } }

  function h(tag, props) {
    var n = document.createElement(tag); props = props || {};
    Object.keys(props).forEach(function (k) {
      if (k === 'class') n.className = props[k]; else if (k === 'text') n.textContent = props[k]; else n.setAttribute(k, props[k]);
    });
    for (var i = 2; i < arguments.length; i++) { var c = arguments[i]; if (c) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); }
    return n;
  }
  function chevron() {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('width', '16'); s.setAttribute('height', '16'); s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor'); s.setAttribute('stroke-width', '2.2'); s.setAttribute('stroke-linecap', 'round'); s.setAttribute('stroke-linejoin', 'round'); s.setAttribute('aria-hidden', 'true');
    var p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', 'm6 9 6 6 6-6'); s.appendChild(p); return s;
  }
  function call(path, method, body) {
    var opts = { method: method, credentials: 'same-origin' };
    if (body) { opts.headers = { 'Content-Type': 'application/json' }; opts.body = JSON.stringify(body); }
    return fetch(path, opts).then(function (res) {
      if (res.status === 401) { location.reload(); throw new Error('Please sign in again'); }
      return res.json().then(function (d) { if (!res.ok) throw new Error(d.error || 'Something went wrong'); return d; }, function () { throw new Error('Something went wrong'); });
    });
  }
  // Same name -> same colour. The lightness is low enough for white text.
  function colour(name) { var n = 0; for (var i = 0; i < name.length; i++) n = (n * 31 + name.charCodeAt(i)) % 360; return 'hsl(' + n + ', 52%, 36%)'; }
  function initials(name) {
    var parts = name.trim().split(/\s+/).filter(Boolean); if (!parts.length) return '?';
    return (parts[0].charAt(0) + (parts.length > 1 ? parts[parts.length - 1].charAt(0) : '')).toUpperCase();
  }
  function when(iso) {
    var d = new Date(iso); if (isNaN(d)) return { short: '', full: '' };
    return { short: d.toLocaleDateString('en-US', { month: 'short', year: 'numeric' }), full: d.toLocaleString('en-US', { dateStyle: 'long', timeStyle: 'short' }) };
  }

  function load(done) {
    call('/api/notes', 'GET').then(function (d) {
      state.byId = {}; state.names = d.names || [];
      (d.notes || []).forEach(function (n) { (state.byId[n.response_id] = state.byId[n.response_id] || []).push(n); });
      state.loaded = true; state.error = '';
    }).catch(function (e) { state.error = 'Could not load notes. ' + (e.message || ''); })
      .then(function () { if (done) done(); });
  }

  function section(id) {
    var box = h('div', { class: 'notes' });
    function draw() {
      box.textContent = '';
      var list = state.byId[id] || [], isOpen = !!open[id];
      var label = state.loaded ? 'Notes (' + list.length + ')' : 'Notes';
      var head = h('button', { type: 'button', class: 'nt-head', 'aria-expanded': String(isOpen) }, chevron(), label);
      head.addEventListener('click', function () { open[id] = !isOpen; draw(); });
      box.appendChild(head);
      if (!isOpen) return;
      var body = h('div', { class: 'nt-body' }); box.appendChild(body);
      if (state.error) { body.appendChild(h('p', { class: 'nt-err', role: 'alert', text: state.error })); return; }
      if (!state.loaded) { body.appendChild(h('p', { class: 'nt-hint', text: 'Loading notes…' })); return; }
      body.appendChild(h('p', { class: 'nt-hint', text: 'Shared with all staff, never shown to alumni. Names are not verified.' }));
      body.appendChild(form());
      if (list.length) {
        var ul = h('ul', { class: 'nt-list' });
        list.forEach(function (n) {
          var t = when(n.created_at), del;
          if (confirming[n.id]) {
            del = h('span', { class: 'nt-meta', style: 'margin-left:auto' }, 'Delete this note? ',
              btn('Yes, delete', 'nt-btn danger', function () { remove(n); }), btn('Cancel', 'nt-btn', function () { confirming[n.id] = false; draw(); }));
          } else {
            del = btn('Delete', 'nt-del', function () { confirming[n.id] = true; draw(); }); del.setAttribute('aria-label', 'Delete note by ' + n.author);
          }
          ul.appendChild(h('li', { class: 'nt-item' },
            h('span', { class: 'nt-badge', style: 'background:' + colour(n.author), 'aria-hidden': 'true', text: initials(n.author) }),
            h('div', { class: 'nt-main' },
              h('div', { class: 'nt-meta' }, h('b', { text: n.author }), h('span', { title: t.full, text: t.short }), del),
              h('p', { class: 'nt-text', text: n.body }))));
        });
        body.appendChild(ul);
      } else {
        body.appendChild(h('p', { class: 'nt-hint', text: 'No notes yet.' }));
      }
    }
    function btn(text, cls, fn) { var b = h('button', { type: 'button', class: cls, text: text }); b.addEventListener('click', fn); return b; }
    function remove(n) {
      call('/api/notes/delete', 'POST', { id: n.id }).then(function () {
        state.byId[id] = (state.byId[id] || []).filter(function (x) { return x.id !== n.id; }); confirming[n.id] = false; errors[id] = '';
      }).catch(function (e) { errors[id] = e.message; confirming[n.id] = false; }).then(draw);
    }
    function form() {
      var f = h('div', { class: 'nt-form' }), names = state.names, select = null;
      var other = h('input', { type: 'text', 'aria-label': 'Your name', placeholder: 'Your name', maxlength: '60', autocomplete: 'off' });
      if (names.length) {
        select = h('select', { 'aria-label': 'Who is writing this note' }, h('option', { value: '', text: 'Select your name' }));
        names.forEach(function (nm) { select.appendChild(h('option', { value: nm, text: nm })); });
        select.appendChild(h('option', { value: '__other', text: 'Someone else…' }));
        select.value = names.indexOf(who) !== -1 ? who : (who ? '__other' : '');
        other.value = names.indexOf(who) === -1 ? who : '';
        other.hidden = select.value !== '__other';
        select.addEventListener('change', function () {
          other.hidden = select.value !== '__other';
          if (select.value && select.value !== '__other') { who = select.value; saveWho(); }
          if (!other.hidden) other.focus();
        });
      } else { other.value = who; }
      var ta = h('textarea', { 'aria-label': 'Note', placeholder: 'Add a note for other staff (2000 characters at most)', maxlength: '2000', rows: '3' });
      ta.value = drafts[id] || '';
      ta.addEventListener('input', function () { drafts[id] = ta.value; });
      var add = h('button', { type: 'button', class: 'nt-btn primary', text: busy[id] ? 'Saving…' : 'Add note' });
      if (busy[id]) add.disabled = true;
      add.addEventListener('click', function () {
        var author = (select && select.value && select.value !== '__other') ? select.value : other.value.trim(), text = ta.value.trim();
        if (!author) { errors[id] = 'Choose or type your name first.'; draw(); return; }
        if (!text) { errors[id] = 'Write something first.'; draw(); return; }
        busy[id] = true; errors[id] = ''; drafts[id] = ta.value; draw();
        call('/api/notes', 'POST', { response_id: id, author: author, body: text }).then(function (d) {
          who = d.note.author; saveWho(); drafts[id] = ''; state.byId[id] = [d.note].concat(state.byId[id] || []);
          if (!state.names.some(function (x) { return x.toLowerCase() === who.toLowerCase(); })) { // a new name: offer it to everyone from now on
            state.names.push(who); state.names.sort(function (a, b) { return a.toLowerCase() < b.toLowerCase() ? -1 : 1; });
          }
        }).catch(function (e) { errors[id] = e.message; }).then(function () { busy[id] = false; draw(); });
      });
      f.appendChild(h('div', { class: 'nt-row' }, select, other));
      f.appendChild(ta);
      if (errors[id]) f.appendChild(h('p', { class: 'nt-err', role: 'alert', text: errors[id] }));
      f.appendChild(add);
      return f;
    }
    draw();
    return box;
  }
  return { load: load, section: section };
})();

// ---------------------------------------------------------------------------------------------
// Searchable multi-select dropdown, used for the filters on both pages.
// The page rebuilds its filters after every pick, so whether a dropdown is open, what was typed and how far the
// list was scrolled are kept here, outside the elements.
var SearchSelect = (function () {
  'use strict';
  var st = {}, boxes = {};
  function h(tag, props) {
    var n = document.createElement(tag); props = props || {};
    Object.keys(props).forEach(function (k) { if (k === 'class') n.className = props[k]; else if (k === 'text') n.textContent = props[k]; else n.setAttribute(k, props[k]); });
    for (var i = 2; i < arguments.length; i++) { var c = arguments[i]; if (c) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); }
    return n;
  }
  function chevron() {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('width', '16'); s.setAttribute('height', '16'); s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor'); s.setAttribute('stroke-width', '2.2'); s.setAttribute('stroke-linecap', 'round'); s.setAttribute('stroke-linejoin', 'round'); s.setAttribute('aria-hidden', 'true');
    var p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', 'm6 9 6 6 6-6'); s.appendChild(p); return s;
  }
  function has(list, t) { var l = t.toLowerCase(); return list.some(function (x) { return x.toLowerCase() === l; }); }
  var LIMIT = 200;
  function closeId(id) {
    var s = st[id], b = boxes[id]; if (!s) return;
    s.open = false;
    if (b) { b.classList.remove('open'); var p = b.querySelector('.ss-panel'), t = b.querySelector('.ss-trigger'); if (p) p.hidden = true; if (t) t.setAttribute('aria-expanded', 'false'); }
  }

  // cfg: { id, label, options: [text], selected: [text], counts: {text: n}, onToggle(text) }
  function make(cfg) {
    var s = st[cfg.id] = st[cfg.id] || { open: false, query: '', active: -1, scroll: 0, focus: false };
    var box = h('div', { class: 'ss' + (s.open ? ' open' : '') });
    var listId = 'ss-list-' + cfg.id;
    var n = cfg.selected.length;
    var trigger = h('button', { type: 'button', class: 'ss-trigger', 'aria-haspopup': 'listbox', 'aria-expanded': String(s.open), 'aria-controls': listId, 'data-ss': cfg.id },
      h('span', { class: 'ss-text', text: n ? n + ' selected' : 'Choose or search…' }), chevron());
    var input = h('input', { type: 'text', class: 'ss-input', role: 'combobox', 'aria-expanded': 'true', 'aria-controls': listId, 'aria-autocomplete': 'list',
      'aria-label': 'Search ' + cfg.label.toLowerCase(), placeholder: 'Type to search ' + cfg.label.toLowerCase(), autocomplete: 'off', spellcheck: 'false' });
    input.value = s.query;
    var list = h('ul', { class: 'ss-list', id: listId, role: 'listbox', 'aria-multiselectable': 'true', 'aria-label': cfg.label });
    var more = h('p', { class: 'ss-more' });
    var panel = h('div', { class: 'ss-panel' }, input, list, more);
    panel.hidden = !s.open;
    var chips = h('div', { class: 'ss-chips' });
    cfg.selected.forEach(function (t) {
      var b = h('button', { type: 'button', class: 'ss-chip', 'aria-label': 'Remove ' + t, text: t });
      b.appendChild(h('span', { 'aria-hidden': 'true', class: 'ss-x', text: '×' }));
      b.addEventListener('click', function () { s.focus = false; cfg.onToggle(t); });
      chips.appendChild(b);
    });
    var visible = [];
    function drawList() {
      list.textContent = ''; visible = [];
      var q = s.query.trim().toLowerCase(), shown = 0, total = 0;
      cfg.options.forEach(function (t) {
        if (q && t.toLowerCase().indexOf(q) === -1) return;
        total++; if (shown >= LIMIT) return; shown++;
        var on = has(cfg.selected, t), i = visible.length;
        var li = h('li', { class: 'ss-opt' + (i === s.active ? ' active' : ''), role: 'option', id: listId + '-' + i, 'aria-selected': String(on) },
          h('span', { class: 'ss-box', 'aria-hidden': 'true', text: on ? '✓' : '' }), h('span', { class: 'ss-name', text: t }),
          cfg.counts && cfg.counts[t] ? h('span', { class: 'ss-num', text: String(cfg.counts[t]) }) : null);
        li.addEventListener('mousedown', function (e) { e.preventDefault(); });
        li.addEventListener('click', function () { s.focus = true; cfg.onToggle(t); });
        visible.push(t); list.appendChild(li);
      });
      if (!visible.length) list.appendChild(h('li', { class: 'ss-empty', text: q ? 'No match. Try fewer letters.' : 'Nothing to choose yet.' }));
      more.textContent = total > shown ? (total - shown) + ' more. Keep typing to narrow the list.' : '';
      more.hidden = !more.textContent;
      if (s.active >= 0 && s.active < visible.length) input.setAttribute('aria-activedescendant', listId + '-' + s.active); else input.removeAttribute('aria-activedescendant');
    }
    function setOpen(v) {
      if (v) Object.keys(st).forEach(function (id) { if (id !== cfg.id) closeId(id); });
      s.open = v; box.classList.toggle('open', v); panel.hidden = !v; trigger.setAttribute('aria-expanded', String(v));
      if (v) { drawList(); input.focus(); }
    }
    trigger.addEventListener('click', function () { s.active = -1; setOpen(!s.open); });
    input.addEventListener('input', function () { s.query = input.value; s.active = -1; drawList(); });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); s.active = Math.min(visible.length - 1, s.active + 1); drawList(); scrollActive(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); s.active = Math.max(0, s.active - 1); drawList(); scrollActive(); }
      else if (e.key === 'Enter') { e.preventDefault(); var t = visible[s.active >= 0 ? s.active : (visible.length === 1 || s.query.trim() ? 0 : -1)]; if (t) { s.focus = true; cfg.onToggle(t); } }
      else if (e.key === 'Escape') { e.preventDefault(); closeId(cfg.id); trigger.focus(); }
    });
    function scrollActive() { var el = document.getElementById(listId + '-' + s.active); if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' }); }
    list.addEventListener('scroll', function () { s.scroll = list.scrollTop; });
    box.appendChild(trigger); box.appendChild(panel); box.appendChild(chips);
    boxes[cfg.id] = box;
    if (s.open) {
      drawList();
      setTimeout(function () { // after the page has put this box on screen
        list.scrollTop = s.scroll;
        if (s.focus) { input.focus(); var l = input.value.length; try { input.setSelectionRange(l, l); } catch (e) { /* not supported */ } s.focus = false; }
      }, 0);
    }
    return box;
  }
  // A click anywhere outside an open dropdown closes it.
  document.addEventListener('mousedown', function (e) {
    Object.keys(st).forEach(function (id) { var b = boxes[id]; if (st[id].open && b && !b.contains(e.target)) closeId(id); });
  });
  document.addEventListener('focusin', function (e) {
    Object.keys(st).forEach(function (id) { var b = boxes[id]; if (st[id].open && b && !b.contains(e.target)) closeId(id); });
  });
  return { make: make };
})();

// ---------------------------------------------------------------------------------------------
// Site colors: a small corner panel. Edits show on the page straight away but only become permanent (and visible to all staff) when Save is pressed.
var Theme = (function () {
  'use strict';
  var ITEMS = [
    { key: 'accent', label: 'Buttons and Selected Items', css: '--accent', def: '#6f52c8', against: '#ffffff', note: 'white text sits on it' },
    { key: 'lime', label: 'Filter Titles and Matches', css: '--lime', def: '#d9e583', against: '#0a090a', note: 'dark text sits on it' },
    { key: 'coral', label: 'Missing Labels', css: '--coral', def: '#f69195', against: '#0a090a', note: 'dark text sits on it' },
    { key: 'sky', label: 'Accent Highlights', css: '--sky', def: '#a7d3f0', against: '#0a090a', note: 'dark text sits on it' },
    { key: 'link', label: 'Links', css: '--link', def: '#0030ef', against: 'background', note: 'it is drawn on the page background' },
    { key: 'background', label: 'Background', css: '--bg', def: '#f9f4eb', against: '#1c1248', note: 'dark text sits on it' },
    { key: 'banner', label: 'Banners', css: '--hero-bg', def: '#1c1248', against: '#ecf2c1', note: 'light text sits on it' }
  ];
  var HEX = /^#[0-9a-f]{6}$/i;
  function h(tag, props) {
    var n = document.createElement(tag); props = props || {};
    Object.keys(props).forEach(function (k) { if (k === 'class') n.className = props[k]; else if (k === 'text') n.textContent = props[k]; else n.setAttribute(k, props[k]); });
    for (var i = 2; i < arguments.length; i++) { var c = arguments[i]; if (c) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); }
    return n;
  }
  function lum(hex) {
    var v = [1, 3, 5].map(function (i) { var c = parseInt(hex.slice(i, i + 2), 16) / 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); });
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  }
  function ratio(a, b) { var x = lum(a), y = lum(b), hi = Math.max(x, y), lo = Math.min(x, y); return (hi + 0.05) / (lo + 0.05); }
  function normalize(v) {
    v = String(v || '').trim().toLowerCase(); if (v.charAt(0) !== '#') v = '#' + v;
    if (/^#[0-9a-f]{3}$/.test(v)) v = '#' + v.slice(1).split('').map(function (c) { return c + c; }).join('');
    return HEX.test(v) ? v : '';
  }
  function call(path, method, body) {
    var opts = { method: method, credentials: 'same-origin' };
    if (body) { opts.headers = { 'Content-Type': 'application/json' }; opts.body = JSON.stringify(body); }
    return fetch(path, opts).then(function (res) {
      if (res.status === 401) { location.reload(); throw new Error('Please sign in again'); }
      return res.json().then(function (d) { if (!res.ok) throw new Error(d.error || 'Something went wrong'); return d; }, function () { throw new Error('Something went wrong'); });
    });
  }
  var committed = {}, working = {}; // what is saved for everyone, and what is on screen now
  ITEMS.forEach(function (it) { committed[it.key] = it.def; working[it.key] = it.def; });
  var live = false; // true once this script (not the server's saved-colors style) is in charge of the colors
  var fab, panel, status, saveBtn, prevBtn, rows = {};
  function paint(it, v) {
    if (v === it.def && live) document.documentElement.style.removeProperty(it.css); // back to the page's own value, which also suits dark mode
    else document.documentElement.style.setProperty(it.css, v);
  }
  function paintAll() { ITEMS.forEach(function (it) { paint(it, working[it.key]); }); }
  function dirty() { return ITEMS.filter(function (it) { return working[it.key] !== committed[it.key]; }); }
  function showRow(it) {
    var r = rows[it.key]; if (!r) return;
    var v = working[it.key]; r.swatch.value = v; r.hex.value = v.toUpperCase();
    var bg = it.against === 'background' ? working.background : it.against;
    var c = ratio(v, bg), low = c < 4.5;
    r.warn.textContent = low ? 'Low contrast (' + c.toFixed(1) + ':1): text may be hard to read, because ' + it.note + '.' : '';
    r.warn.hidden = !low;
  }
  function refresh() {
    ITEMS.forEach(showRow);
    var n = dirty().length; saveBtn.disabled = !n; prevBtn.disabled = !n;
  }
  function stage(it, v) {
    v = normalize(v);
    if (!v) { status.textContent = 'Use a six-digit hex code like #A7D3F0.'; showRow(it); return; }
    working[it.key] = v; paint(it, v); refresh();
    status.textContent = dirty().length ? 'Unsaved changes. Press Save to keep them for all staff.' : '';
  }
  function saveAll() {
    var keys = dirty(); if (!keys.length) { status.textContent = 'Nothing to save.'; return; }
    saveBtn.disabled = true; prevBtn.disabled = true; status.textContent = 'Saving…';
    var chain = Promise.resolve();
    keys.forEach(function (it) {
      chain = chain.then(function () {
        var v = working[it.key];
        var p = v === it.def ? call('/api/theme/reset', 'POST', { key: it.key }) : call('/api/theme', 'POST', { key: it.key, value: v });
        return p.then(function () { committed[it.key] = v; });
      });
    });
    chain.then(function () { refresh(); status.textContent = 'Saved for all staff.'; })
      .catch(function (e) { refresh(); status.textContent = 'Could not save: ' + e.message; });
  }
  function toPrevious() {
    ITEMS.forEach(function (it) { working[it.key] = committed[it.key]; });
    paintAll(); refresh(); status.textContent = 'Back to the last saved colors.';
  }
  function setOpen(open) {
    if (!open && !panel.hidden && dirty().length) { // closing throws away anything that was not saved
      ITEMS.forEach(function (it) { working[it.key] = committed[it.key]; });
      paintAll(); refresh();
    }
    panel.hidden = !open; fab.setAttribute('aria-expanded', String(open));
    if (open) { status.textContent = 'Loading…'; load(); }
  }
  function build() {
    status = h('p', { class: 'th-status', role: 'status', 'aria-live': 'polite' });
    var x = h('button', { type: 'button', class: 'th-x', 'aria-label': 'Close site colors', text: '×' });
    x.addEventListener('click', function () { setOpen(false); fab.focus(); });
    panel = h('section', { class: 'th-panel', id: 'theme-panel', 'aria-label': 'Site colors' }, x, h('h2', { text: 'Site colors' }),
      h('p', { class: 'th-help', text: 'Try colors out here, then press Save to keep them for everyone who uses the site. Closing without saving undoes your changes.' }));
    panel.hidden = true;
    ITEMS.forEach(function (it) {
      var swatch = h('input', { type: 'color', class: 'th-swatch', 'aria-label': it.label + ' color picker' });
      var hex = h('input', { type: 'text', class: 'th-hex', 'aria-label': it.label + ' hex code', maxlength: '7', spellcheck: 'false', autocomplete: 'off' });
      var warn = h('p', { class: 'th-warn', role: 'status' }); warn.hidden = true;
      swatch.addEventListener('input', function () { paint(it, swatch.value); hex.value = swatch.value.toUpperCase(); });
      swatch.addEventListener('change', function () { stage(it, swatch.value); });
      hex.addEventListener('change', function () { stage(it, hex.value); });
      hex.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); stage(it, hex.value); } });
      rows[it.key] = { swatch: swatch, hex: hex, warn: warn };
      panel.appendChild(h('div', { class: 'th-row' }, h('label', { class: 'th-label', text: it.label }), h('div', { class: 'th-controls' }, swatch, hex), warn));
    });
    prevBtn = h('button', { type: 'button', class: 'th-all', text: 'Reset to previous' });
    saveBtn = h('button', { type: 'button', class: 'th-save', text: 'Save' });
    prevBtn.addEventListener('click', toPrevious); saveBtn.addEventListener('click', saveAll);
    panel.appendChild(h('div', { class: 'th-actions' }, prevBtn, saveBtn)); panel.appendChild(status);
    var svg = '<circle cx="13.5" cy="6.5" r="1"></circle><circle cx="17.5" cy="10.5" r="1"></circle><circle cx="8.5" cy="7.5" r="1"></circle><circle cx="6.5" cy="12.5" r="1"></circle><path d="M12 2a10 10 0 1 0 0 20 2 2 0 0 0 2-2c0-.5-.2-1-.5-1.300-.3-.4-.5-.8-.5-1.300a2 2 0 0 1 2-2H17a5 5 0 0 0 5-5c0-4.900-4.500-8.400-10-8.400Z"></path>';
    fab = h('button', { type: 'button', class: 'th-fab', id: 'theme-fab', 'aria-expanded': 'false', 'aria-controls': 'theme-panel', 'aria-label': 'Site colors', title: 'Site colors' });
    var icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    icon.setAttribute('width', '20'); icon.setAttribute('height', '20'); icon.setAttribute('viewBox', '0 0 24 24'); icon.setAttribute('fill', 'none'); icon.setAttribute('stroke', 'currentColor');
    icon.setAttribute('stroke-width', '2'); icon.setAttribute('stroke-linecap', 'round'); icon.setAttribute('stroke-linejoin', 'round'); icon.setAttribute('aria-hidden', 'true'); icon.innerHTML = svg; // fixed markup, no user data
    fab.appendChild(icon);
    fab.addEventListener('click', function () { setOpen(panel.hidden); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !panel.hidden) { setOpen(false); fab.focus(); } });
    document.body.appendChild(panel); document.body.appendChild(fab);
    refresh();
  }
  function load() {
    call('/api/theme', 'GET').then(function (d) {
      var wasDirty = dirty().length > 0, saved = d.theme || {};
      ITEMS.forEach(function (it) { var v = normalize(saved[it.key]); committed[it.key] = v || it.def; if (!wasDirty) working[it.key] = committed[it.key]; });
      var s = document.getElementById('theme-css'); if (s) s.parentNode.removeChild(s); // from now on the colors are applied from here
      live = true; paintAll(); refresh();
      status.textContent = dirty().length ? 'Unsaved changes. Press Save to keep them for all staff.' : '';
    }).catch(function (e) { status.textContent = 'Colors cannot be saved yet. ' + e.message; });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build); else build();
  return { load: load };
})();
