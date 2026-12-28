/* JDS Developers: language tabs, copy buttons and trying out the API. */
(function () {
  'use strict';
  var all = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  /* One choice of the language for all examples, also on the next page. */
  function show(lang) {
    all('.dev-code').forEach(function (box) {
      if (!box.querySelector('pre[data-lang="' + lang + '"]')) return;
      all('pre', box).forEach(function (pre) { pre.hidden = pre.dataset.lang !== lang; });
      all('button[data-lang]', box).forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.lang === lang); });
    });
  }
  var known = ['curl', 'Python', 'Node.js'], last = null;
  try { last = localStorage.getItem('jds-dev-lang'); } catch (e) { /* private mode */ }
  if (known.indexOf(last) > -1) show(last);

  all('.dev pre').forEach(function (pre) {
    if (pre.closest('[data-try]')) return;
    var wrap = document.createElement('div'), button = document.createElement('button');
    wrap.className = 'dev-pre'; button.type = 'button'; button.className = 'dev-copy';
    button.setAttribute('aria-label', 'Kopieren'); button.title = 'Kopieren';
    button.innerHTML = '<svg class="ic"><use href="#i-copy"/></svg>';
    pre.parentNode.insertBefore(wrap, pre); wrap.appendChild(pre); wrap.appendChild(button);
    button.onclick = function () {
      navigator.clipboard.writeText(pre.textContent).then(function () {
        button.textContent = 'Kopiert';
        setTimeout(function () { button.innerHTML = '<svg class="ic"><use href="#i-copy"/></svg>'; }, 1500);
      }, function () { getSelection().selectAllChildren(pre); });
    };
  });

  document.addEventListener('click', function (e) {
    var tab = e.target.closest('.dev-tabs button');
    if (!tab) return;
    show(tab.dataset.lang);
    try { localStorage.setItem('jds-dev-lang', tab.dataset.lang); } catch (err) { /* private mode */ }
  });

  /* The key typed in once is used for every endpoint of the page, and forgotten with it. */
  document.addEventListener('input', function (e) {
    if (e.target.matches('[data-key]')) all('[data-key]').forEach(function (i) { i.value = e.target.value; });
  });
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (!form.matches('[data-try]')) return;
    e.preventDefault();
    var sends = /^(POST|PATCH)$/.test(form.dataset.method), key = form.querySelector('[data-key]'), url = form.dataset.path;
    var state = form.querySelector('.dev-state'), out = form.querySelector('pre'), button = form.querySelector('button');
    var values = {}, options = { method: form.dataset.method, headers: {}, credentials: 'omit' }, start = Date.now();
    all('[name]', form).forEach(function (i) {
      var value = i.value.trim();
      if (!value) return;
      if (url.indexOf('{' + i.name + '}') > -1) { url = url.replace('{' + i.name + '}', encodeURIComponent(value)); return; }
      if (sends && i.dataset.type === 'Ja/Nein') value = value === 'true';
      if (sends && i.dataset.type === 'Zahl') value = Number(value);
      values[i.name] = value;
    });
    if (key) options.headers.Authorization = 'Bearer ' + key.value.trim();
    if (sends) { options.headers['Content-Type'] = 'application/json'; options.body = JSON.stringify(values); }
    else if (Object.keys(values).length) url += '?' + new URLSearchParams(values);
    button.disabled = true; out.hidden = true; state.className = 'dev-state'; state.textContent = 'Warte auf Antwort …';
    var status = 0;
    new Promise(function (go) { go(fetch(url, options)); }).then(function (r) { status = r.status; return r.text(); }).then(function (text) {
      state.textContent = 'Status ' + status + ' nach ' + (Date.now() - start) + ' ms';
      state.classList.add(status < 400 ? 'good' : 'bad');
      try { text = JSON.stringify(JSON.parse(text), null, 2); } catch (err) { text = text.slice(0, 2000); }
      out.textContent = text; out.hidden = false;
    }).catch(function () {
      state.textContent = 'Der Aufruf hat nicht geklappt. Prüfe deine Eingaben und die Verbindung.'; state.classList.add('bad');
    }).then(function () { button.disabled = false; });
  });

  /* Contents of the page, beside the text on wide screens. */
  var text = document.querySelector('.dev-text'), heads = text ? all('h2', text) : [];
  if (heads.length > 2) {
    var toc = document.createElement('nav');
    toc.className = 'dev-toc'; toc.setAttribute('aria-label', 'Auf dieser Seite');
    toc.innerHTML = '<b>Auf dieser Seite</b>';
    heads.forEach(function (h, i) {
      var a = document.createElement('a');
      h.id = h.id || 'teil-' + (i + 1); a.href = '#' + h.id; a.textContent = h.textContent; toc.appendChild(a);
    });
    text.parentNode.insertBefore(toc, text);
    var target = location.hash && document.getElementById(location.hash.slice(1));
    if (target) target.scrollIntoView();
  }

  /* On phones the menu is one row; start with the open page in view. */
  var nav = document.querySelector('.dev .acc-nav'), on = nav && nav.querySelector('.on');
  if (on) nav.scrollLeft = on.offsetLeft - 60;
})();
