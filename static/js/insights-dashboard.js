/* Dashboard of one domain: line chart, tabs, live counter. */
(function () {
  'use strict';
  var root = document.getElementById('insights'), box = document.getElementById('chart');
  var data = JSON.parse(document.getElementById('chart-data').textContent);
  var NS = 'http://www.w3.org/2000/svg', NAMES = data.names || { visitors: 'Besucher', visits: 'Sitzungen', views: 'Seitenaufrufe' };
  var KEYS = Object.keys(NAMES), metric = KEYS[0], number = new Intl.NumberFormat('de-DE');

  function el(name, attrs, parent, text) {
    var svg = /^(svg|g|line|path|circle|text|rect)$/.test(name);
    var node = svg ? document.createElementNS(NS, name) : document.createElement(name);
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    if (text !== undefined) node.textContent = text;
    if (parent) parent.appendChild(node);
    return node;
  }
  function label(text, long) {
    if (data.hourly) return text + ' Uhr';
    return new Date(text + 'T12:00').toLocaleDateString('de-DE', long ? { weekday: 'short', day: 'numeric', month: 'long' } : { day: 'numeric', month: 'short' });
  }
  function step(max) {
    var raw = Math.max(max, 1) / 4, size = Math.pow(10, Math.floor(Math.log10(raw)));
    return Math.max(1, [1, 2, 5, 10].map(function (f) { return f * size; }).find(function (s) { return s >= raw; }));
  }

  function draw() {
    var now = data.now, before = data.before, width = box.clientWidth, height = 260;
    var last = data.until === null ? now.length - 1 : data.until;
    var max = Math.max.apply(null, now.concat(before).map(function (r) { return r[metric]; }));
    var unit = step(max), top = Math.max(unit, Math.ceil(max / unit) * unit);
    var left = 14 + number.format(top).length * 8, right = width - 12, bottom = height - 28, start = 12;
    var x = function (i) { return left + (right - left) * i / Math.max(1, now.length - 1); };
    var y = function (v) { return bottom - (bottom - start) * v / top; };
    box.textContent = '';
    var svg = el('svg', { width: width, height: height, tabindex: 0, role: 'img', 'aria-label': NAMES[metric] + ' im Verlauf. Mit den Pfeiltasten einzelne Werte ansehen.' }, box);

    for (var v = 0; v <= top; v += unit) {
      el('line', { x1: left, x2: right, y1: y(v), y2: y(v), 'class': 'grid' }, svg);
      el('text', { x: left - 8, y: y(v) + 4, 'text-anchor': 'end' }, svg, number.format(v));
    }
    var every = Math.max(1, Math.ceil(now.length / Math.max(2, Math.floor((right - left) / 80))));
    for (var i = 0; i < now.length; i += every) {
      var anchor = i === 0 ? 'start' : x(i) > right - 24 ? 'end' : 'middle';
      el('text', { x: x(i), y: height - 6, 'text-anchor': anchor }, svg, data.hourly ? now[i].label : label(now[i].label));
    }
    function path(rows) { return rows.map(function (r, i) { return (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(r[metric]).toFixed(1); }).join(''); }
    var shown = now.slice(0, last + 1);
    el('path', { d: path(before), 'class': 'old' }, svg);
    el('path', { d: path(shown) + 'L' + x(last) + ' ' + bottom + 'L' + left + ' ' + bottom + 'Z', 'class': 'area' }, svg);
    el('path', { d: path(shown), 'class': 'line' }, svg);
    if (shown.length === 1) el('circle', { cx: x(0), cy: y(shown[0][metric]), r: 4, 'class': 'dot' }, svg);

    var hair = el('line', { y1: start, y2: bottom, 'class': 'hair', visibility: 'hidden' }, svg);
    var dot = el('circle', { r: 4.5, 'class': 'dot', visibility: 'hidden' }, svg);
    var tip = el('div', { 'class': 'in-tip', hidden: '' }, box), at = -1;
    function row(kind, value, text) {
      var line = el('div', {}, tip);
      el('i', { 'class': kind }, line); el('b', {}, line, number.format(value)); el('span', {}, line, text);
    }
    function show(i) {
      at = Math.max(0, Math.min(now.length - 1, i));
      var has = at <= last;
      hair.setAttribute('x1', x(at)); hair.setAttribute('x2', x(at)); hair.setAttribute('visibility', 'visible');
      dot.setAttribute('visibility', has ? 'visible' : 'hidden');
      if (has) { dot.setAttribute('cx', x(at)); dot.setAttribute('cy', y(now[at][metric])); }
      tip.textContent = ''; tip.hidden = false;
      el('strong', {}, tip, label(now[at].label, true));
      if (has) row('', now[at][metric], NAMES[metric]);
      row('old', before[at][metric], data.hourly ? 'Tag davor' : label(before[at].label, true));
      var side = x(at) + 14 + tip.offsetWidth > width ? x(at) - 14 - tip.offsetWidth : x(at) + 14;
      tip.style.left = Math.max(0, side) + 'px';
    }
    function hide() { at = -1; tip.hidden = true; hair.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); }
    svg.addEventListener('pointermove', function (e) {
      show(Math.round((e.clientX - svg.getBoundingClientRect().left - left) / (right - left) * (now.length - 1)));
    });
    svg.addEventListener('pointerleave', hide);
    svg.addEventListener('blur', hide);
    svg.addEventListener('focus', function () { if (at < 0 && svg.matches(':focus-visible')) show(last); });
    svg.addEventListener('keydown', function (e) {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      e.preventDefault(); show(at + (e.key === 'ArrowLeft' ? -1 : 1));
    });
  }

  function table() {
    var t = document.getElementById('table'), head = el('tr', {}, el('thead', {}, t)), body = el('tbody', {}, t);
    ['Zeit'].concat(KEYS.map(function (k) { return NAMES[k]; }), NAMES[KEYS[0]] + ' davor').forEach(function (h) { el('th', { scope: 'col' }, head, h); });
    data.now.forEach(function (r, i) {
      var tr = el('tr', {}, body);
      el('th', { scope: 'row' }, tr, label(r.label, true));
      KEYS.map(function (k) { return r[k]; }).concat(data.before[i][KEYS[0]]).forEach(function (v) { el('td', {}, tr, number.format(v)); });
    });
  }

  /* "de" -> "Deutsch", "AT" -> "Österreich" */
  [['language', 'language'], ['country', 'region']].forEach(function (pair) {
    var names; try { names = new Intl.DisplayNames(['de'], { type: pair[1] }); } catch (e) { return; }
    root.querySelectorAll('[data-code="' + pair[0] + '"]').forEach(function (n) {
      try { n.textContent = names.of(n.textContent) || n.textContent; } catch (e) { /* unknown code stays */ }
    });
  });

  function press(button) {
    button.parentNode.querySelectorAll('button').forEach(function (b) { b.setAttribute('aria-pressed', b === button); });
  }
  root.addEventListener('click', function (e) {
    var tile = e.target.closest('[data-metric]'), tab = e.target.closest('.in-tabs button'), copy = e.target.closest('[data-copy-snippet]');
    if (tile) { press(tile); metric = tile.dataset.metric; draw(); }
    if (tab) {
      press(tab);
      var index = [].indexOf.call(tab.parentNode.children, tab);
      tab.closest('.in-panel').querySelectorAll('.in-rows').forEach(function (r, i) { r.hidden = i !== index; });
    }
    if (copy) navigator.clipboard.writeText(document.getElementById('snippet').textContent).then(function () { copy.textContent = 'Kopiert'; });
  });

  var had = !root.querySelector('.in-setup');
  if (root.dataset.live) setInterval(function () {
    if (document.hidden) return;
    fetch(root.dataset.live).then(function (r) { return r.ok ? r.json() : null; }).then(function (live) {
      if (!live) return;
      if (live.any && !had) location.reload();
      root.querySelector('[data-live-now]').textContent = live.now;
      root.querySelector('.in-live i').className = live.now ? 'on' : '';
    }).catch(function () {});
  }, 15000);

  table(); draw();
  var width = box.clientWidth;
  new ResizeObserver(function () { if (box.clientWidth !== width) { width = box.clientWidth; draw(); } }).observe(box);
})();
