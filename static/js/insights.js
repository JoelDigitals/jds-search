/* JDS Insights: counts page views without cookies. Usage:
   <script defer src="https://jds-search.de/static/js/insights.js" data-site="KEY"></script>
   Own events: jdsInsights('Newsletter bestellt') */
(function () {
  'use strict';
  var me = document.currentScript, key = me && me.getAttribute('data-site');
  if (!key || navigator.webdriver || navigator.globalPrivacyControl || navigator.doNotTrack === '1') return;
  var target = new URL('/insights/collect/', me.src).href;
  var page = '', last = '', referrer = document.referrer, seconds = 0, since = 0, sent = 0;

  function send(data) {
    data.k = key; data.u = location.href;
    var body = JSON.stringify(data);
    if (!(navigator.sendBeacon && navigator.sendBeacon(target, body))) {
      fetch(target, { method: 'POST', body: body, keepalive: true, mode: 'no-cors', credentials: 'omit' }).catch(function () {});
    }
  }
  function visible() { return seconds + (since ? (Date.now() - since) / 1000 : 0); }
  function ping() {
    var s = Math.round(visible());
    if (page && s > sent) { sent = s; send({ t: 'ping', p: page, s: s }); }
  }
  function view() {
    if (location.pathname === last) return;
    ping();
    last = location.pathname; page = Math.random().toString(36).slice(2, 14); seconds = 0; sent = 0;
    since = document.visibilityState === 'visible' ? Date.now() : 0;
    send({ t: 'view', p: page, r: referrer, h: document.title, l: navigator.language || '' });
    referrer = location.href;
  }

  window.jdsInsights = function (name) { if (name) send({ t: 'event', n: String(name) }); };
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') { seconds = visible(); since = 0; ping(); } else since = Date.now();
  });
  addEventListener('pagehide', ping);
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href]');
    if (a && /^https?:$/.test(a.protocol) && a.hostname !== location.hostname) window.jdsInsights('Externer Link: ' + a.hostname);
    else if (a && a.protocol === 'tel:') window.jdsInsights('Anruf angetippt');
    else if (a && a.protocol === 'mailto:') window.jdsInsights('E-Mail angetippt');
  }, true);
  /* Single-page apps change the address without loading a new page. */
  ['pushState', 'replaceState'].forEach(function (fn) {
    var old = history[fn];
    history[fn] = function () { old.apply(this, arguments); setTimeout(view, 50); };
  });
  addEventListener('popstate', function () { setTimeout(view, 50); });
  setTimeout(ping, 11000);
  setInterval(function () { if (since) ping(); }, 60000);
  view();
})();
