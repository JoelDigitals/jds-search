// Runs for free at Cloudflare in front of JDS Search: every subdomain works, files come from the cache nearby.
// The pages themselves are still made by Django at ORIGIN. Setup: see wrangler.toml.
export default {
  async fetch(request, env) {
    const url = new URL(request.url), host = url.host, origin = new URL(env.ORIGIN || 'https://jds-search.onrender.com');
    if (url.protocol === 'http:' && !env.LOCAL) {
      url.protocol = 'https:';
      return Response.redirect(url.href, 301);
    }
    // The address Cloudflare gives the project is not meant for visitors.
    if (host.endsWith('.pages.dev')) return Response.redirect('https://jds-search.de/', 302);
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
    // Only files. Pages may contain personal data and must never be stored.
    if (request.method === 'GET' && url.pathname.startsWith('/static/')) init.cf = { cacheEverything: true };
    try {
      return await fetch(url.href, init);
    } catch (error) {
      return new Response('JDS ist gerade nicht erreichbar. Bitte versuche es gleich noch einmal.', {
        status: 502, headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Retry-After': '30' },
      });
    }
  },
};
