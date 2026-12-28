/* JDS calendar app. All times are local wall time as text ("2026-03-05T09:00"). */
(function () {
  'use strict';
  function $(id) { return document.getElementById(id); }
  var S = JSON.parse($('cal-data').textContent), esc = JDS.esc, HOUR = 48, ROW = 23;
  var MONTHS = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember'];
  var DAYS = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'], LONG = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag'];
  var COLORS = [['#d50000', 'Tomate'], ['#e67c73', 'Flamingo'], ['#f4511e', 'Mandarine'], ['#f6bf26', 'Banane'], ['#33b679', 'Salbei'], ['#0b8043', 'Basilikum'], ['#039be5', 'Pfau'], ['#007aff', 'Blau'], ['#3f51b5', 'Heidelbeere'], ['#7986cb', 'Lavendel'], ['#8e24aa', 'Traube'], ['#616161', 'Graphit']];
  function get(k, d) { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } }
  function set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } }
  var start = (document.cookie.match(/(?:^|; )jds-cal=(month|week|day|list)/) || [])[1];  // setting of the account
  var view = start || get('jds-cal-view', innerWidth < 701 ? 'list' : 'month'), day = date(S.day), mini = date(S.day), hidden = get('jds-cal-hidden', []);
  var body = $('calBody'), dialog = $('calDialog'), form = $('calForm'), editing = null, query = '', loadRun = 0, loadedAt = Date.now();
  var shown = [];  // the events on the screen; data-e is the place in this list
  if (!/^(day|days|week|month|year|list)$/.test(view)) view = 'month';

  /* Dates at noon, so that summer time never changes the day. */
  function date(t) { var p = t.slice(0, 10).split('-'); return new Date(+p[0], p[1] - 1, +p[2], 12); }
  function two(n) { return (n < 10 ? '0' : '') + n; }
  function iso(d) { return d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate()); }
  function now() { var d = new Date(); return iso(d) + 'T' + two(d.getHours()) + ':' + two(d.getMinutes()); }
  function add(d, n) { return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n, 12); }
  function wd(d) { return (d.getDay() + 6) % 7; }
  function monday(d) { return add(d, -wd(d)); }
  function between(a, b) { return Math.round((b - a) / 864e5); }
  function minutes(t) { return +t.slice(11, 13) * 60 + +t.slice(14, 16); }
  function shift(t, days, mins) { var m = minutes(t) + mins, extra = Math.floor(m / 1440); m -= extra * 1440; return iso(add(date(t), days + extra)) + 'T' + two(Math.floor(m / 60)) + ':' + two(m % 60); }
  function length(a, b) { return between(date(a), date(b)) * 1440 + minutes(b) - minutes(a); }
  function week(d) { var t = add(monday(d), 3), f = new Date(t.getFullYear(), 0, 4, 12); return 1 + Math.round(between(monday(f), monday(d)) / 7); }
  function dayText(d) { return LONG[wd(d)] + ', ' + d.getDate() + '. ' + MONTHS[d.getMonth()] + (d.getFullYear() !== date(S.today).getFullYear() ? ' ' + d.getFullYear() : ''); }
  function icon(name) { return '<svg class="ic"><use href="#i-' + name + '"/></svg>'; }

  /* --- public holidays in Germany; those of single states say so --- */
  var years = {};
  function holidays(y) {
    if (years[y]) return years[y];
    var a = y % 19, b = Math.floor(y / 100), c = y % 100, h = (19 * a + b - Math.floor(b / 4) - Math.floor((b - Math.floor((b + 8) / 25) + 1) / 3) + 15) % 30;
    var l = (32 + 2 * (b % 4) + 2 * Math.floor(c / 4) - h - c % 4) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451), n = h + l - 7 * m + 114;
    var easter = new Date(y, Math.floor(n / 31) - 1, n % 31 + 1, 12), nov = new Date(y, 10, 22, 12);
    function on(month, d) { return new Date(y, month - 1, d, 12); }
    return (years[y] = [
      [on(1, 1), 'Neujahr'], [on(1, 6), 'Heilige Drei Könige', 'Baden-Württemberg, Bayern, Sachsen-Anhalt'], [on(3, 8), 'Internationaler Frauentag', 'Berlin, Mecklenburg-Vorpommern'],
      [add(easter, -2), 'Karfreitag'], [easter, 'Ostersonntag', 'Brandenburg'], [add(easter, 1), 'Ostermontag'], [on(5, 1), 'Tag der Arbeit'], [add(easter, 39), 'Christi Himmelfahrt'],
      [add(easter, 49), 'Pfingstsonntag', 'Brandenburg'], [add(easter, 50), 'Pfingstmontag'], [add(easter, 60), 'Fronleichnam', 'Baden-Württemberg, Bayern, Hessen, Nordrhein-Westfalen, Rheinland-Pfalz, Saarland, teils Sachsen und Thüringen'],
      [on(8, 15), 'Mariä Himmelfahrt', 'Saarland, teils Bayern'], [on(9, 20), 'Weltkindertag', 'Thüringen'], [on(10, 3), 'Tag der Deutschen Einheit'],
      [on(10, 31), 'Reformationstag', 'Brandenburg, Bremen, Hamburg, Mecklenburg-Vorpommern, Niedersachsen, Sachsen, Sachsen-Anhalt, Schleswig-Holstein, Thüringen'],
      [on(11, 1), 'Allerheiligen', 'Baden-Württemberg, Bayern, Nordrhein-Westfalen, Rheinland-Pfalz, Saarland'], [add(nov, -((nov.getDay() + 4) % 7)), 'Buß- und Bettag', 'Sachsen'],
      [on(12, 25), '1. Weihnachtstag'], [on(12, 26), '2. Weihnachtstag']
    ].map(function (x) {
      return { fixed: true, title: x[1], description: x[2] ? 'Gesetzlicher Feiertag nur in: ' + x[2] : 'Gesetzlicher Feiertag in ganz Deutschland', location: '', start: iso(x[0]) + 'T00:00', end: iso(x[0]) + 'T23:59', all_day: true, color: '#0b8043', calendar: 'holidays', repeat: '' };
    }));
  }

  /* --- which events --- */
  function range() {
    var first;
    if (view === 'month') { first = monday(new Date(day.getFullYear(), day.getMonth(), 1, 12)); return [first, add(first, 42)]; }
    if (view === 'year') return [new Date(day.getFullYear(), 0, 1, 12), new Date(day.getFullYear() + 1, 0, 1, 12)];
    if (view === 'week') return [monday(day), add(monday(day), 7)];
    if (view === 'days') return [day, add(day, 4)];
    if (view === 'day') return [day, add(day, 1)];
    return [day, add(day, 60)];
  }
  /* An event that ends at midnight does not belong to the next day. */
  function lastDay(e) { return !e.all_day && e.end.slice(11) === '00:00' && e.end > e.start ? iso(add(date(e.end), -1)) : e.end.slice(0, 10); }
  function long(e) { return e.all_day || length(e.start, e.end) >= 1440; }
  function events(from, to) {
    var a = iso(from), b = iso(to), all = S.events;
    for (var y = from.getFullYear(); y <= to.getFullYear(); y++) all = all.concat(holidays(y));
    return all.filter(function (e) { return hidden.indexOf(e.calendar) < 0 && e.start.slice(0, 10) < b && lastDay(e) >= a; })
      .sort(function (x, y) { return x.start < y.start ? -1 : x.start > y.start ? 1 : length(y.start, y.end) - length(x.start, x.end); });
  }
  function calendar(id) { return S.calendars.filter(function (c) { return c.id == id; })[0]; }
  function own() { return S.calendars.filter(function (c) { return !c.url; }); }
  function locked(e) { var c = calendar(e.calendar); return !!e.fixed || !!(c && c.url); }

  function load(force) {
    draw();
    if (!S.loggedIn) return Promise.resolve();
    var r = range(), a = iso(r[0]), b = iso(r[1]);
    if (!force && S.loaded && S.loaded[0] <= a && S.loaded[1] >= b) return Promise.resolve();
    a = iso(add(r[0], -14)); b = iso(add(r[1], 14));
    var run = ++loadRun;
    return fetch('/planner/events/?from=' + a + '&to=' + b).then(function (x) { if (!x.ok) throw new Error(); return x.json(); })
      .then(function (d) { if (run !== loadRun) return; S.events = d.events; S.loaded = [a, b]; loadedAt = Date.now(); if (!drag) draw(); near(); })
      .catch(function () { if (run === loadRun) toast('Die Termine konnten nicht geladen werden.', 'Nochmal', function () { load(true); }, true); });
  }

  /* --- drawing --- */
  function ref(e) { return 'data-e="' + (shown.push(e) - 1) + '"' + (e.end < now() ? ' data-past' : ''); }
  function tip(e) { return esc((long(e) ? '' : e.start.slice(11) + ' ') + e.title + (e.location ? ' · ' + e.location : '')); }
  function chip(e, style, cut) {
    return '<button type="button" class="cal-ev' + (long(e) ? ' full' : '') + (cut || '') + '"' + (locked(e) ? '' : ' draggable="true"') + ' ' + ref(e) + ' style="--c:' + esc(e.color) + ';' + (style || '') + '" title="' + tip(e) + '">' + (long(e) ? '' : '<b>' + e.start.slice(11) + '</b> ') + esc(e.title) + '</button>';
  }
  function draw() {
    closePop();
    var r = range(), end = add(r[1], -1), title, small = innerWidth < 701; shown = [];
    $('calView').value = view;
    if (query) title = 'Suche: ' + query;
    else if (view === 'year') title = '' + day.getFullYear();
    else if (view === 'day') title = day.getDate() + '. ' + (small ? MONTHS[day.getMonth()].slice(0, 3) : MONTHS[day.getMonth()]) + ' ' + day.getFullYear();
    else if ((view === 'week' || view === 'days') && r[0].getMonth() !== end.getMonth()) title = MONTHS[r[0].getMonth()].slice(0, 3) + ' – ' + MONTHS[end.getMonth()].slice(0, 3) + (small ? '' : ' ' + end.getFullYear());
    else title = (small ? MONTHS[day.getMonth()].slice(0, 3) : MONTHS[day.getMonth()]) + ' ' + day.getFullYear();
    $('calTitle').textContent = title; document.title = title + ' – JDS Kalender';
    body.className = 'cal-view is-' + (query ? 'list' : view);
    if (query) drawList(S.found || []); else if (view === 'month') drawMonth(r[0]); else if (view === 'year') drawYear();
    else if (view === 'list') drawList(events(r[0], r[1])); else drawWeek(r[0], between(r[0], r[1]));
    drawMini(); drawCalendars();
  }
  /* Events of n days as bars, each in the first free row: long ones first, short ones on the day they start. */
  function bars(first, n, list) {
    var rows = [];
    return list.map(function (e) { var a = between(first, date(e.start)); return { e: e, a: a, b: long(e) ? between(first, date(lastDay(e))) : a }; })
      .filter(function (x) { return x.b >= 0 && x.a < n; })
      .sort(function (x, y) { return long(y.e) - long(x.e) || (long(x.e) ? x.a - y.a || y.b - x.b : 0); })
      .map(function (x) {
        x.cut = (x.a < 0 ? ' from' : '') + (x.b >= n ? ' on' : ''); x.a = Math.max(0, x.a); x.b = Math.min(n - 1, x.b);
        for (x.row = 0; ; x.row++) {
          var used = rows[x.row] = rows[x.row] || [], free = true;
          for (var i = x.a; i <= x.b; i++) if (used[i]) free = false;
          if (free) { for (i = x.a; i <= x.b; i++) used[i] = true; return x; }
        }
      });
  }
  function bar(x, n) { return chip(x.e, 'left:calc(' + x.a / n * 100 + '% + 2px);width:calc(' + (x.b - x.a + 1) / n * 100 + '% - 5px);top:' + x.row * ROW + 'px', x.cut); }
  function drawMonth(first) {
    var html = '<div class="cal-wd">' + DAYS.map(function (d) { return '<span>' + d + '</span>'; }).join('') + '</div><div class="cal-grid">';
    var height = (body.clientHeight || innerHeight - 100) - 26, room = Math.max(1, Math.floor((height / 6 - 31) / ROW)), all = events(first, add(first, 42));
    for (var w = 0; w < 6; w++) {
      var monday1 = add(first, w * 7), list = bars(monday1, 7, all), full = [], more = [0, 0, 0, 0, 0, 0, 0], i;
      list.forEach(function (x) { if (x.row >= room) for (i = x.a; i <= x.b; i++) full[i] = true; });
      list = list.filter(function (x) {
        var hide = x.row >= room; if (x.row === room - 1) for (i = x.a; i <= x.b; i++) if (full[i]) hide = true;
        if (hide) for (i = x.a; i <= x.b; i++) more[i]++;
        return !hide;
      });
      html += '<div class="cal-week">';
      for (i = 0; i < 7; i++) {
        var d = add(monday1, i), t = iso(d);
        html += '<div class="cal-day' + (t === S.today ? ' today' : '') + (d.getMonth() !== day.getMonth() ? ' other' : '') + '" data-day="' + t + '">' + (i ? '' : '<small class="cal-wk" title="Kalenderwoche">' + week(d) + '</small>') + '<button type="button" class="cal-num" data-go="' + t + '" aria-label="' + dayText(d) + '">' + (d.getDate() === 1 ? '1. ' + MONTHS[d.getMonth()].slice(0, 3) : d.getDate()) + '</button></div>';
      }
      html += '<div class="cal-bars">' + list.map(function (x) { return bar(x, 7); }).join('') + more.map(function (n, i) { return n ? '<button type="button" class="cal-more" data-more="' + iso(add(monday1, i)) + '" style="left:calc(' + i / 7 * 100 + '% + 2px);top:' + (room - 1) * ROW + 'px">' + (innerWidth < 701 ? '+' + n : n + ' weitere') + '</button>' : ''; }).join('') + '</div></div>';
    }
    body.innerHTML = html + '</div>';
  }
  function drawWeek(first, count) {
    var all = events(first, add(first, count)), top = bars(first, count, all.filter(long)), rows = 1 + Math.max.apply(null, [0].concat(top.map(function (x) { return x.row; })));
    var head = '<div class="cal-whead"><span class="cal-kw">KW ' + week(first) + '</span>', cells = '', cols = '', timed = all.filter(function (e) { return !long(e); });
    for (var i = 0; i < count; i++) {
      var d = add(first, i), t = iso(d);
      head += '<button type="button" data-go="' + t + '" class="' + (t === S.today ? 'today' : '') + '"><small>' + DAYS[wd(d)] + '</small><b>' + d.getDate() + '</b></button>';
      cells += '<div data-day="' + t + '"></div>';
      cols += '<div class="cal-col" data-day="' + t + '">' + blocks(timed, t) + (t === S.today ? '<i class="cal-now"></i>' : '') + '</div>';
    }
    var hours = ''; for (var h = 1; h < 24; h++) hours += '<span style="top:' + h * HOUR + 'px">' + two(h) + ':00</span>';
    var old = body.querySelector('.cal-scroll'), scroll = old ? old.scrollTop : Math.max(0, Math.min(16, (iso(first) <= S.today && S.today < iso(add(first, count)) ? new Date().getHours() - 2 : 7)) * HOUR);
    body.style.setProperty('--n', count);
    body.innerHTML = head + '</div><div class="cal-all"><div class="cal-allin" style="height:' + (rows * ROW + 5) + 'px"><span></span>' + cells + '<div class="cal-bars">' + top.map(function (x) { return bar(x, count); }).join('') + '</div></div></div><div class="cal-scroll"><div class="cal-cols" style="height:' + 24 * HOUR + 'px"><div class="cal-hours">' + hours + '</div>' + cols + '</div></div>';
    var box = body.querySelector('.cal-scroll'); box.scrollTop = scroll;
    body.style.setProperty('--bar', box.offsetWidth - box.clientWidth + 'px'); nowLine();
  }
  /* The timed events of a day. Those at the same time share the width. */
  function blocks(list, t) {
    var groups = [], until = -1;
    list.forEach(function (e) {
      if (e.start.slice(0, 10) > t || lastDay(e) < t) return;
      var a = e.start.slice(0, 10) < t ? 0 : minutes(e.start), b = e.end.slice(0, 10) > t ? 1440 : minutes(e.end); b = Math.min(1440, Math.max(a + 22, b)); a = Math.min(a, b - 22);
      if (a >= until) { groups.push([]); until = b; } else until = Math.max(until, b);
      var g = groups[groups.length - 1], lane = 0;
      while (g.some(function (x) { return x.lane === lane && x.b > a; })) lane++;
      g.push({ e: e, a: a, b: b, lane: lane });
    });
    return groups.map(function (g) {
      var lanes = 1 + Math.max.apply(null, g.map(function (x) { return x.lane; }));
      /* On a phone they lie on top of each other like cards instead. */
      return g.map(function (x) { var left = innerWidth < 701 && view !== 'day' ? x.lane * Math.min(24, 60 / lanes) : x.lane / lanes * 100, wide = innerWidth < 701 && view !== 'day' ? 100 - left : 100 / lanes; return block(x.e, x.a, x.b, 'left:' + left + '%;width:calc(' + wide + '% - ' + (innerWidth < 701 ? 2 : 4) + 'px)', !locked(x.e) && lastDay(x.e) === t); }).join('');
    }).join('');
  }
  function block(e, a, b, style, grip) {
    return '<button type="button" class="cal-block' + (b - a < 45 ? ' flat' : '') + (locked(e) ? ' locked' : '') + '" ' + ref(e) + ' style="--c:' + esc(e.color) + ';top:' + a / 60 * HOUR + 'px;height:' + ((b - a) / 60 * HOUR - 2) + 'px;' + style + '" title="' + tip(e) + '"><b>' + esc(e.title) + '</b><small>' + e.start.slice(11) + '–' + e.end.slice(11) + (e.location ? ', ' + esc(e.location) : '') + '</small>' + (grip ? '<i class="cal-grip"></i>' : '') + '</button>';
  }
  function nowLine() { var line = body.querySelector('.cal-now'), d = new Date(); if (line) line.style.top = (d.getHours() + d.getMinutes() / 60) * HOUR + 'px'; }
  function drawYear() {
    var busy = {}, first = new Date(day.getFullYear(), 0, 1, 12), last = new Date(day.getFullYear() + 1, 0, 1, 12);
    events(first, last).forEach(function (e) { var d = date(e.start), end = lastDay(e); if (d < first) d = first; for (; iso(d) <= end && d < last; d = add(d, 1)) busy[iso(d)] = busy[iso(d)] || e.color; });
    body.innerHTML = MONTHS.map(function (name, m) {
      return '<section><h2><button type="button" data-month="' + day.getFullYear() + '-' + two(m + 1) + '-01">' + name + '</button></h2>' + grid(new Date(day.getFullYear(), m, 1, 12), 'data-more', busy) + '</section>';
    }).join('');
  }
  function drawList(events) {
    var html = '', last = '';
    events.forEach(function (e) {
      var from = e.start.slice(0, 10), t = !query && from < iso(day) ? iso(day) : from, d = date(t);
      if (t !== last) html += (last ? '</div></section>' : '') + '<section class="cal-lday' + (t === S.today ? ' today' : '') + '"><h2><b>' + d.getDate() + '</b>' + MONTHS[d.getMonth()].slice(0, 3) + (d.getFullYear() !== date(S.today).getFullYear() ? ' ' + d.getFullYear() : '') + ', ' + DAYS[wd(d)] + '</h2><div>';
      last = t; html += item(e);
    });
    body.innerHTML = html ? html + '</div></section>' : '<div class="ios-empty">' + (query ? 'Kein Termin passt zu „' + esc(query) + '“.' : 'Keine Termine in den nächsten 60 Tagen.') + '</div>';
  }
  function item(e) { return '<button type="button" class="cal-litem" style="--c:' + esc(e.color) + '" ' + ref(e) + '><i></i><span>' + (e.all_day ? 'Ganztägig' : e.start.slice(11) + ' – ' + e.end.slice(11)) + '</span><b>' + esc(e.title) + '</b><small>' + esc(e.location) + '</small></button>'; }
  function grid(month, action, busy) {
    var first = monday(month), html = '<div class="cal-mg">' + DAYS.map(function (d) { return '<span>' + d.charAt(0) + '</span>'; }).join('');
    for (var i = 0; i < 42; i++) {
      var d = add(first, i), t = iso(d), other = d.getMonth() !== month.getMonth();
      html += '<button type="button" ' + action + '="' + t + '" aria-label="' + dayText(d) + '" class="' + (t === S.today ? 'today ' : '') + (t === iso(day) && !busy ? 'sel ' : '') + (other ? 'other' : '') + '"' + (busy && busy[t] && !other ? ' style="--c:' + esc(busy[t]) + '" data-busy' : '') + '>' + d.getDate() + '</button>';
    }
    return html + '</div>';
  }
  function drawMini() {
    $('calMini').innerHTML = '<div class="cal-mh"><b>' + MONTHS[mini.getMonth()] + ' ' + mini.getFullYear() + '</b><button type="button" data-m="-1" aria-label="Voriger Monat">' + icon('left') + '</button><button type="button" data-m="1" aria-label="Nächster Monat">' + icon('right') + '</button></div>' + grid(new Date(mini.getFullYear(), mini.getMonth(), 1, 12), 'data-go');
  }
  function check(id, name, color, extra) { return '<div style="--c:' + esc(color) + '"><label><input type="checkbox" data-c="' + id + '"' + (hidden.indexOf(id) < 0 ? ' checked' : '') + '> <span>' + esc(name) + '</span></label>' + (extra || '') + '</div>'; }
  function drawCalendars() {
    function row(c) { return check(c.id, c.name, c.color, (c.problem ? '<span class="cal-bad" title="' + esc(c.problem) + '">' + icon('warn') + '</span>' : '') + '<button type="button" data-edit="' + c.id + '" aria-label="' + esc(c.name) + ' bearbeiten" title="Einstellungen">⋯</button>'); }
    $('calList').innerHTML = own().map(row).join('');
    $('calOther').innerHTML = S.calendars.filter(function (c) { return c.url; }).map(row).join('') + check('holidays', 'Feiertage in Deutschland', '#0b8043');
  }

  /* --- messages --- */
  function toast(text, action, run, bad) {
    var box = document.querySelector('.toasts'), t = document.createElement('div');
    if (!box) { box = document.createElement('div'); box.className = 'toasts'; box.setAttribute('role', 'status'); document.body.appendChild(box); }
    t.className = 'toast' + (bad ? ' error' : ''); t.innerHTML = '<span>' + esc(text) + '</span>' + (action ? '<button type="button" class="cal-undo">' + esc(action) + '</button>' : '') + '<button type="button" aria-label="Schließen">' + icon('x') + '</button>';
    t.onclick = function (e) { var b = e.target.closest('button'); if (!b) return; t.remove(); if (b.className === 'cal-undo') run(); };
    if (action) box.querySelectorAll('.cal-undo').forEach(function (b) { b.parentNode.remove(); });
    box.appendChild(t); setTimeout(function () { t.remove(); }, 8000);
  }
  function failed(x) { toast(x.message, '', null, true); }

  /* --- the small card next to an event or a free time --- */
  var pop = $('calPop'), popFor = null;
  function closePop() { if (pop.hidden) return; pop.hidden = true; pop.innerHTML = ''; var g = body.querySelector('.cal-ghost'); if (g) g.remove(); if (popFor && popFor.isConnected) popFor.focus({ preventScroll: true }); popFor = null; }
  function openPop(html, near, from) {
    closePop(); popFor = from || null; pop.innerHTML = html; pop.hidden = false; pop.style.left = pop.style.top = '';
    if (innerWidth < 701) return;  // a sheet at the lower edge
    var w = pop.offsetWidth, h = pop.offsetHeight, x = near.right + 8;
    if (x + w > innerWidth - 8) x = near.left - w - 8;
    if (x < 8) x = Math.max(8, Math.min(innerWidth - w - 8, near.left + 20));
    pop.style.left = x + 'px'; pop.style.top = Math.max(8, Math.min(innerHeight - h - 8, near.top)) + 'px';
  }
  function when(e) {
    var a = date(e.start), b = date(e.all_day ? e.end : lastDay(e)), same = iso(a) === iso(b);
    if (e.all_day) return dayText(a) + (same ? '' : ' – ' + dayText(b));
    return dayText(a) + ', ' + e.start.slice(11) + ' – ' + (same ? '' : dayText(date(e.end)) + ', ') + e.end.slice(11);
  }
  function nth(d) { return ['ersten', 'zweiten', 'dritten', 'vierten', 'fünften'][Math.floor((d.getDate() - 1) / 7)]; }
  function ruleText(e) {
    var d = date(e.start), n = e.interval || 1, days = e.days && e.days.length ? e.days : [wd(d)], text;
    if (e.repeat === 'daily') text = n > 1 ? 'Alle ' + n + ' Tage' : 'Täglich';
    else if (e.repeat === 'weekly') text = (n > 1 ? 'Alle ' + n + ' Wochen' : 'Wöchentlich') + (days.join() === '0,1,2,3,4' ? ' Montag bis Freitag' : ' am ' + days.map(function (x) { return LONG[x]; }).join(', '));
    else if (e.repeat === 'yearly') text = (n > 1 ? 'Alle ' + n + ' Jahre' : 'Jährlich') + ' am ' + d.getDate() + '. ' + MONTHS[d.getMonth()];
    else text = (n > 1 ? 'Alle ' + n + ' Monate' : 'Monatlich') + ' am ' + (e.repeat === 'nthday' ? nth(d) + ' ' + LONG[wd(d)] : e.repeat === 'lastday' ? 'letzten ' + LONG[wd(d)] : d.getDate() + '.');
    if (e.until) { var u = date(e.until); text += ', bis ' + u.getDate() + '. ' + MONTHS[u.getMonth()] + ' ' + u.getFullYear(); }
    return text + (e.count ? ', ' + e.count + '-mal' : '');
  }
  function remindText(m) { return m === 0 ? 'Zum Beginn' : (m % 10080 === 0 ? m / 10080 + (m === 10080 ? ' Woche' : ' Wochen') : m % 1440 === 0 ? m / 1440 + (m === 1440 ? ' Tag' : ' Tage') : m % 60 === 0 ? m / 60 + (m === 60 ? ' Stunde' : ' Stunden') : m + ' Minuten') + ' vorher'; }
  /* Text with its links made clickable. */
  function linked(text) { return text.split(/(https?:\/\/[^\s<>"]+)/).map(function (part, i) { return i % 2 ? '<a href="' + esc(part) + '" target="_blank" rel="noopener noreferrer">' + esc(part) + '</a>' : esc(part); }).join(''); }
  function show(e, el) {
    var c = calendar(e.calendar), html = '<div class="cal-pbar">';
    if (!locked(e)) html += '<button type="button" data-p="edit" aria-label="Bearbeiten" title="Bearbeiten">' + icon('pencil') + '</button><button type="button" data-p="copy" aria-label="Duplizieren" title="Duplizieren">' + icon('copy') + '</button><button type="button" data-p="delete" aria-label="Löschen" title="Löschen">' + icon('trash') + '</button>';
    html += '<button type="button" data-p="close" aria-label="Schließen" title="Schließen">' + icon('x') + '</button></div><h2 style="--c:' + esc(e.color) + '"><i></i><span>' + esc(e.title) + '</span></h2><p class="cal-pwhen">' + esc(when(e)) + (e.repeat ? '<br>' + esc(ruleText(e)) : '') + '</p>';
    if (e.location) html += '<p>' + icon('map') + '<span>' + (/^https?:\/\//.test(e.location) ? linked(e.location) : esc(e.location) + ' <a href="/search/maps/?q=' + encodeURIComponent(e.location) + '" target="_blank">Karte</a>') + '</span></p>';
    if (e.description) html += '<p>' + icon('note') + '<span class="cal-ptext">' + linked(e.description) + '</span></p>';
    if (e.reminder != null) html += '<p>' + icon('bell') + '<span>' + remindText(e.reminder) + '</span></p>';
    html += '<p>' + icon('calendar') + '<span>' + esc(c ? c.name + (c.url ? ' (extern, nur lesen)' : '') : 'Feiertage in Deutschland') + '</span></p>';
    openPop(html, el.getBoundingClientRect(), el);
    pop.onclick = function (ev) {
      var b = ev.target.closest('[data-p]'); if (!b) return; var p = b.dataset.p; closePop();
      if (p === 'edit') edit(e); else if (p === 'delete') remove(e); else if (p === 'copy') { edit(null, e.start, e.end, e); }
    };
  }
  function showDay(t, el) {
    var d = date(t), list = events(d, add(d, 1));
    openPop('<div class="cal-pbar"><button type="button" data-p="close" aria-label="Schließen">' + icon('x') + '</button></div><button type="button" class="cal-pday" data-go="' + t + '"><small>' + LONG[wd(d)] + '</small><b>' + d.getDate() + '. ' + MONTHS[d.getMonth()] + '</b></button>' + (list.map(function (e) { return chip(e); }).join('') || '<p>Keine Termine</p>') + (S.loggedIn ? '<button type="button" class="ios-btn ios-btn-sm" data-p="new">Eintragen</button>' : ''), el.getBoundingClientRect(), el);
    pop.onclick = function (ev) {
      var b = ev.target.closest('button'); if (!b) return;
      if (b.dataset.e) show(shown[b.dataset.e], b); else if (b.dataset.go) go(t, 'day'); else { closePop(); if (b.dataset.p === 'new') edit(null, t + 'T09:00', t + 'T10:00'); }
    };
  }
  /* A title is enough for a new event; everything else is behind "Weitere Optionen". */
  function quick(a, b, all, near) {
    if (!S.loggedIn) { login(); return; }
    openPop('<form><div class="cal-pbar"><button type="button" data-p="close" aria-label="Schließen">' + icon('x') + '</button></div><input name="title" class="cal-title" placeholder="Titel hinzufügen" aria-label="Titel" maxlength="300" autocomplete="off"><p>' + icon('clock') + '<span>' + esc(when({ start: a, end: b, all_day: all })) + '</span></p><p>' + icon('calendar') + '<select name="calendar" class="ios-input slim" aria-label="Kalender">' + options() + '</select></p><div class="form-foot"><button type="button" class="ios-btn" data-p="more">Weitere Optionen</button><button class="ios-btn ios-btn-blue push">Speichern</button></div></form>', near);
    var f = pop.querySelector('form'), box = f.elements; box.calendar.value = preferred(); box.title.focus();
    pop.onclick = function (ev) { var p = ev.target.closest('[data-p]'); if (!p) return; var draft = { title: box.title.value, all_day: all, calendar: box.calendar.value }; closePop(); if (p.dataset.p === 'more') edit(null, a, b, draft); };
    f.onsubmit = function (ev) {
      ev.preventDefault(); var c = calendar(box.calendar.value), button = f.querySelector('.ios-btn-blue'); button.disabled = true;
      var data = { title: box.title.value.trim() || 'Ohne Titel', start_time: a, end_time: b, calendar: c.id, color: c.color, reminder: all ? '' : 30 }; if (all) data.all_day = 'on';
      set('jds-cal-last', c.id);
      post('/planner/create/', data).then(function () { closePop(); load(true); toast('Termin gespeichert.'); }).catch(function (x) { button.disabled = false; failed(x); });
    };
  }
  document.addEventListener('mousedown', function (e) { if (!pop.hidden && !pop.contains(e.target) && !body.contains(e.target)) closePop(); });

  /* --- saving --- */
  function login() { location.href = '/login/?next=/planner/'; }
  function post(url, data) {
    return fetch(url, { method: 'POST', body: data instanceof FormData ? data : new URLSearchParams(data), headers: { 'X-CSRFToken': JDS.csrf(), Accept: 'application/json' } })
      .then(function (r) { return r.json().catch(function () { throw new Error(r.status === 404 ? 'Das gibt es nicht mehr. Bitte lade die Seite neu.' : 'Das hat nicht geklappt. Bitte versuche es noch einmal.'); }); }, function () { throw new Error('Keine Verbindung. Bitte versuche es noch einmal.'); })
      .then(function (d) { if (d.error) throw new Error(d.error); return d; });
  }
  function options() { return own().map(function (c) { return '<option value="' + c.id + '">' + esc(c.name) + '</option>'; }).join(''); }
  function preferred() { var c = calendar(get('jds-cal-last', 0)); return c && !c.url ? c.id : own()[0].id; }
  function values(e, a, b) {
    var d = { title: e.title, location: e.location, description: e.description, start_time: a, end_time: b, repeat: e.repeat, repeat_interval: e.interval || 1, repeat_days: (e.days || []).join(), repeat_count: e.count || '', repeat_until: e.until || '', reminder: e.reminder == null ? '' : e.reminder, calendar: e.calendar, color: e.color };
    if (e.all_day) d.all_day = 'on';
    return d;
  }
  function ask(html, setup) {
    return new Promise(function (done) {
      var box = document.createElement('dialog'); box.className = 'cal-dialog small'; box.innerHTML = html; document.body.appendChild(box); box.showModal();
      box.addEventListener('close', function () { box.remove(); done(box.returnValue || ''); });
      box.addEventListener('mousedown', function (e) { if (e.target === box) box.close(''); });
      box.querySelectorAll('[data-x]').forEach(function (b) { b.onclick = function () { box.close(''); }; });
      if (setup) setup(box);
    });
  }
  function scope(title, noOne) {
    return ask('<form method="dialog"><h2>' + title + '</h2>' + [['one', 'Nur diesen Termin'], ['following', 'Diesen und alle folgenden'], ['all', 'Alle Termine']].filter(function (x) { return !noOne || x[0] !== 'one'; }).map(function (x, i) { return '<label class="cal-radio"><input type="radio" name="s" value="' + x[0] + '"' + (i ? '' : ' checked') + '> ' + x[1] + '</label>'; }).join('') + '<div class="form-foot"><button class="ios-btn ios-btn-blue">OK</button><button type="button" class="ios-btn" data-x>Abbrechen</button></div></form>', function (box) {
      box.querySelector('form').onsubmit = function (ev) { ev.preventDefault(); box.close(box.querySelector(':checked').value); };
    });
  }
  function move(e, a, b) {
    if (a === e.start && b === e.end) { draw(); return; }
    function send(s) { return post('/planner/edit/' + e.id + '/', Object.assign(values(e, a, b), s ? { scope: s, occurrence: e.start } : {})).then(function () { return load(true); }); }
    if (e.repeat) { draw(); scope('Serie ändern').then(function (s) { if (s) send(s).catch(failed); }); return; }
    var from = [e.start, e.end]; e.start = a; e.end = b; draw();  // at once; the server follows
    send().then(function () { toast('Termin verschoben.', 'Rückgängig', function () { post('/planner/edit/' + e.id + '/', values(e, from[0], from[1])).then(function () { load(true); }).catch(failed); }); }).catch(function (x) { e.start = from[0]; e.end = from[1]; draw(); failed(x); });
  }
  function remove(e) {
    function send(s) { return post('/planner/delete/' + e.id + '/', s ? { scope: s, occurrence: e.start } : {}).then(function () { if (dialog.open) dialog.close(); load(true); if (query) search(); }); }
    if (e.repeat) { scope('Serie löschen').then(function (s) { if (s) send(s).then(function () { toast('Gelöscht.'); }).catch(failed); }); return; }
    send().then(function () { toast('Termin gelöscht.', 'Rückgängig', function () { post('/planner/create/', values(e, e.start, e.end)).then(function () { load(true); }).catch(failed); }); }).catch(failed);
  }

  /* --- the large form --- */
  var F = form.elements;
  $('calColors').innerHTML = COLORS.map(function (c) { return '<label style="--c:' + c[0] + '" title="' + c[1] + '"><input type="radio" name="swatch" value="' + c[0] + '" aria-label="' + c[1] + '"></label>'; }).join('') + $('calColors').innerHTML;
  function paint(color) { F.color.value = color; form.querySelectorAll('[name=swatch]').forEach(function (x) { x.checked = x.value === color.toLowerCase(); }); }
  F.color.oninput = function () { paint(this.value); };
  $('calColors').onchange = function (e) { if (e.target.name === 'swatch') paint(e.target.value); };
  $('calDays').innerHTML = DAYS.map(function (d, i) { return '<label title="' + LONG[i] + '"><input type="checkbox" value="' + i + '" aria-label="' + LONG[i] + '"><span>' + d + '</span></label>'; }).join('');
  F.reminder.innerHTML = '<option value="">Keine Erinnerung</option>' + [0, 5, 10, 15, 30, 60, 120, 1440, 2880, 10080].map(function (m) { return '<option value="' + m + '">' + remindText(m) + '</option>'; }).join('');

  function repeats(keep) {
    var d = F.d1.value ? date(F.d1.value) : date(S.today), last = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate(), at = d.getDate(), name = LONG[wd(d)];
    var list = [['', 'Keine Wiederholung'], ['daily', 'Täglich'], ['weekly', 'Wöchentlich am ' + name], ['workdays', 'Montag bis Freitag'], ['monthly', 'Monatlich am ' + at + '.']];
    list.push(['nthday', 'Monatlich am ' + nth(d) + ' ' + name]);
    if (at > last - 7) list.push(['lastday', 'Monatlich am letzten ' + name]);
    list.push(['yearly', 'Jährlich am ' + at + '. ' + MONTHS[d.getMonth()]], ['custom', 'Benutzerdefiniert …']);
    if (!list.some(function (x) { return x[0] === keep; })) keep = 'monthly';
    F.repeat.innerHTML = list.map(function (x) { return '<option value="' + x[0] + '">' + x[1] + '</option>'; }).join(''); F.repeat.value = keep;
    var unit = F.unit.value; F.unit.innerHTML = [['daily', 'Tage'], ['weekly', 'Wochen'], ['monthly', 'Monate am ' + at + '.'], ['nthday', 'Monate am ' + nth(d) + ' ' + name], ['yearly', 'Jahre']].concat(at > last - 7 ? [['lastday', 'Monate am letzten ' + name]] : []).map(function (x) { return '<option value="' + x[0] + '">' + x[1] + '</option>'; }).join('');
    F.unit.value = unit; if (!F.unit.value) F.unit.value = 'weekly';
  }
  function repeatShown() {
    var r = F.repeat.value; $('calCustom').hidden = r !== 'custom'; $('calDays').hidden = F.unit.value !== 'weekly'; $('calEnds').hidden = !r;
    F.repeat_until.hidden = F.ends.value !== 'until'; $('calCount').hidden = F.ends.value !== 'count';
  }
  function ticked() { return [].filter.call($('calDays').querySelectorAll('input'), function (x) { return x.checked; }).map(function (x) { return x.value; }); }
  function tick(days) { $('calDays').querySelectorAll('input').forEach(function (x) { x.checked = days.indexOf(+x.value) >= 0; }); }
  function rule() {
    var r = F.repeat.value, custom = r === 'custom', data = { repeat: custom ? F.unit.value : r === 'workdays' ? 'weekly' : r, repeat_interval: custom ? F.interval.value || 1 : 1, repeat_days: '', repeat_count: '', repeat_until: '' };
    if (data.repeat === 'weekly') data.repeat_days = r === 'workdays' ? '0,1,2,3,4' : custom && ticked().length ? ticked().join() : '' + wd(date(F.d1.value));
    if (r && F.ends.value === 'until') data.repeat_until = F.repeat_until.value;
    if (r && F.ends.value === 'count') data.repeat_count = F.count.value || 1;
    return data;
  }
  var ruleBefore = '', before = '';  // the rule and the start the form shows
  function edit(e, a, b, draft) {
    if (!S.loggedIn) { login(); return; }
    closePop(); editing = e || null; form.reset(); $('calError').hidden = true;
    var x = e || draft || {}, c = x.calendar && calendar(x.calendar), days = x.days && x.days.length ? x.days : [], preset = x.repeat || '';
    if (e) { a = e.start; b = e.end; }
    if (!c || c.url) c = calendar(preferred());
    F.title.value = x.title || ''; F.location.value = x.location || ''; F.description.value = x.description || '';
    F.d1.value = a.slice(0, 10); F.d2.value = b.slice(0, 10); F.t1.value = x.all_day ? '09:00' : a.slice(11); F.t2.value = x.all_day ? '10:00' : b.slice(11);
    F.all_day.checked = !!x.all_day; F.calendar.innerHTML = options(); F.calendar.value = c.id; paint(x.color || c.color);
    var remind = x.reminder !== undefined ? x.reminder : x.all_day ? null : 30;
    if (remind != null && !F.reminder.querySelector('[value="' + remind + '"]')) F.reminder.add(new Option(remindText(remind), remind));
    F.reminder.value = remind == null ? '' : remind;
    if (preset === 'weekly' && days.length && days.join() !== '' + wd(date(a))) preset = days.join() === '0,1,2,3,4' ? 'workdays' : 'custom';
    if (preset && x.interval > 1) preset = 'custom';
    repeats(preset); F.interval.value = x.interval || 1; if (x.repeat) F.unit.value = x.repeat; tick(days.length ? days : [wd(date(a))]);
    F.ends.value = x.until ? 'until' : x.count ? 'count' : ''; F.repeat_until.value = x.until || iso(add(date(a), 90)); F.count.value = x.count || 10;
    before = F.d1.value + 'T' + F.t1.value; $('calDelete').hidden = !e; allDay(); repeatShown(); place(); ruleBefore = JSON.stringify(rule());
    dialog.showModal(); dialog.scrollTop = 0; F.title.focus();
  }
  function allDay() { F.t1.hidden = F.t2.hidden = F.all_day.checked; }
  function place() { var a = $('calMap'); a.hidden = !F.location.value; a.href = '/search/maps/?q=' + encodeURIComponent(F.location.value); }
  F.all_day.onchange = function () { allDay(); if (!editing && /^(30)?$/.test(F.reminder.value)) F.reminder.value = this.checked ? '' : '30'; };
  F.repeat.onchange = F.unit.onchange = F.ends.onchange = repeatShown; F.location.oninput = place;
  F.calendar.onchange = function () { var c = calendar(F.calendar.value); if (c) paint(c.color); };
  F.reminder.onchange = function () { if (this.value !== '' && 'Notification' in window && Notification.permission === 'default') Notification.requestPermission(); };
  ['d1', 't1'].forEach(function (n) {
    F[n].onchange = function () {
      var at = F.d1.value + 'T' + (F.t1.value || '09:00'); if (!F.d1.value || before.length < 16) return;
      var end = shift(F.d2.value + 'T' + (F.t2.value || '10:00'), 0, length(before, at)), old = wd(date(before)); F.d2.value = end.slice(0, 10); F.t2.value = end.slice(11); before = at;
      if (ticked().join() === '' + old) tick([wd(date(at))]);
      repeats(F.repeat.value); repeatShown();
    };
  });
  form.onsubmit = function (ev) {
    ev.preventDefault();
    var all = F.all_day.checked, r = rule(), e = editing;
    var data = Object.assign({ title: F.title.value.trim() || 'Ohne Titel', location: F.location.value, description: F.description.value, start_time: F.d1.value + 'T' + (all ? '00:00' : F.t1.value), end_time: F.d2.value + 'T' + (all ? '23:59' : F.t2.value), calendar: F.calendar.value, color: F.color.value, reminder: F.reminder.value }, r);
    if (all) data.all_day = 'on';
    set('jds-cal-last', +F.calendar.value);
    (e && e.repeat ? scope('Serie ändern', JSON.stringify(r) !== ruleBefore && e.start.slice(0, 10) === F.d1.value) : Promise.resolve('none')).then(function (s) {
      if (!s) return;
      if (s !== 'none') { data.scope = s; data.occurrence = e.start; }
      return post(e ? '/planner/edit/' + e.id + '/' : '/planner/create/', data).then(function () { dialog.close(); load(true); if (query) search(); toast('Termin gespeichert.'); });
    }).catch(function (x) { $('calError').textContent = x.message; $('calError').hidden = false; dialog.scrollTop = 0; });
  };
  $('calCancel').onclick = function () { dialog.close(); };
  dialog.addEventListener('mousedown', function (e) { if (e.target === dialog) dialog.close(); });
  $('calDelete').onclick = function () { remove(editing); };
  function fresh() {
    var t = date(S.today), here = range(), at = view === 'day' || !(here[0] <= t && t < here[1]) ? day : t, a = iso(at) + 'T' + two(Math.min(new Date().getHours() + 1, 22)) + ':00';
    edit(null, a, shift(a, 0, 60));
  }

  /* --- clicks and dragging --- */
  function cellAt(x, y) { return document.elementsFromPoint(x, y).filter(function (n) { return n.dataset && n.dataset.day && body.contains(n); })[0]; }
  function go(t, v) { day = date(t); mini = date(t); if (v) { view = v; set('jds-cal-view', v); } query = ''; $('calSearch').value = ''; load(); }
  var dragged = false, drag = null;
  body.addEventListener('click', function (ev) {
    if (dragged) { dragged = false; return; }
    var t = ev.target, e = t.closest('[data-e]'), more = t.closest('[data-more]'), to = t.closest('[data-go]'), month = t.closest('[data-month]'), cell = t.closest('[data-day]') || (t.closest('.cal-bars') && cellAt(ev.clientX, ev.clientY));
    if (e) show(shown[e.dataset.e], e);
    else if (more) showDay(more.dataset.more, more);
    else if (month) go(month.dataset.month, 'month');
    else if (to) go(to.dataset.go, 'day');
    else if (!pop.hidden) closePop();
    else if (cell && cell.classList.contains('cal-col')) { var m = Math.min(1380, Math.floor((ev.clientY - cell.getBoundingClientRect().top) / HOUR * 2) * 30), a = shift(cell.dataset.day + 'T00:00', 0, m); ghost(cell, m, m + 60); quick(a, shift(a, 0, 60), false, body.querySelector('.cal-ghost').getBoundingClientRect()); }
    else if (cell) quick(cell.dataset.day + 'T00:00', cell.dataset.day + 'T23:59', true, cell.getBoundingClientRect());
  });
  function ghost(col, a, b, color, title) {
    var g = body.querySelector('.cal-ghost') || document.createElement('div'); g.className = 'cal-block cal-ghost'; if (g.parentNode !== col) col.appendChild(g);
    g.style.cssText = '--c:' + (color || calendar(preferred() || 0) && calendar(preferred()).color || '#007aff') + ';left:0;width:calc(100% - 4px);top:' + a / 60 * HOUR + 'px;height:' + ((b - a) / 60 * HOUR - 2) + 'px';
    g.innerHTML = '<b>' + esc(title || 'Neuer Termin') + '</b><small>' + two(Math.floor(a / 60)) + ':' + two(a % 60) + '–' + two(Math.floor(b / 60) % 24) + ':' + two(b % 60) + '</small>';
  }
  /* With the mouse in the time grid: draw a new event, move one, or pull its lower edge. */
  body.addEventListener('pointerdown', function (ev) {
    dragged = false;
    if (ev.pointerType === 'touch' || ev.button || !S.loggedIn || !pop.hidden) return;
    var col = ev.target.closest('.cal-col'), el = ev.target.closest('.cal-block'); if (!col) return;
    var e = el && shown[el.dataset.e]; if (e && locked(e)) return;
    var at = (ev.clientY - col.getBoundingClientRect().top) / HOUR * 60;
    drag = { e: e, el: el, kind: !e ? 'new' : ev.target.closest('.cal-grip') ? 'end' : 'move', col: col, at: at, x: ev.clientX, y: ev.clientY, on: false };
  });
  document.addEventListener('pointermove', function (ev) {
    if (!drag || drag.html) return;
    if (!drag.on) { if (Math.abs(ev.clientX - drag.x) + Math.abs(ev.clientY - drag.y) < 5) return; drag.on = true; document.body.classList.add('cal-dragging'); if (drag.el) drag.el.style.opacity = .35; }
    ev.preventDefault();
    var box = body.querySelector('.cal-scroll'), area = box.getBoundingClientRect();
    if (ev.clientY < area.top + 24) box.scrollTop -= 12; else if (ev.clientY > area.bottom - 24) box.scrollTop += 12;
    var cols = [].slice.call(body.querySelectorAll('.cal-col')), col = drag.kind === 'new' ? drag.col : cols.filter(function (c) { var r = c.getBoundingClientRect(); return ev.clientX >= r.left && ev.clientX < r.right; })[0] || drag.last || drag.col;
    var pos = (ev.clientY - col.getBoundingClientRect().top) / HOUR * 60, a, b, e = drag.e;
    function snap(m) { return Math.max(0, Math.min(1440, Math.round(m / 15) * 15)); }
    drag.last = col;
    if (drag.kind === 'new') { a = Math.floor(Math.min(drag.at, pos) / 15) * 15; b = Math.ceil(Math.max(drag.at, pos) / 15) * 15; a = Math.max(0, a); b = Math.min(1440, Math.max(b, a + 15)); drag.a = shift(col.dataset.day + 'T00:00', 0, a); drag.b = shift(col.dataset.day + 'T00:00', 0, b); }
    else if (drag.kind === 'end') { col = drag.col; b = snap(pos); drag.a = e.start; drag.b = shift(col.dataset.day + 'T00:00', 0, b); if (length(drag.a, drag.b) < 15) drag.b = shift(drag.a, 0, 15); a = e.start.slice(0, 10) < col.dataset.day ? 0 : minutes(e.start); b = Math.max(a + 15, b); }
    else { var days = between(date(drag.col.dataset.day), date(col.dataset.day)), by = Math.round((pos - drag.at) / 15) * 15, long1 = length(e.start, e.end); by = Math.max(-minutes(e.start), Math.min(1425 - minutes(e.start), by)); drag.a = shift(e.start, days, by); drag.b = shift(drag.a, 0, long1); a = minutes(drag.a); b = Math.min(1440, a + Math.max(22, long1)); if (e.start.slice(0, 10) < drag.col.dataset.day) col = cols[cols.indexOf(col) - 1] || col; }
    ghost(col, a, b, e && e.color, e && e.title);
  });
  function drop(ev) {
    var d = drag; if (!d || d.html) return; drag = null; document.body.classList.remove('cal-dragging');
    if (!d.on) return;
    dragged = true; setTimeout(function () { dragged = false; }, 50);
    if (ev.type === 'pointercancel' || !d.a) { draw(); return; }
    if (d.kind === 'new') quick(d.a, d.b, false, body.querySelector('.cal-ghost').getBoundingClientRect()); else move(d.e, d.a, d.b);
  }
  document.addEventListener('pointerup', drop); document.addEventListener('pointercancel', drop);
  /* Bars in the month and in the row for whole days move from day to day. */
  body.addEventListener('dragstart', function (ev) { var b = ev.target.closest('.cal-ev'), cell = cellAt(ev.clientX, ev.clientY); if (!b || !cell) return; drag = { html: true, e: shown[b.dataset.e], day: cell.dataset.day }; ev.dataTransfer.effectAllowed = 'move'; ev.dataTransfer.setData('text/plain', drag.e.title); });
  body.addEventListener('dragover', function (ev) { if (!drag || !drag.html) return; var cell = cellAt(ev.clientX, ev.clientY); body.querySelectorAll('.drop').forEach(function (x) { if (x !== cell) x.classList.remove('drop'); }); if (cell && !cell.classList.contains('cal-col')) { ev.preventDefault(); cell.classList.add('drop'); } });
  body.addEventListener('drop', function (ev) {
    var cell = cellAt(ev.clientX, ev.clientY), d = drag; if (!d || !d.html || !cell) return; ev.preventDefault(); drag = null;
    var days = between(date(d.day), date(cell.dataset.day)); move(d.e, shift(d.e.start, days, 0), shift(d.e.end, days, 0));
  });
  body.addEventListener('dragend', function () { drag = null; body.querySelectorAll('.drop').forEach(function (x) { x.classList.remove('drop'); }); });
  /* A finger pushes to the next or the last page. */
  var touch = null;
  body.addEventListener('touchstart', function (e) { touch = e.touches.length === 1 ? [e.touches[0].clientX, e.touches[0].clientY] : null; }, { passive: true });
  body.addEventListener('touchend', function (e) { if (!touch || view === 'list' || view === 'year' || query) return; var x = e.changedTouches[0].clientX - touch[0], y = e.changedTouches[0].clientY - touch[1]; touch = null; if (Math.abs(x) > 70 && Math.abs(y) < 45) step(x < 0 ? 1 : -1); }, { passive: true });

  /* --- side bar: calendars --- */
  $('calSide').addEventListener('click', function (ev) {
    var b = ev.target.closest('button'); if (!b) return;
    if (b.dataset.m) { mini = new Date(mini.getFullYear(), mini.getMonth() + +b.dataset.m, 1, 12); drawMini(); }
    else if (b.dataset.go) { go(b.dataset.go); document.body.classList.remove('cal-side-open'); }
    else if (b.dataset.edit) calendarDialog(calendar(b.dataset.edit));
  });
  $('calSide').addEventListener('change', function (ev) { var id = ev.target.dataset.c; if (!id) return; if (id !== 'holidays') id = +id; hidden = hidden.filter(function (x) { return x !== id; }); if (!ev.target.checked) hidden.push(id); set('jds-cal-hidden', hidden); draw(); });
  function put(d) { var c = calendar(d.id); if (c) Object.assign(c, d); else S.calendars.push(d); return calendar(d.id); }
  function sheet(html, setup) {
    if (!S.loggedIn) { login(); return; }
    ask('<form>' + html + '</form>', function (box) {
      var f = box.querySelector('form'), err = document.createElement('p'); err.className = 'auth-error'; err.hidden = true; err.setAttribute('role', 'alert'); f.insertBefore(err, f.children[1]);
      setup(box, f, function (x) { err.textContent = x.message; err.hidden = false; f.querySelectorAll('button').forEach(function (b) { b.disabled = false; }); });
    });
  }
  function foot(label, extra) { return '<div class="form-foot"><button class="ios-btn ios-btn-blue">' + label + '</button><button type="button" class="ios-btn" data-x>Abbrechen</button>' + (extra || '') + '</div>'; }
  function named(c, color, need) { return '<div class="cal-field"><input name="name" maxlength="200" placeholder="' + (need ? 'Name, z. B. Arbeit' : 'Name (optional)') + '" aria-label="Name"' + (need ? ' required' : '') + ' value="' + esc(c ? c.name : '') + '"><input type="color" name="color" class="color-in" aria-label="Farbe" value="' + esc(c ? c.color : color) + '"></div>'; }
  function calendarDialog(c) {
    var html = '<h2>' + (c ? 'Kalender-Einstellungen' : 'Neuer Kalender') + '</h2>' + named(c, '#33b679', true);
    if (c && c.url) html += '<p class="hint">Extern eingebunden, nur zum Lesen.' + (c.synced ? ' Zuletzt abgeglichen: ' + c.synced.slice(8, 10) + '.' + c.synced.slice(5, 7) + '., ' + c.synced.slice(11) + ' Uhr.' : '') + '</p>' + (c.problem ? '<p class="auth-error">' + esc(c.problem) + '</p>' : '') + '<button type="button" class="ios-btn ios-btn-sm" data-sync>Jetzt abgleichen</button>';
    else if (c) html += '<h3>In anderen Kalendern anzeigen</h3><div data-feed></div><p><a class="ios-btn ios-btn-sm" href="/planner/export/' + c.id + '/" download>Als Datei exportieren (.ics)</a></p>';
    sheet(html + foot('Speichern', c && (c.url || own().length > 1) ? '<button type="button" class="ios-btn ios-btn-red push" data-del>' + (c.url ? 'Entfernen' : 'Löschen') + '</button>' : ''), function (box, f, fail) {
      f.onsubmit = function (e) { e.preventDefault(); post('/planner/calendars/', { id: c ? c.id : '', name: f.elements.name.value, color: f.elements.color.value }).then(function (d) { put(d); box.close(); load(true); }).catch(fail); };
      var del = box.querySelector('[data-del]'), sync = box.querySelector('[data-sync]'), feed = box.querySelector('[data-feed]');
      if (del) del.onclick = function () { if (confirm(c.url ? '„' + c.name + '“ aus JDS entfernen? Beim anderen Anbieter bleibt der Kalender bestehen.' : '„' + c.name + '“ mit allen Terminen darin löschen? Das lässt sich nicht rückgängig machen.')) post('/planner/calendars/', { id: c.id, action: 'delete' }).then(function () { S.calendars.splice(S.calendars.indexOf(c), 1); box.close(); load(true); }).catch(fail); };
      if (sync) sync.onclick = function () { sync.disabled = true; sync.textContent = 'Wird abgeglichen …'; post('/planner/calendars/sync/', { id: c.id }).then(function (d) { put(d); box.close(); load(true); toast(d.problem || 'Der Kalender ist auf dem neuesten Stand.', '', null, !!d.problem); }).catch(fail); };
      function drawFeed() {
        feed.innerHTML = c.feed ? '<p class="hint">Diesen Link in Google, Outlook oder iCloud als „Kalender per URL“ abonnieren. Wer ihn kennt, kann alle Termine dieses Kalenders lesen.</p><div class="cal-field"><input readonly aria-label="Geheimer Link" value="' + esc(c.feed) + '"><button type="button" class="ios-btn ios-btn-sm" data-f="copy">Kopieren</button></div><button type="button" class="ios-btn ios-btn-sm" data-f="off">Link zurücknehmen</button>' : '<p class="hint">Mit einem geheimen Link zeigen Google, Outlook oder iCloud diesen Kalender an.</p><button type="button" class="ios-btn ios-btn-sm" data-f="on">Geheimen Link erstellen</button>';
      }
      if (feed) {
        drawFeed();
        feed.onclick = function (ev) {
          var b = ev.target.closest('[data-f]'), input = feed.querySelector('input'); if (!b) return;
          if (b.dataset.f === 'copy') { input.select(); (navigator.clipboard ? navigator.clipboard.writeText(c.feed) : Promise.reject()).then(function () { b.textContent = 'Kopiert'; }, function () { document.execCommand('copy'); b.textContent = 'Kopiert'; }); return; }
          if (b.dataset.f === 'off' && !confirm('Link zurücknehmen? Kalender, die ihn benutzen, zeigen deine Termine dann nicht mehr an.')) return;
          post('/planner/calendars/feed/', { id: c.id, action: b.dataset.f }).then(function (d) { put(d); drawFeed(); }).catch(fail);
        };
      }
    });
  }
  function subscribe() {
    sheet('<h2>Externen Kalender einbinden</h2><div class="cal-field"><input name="url" type="text" inputmode="url" placeholder="https://… oder webcal://…" aria-label="Link zum Kalender (iCal)" maxlength="1000" required autocomplete="off"></div>' + named(null, '#8e24aa') + '<details class="cal-help"><summary>Wo finde ich den Link?</summary><p><b>Google:</b> Am Computer Einstellungen, dann den Kalender links wählen, „Privatadresse im iCal-Format“ kopieren.</p><p><b>Outlook:</b> Einstellungen, Kalender, Freigegebene Kalender, Kalender veröffentlichen, dann den ICS-Link kopieren.</p><p><b>iCloud:</b> Neben dem Kalender auf Freigeben, „Öffentlicher Kalender“ einschalten und den Link kopieren.</p></details><p class="hint">JDS holt neue Termine etwa alle 30 Minuten, wenn du den Kalender öffnest. Ändern kannst du sie nur beim anderen Anbieter.</p>' + foot('Einbinden'), function (box, f, fail) {
      f.onsubmit = function (e) {
        e.preventDefault(); var b = f.querySelector('.ios-btn-blue'); b.disabled = true; b.textContent = 'Wird geladen …';
        post('/planner/calendars/', { url: f.elements.url.value.trim(), name: f.elements.name.value, color: f.elements.color.value }).then(function (d) { put(d); box.close(); load(true); toast('„' + d.name + '“ ist eingebunden.'); }).catch(function (x) { b.textContent = 'Einbinden'; fail(x); });
      };
    });
  }
  function importFile() {
    sheet('<h2>Termine importieren</h2><p class="hint">Eine Kalenderdatei (.ics), z. B. aus dem Export von Google, Outlook oder Apple.</p><div class="cal-field"><input type="file" name="file" accept=".ics,text/calendar" aria-label="Datei" required></div><div class="cal-field">' + icon('calendar') + '<select name="calendar" aria-label="In diesen Kalender">' + options() + '</select></div>' + foot('Importieren'), function (box, f, fail) {
      f.onsubmit = function (e) {
        e.preventDefault(); f.querySelector('.ios-btn-blue').disabled = true;
        post('/planner/import/', new FormData(f)).then(function (d) { box.close(); load(true); toast(d.new + ' Termine importiert' + (d.changed ? ', ' + d.changed + ' aktualisiert' : '') + (d.simplified ? '. Bei ' + d.simplified + ' davon kennt JDS die Wiederholung nicht, sie stehen nur einmal im Kalender' : '') + '.'); }).catch(fail);
      };
    });
  }
  $('calAdd').onclick = function () { calendarDialog(); }; $('calSubscribe').onclick = subscribe; $('calImport').onclick = importFile;
  /* Calendars from elsewhere, one after the other. */
  function syncDue() {
    var due = S.calendars.filter(function (c) { return c.due; }), any = false;
    (function next() {
      var c = due.shift(); if (!c) { if (any) load(true); return; }
      c.due = false; post('/planner/calendars/sync/', { id: c.id }).then(function (d) { put(d); any = true; }).catch(function () {}).then(next);
    })();
  }

  /* --- top bar and keyboard --- */
  function step(n) { day = view === 'month' ? new Date(day.getFullYear(), day.getMonth() + n, 1, 12) : view === 'year' ? new Date(day.getFullYear() + n, 0, 1, 12) : add(day, n * ({ week: 7, day: 1, days: 4 }[view] || 30)); mini = day; load(); }
  function change(v) { view = v; set('jds-cal-view', v); load(); }
  $('calPrev').onclick = function () { step(-1); }; $('calNext').onclick = function () { step(1); };
  $('calToday').onclick = function () { go(S.today); };
  $('calView').onchange = function () { change(this.value); this.blur(); };
  $('calNew').onclick = $('calFab').onclick = fresh;
  $('calMenu').onclick = function () { document.body.classList.toggle(innerWidth < 901 ? 'cal-side-open' : 'cal-side-closed'); draw(); };
  var searchTimer;
  function search() {
    var q = query;
    fetch('/planner/events/?q=' + encodeURIComponent(q)).then(function (r) { return r.json(); }).then(function (d) { if (query === q) { S.found = d.events; draw(); } }).catch(function () {});
  }
  $('calSearch').addEventListener('input', function () { clearTimeout(searchTimer); query = this.value.trim(); if (!query) { draw(); return; } if (S.loggedIn) searchTimer = setTimeout(search, 250); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !pop.hidden) { closePop(); return; }
    if (e.ctrlKey || e.metaKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || document.querySelector('dialog[open]')) return;
    var v = { d: 'day', '1': 'day', w: 'week', '2': 'week', m: 'month', '3': 'month', x: 'days', '4': 'days', a: 'list', '5': 'list', y: 'year', '6': 'year' }[e.key];
    if (v) change(v);
    else if (e.key === 'c') { e.preventDefault(); fresh(); }
    else if (e.key === '/') { e.preventDefault(); $('calSearch').focus(); }
    else if (e.key === 't') go(S.today);
    else if (e.key === 'ArrowLeft' || e.key === 'k' || e.key === 'p') step(-1); else if (e.key === 'ArrowRight' || e.key === 'j' || e.key === 'n') step(1);
  });
  var resizeTimer, width = innerWidth;
  addEventListener('resize', function () { clearTimeout(resizeTimer); resizeTimer = setTimeout(function () { if (innerWidth === width && !pop.hidden) return; width = innerWidth; if (view === 'month' && !query) draw(); }, 150); });

  /* --- reminders, as long as the calendar is open --- */
  var soon = [];
  function near() { if (S.loaded && S.loaded[0] <= S.today && S.loaded[1] > S.today) soon = S.events.filter(function (e) { return e.reminder != null; }); }
  function remind() {
    var t = now(), seen = get('jds-cal-seen', []).filter(function (k) { return k.split('|')[1] >= iso(add(date(S.today), -9)); }), count = seen.length;
    soon.forEach(function (e) {
      var key = e.id + '|' + e.start + '|' + e.reminder, until = e.all_day ? e.end : shift(e.start, 0, 1);
      if (shift(e.start, 0, -e.reminder) > t || until < t || seen.indexOf(key) >= 0) return;
      seen.push(key); toast((e.all_day ? 'Heute' : e.start.slice(11)) + ' · ' + e.title + (e.start.slice(0, 10) !== S.today ? ' (' + dayText(date(e.start)) + ')' : ''));
      if (!('Notification' in window) || Notification.permission !== 'granted') return;
      var text = { body: when(e) + (e.location ? '\n' + e.location : ''), tag: key };
      try { new Notification(e.title, text); } catch (x) { navigator.serviceWorker.getRegistrations().then(function (r) { if (r[0]) r[0].showNotification(e.title, text); }); }  // Android
    });
    if (seen.length !== count) set('jds-cal-seen', seen);
  }
  setInterval(function () { var t = now().slice(0, 10); if (t !== S.today) { S.today = t; if (!drag && pop.hidden) draw(); } nowLine(); remind(); }, 20000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden && Date.now() - loadedAt > 3e5 && pop.hidden && !dialog.open) load(true); });
  load(); near(); remind(); syncDue();
})();
