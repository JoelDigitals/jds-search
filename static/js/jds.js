/* Shared helpers for all JDS pages. */
(function () {
  'use strict';
  var JDS = window.JDS = {};
  /* Theme and cookie notice apply to all subdomains, so they are kept in a cookie of the whole domain. */
  var shared = /(^|\.)jds-search\.de$/.test(location.hostname) ? ';domain=.jds-search.de;secure' : '';
  var store = {
    get: function (k) {
      var m = document.cookie.match(new RegExp('(?:^|; )' + k + '=([^;]*)'));
      try { return m ? m[1] : localStorage.getItem(k); } catch (e) { return null; }
    },
    set: function (k, v) {
      document.cookie = k + '=' + v + ';path=/;max-age=31536000;samesite=lax' + shared;
      try { localStorage.setItem(k, v); } catch (e) { /* private mode */ }
    }
  };
  // Choices made before there was a cookie move along.
  ['jds-theme', 'jds-ck'].forEach(function (k) { var v = store.get(k); if (v) store.set(k, v); });
  JDS.pref = function (k) { return store.get(k); };
  JDS.showTheme = function () {
    var t = store.get('jds-theme');
    if (t !== 'light' && t !== 'dark') t = matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', t);
  };
  JDS.csrf = function () { return document.body.dataset.csrf; };
  JDS.esc = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };

  /* Small, safe Markdown subset: everything is escaped first. */
  function inline(text, sources) {
    var codes = [];
    var html = JDS.esc(text).replace(/`([^`\n]+)`/g, function (_, c) { codes.push(c); return '\u0000' + (codes.length - 1) + '\u0000'; });
    html = html
      .replace(/\[([^\]\n]+)\]\(((?:https?:\/\/|\/(?!\/))[^\s)]+)\)/g, '<a href="$2" rel="noopener">$1</a>')
      .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
      .replace(/(^|[\s(])\*([^*\s][^*\n]*)\*(?=[\s).,!?:;<\[]|$)/g, '$1<em>$2</em>');
    if (sources && sources.length) {
      html = html.replace(/\[(\d+(?:\s*,\s*\d+)*)\](?!\()/g, function (all, list) {
        return list.split(',').map(function (n) {
          var s = sources.filter(function (x) { return x.n === Number(n); })[0];
          return s ? '<a class="cite" href="' + JDS.esc(s.url) + '" title="' + JDS.esc(s.title) + '">' + s.n + '</a>' : '';
        }).join('') || all;
      });
    }
    return html.replace(/\u0000(\d+)\u0000/g, function (_, i) { return '<code>' + codes[i] + '</code>'; });
  }
  JDS.markdown = function (text, sources) {
    var out = [], list = '', para = [], lines = String(text).replace(/【(\d+)[^】]*】/g, '[$1]').split('\n'), i, m;
    function endPara() { if (para.length) { out.push('<p>' + para.map(function (l) { return inline(l, sources); }).join('<br>') + '</p>'); para = []; } }
    function endList() { if (list) { out.push('</' + list + '>'); list = ''; } }
    for (i = 0; i < lines.length; i++) {
      var line = lines[i];
      if (/^\s*```/.test(line)) {
        endPara(); endList();
        var code = [];
        for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) code.push(lines[i]);
        out.push('<pre><code>' + JDS.esc(code.join('\n')) + '</code></pre>');
      } else if ((m = line.match(/^#{1,6}\s+(.+)/))) {
        endPara(); endList(); out.push('<h4>' + inline(m[1], sources) + '</h4>');
      } else if ((m = line.match(/^\s*(?:([-*•])|(\d+)[.)])\s+(.+)/))) {
        endPara();
        var kind = m[1] ? 'ul' : 'ol';
        if (list !== kind) { endList(); out.push(kind === 'ol' ? '<ol start="' + m[2] + '">' : '<ul>'); list = kind; }
        out.push('<li>' + inline(m[3], sources) + '</li>');
      } else if (!line.trim()) { endPara(); if (!/^\s*(?:[-*•]|\d+[.)])\s/.test(lines[i + 1] || '')) endList(); }
      else { endList(); para.push(line); }
    }
    endPara(); endList();
    return out.join('');
  };

  /* Reads the NDJSON stream of the AI endpoints. Calls on[key](value) per event. Returns {stop, done}. */
  JDS.stream = function (url, data, on) {
    var ctrl = new AbortController(), body = new FormData();
    Object.keys(data).forEach(function (k) { if (data[k] != null) body.append(k, data[k]); });
    function emit(line) {
      if (!line.trim()) return;
      var event = JSON.parse(line);
      Object.keys(event).forEach(function (k) { if (on[k]) on[k](event[k], event); });
    }
    var done = fetch(url, { method: 'POST', body: body, signal: ctrl.signal, headers: { 'X-CSRFToken': JDS.csrf() } }).then(function (r) {
      if (!r.ok) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          throw new Error(d.error || (r.status === 403 ? 'Die Sitzung ist abgelaufen. Bitte lade die Seite neu.' : 'Der Server meldet einen Fehler (' + r.status + ').'));
        });
      }
      var reader = r.body.getReader(), decoder = new TextDecoder(), buffer = '';
      return (function pump() {
        return reader.read().then(function (res) {
          buffer += res.done ? decoder.decode() : decoder.decode(res.value, { stream: true });
          var lines = buffer.split('\n');
          buffer = lines.pop();
          lines.forEach(emit);
          if (res.done) { emit(buffer); return; }
          return pump();
        });
      })();
    }).catch(function (e) {
      if (e.name === 'AbortError') return;
      if (on.error) on.error(e instanceof TypeError ? 'Keine Verbindung zum Server.' : e.message, {});
    }).then(function () { if (on.end) on.end(); });
    return { stop: function () { ctrl.abort(); }, done: done };
  };

  /* Buttons with data-assist fill a text field with an AI result. */
  function assist(btn) {
    var from = document.querySelector(btn.dataset.from), to = document.querySelector(btn.dataset.to || btn.dataset.from);
    var info = btn.parentNode.querySelector('.assist-info'), before = to.value, text = '';
    function say(t, bad) { if (info) { info.textContent = t; info.classList.toggle('bad', !!bad); } }
    if (btn._run) { btn._run.stop(); return; }
    if (!from.value.trim()) { say('Bitte schreib zuerst ein paar Stichpunkte.', true); from.focus(); return; }
    var label = btn.innerHTML;
    btn.textContent = 'Stopp'; say('JDAI schreibt …');
    btn._run = JDS.stream('/jdai/assist/' + btn.dataset.assist + '/', { text: from.value }, {
      t: function (t) { text += t; to.value = text; to.scrollTop = to.scrollHeight; say('JDAI schreibt …'); },
      error: function (m) { to.value = before; text = ''; say(m, true); },
      end: function () {
        btn._run = null; btn.innerHTML = label;
        if (text) { say('Bitte prüfe den Text. '); undo(); to.dispatchEvent(new Event('change', { bubbles: true })); }
      }
    });
    function undo() {
      if (!info) return;
      var b = document.createElement('button'); b.type = 'button'; b.className = 'link-btn'; b.textContent = 'Rückgängig';
      b.onclick = function () { to.value = before; say(''); to.dispatchEvent(new Event('change', { bubbles: true })); };
      info.appendChild(b);
    }
  }

  /* Upload to the JDS Cloud; the key is the public (anon) key. */
  JDS.upload = function (file, status, done) {
    if (!file) return;
    status.textContent = 'Lade hoch …'; status.className = 'upload-status';
    var fd = new FormData(); fd.append('file', file);
    fetch('https://ppkinjwiewiynqgofdcz.supabase.co/functions/v1/upload', {
      method: 'POST', body: fd,
      headers: { Authorization: 'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InBwa2luandpZXdpeW5xZ29mZGN6Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3NzU4NDY2MTksImV4cCI6MjA5MTQyMjYxOX0.hSU2FfTONOrOZrbBOASoAXlx7W3ePg3tsHj-VaCg-Jo' }
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (!d.success) throw new Error();
      status.textContent = 'Hochgeladen'; status.classList.add('ok'); done(d.file.view_url);
    }).catch(function () { status.textContent = 'Der Upload hat nicht geklappt.'; status.classList.add('bad'); });
  };

  JDS.voice = function (btn, done) {
    var R = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!R) { alert('Dein Browser unterstützt keine Spracheingabe.'); return; }
    var r = new R(); r.lang = 'de-DE'; btn.classList.add('listening'); r.start();
    r.onresult = function (e) { done(e.results[0][0].transcript); };
    r.onerror = r.onend = function () { btn.classList.remove('listening'); };
  };

  document.addEventListener('click', function (e) {
    var t = e.target, drop = t.closest('[data-drop]'), post = t.closest('[data-post]'), as = t.closest('[data-assist]');
    document.querySelectorAll('.ios-apps-drop.show,.ios-prof-drop.show').forEach(function (d) {
      if ((!drop || drop.dataset.drop !== d.id) && !d.contains(t)) d.classList.remove('show');
    });
    if (drop) document.getElementById(drop.dataset.drop).classList.toggle('show');
    /* Setting "open results in a new tab" */
    var hit = t.closest('.serp-page a[href^="http"]');
    if (hit && hit.host !== location.host && store.get('jds-newtab') === '1') { hit.target = '_blank'; hit.rel = 'noopener'; }
    if (t.closest('[data-theme-toggle]')) {
      var next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next); store.set('jds-theme', next);
    }
    /* The menu button of the header hides the side bar; on phones it slides in. */
    var small = innerWidth < 769, open = document.body.classList.contains('side-open');
    if (t.closest('#sideMenu')) document.body.classList.toggle(small ? 'side-open' : 'side-closed');
    else if (open && !t.closest('[data-side]')) { e.preventDefault(); document.body.classList.remove('side-open'); }
    if (t.closest('[data-cookie-ok]')) { store.set('jds-ck', '1'); document.getElementById('cbar').style.display = 'none'; }
    if (as) { e.preventDefault(); assist(as); }
    /* Actions that change data are sent as POST with CSRF token. */
    if (post) {
      e.preventDefault();
      if (post.dataset.confirm && !confirm(post.dataset.confirm)) return;
      var f = document.createElement('form'); f.method = 'POST'; f.action = post.dataset.post;
      [['csrfmiddlewaretoken', JDS.csrf()], ['next', post.dataset.next || '']].forEach(function (p) {
        var i = document.createElement('input'); i.type = 'hidden'; i.name = p[0]; i.value = p[1]; f.appendChild(i);
      });
      document.body.appendChild(f); f.submit();
    }
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') document.body.classList.remove('side-open');
    if (e.key === 'Escape') document.querySelectorAll('.ios-apps-drop.show,.ios-prof-drop.show').forEach(function (d) { d.classList.remove('show'); });
  });
  /* Adds a button to every password field that shows what was typed. */
  function passwordToggle(field) {
    var box = document.createElement('div'), button = document.createElement('button');
    function show(visible) {
      field.type = visible ? 'text' : 'password';
      button.setAttribute('aria-label', visible ? 'Passwort verbergen' : 'Passwort anzeigen');
      button.title = button.getAttribute('aria-label');
      button.innerHTML = '<svg class="ic"><use href="#i-eye' + (visible ? '-off' : '') + '"/></svg>';
    }
    var focused = document.activeElement === field;
    box.className = 'pw-box'; button.type = 'button';
    field.parentNode.insertBefore(box, field); box.appendChild(field); box.appendChild(button);
    if (focused) field.focus();
    show(false);
    button.addEventListener('click', function () { show(field.type === 'password'); });
    /* Browsers only offer to save the password if the field is of type password again. */
    if (field.form) field.form.addEventListener('submit', function () { show(false); });
  }
  /* Waits until the request was answered in the Joel Digitals app, then sends the form. */
  function waitForApp(form) {
    var tries = 0;
    function next() { if (++tries < 240) setTimeout(check, 2500); }
    function check() {
      fetch('?status=1', { headers: { Accept: 'application/json' } })
        .then(function (r) { return r.json(); })
        .then(function (d) { if (d.status === 'pending') next(); else form.submit(); })
        .catch(next);
    }
    next();
  }
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('input[type=password]:not([data-plain])').forEach(passwordToggle);
    document.querySelectorAll('form[data-app-wait]').forEach(waitForApp);
    if (!store.get('jds-ck')) document.getElementById('cbar').style.display = 'flex';
    setTimeout(function () { document.querySelectorAll('.toast.success').forEach(function (t) { t.remove(); }); }, 6000);
    if ('serviceWorker' in navigator && !window.JDSApp) navigator.serviceWorker.register('/static/sw.js').catch(function () {});
  });

  /* "Install as an app" appears in the apps menu when the browser offers it. */
  var installer = null, install = document.querySelector('[data-install]');
  addEventListener('beforeinstallprompt', function (e) { e.preventDefault(); installer = e; if (install) install.hidden = false; });
  addEventListener('appinstalled', function () { if (install) install.hidden = true; });
  if (install) install.addEventListener('click', function () { if (installer) { installer.prompt(); installer = null; install.hidden = true; } });

  /* Settings kept in the browser: switches store 1 or 0, "data-off" means off until chosen. */
  document.querySelectorAll('[data-pref]').forEach(function (field) {
    var key = field.dataset.pref, value = store.get(key), box = field.type === 'checkbox';
    if (box) field.checked = value ? value === '1' : !('off' in field.dataset);
    else field.value = value || field.dataset.default;
    field.addEventListener('change', function () {
      store.set(key, box ? (field.checked ? '1' : '0') : field.value);
      if (key === 'jds-theme') JDS.showTheme();
      else document.documentElement.setAttribute('data-' + key.slice(4), box ? (field.checked ? '1' : '0') : field.value);
    });
  });
  document.querySelectorAll('form[data-ask]').forEach(function (form) {
    form.addEventListener('submit', function (e) { if (!confirm(form.dataset.ask)) e.preventDefault(); });
  });
})();
