/* Search box: suggestions, own history, speech and "/" to jump into it. */
(function () {
  'use strict';
  var input = document.getElementById('serpInput'), box = document.getElementById('serpAC'), form = document.getElementById('serpForm');
  if (!input || !box || !form) return;
  var known = {}, items = [], at = -1, timer, typed = '', NS = 'http://www.w3.org/2000/svg';
  var clear = document.getElementById('serpClear'), mic = document.getElementById('serpMic'), Speech = window.SpeechRecognition || window.webkitSpeechRecognition;

  function hide() { box.style.display = 'none'; form.parentNode.classList.remove('open'); at = -1; }
  function icon(name) {
    var svg = document.createElementNS(NS, 'svg'), use = document.createElementNS(NS, 'use');
    svg.setAttribute('class', 'ic'); use.setAttribute('href', '#i-' + name); svg.appendChild(use); return svg;
  }
  function text(tag, name, value) { var node = document.createElement(tag); node.className = name; node.textContent = value; return node; }
  function mark() { [].forEach.call(box.children, function (row, i) { row.classList.toggle('on', i === at); }); }
  function draw() {
    box.textContent = '';
    if (!items.length) return hide();
    items.forEach(function (item, i) {
      var row = text('div', 'ios-ac-item', ''), past = item.type === 'Verlauf', meta = past ? '' : [item.type, item.meta].filter(Boolean).join(', ');
      row.append(icon(past ? 'clock' : 'search'), text('span', 'serp-ac-text', item.text));
      if (meta) row.append(text('span', 'serp-ac-meta', meta));
      row.addEventListener('mousedown', function (e) { e.preventDefault(); input.value = items[i].text; hide(); form.submit(); });
      box.appendChild(row);
    });
    at = -1; box.style.display = 'block'; form.parentNode.classList.add('open');
  }
  function load() {
    var q = input.value.trim();
    if (q.length === 1) return hide();
    /* Every text is asked for only once per page. */
    var key = '=' + q, answer = known[key] = known[key] || fetch('/search/autocomplete/?q=' + encodeURIComponent(q)).then(function (r) { return r.json(); });
    answer.then(function (d) {
      if (input.value.trim() !== q || document.activeElement !== input) return;
      typed = input.value; items = d.items || []; draw();
    }).catch(function () { delete known[key]; hide(); });
  }
  input.addEventListener('input', function () { clear.hidden = !input.value; clearTimeout(timer); timer = setTimeout(load, 220); });
  input.addEventListener('click', function () { if (box.style.display !== 'block') load(); });
  input.addEventListener('blur', hide);
  input.addEventListener('keydown', function (e) {
    var open = box.style.display === 'block';
    if (e.key === 'Escape') hide();
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    if (!open) return load();
    at += e.key === 'ArrowDown' ? 1 : -1;
    if (at >= items.length) at = -1; else if (at < -1) at = items.length - 1;
    input.value = at < 0 ? typed : items[at].text; mark();
  });
  form.addEventListener('submit', function (e) { if (!input.value.trim() && !(e.submitter && e.submitter.hasAttribute('formaction'))) { e.preventDefault(); input.focus(); } });
  document.addEventListener('keydown', function (e) {
    if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable) return;
    e.preventDefault(); input.focus(); input.select();
  });
  clear.hidden = !input.value;
  clear.addEventListener('mousedown', function (e) { e.preventDefault(); });
  clear.onclick = function () { input.value = ''; clear.hidden = true; input.focus(); load(); };
  if (Speech && mic) {
    mic.hidden = false;
    mic.onclick = function () {
      var rec = new Speech(); rec.lang = 'de-DE'; mic.classList.add('listening'); rec.start();
      rec.onresult = function (e) { input.value = e.results[0][0].transcript; form.submit(); };
      rec.onerror = rec.onend = function () { mic.classList.remove('listening'); };
    };
  }
})();
