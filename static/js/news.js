/* JDS News: tells JDS about new articles. Add it to every article page of a website confirmed at JDS:
   <script defer src="https://jds-search.de/static/js/news.js"></script> */
(function () {
  'use strict';
  var me = document.currentScript;
  if (!me || navigator.webdriver) return;
  function article() {
    var type = document.querySelector('meta[property="og:type"]');
    if (type && type.content === 'article') return true;
    if (document.querySelector('meta[property="article:published_time"]')) return true;
    return Array.prototype.some.call(document.querySelectorAll('script[type="application/ld+json"]'), function (s) {
      return /"@type"\s*:\s*\[?\s*"(News|Blog|Reportage|Analysis)?(Article|Posting)/.test(s.textContent);
    });
  }
  if (!article()) return;
  var target = new URL('/news/ping/', me.src).href, body = location.href.split('#')[0];
  if (!(navigator.sendBeacon && navigator.sendBeacon(target, body))) {
    fetch(target, { method: 'POST', body: body, mode: 'no-cors', credentials: 'omit', keepalive: true }).catch(function () {});
  }
})();
