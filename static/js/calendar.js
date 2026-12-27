/* JDS calendar app. All times are local wall time as text ("2026-03-05T09:00"). */
(function () {
  'use strict';
  function $(id) { return document.getElementById(id); }
  var S = JSON.parse($('cal-data').textContent), esc = JDS.esc, HOUR = 48;
  var MONTHS = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember'];
  var DAYS = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'];
  function get(k, d) { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } }
  function set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } }
  var start = (document.cookie.match(/(?:^|; )jds-cal=(month|week|day|list)/) || [])[1];  // setting of the account
  var view = start || get('jds-cal-view', innerWidth < 701 ? 'list' : 'month'), day = date(S.day), mini = date(S.day), hidden = get('jds-cal-hidden', []);
  var body = $('calBody'), dialog = $('calDialog'), form = $('calForm'), editing = null, query = '', loadRun = 0;

  /* Dates at noon, so that summer time never changes the day. */
  function date(t) { var p = t.slice(0, 10).split('-'); return new Date(+p[0], p[1] - 1, +p[2], 12); }
  function two(n) { return (n < 10 ? '0' : '') + n; }
  function iso(d) { return d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate()); }
  function add(d, n) { return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n, 12); }
  function monday(d) { return add(d, -((d.getDay() + 6) % 7)); }
  function between(a, b) { return Math.round((b - a) / 864e5); }
  function minutes(t) { return +t.slice(11, 13) * 60 + +t.slice(14, 16); }
  function shift(t, days, mins) { var m = minutes(t) + mins, extra = Math.floor(m / 1440); m -= extra * 1440; return iso(add(date(t), days + extra)) + 'T' + two(Math.floor(m / 60)) + ':' + two(m % 60); }
  function length(a, b) { return between(date(a), date(b)) * 1440 + minutes(b) - minutes(a); }
  function week(d) { var t = add(monday(d), 3), f = new Date(t.getFullYear(), 0, 4, 12); return 1 + Math.round(between(monday(f), monday(d)) / 7); }

  function range() {
    if (view === 'month') { var first = monday(new Date(day.getFullYear(), day.getMonth(), 1, 12)); return [first, add(first, 42)]; }
    if (view === 'week') return [monday(day), add(monday(day), 7)];
    if (view === 'day') return [day, add(day, 1)];
    return [day, add(day, 60)];
  }
  function visible() { return S.events.filter(function (e) { return hidden.indexOf(e.calendar) < 0; }); }
  /* An event that ends at midnight does not belong to the next day. */
  function lastDay(e) { return !e.all_day && e.end.slice(11) === '00:00' && e.end > e.start ? iso(add(date(e.end), -1)) : e.end.slice(0, 10); }
  function on(d) { var t = iso(d); return visible().filter(function (e) { return e.start.slice(0, 10) <= t && lastDay(e) >= t; }); }
  function long(e) { return e.all_day || lastDay(e) !== e.start.slice(0, 10); }

  function load(force) {
    draw();
    if (!S.loggedIn) return;
    var r = range(), a = iso(r[0]), b = iso(r[1]);
    if (!force && S.loaded && S.loaded[0] <= a && S.loaded[1] >= b) return;
    a = iso(add(r[0], -14)); b = iso(add(r[1], 14));
    var run = ++loadRun;
    fetch('/planner/events/?from=' + a + '&to=' + b).then(function (x) { if (!x.ok) throw new Error(); return x.json(); })
      .then(function (d) { if (run === loadRun) { S.events = d.events; S.loaded = [a, b]; draw(); } })
      .catch(function () { if (run === loadRun) $('calTitle').textContent += ' (nicht geladen)'; });
  }

  function chip(e) {
    return '<button class="cal-ev' + (long(e) ? ' full' : '') + '" draggable="true" data-e="' + S.events.indexOf(e) + '" style="--c:' + esc(e.color) + '" title="' + esc(e.title + (e.location ? ' · ' + e.location : '')) + '">' + (long(e) ? '' : '<b>' + e.start.slice(11) + '</b> ') + esc(e.title) + '</button>';
  }
  function draw() {
    var r = range(), end = add(r[1], -1), title;
    $('calView').value = view;
    if (query) title = 'Suche: ' + query;
    else if (view === 'day') title = day.getDate() + '. ' + MONTHS[day.getMonth()] + ' ' + day.getFullYear();
    else if (view === 'week' && r[0].getMonth() !== end.getMonth()) title = MONTHS[r[0].getMonth()].slice(0, 3) + ' – ' + MONTHS[end.getMonth()].slice(0, 3) + ' ' + end.getFullYear();
    else title = (innerWidth < 701 ? MONTHS[day.getMonth()].slice(0, 3) : MONTHS[day.getMonth()]) + ' ' + day.getFullYear();
    $('calTitle').textContent = title; document.title = title + ' – JDS Kalender';
    body.className = 'cal-view is-' + (query ? 'list' : view);
    if (query) drawList(S.found || []); else if (view === 'month') drawMonth(r[0]); else if (view === 'list') drawList(visible().filter(function (e) { return lastDay(e) >= iso(day) && e.start.slice(0, 10) < iso(r[1]); })); else drawWeek(r[0], view === 'day' ? 1 : 7);
    drawMini(); drawCalendars();
  }
  function drawMonth(first) {
    var room = Math.max(1, Math.floor(((innerHeight - 112) / 6 - 32) / 23)), html = '<div class="cal-wd">' + DAYS.map(function (d) { return '<span>' + d + '</span>'; }).join('') + '</div><div class="cal-grid">';
    for (var i = 0; i < 42; i++) {
      var d = add(first, i), own = on(d).sort(function (a, b) { return long(b) - long(a) || (a.start < b.start ? -1 : 1); }), show = own.length > room ? room - 1 : room;
      html += '<div class="cal-day' + (iso(d) === S.today ? ' today' : '') + (d.getMonth() !== day.getMonth() ? ' other' : '') + '" data-day="' + iso(d) + '"><button class="cal-num" data-go="' + iso(d) + '" aria-label="' + d.getDate() + '. ' + MONTHS[d.getMonth()] + '">' + (d.getDate() === 1 ? '1. ' + MONTHS[d.getMonth()].slice(0, 3) : d.getDate()) + '</button>' + own.slice(0, show).map(chip).join('') + (own.length > show ? '<button class="cal-more" data-go="' + iso(d) + '">' + (own.length - show) + ' weitere</button>' : '') + '</div>';
    }
    body.innerHTML = html + '</div>';
  }
  function drawWeek(first, count) {
    var head = '<div class="cal-whead"><span class="cal-kw">KW ' + week(first) + '</span>', all = '<div class="cal-all"><span></span>', cols = '';
    for (var i = 0; i < count; i++) {
      var d = add(first, i), t = iso(d), own = on(d), timed = own.filter(function (e) { return !long(e); }).sort(function (a, b) { return a.start < b.start ? -1 : a.start > b.start ? 1 : length(b.start, b.end) - length(a.start, a.end); });
      head += '<button data-go="' + t + '" class="' + (t === S.today ? 'today' : '') + '"><small>' + DAYS[(d.getDay() + 6) % 7] + '</small><b>' + d.getDate() + '</b></button>';
      all += '<div data-day="' + t + '">' + own.filter(long).map(chip).join('') + '</div>';
      /* Overlapping events share the width. */
      var groups = [], until = -1;
      timed.forEach(function (e) {
        var a = minutes(e.start), b = Math.max(a + 25, a + length(e.start, e.end));
        if (a >= until) { groups.push([]); until = b; } else until = Math.max(until, b);
        var g = groups[groups.length - 1], lane = 0;
        while (g.some(function (x) { return x.lane === lane && x.b > a; })) lane++;
        g.push({ e: e, a: a, b: b, lane: lane });
      });
      cols += '<div class="cal-col" data-day="' + t + '">' + groups.map(function (g) {
        var lanes = 1 + Math.max.apply(null, g.map(function (x) { return x.lane; }));
        return g.map(function (x) { return '<button class="cal-block" draggable="true" data-e="' + S.events.indexOf(x.e) + '" style="--c:' + esc(x.e.color) + ';top:' + x.a / 60 * HOUR + 'px;height:' + ((x.b - x.a) / 60 * HOUR - 2) + 'px;left:' + x.lane / lanes * 100 + '%;width:calc(' + 100 / lanes + '% - 4px)"><b>' + esc(x.e.title) + '</b><small>' + x.e.start.slice(11) + '–' + x.e.end.slice(11) + (x.e.location ? ', ' + esc(x.e.location) : '') + '</small></button>'; }).join('');
      }).join('') + (t === S.today ? '<i class="cal-now" style="top:' + (new Date().getHours() + new Date().getMinutes() / 60) * HOUR + 'px"></i>' : '') + '</div>';
    }
    var hours = ''; for (var h = 1; h < 24; h++) hours += '<span style="top:' + h * HOUR + 'px">' + two(h) + ':00</span>';
    var old = body.querySelector('.cal-scroll'), top = old ? old.scrollTop : 7 * HOUR;
    body.style.setProperty('--n', count);
    body.innerHTML = head + '</div>' + all + '</div><div class="cal-scroll"><div class="cal-cols" style="height:' + 24 * HOUR + 'px"><div class="cal-hours">' + hours + '</div>' + cols + '</div></div>';
    var box = body.querySelector('.cal-scroll'); box.scrollTop = top;
    body.style.setProperty('--bar', box.offsetWidth - box.clientWidth + 'px');
  }
  function drawList(events) {
    var html = '', last = '';
    events.forEach(function (e) {
      var from = e.start.slice(0, 10), t = !query && from < iso(day) ? iso(day) : from, d = date(t);
      if (t !== last) html += (last ? '</div></section>' : '') + '<section class="cal-lday' + (t === S.today ? ' today' : '') + '"><h2><b>' + d.getDate() + '</b>' + MONTHS[d.getMonth()].slice(0, 3) + (d.getFullYear() !== date(S.today).getFullYear() ? ' ' + d.getFullYear() : '') + ', ' + DAYS[(d.getDay() + 6) % 7] + '</h2><div>';
      last = t;
      var i = S.events.indexOf(e);
      html += '<button class="cal-litem" style="--c:' + esc(e.color) + '" data-' + (i < 0 ? 'f="' + S.found.indexOf(e) : 'e="' + i) + '"><i></i><span>' + (e.all_day ? 'Ganztägig' : e.start.slice(11) + ' – ' + e.end.slice(11)) + '</span><b>' + esc(e.title) + '</b><small>' + esc(e.location) + '</small></button>';
    });
    body.innerHTML = html ? html + '</div></section>' : '<div class="ios-empty">' + (query ? 'Kein Termin passt zu „' + esc(query) + '“.' : 'Keine Termine in den nächsten 60 Tagen.') + '</div>';
  }
  function drawMini() {
    var first = monday(new Date(mini.getFullYear(), mini.getMonth(), 1, 12)), html = '<div class="cal-mh"><b>' + MONTHS[mini.getMonth()] + ' ' + mini.getFullYear() + '</b><button data-m="-1" aria-label="Voriger Monat"><svg class="ic"><use href="#i-left"/></svg></button><button data-m="1" aria-label="Nächster Monat"><svg class="ic"><use href="#i-right"/></svg></button></div><div class="cal-mg">' + DAYS.map(function (d) { return '<span>' + d.charAt(0) + '</span>'; }).join('');
    for (var i = 0; i < 42; i++) { var d = add(first, i), t = iso(d); html += '<button data-go="' + t + '" class="' + (t === S.today ? 'today ' : '') + (t === iso(day) ? 'sel ' : '') + (d.getMonth() !== mini.getMonth() ? 'other' : '') + '">' + d.getDate() + '</button>'; }
    $('calMini').innerHTML = html + '</div>';
  }
  function drawCalendars() {
    $('calList').innerHTML = S.calendars.map(function (c) { return '<div style="--c:' + esc(c.color) + '"><label><input type="checkbox" data-c="' + c.id + '"' + (hidden.indexOf(c.id) < 0 ? ' checked' : '') + '> ' + esc(c.name) + '</label><button data-edit="' + c.id + '" aria-label="' + esc(c.name) + ' bearbeiten" title="Bearbeiten">⋯</button></div>'; }).join('');
  }

  /* --- editing --- */
  function login() { location.href = '/login/?next=/planner/'; }
  function post(url, data) {
    return fetch(url, { method: 'POST', body: new URLSearchParams(data), headers: { 'X-CSRFToken': JDS.csrf(), Accept: 'application/json' } }).then(function (r) { return r.json(); }).then(function (d) { if (d.error) throw new Error(d.error); return d; });
  }
  function untilShown() { $('calUntil').hidden = !form.repeat.value; }
  function edit(e, start, end) {
    if (!S.loggedIn) { login(); return; }
    editing = e || null; form.reset(); $('calError').hidden = true;
    var a = e ? e.first : start, b = e ? e.last : end;
    form.title.value = e ? e.title : ''; form.location.value = e ? e.location : ''; form.description.value = e ? e.description : '';
    form.d1.value = a.slice(0, 10); form.t1.value = a.slice(11); form.d2.value = b.slice(0, 10); form.t2.value = b.slice(11);
    form.all_day.checked = !!(e && e.all_day); form.repeat.value = e ? e.repeat : ''; form.repeat_until.value = e ? e.until : '';
    form.calendar.innerHTML = S.calendars.map(function (c) { return '<option value="' + c.id + '">' + esc(c.name) + '</option>'; }).join('');
    form.calendar.value = e ? e.calendar : S.calendars[0].id; form.color.value = e ? e.color : S.calendars[0].color;
    $('calDelete').hidden = !e; $('calSeries').hidden = !(e && e.repeat);
    allDay(); untilShown(); place(); dialog.showModal(); form.title.focus();
  }
  function allDay() { form.t1.hidden = form.t2.hidden = form.all_day.checked; }
  function place() { var a = $('calMap'); a.hidden = !form.location.value; a.href = '/search/maps/?q=' + encodeURIComponent(form.location.value); }
  form.all_day.onchange = allDay; form.repeat.onchange = untilShown; form.location.oninput = place;
  form.calendar.onchange = function () { var c = S.calendars.filter(function (x) { return x.id == form.calendar.value; })[0]; if (c) form.color.value = c.color; };
  var before = '';
  ['d1', 't1'].forEach(function (n) {
    form[n].onfocus = function () { before = form.d1.value + 'T' + (form.t1.value || '09:00'); };
    form[n].onchange = function () {
      var now = form.d1.value + 'T' + (form.t1.value || '09:00'); if (!form.d1.value || before.length < 16) return;
      var end = shift(form.d2.value + 'T' + (form.t2.value || '10:00'), 0, length(before, now)); form.d2.value = end.slice(0, 10); form.t2.value = end.slice(11); before = now;
    };
  });
  function save(e, values) { return post(e ? '/planner/edit/' + e.id + '/' : '/planner/create/', values).then(function () { load(true); }); }
  form.onsubmit = function (ev) {
    ev.preventDefault();
    var all = form.all_day.checked, data = { title: form.title.value.trim() || 'Ohne Titel', location: form.location.value, description: form.description.value, start_time: form.d1.value + 'T' + (all ? '00:00' : form.t1.value), end_time: form.d2.value + 'T' + (all ? '23:59' : form.t2.value), repeat: form.repeat.value, repeat_until: form.repeat.value ? form.repeat_until.value : '', calendar: form.calendar.value, color: form.color.value };
    if (all) data.all_day = 'on';
    save(editing, data).then(function () { dialog.close(); if (query) search(); }).catch(function (x) { $('calError').textContent = x.message; $('calError').hidden = false; });
  };
  $('calCancel').onclick = function () { dialog.close(); };
  dialog.addEventListener('mousedown', function (e) { if (e.target === dialog) dialog.close(); });
  $('calDelete').onclick = function () {
    if (!confirm(editing.repeat ? 'Die ganze Serie „' + editing.title + '“ löschen?' : 'Termin „' + editing.title + '“ löschen?')) return;
    post('/planner/delete/' + editing.id + '/', {}).then(function () { dialog.close(); load(true); if (query) search(); }).catch(function (x) { alert(x.message); });
  };
  function values(e, days, mins) {
    var d = { title: e.title, location: e.location, description: e.description, start_time: shift(e.first, days, mins), end_time: shift(e.last, days, mins), repeat: e.repeat, repeat_until: e.until, calendar: e.calendar, color: e.color };
    if (e.all_day) d.all_day = 'on';
    return d;
  }
  function fresh() {
    var now = new Date(), t = iso(view === 'month' && day.getMonth() === date(S.today).getMonth() && day.getFullYear() === date(S.today).getFullYear() ? date(S.today) : day) + 'T' + two(Math.min(now.getHours() + 1, 22)) + ':00';
    edit(null, t, shift(t, 0, 60));
  }

  /* --- clicks, dragging, keyboard --- */
  function slot(col, y) { return Math.max(0, Math.min(1425, Math.floor((y - col.getBoundingClientRect().top) / HOUR * 4) * 15)); }
  function go(t, v) { day = date(t); mini = date(t); if (v) { view = v; set('jds-cal-view', v); } query = ''; $('calSearch').value = ''; load(); }
  body.addEventListener('click', function (ev) {
    var item = ev.target.closest('[data-e],[data-f]'), to = ev.target.closest('[data-go]'), cell = ev.target.closest('[data-day]');
    if (item) edit(item.dataset.e !== undefined ? S.events[item.dataset.e] : S.found[item.dataset.f]);
    else if (to) go(to.dataset.go, 'day');
    else if (cell) {
      var m = cell.classList.contains('cal-col') ? Math.floor(slot(cell, ev.clientY) / 30) * 30 : 9 * 60, t = shift(cell.dataset.day + 'T00:00', 0, m);
      edit(null, t, shift(t, 0, 60));
    }
  });
  var drag = null;
  body.addEventListener('dragstart', function (ev) { var b = ev.target.closest('[data-e]'); if (!b) return; var cell = b.closest('[data-day]'); drag = { e: S.events[b.dataset.e], day: cell.dataset.day, y: ev.clientY - b.getBoundingClientRect().top }; ev.dataTransfer.effectAllowed = 'move'; ev.dataTransfer.setData('text/plain', drag.e.title); });
  body.addEventListener('dragover', function (ev) { if (drag && ev.target.closest('[data-day]')) ev.preventDefault(); });
  body.addEventListener('drop', function (ev) {
    var cell = ev.target.closest('[data-day]'); if (!drag || !cell) return; ev.preventDefault();
    var days = between(date(drag.day), date(cell.dataset.day)), mins = cell.classList.contains('cal-col') && !long(drag.e) ? slot(cell, ev.clientY - drag.y + 6) - minutes(drag.e.start) : 0, e = drag.e; drag = null;
    if (days || mins) save(e, values(e, days, mins)).catch(function (x) { alert(x.message); });
  });
  body.addEventListener('dragend', function () { drag = null; });
  $('calSide').addEventListener('click', function (ev) {
    var b = ev.target.closest('button'); if (!b) return;
    if (b.dataset.m) { mini = new Date(mini.getFullYear(), mini.getMonth() + +b.dataset.m, 1, 12); drawMini(); }
    else if (b.dataset.go) { go(b.dataset.go); document.body.classList.remove('cal-side-open'); }
    else if (b.dataset.edit) calendarDialog(S.calendars.filter(function (c) { return c.id == b.dataset.edit; })[0]);
  });
  $('calList').addEventListener('change', function (ev) { var id = +ev.target.dataset.c; hidden = hidden.filter(function (x) { return x !== id; }); if (!ev.target.checked) hidden.push(id); set('jds-cal-hidden', hidden); draw(); });

  function calendarDialog(c) {
    if (!S.loggedIn) { login(); return; }
    var box = document.createElement('dialog'); box.className = 'cal-dialog small';
    box.innerHTML = '<form><h2>' + (c ? 'Kalender bearbeiten' : 'Neuer Kalender') + '</h2><p class="auth-error" hidden></p><div class="cal-field"><input name="name" maxlength="200" placeholder="Name, z.B. Arbeit" aria-label="Name" required value="' + esc(c ? c.name : '') + '"><input type="color" name="color" class="color-in" aria-label="Farbe" value="' + esc(c ? c.color : '#34a853') + '"></div><div class="form-foot"><button class="ios-btn ios-btn-blue">Speichern</button><button type="button" class="ios-btn" data-x>Abbrechen</button>' + (c && S.calendars.length > 1 ? '<button type="button" class="ios-btn ios-btn-red push" data-del>Löschen</button>' : '') + '</div></form>';
    document.body.appendChild(box); box.showModal(); box.addEventListener('close', function () { box.remove(); });
    var f = box.querySelector('form'), err = box.querySelector('.auth-error');
    function fail(x) { err.textContent = x.message; err.hidden = false; }
    box.querySelector('[data-x]').onclick = function () { box.close(); };
    f.onsubmit = function (e) { e.preventDefault(); post('/planner/calendars/', { id: c ? c.id : '', name: f.elements.name.value, color: f.color.value }).then(function (d) { if (c) { c.name = d.name; c.color = d.color; } else S.calendars.push({ id: d.id, name: d.name, color: d.color }); box.close(); draw(); }).catch(fail); };
    var del = box.querySelector('[data-del]');
    if (del) del.onclick = function () { if (confirm('„' + c.name + '“ mit allen Terminen darin löschen? Das lässt sich nicht rückgängig machen.')) post('/planner/calendars/', { id: c.id, action: 'delete' }).then(function () { S.calendars.splice(S.calendars.indexOf(c), 1); box.close(); load(true); }).catch(fail); };
  }
  $('calAdd').onclick = function () { calendarDialog(); };
  function step(n) { day = view === 'month' ? new Date(day.getFullYear(), day.getMonth() + n, 1, 12) : add(day, n * (view === 'week' ? 7 : view === 'day' ? 1 : 30)); mini = day; load(); }
  $('calPrev').onclick = function () { step(-1); }; $('calNext').onclick = function () { step(1); };
  $('calToday').onclick = function () { go(S.today); };
  $('calView').onchange = function () { view = this.value; set('jds-cal-view', view); load(); };
  $('calNew').onclick = $('calFab').onclick = fresh;
  $('calMenu').onclick = function () { document.body.classList.toggle(innerWidth < 901 ? 'cal-side-open' : 'cal-side-closed'); if (view === 'month') draw(); };
  var searchTimer;
  function search() {
    fetch('/planner/events/?q=' + encodeURIComponent(query)).then(function (r) { return r.json(); }).then(function (d) { S.found = d.events; if (query) draw(); }).catch(function () {});
  }
  $('calSearch').addEventListener('input', function () { clearTimeout(searchTimer); query = this.value.trim(); if (!query) { draw(); return; } if (S.loggedIn) searchTimer = setTimeout(search, 250); });
  document.addEventListener('keydown', function (e) {
    if (dialog.open || e.ctrlKey || e.metaKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || document.querySelector('dialog[open]')) return;
    var v = { m: 'month', w: 'week', t: 'day', l: 'list' }[e.key];
    if (v) { view = v; set('jds-cal-view', v); load(); }
    else if (e.key === 'n') { e.preventDefault(); fresh(); }
    else if (e.key === 'h') go(S.today);
    else if (e.key === 'ArrowLeft') step(-1); else if (e.key === 'ArrowRight') step(1);
  });
  var resizeTimer; addEventListener('resize', function () { clearTimeout(resizeTimer); resizeTimer = setTimeout(function () { if (view === 'month' && !query) draw(); }, 150); });
  load();
})();
