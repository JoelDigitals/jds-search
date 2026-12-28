// Runs for free at Cloudflare in front of JDS Search: every subdomain works, files come from the cache nearby.
// The pages themselves are still made by Django at ORIGIN. Setup: see wrangler.toml.
// Crawlers never come to an end in the searches, and scanners look for security holes. Same rules as core/middleware.py.
const CRAWLER = /(?<!cu)bot\b|crawler|spider|slurp|meta-externalagent/i;
const PROBE = /\/\.(?!well-known\/)|\.(php\d?|aspx?|jsp|cgi|env|sql|bak)$|\/wp-(admin|includes|content|login)/i;

function text(message, status) {
  return new Response(message, { status, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url), host = url.host, origin = new URL(env.ORIGIN || 'https://jds-search.onrender.com');
    if (url.protocol === 'http:' && !env.LOCAL) {
      url.protocol = 'https:';
      return Response.redirect(url.href, 301);
    }
    // The address Cloudflare gives the project is not meant for visitors.
    if (host.endsWith('.pages.dev')) return Response.redirect('https://jds-search.de/', 302);
    if (PROBE.test(url.pathname)) return text('Nicht gefunden', 404);
    if ((url.searchParams.has('q') || url.pathname.includes('/ads/click/') || url.pathname.startsWith('/click/')) &&
        CRAWLER.test(request.headers.get('User-Agent') || '')) {
      return text('Suchergebnisse sind laut robots.txt nicht für Crawler gedacht.', 403);
    }
    // Only files, and only with a version. Pages may contain personal data and must never be stored.
    const store = request.method === 'GET' && url.pathname.startsWith('/static/') && url.searchParams.has('v') &&
      !request.headers.has('Range') ? caches.default : null;
    const key = store && new Request(url.href);
    const kept = store && await store.match(key);
    if (kept) return kept;

    url.protocol = origin.protocol;
    url.host = origin.host;
    url.port = origin.port;

    const headers = new Headers(request.headers);
    headers.delete('host');
    // Django believes these only together with the key (core/middleware.py).
    headers.set('X-JDS-Key', env.PROXY_KEY || '');
    headers.set('X-JDS-Host', host);
    headers.set('X-JDS-IP', request.headers.get('CF-Connecting-IP') || '');

    const init = { method: request.method, headers, redirect: 'manual' };
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      init.body = request.body;
      init.duplex = 'half';
    }
    try {
      const response = await fetch(url.href, init);
      if (store && response.status === 200) ctx.waitUntil(store.put(key, response.clone()));
      return response;
    } catch (error) {
      return new Response('JDS ist gerade nicht erreichbar. Bitte versuche es gleich noch einmal.', {
        status: 502, headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Retry-After': '30' },
      });
    }
  },
};
