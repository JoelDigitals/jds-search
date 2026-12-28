/* JDS Maps: places (Photon), surroundings (Overpass), routes (Valhalla) and JDS businesses on OpenStreetMap. */
(function () {
  'use strict';
  function $(id) { return document.getElementById(id); }
  var APP = window.JDSApp, SITE = APP ? 'https://jds-search.de/search/maps/' : location.origin + location.pathname;
  var esc = JDS.esc, DATA = JSON.parse($('maps-data').textContent || '[]'), INIT = JSON.parse($('maps-initial').textContent || '{}');
  var PHOTON = 'https://photon.komoot.io/', OVERPASS = 'https://overpass-api.de/api/interpreter', ROUTING = 'https://valhalla1.openstreetmap.de/route';
  var CATS = [
    ['Restaurants', ['amenity=restaurant'], 'restaurant pizzeria essen gastronomie'], ['Cafés', ['amenity=cafe'], 'cafe café kaffee'],
    ['Supermärkte', ['shop=supermarket'], 'supermarkt einkaufen'], ['Hotels', ['tourism=hotel'], 'hotel unterkunft'],
    ['Tankstellen', ['amenity=fuel'], 'tankstelle tanken'], ['Ladesäulen', ['amenity=charging_station'], 'ladesäule ladestation'],
    ['Apotheken', ['amenity=pharmacy'], 'apotheke'], ['Geldautomaten', ['amenity=atm', 'amenity=bank'], 'geldautomat bank'],
    ['Parkplätze', ['amenity=parking'], 'parkplatz parkhaus parken'], ['Ärzte', ['amenity=doctors', 'amenity=hospital'], 'arzt krankenhaus'],
    ['Museen', ['tourism=museum'], 'museum'], ['Haltestellen', ['railway=station', 'highway=bus_stop'], 'haltestelle bahnhof bus']
  ];
  var TYPES = { restaurant: 'Restaurant', cafe: 'Café', supermarket: 'Supermarkt', hotel: 'Hotel', fuel: 'Tankstelle', charging_station: 'Ladesäule', pharmacy: 'Apotheke', atm: 'Geldautomat', bank: 'Bank', parking: 'Parkplatz', doctors: 'Arztpraxis', hospital: 'Krankenhaus', museum: 'Museum', station: 'Bahnhof', bus_stop: 'Bushaltestelle', city: 'Stadt', town: 'Stadt', village: 'Ort', suburb: 'Stadtteil', street: 'Straße', house: 'Adresse', residential: 'Straße', square: 'Platz', school: 'Schule', university: 'Universität', park: 'Park', attraction: 'Sehenswürdigkeit', bakery: 'Bäckerei', fast_food: 'Schnellimbiss', bar: 'Bar', pub: 'Kneipe', cinema: 'Kino', theatre: 'Theater', aerodrome: 'Flughafen', country: 'Land', state: 'Bundesland', county: 'Landkreis', townhall: 'Rathaus', place_of_worship: 'Gotteshaus', church: 'Kirche', castle: 'Schloss', monument: 'Denkmal', memorial: 'Denkmal', stadium: 'Stadion', viewpoint: 'Aussichtspunkt', tower: 'Turm', zoo: 'Zoo', theme_park: 'Freizeitpark', stop: 'Haltestelle', tram_stop: 'Haltestelle', platform: 'Haltestelle', halt: 'Haltepunkt', gallery: 'Galerie', library: 'Bibliothek', police: 'Polizei', post_office: 'Post', kindergarten: 'Kita', playground: 'Spielplatz', sports_centre: 'Sportzentrum', swimming_pool: 'Schwimmbad', river: 'Fluss', peak: 'Berg', mall: 'Einkaufszentrum' };
  var store = {
    get: function (k, d) { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } },
    set: function (k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } }
  };

  /* --- map --- */
  var map = L.map('mm', { zoomControl: false, maxZoom: 19 });
  L.control.zoom({ position: 'bottomright', zoomInTitle: 'Vergrößern', zoomOutTitle: 'Verkleinern' }).addTo(map);
  L.control.scale({ imperial: false, position: 'bottomright' }).addTo(map);
  var osm = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
  function rasterMap() { return L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: osm, maxZoom: 19, className: 'mp-tiles' }); }
  function isDark() { return document.documentElement.dataset.theme === 'dark'; }
  /* Needs WebGL; without it, or when the tile server does not answer, the plain OpenStreetMap picture is used. */
  function vectorMap() {
    try { if (!window.maplibregl || !L.maplibreGL || !document.createElement('canvas').getContext('webgl2')) return null; } catch (e) { return null; }
    var gl = L.maplibreGL({ style: window.JDSMapStyle(isDark()), attribution: '<a href="https://openfreemap.org">OpenFreeMap</a> &copy; <a href="https://openmaptiles.org">OpenMapTiles</a>, ' + osm });
    gl.on('add', function () {
      var view = gl.getMaplibreMap(), ready = false;
      view.on('sourcedata', function (e) { if (e.isSourceLoaded && !ready) { ready = true; showHazards(); } });
      view.on('error', function () { if (!ready && !APP && LAYERS.map === gl) { ready = true; LAYERS.map = rasterMap(); if (layer === gl) setLayer('map'); } });
    });
    new MutationObserver(function () { var view = map.hasLayer(gl) && gl.getMaplibreMap(); if (view) view.setStyle(window.JDSMapStyle(isDark())); else gl.options.style = window.JDSMapStyle(isDark()); }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return gl;
  }
  var LAYERS = {
    map: vectorMap() || rasterMap(),
    satellite: L.tileLayer('https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg', { attribution: '<a href="https://s2maps.eu">Sentinel-2 cloudless</a> von EOX (Copernicus-Daten 2016)', maxNativeZoom: 14, maxZoom: 19 }),
    terrain: L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', { attribution: osm + ', SRTM | <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)', maxNativeZoom: 17, maxZoom: 19 })
  };
  /* Without internet only the own map is there. */
  if (APP) ['satellite', 'terrain'].forEach(function (name) { LAYERS[name].on('tileerror', function () { if (!navigator.onLine && layer === LAYERS[name]) { setLayer('map'); toast('Satellit und Gelände brauchen Internet.'); } }); });
  var layer;
  function setLayer(name) {
    if (!LAYERS[name]) name = 'map';
    if (layer) map.removeLayer(layer);
    layer = LAYERS[name].addTo(map); if (layer.bringToBack) layer.bringToBack(); store.set('jds-maps-layer', name);
    document.querySelectorAll('[data-layer]').forEach(function (b) { b.classList.toggle('on', b.dataset.layer === name); });
  }
  document.querySelectorAll('[data-layer]').forEach(function (b) { b.onclick = function () { setLayer(b.dataset.layer); }; });

  var clusters = L.markerClusterGroup ? L.markerClusterGroup({ showCoverageOnHover: false, maxClusterRadius: 40 }) : L.featureGroup();
  clusters.addTo(map);
  var results = L.featureGroup().addTo(map), routeLayer = L.featureGroup().addTo(map), pin = null, me = null, meMarker = null;
  function icon(cls, text) { return L.divIcon({ className: 'mp-pin ' + (cls || ''), html: '<i>' + esc(text || '') + '</i>', iconSize: [30, 38], iconAnchor: [15, 37], tooltipAnchor: [0, -34] }); }

  function km(a, b) { return map.distance([a.lat, a.lng], [b.lat, b.lng]) / 1000; }
  function dist(v) { return v < 1 ? Math.round(v * 100) * 10 + ' m' : v.toFixed(v < 10 ? 1 : 0).replace('.', ',') + ' km'; }
  function stars(p) { return p.rating ? '<span class="mp-rate">' + esc(String(p.rating_text || p.rating)) + ' <i>★</i> <small>(' + (p.reviews || 0) + ')</small></span>' : ''; }
  function svg(id) { return '<svg class="ic"><use href="#i-' + id + '"/></svg>'; }
  function https(url) { return /^https?:\/\//i.test(url || '') ? url : ''; }

  var businesses = [];
  function addBusinesses(list) {
    clusters.clearLayers();
    businesses = list.map(function (b) {
    return { biz: true, id: 'b' + b.id, name: b.name, type: b.category, address: b.address, lat: b.lat, lng: b.lng, phone: b.phone, website: b.website, hours: b.today_hours && 'Heute ' + b.today_hours, allHours: b.hours, open: b.open_now, rating: b.rating, rating_text: b.rating_text, reviews: b.reviews, url: b.url, image: b.logo, text: b.description, review: b.review_snippet, tags: [b.name, b.category, b.address, b.city, (b.tags || []).join(' '), b.description].join(' ').toLowerCase() };
    });
    businesses.forEach(function (p) {
    L.marker([p.lat, p.lng], { icon: icon('biz', p.name.charAt(0).toUpperCase()), title: p.name }).bindTooltip(p.name, { direction: 'top' })
      .on('click', function () { showPlace(p); }).addTo(clusters);
    });
  }
  addBusinesses(DATA);

  /* --- data services --- */
  function getJSON(url, options, wait) {
    var stop = new AbortController(), timer = setTimeout(function () { stop.abort(); }, wait || 20000);
    return fetch(url, Object.assign({ signal: stop.signal }, options)).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).finally(function () { clearTimeout(timer); });
  }
  /* The app answers from its downloaded areas (OfflineApi.kt) when the internet does not, and sooner if it has such areas. */
  var areas = [];
  function offline(name, query) { return getJSON('api/' + name + '?' + new URLSearchParams(query), null, 90000); }
  function either(online, own) {
    if (!APP) return online(20000);
    if (!navigator.onLine) return own();
    return online(areas.length ? 7000 : 20000).catch(function (e) { return own().catch(function () { throw e; }); });
  }
  function ownPlaces(d) { return d.places.map(function (p) { return Object.assign(p, { type: TYPES[p.kind] || '' }); }); }
  if (APP) getJSON('/search/maps/data/').then(function (d) { addBusinesses(d.businesses); APP.keep(JSON.stringify(d.businesses)); }).catch(function () {});
  function fromPhoton(f) {
    var p = f.properties, c = f.geometry.coordinates;
    var street = p.street ? p.street + (p.housenumber ? ' ' + p.housenumber : '') : '', town = [p.postcode, p.city || p.county].filter(Boolean).join(' ');
    var address = [street, town, p.countrycode === 'DE' ? '' : p.country].filter(Boolean).join(', ');
    return { id: 'o' + p.osm_type + p.osm_id, name: p.name || street || town || 'Ort', type: TYPES[p.osm_value] || (p.name && p.type === 'house' ? '' : TYPES[p.type]) || '', key: p.osm_key, address: address, lat: c[1], lng: c[0], extent: p.extent };
  }
  function photon(q, limit) {
    var c = map.getCenter();
    return either(function (wait) {
      return getJSON(PHOTON + 'api/?lang=de&limit=' + (limit || 6) + '&lat=' + c.lat.toFixed(3) + '&lon=' + c.lng.toFixed(3) + '&zoom=' + Math.round(map.getZoom()) + '&q=' + encodeURIComponent(q), null, wait)
        .then(function (d) { var seen = {}; return d.features.map(fromPhoton).filter(function (p) { var k = p.name + p.address; return !seen[k] && (seen[k] = true); }); });
    }, function () { return offline('search', { q: q, limit: limit || 6, lat: c.lat, lng: c.lng }).then(ownPlaces); });
  }
  function reverse(lat, lng) {
    return either(function (wait) { return getJSON(PHOTON + 'reverse?lang=de&limit=1&lat=' + lat + '&lon=' + lng, null, wait).then(function (d) { return d.features[0] ? fromPhoton(d.features[0]) : null; }); },
      function () { return offline('reverse', { lat: lat, lng: lng }).then(ownPlaces).then(function (list) { return list[0] || null; }); });
  }
  function local(q) {
    var words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return businesses.filter(function (p) { return words.every(function (w) { return p.tags.indexOf(w) >= 0; }); });
  }
  function category(q) {
    q = q.trim().toLowerCase();
    return q.length < 3 ? null : CATS.filter(function (c) { return c[0].toLowerCase() === q || c[2].split(' ').some(function (w) { return w === q || w + 's' === q || w + 'n' === q || w + 'en' === q; }); })[0];
  }
  function coordinates(q) {
    var m = q.match(/^\s*(-?\d{1,2}(?:\.\d+)?)\s*[,;\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*$/);
    return m && Math.abs(m[1]) <= 90 && Math.abs(m[2]) <= 180 ? { lat: +m[1], lng: +m[2] } : null;
  }

  /* --- panel --- */
  var panel = $('mpPanel'), body = $('mpBody'), current = null, listState = null;
  function open(html) { body.innerHTML = html; body.scrollTop = 0; panel.hidden = false; document.body.classList.add('mp-open'); }
  function close() {
    panel.hidden = true; document.body.classList.remove('mp-open', 'mp-routing'); current = listState = null; $('mpArea').hidden = true;
    results.clearLayers(); routeLayer.clearLayers(); if (pin) { map.removeLayer(pin); pin = null; }
    if (!map.hasLayer(clusters)) clusters.addTo(map);
    input.value = ''; showClear(); $('mpChips').querySelectorAll('.on').forEach(function (b) { b.classList.remove('on'); });
  }
  var still = 0;  /* until then the map moves by itself, not by the user */
  function padding() { still = Date.now() + 1200; return innerWidth > 760 ? { animate: false, paddingTopLeft: [430, 90], paddingBottomRight: [60, 40] } : { animate: false, paddingTopLeft: [30, 120], paddingBottomRight: [30, innerHeight * 0.48] }; }
  function look(p, zoom) {
    if (p.extent) { map.fitBounds([[p.extent[1], p.extent[0]], [p.extent[3], p.extent[2]]], Object.assign({ maxZoom: 17 }, padding())); return; }
    map.fitBounds([[p.lat, p.lng], [p.lat, p.lng]], Object.assign({ maxZoom: Math.max(zoom || 16, map.getZoom() || 0) }, padding()));
  }

  function saved() { return store.get('jds-maps-saved', []); }
  function isSaved(p) { return saved().some(function (s) { return s.id === p.id; }); }

  function showPlace(p, stay) {
    current = p; routeLayer.clearLayers(); document.body.classList.remove('mp-routing');
    if (pin) map.removeLayer(pin);
    pin = L.marker([p.lat, p.lng], { icon: icon('main'), zIndexOffset: 1000 }).addTo(map);
    if (!stay) look(p);
    var rows = '';
    function row(name, text, href) { if (text) rows += '<li>' + svg(name) + (href ? '<a href="' + esc(href) + '"' + (/^http/.test(href) ? ' target="_blank" rel="noopener"' : '') + '>' + esc(text) + '</a>' : '<span>' + esc(text) + '</span>') + '</li>'; }
    row('map', p.address); row('clock', p.hours);
    if (p.allHours && p.allHours !== p.hours) row('calendar', p.allHours);
    row('phone', p.phone, 'tel:' + String(p.phone || '').replace(/[^\d+]/g, ''));
    if (https(p.website)) row('globe', p.website.replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, ''), p.website);
    row('user', p.wheelchair); (p.facts || []).forEach(function (f) { row(f[0], f[1], f[2]); });
    row('locate', p.lat.toFixed(5) + ', ' + p.lng.toFixed(5));
    var status = p.open === true ? '<span class="serp-status open">Geöffnet</span>' : p.open === false ? '<span class="serp-status closed">Geschlossen</span>' : '';
    open((listState ? '<button class="mp-back" data-do="back">' + svg('left') + 'Ergebnisse</button>' : '') +
      '<div class="mp-hero' + (https(p.image) ? '" style="background-image:url(&quot;' + esc(/%/.test(p.image) ? p.image : encodeURI(p.image)) + '&quot;)"' : ' none"') + '></div>' +
      '<div class="mp-head"><h2>' + esc(p.name) + '</h2><div class="mp-line">' + stars(p) + (p.type ? '<span>' + esc(p.type) + '</span>' : '') + status + (me ? '<span>' + dist(km(me, p)) + '</span>' : '') + '</div></div>' +
      '<div class="mp-acts"><button data-do="route" class="main">' + svg('route') + '<b>Route</b></button><button data-do="save" class="' + (isSaved(p) ? 'on' : '') + '">' + svg('star') + '<b>' + (isSaved(p) ? 'Gemerkt' : 'Merken') + '</b></button><button data-do="near">' + svg('search') + '<b>Umgebung</b></button><button data-do="share">' + svg('share') + '<b>Teilen</b></button></div>' +
      (p.text ? '<p class="mp-text">' + esc(p.text) + (p.wiki ? ' <a href="' + esc(p.wiki) + '" target="_blank" rel="noopener">Wikipedia</a>' + (p.photo ? ' · <a href="' + esc(p.photo) + '" target="_blank" rel="noopener">Foto: Urheber und Lizenz</a>' : '') : '') + '</p>' : '') + '<ul class="mp-rows">' + rows + '</ul>' +
      (p.review ? '<blockquote class="mp-quote">„' + esc(p.review) + '“</blockquote>' : '') + (p.url && !window.JDSApp ? '<a class="ios-btn ios-btn-blue mp-wide" href="' + esc(p.url) + '">Profil und Bewertungen</a>' : ''));
    input.value = p.name; showClear();
    if (!p.biz && !p.known) { p.known = true; enrich(p); }
  }
  /* What else OpenStreetMap knows about a place. */
  function facts(t) {
    var list = [], can = [], pay = [], kitchen = (t.cuisine || '').split(';').map(function (c) { return CUISINE[c.trim()]; }).filter(Boolean).join(', ');
    function yes(key) { return t[key] === 'yes' || t[key] === 'only'; }
    if (kitchen) list.push(['store', 'Küche: ' + kitchen]);
    [['takeaway', 'Zum Mitnehmen'], ['delivery', 'Lieferung'], ['outdoor_seating', 'Plätze draußen'], ['drive_through', 'Drive-in'], ['diet:vegan', 'Vegane Gerichte'], ['diet:vegetarian', 'Vegetarische Gerichte'], ['toilets', 'Toiletten'], ['air_conditioning', 'Klimaanlage'], ['car_wash', 'Waschanlage'], ['shelter', 'Überdacht'], ['bench', 'Sitzbank']].forEach(function (f) { if (yes(f[0])) can.push(f[1]); });
    if (/^(yes|wlan)$/.test(t.internet_access || '')) can.push('WLAN'); if (t.dogs === 'yes') can.push('Hunde erlaubt');
    if (can.length) list.push(['plus', can.join(', ')]);
    [['cash', 'Bar'], ['cards', 'Karte'], ['debit_cards', 'Girocard'], ['credit_cards', 'Kreditkarte'], ['contactless', 'Kontaktlos']].forEach(function (f) { if (yes('payment:' + f[0])) pay.push(f[1]); });
    if (pay.length) list.push(['cart', 'Zahlung: ' + pay.join(', ')]);
    if (t.capacity) list.push(['car', 'Plätze: ' + t.capacity]); if (t.fee) list.push(['cart', t.fee === 'no' ? 'Kostenlos' : 'Kostenpflichtig']);
    if (/^[1-5]S?$/.test(t.stars || '')) list.push(['star', t.stars + ' Sterne']);
    if (t.operator && t.operator !== t.name) list.push(['user', 'Betreiber: ' + t.operator]);
    var mail = t.email || t['contact:email'], menu = https(t['website:menu'] || t['menu:url']);
    if (menu) list.push(['note', 'Speisekarte', menu]); if (mail && /^[^\s@]+@[^\s@]+$/.test(mail)) list.push(['mail', mail, 'mailto:' + mail]);
    return list;
  }
  /* Opening hours, phone and website from OpenStreetMap, photo and text from Wikipedia. */
  function enrich(p) {
    var id = p.id.match(/^o([NWR])(\d+)$/);
    var tags = !id || p.hours || p.phone ? Promise.resolve({}) : getJSON(OVERPASS, { method: 'POST', body: new URLSearchParams({ data: '[out:json][timeout:10];' + { N: 'node', W: 'way', R: 'relation' }[id[1]] + '(' + id[2] + ');out tags;' }) }).then(function (d) { return (d.elements[0] || {}).tags || {}; }).catch(function () { return {}; });
    tags.then(function (t) {
      p.phone = p.phone || t.phone || t['contact:phone']; p.website = p.website || t.website || t['contact:website'];
      if (t.opening_hours && !p.hours) { p.hours = hoursText(t.opening_hours); p.open = openNow(t.opening_hours, new Date()); }
      p.facts = facts(t);
      if (t.wheelchair) p.wheelchair = { yes: 'Rollstuhlgerecht', limited: 'Teilweise rollstuhlgerecht', no: 'Nicht rollstuhlgerecht' }[t.wheelchair];
      var title = /^de:/.test(t.wikipedia || '') ? t.wikipedia.slice(3) : '', base = 'https://de.wikipedia.org/w/api.php?origin=*&action=query&format=json&redirects=1&prop=extracts|pageimages|info&exintro=1&explaintext=1&exsentences=3&piprop=thumbnail|name&pithumbsize=640&inprop=url';
      if (current === p) showPlace(p, true);
      return getJSON(base + (title ? '&titles=' + encodeURIComponent(title) : '&exlimit=5&pilimit=5&generator=geosearch&ggsradius=400&ggslimit=5&ggscoord=' + p.lat.toFixed(5) + '|' + p.lng.toFixed(5))).then(function (d) {
        var pages = Object.values((d.query || {}).pages || {}), name = p.name.toLowerCase();
        /* Without a link in OpenStreetMap only an article with the same name counts. */
        var page = pages.filter(function (x) { return x.extract && (title || x.title.toLowerCase().replace(/ \(.*\)$/, '') === name); })[0];
        if (!page) return;
        p.text = page.extract; p.wiki = page.fullurl; p.image = page.thumbnail && page.thumbnail.source; p.photo = page.pageimage && 'https://de.wikipedia.org/wiki/Datei:' + encodeURIComponent(page.pageimage);
        if (current === p) showPlace(p, true);
      });
    }).catch(function () {});
  }

  function showList(title, places, note) {
    listState = { title: title, places: places, note: note, open: listState ? listState.open : !!INIT.open, rating: listState ? listState.rating : Number(INIT.rating) || 0, sort: listState ? listState.sort : INIT.sort || 'recommended' };
    current = null; if (pin) { map.removeLayer(pin); pin = null; }
    renderList(); 
  }
  function renderList(keep) {
    var s = listState, from = me || map.getCenter();
    var items = s.places.filter(function (p) { return (!s.open || p.open === true) && (!s.rating || (p.rating || 0) >= s.rating); });
    items.sort(function (a, b) {
      if (s.sort === 'rating') return (b.rating || 0) - (a.rating || 0);
      if (s.sort === 'name') return a.name.localeCompare(b.name, 'de');
      if (s.sort === 'distance') return km(from, a) - km(from, b);
      return (b.biz ? 1 : 0) - (a.biz ? 1 : 0) || (b.rating || 0) - (a.rating || 0) || km(from, a) - km(from, b);
    });
    s.shown = items;
    function opt(v, t, now) { return '<option value="' + v + '"' + (String(now) === String(v) ? ' selected' : '') + '>' + t + '</option>'; }
    open('<div class="mp-head"><h2>' + esc(s.title) + '</h2><div class="mp-filters"><label><input type="checkbox" data-f="open"' + (s.open ? ' checked' : '') + '> Jetzt geöffnet</label><select data-f="rating" aria-label="Bewertung">' + opt(0, 'Alle Sterne', s.rating) + opt(3, '3+ Sterne', s.rating) + opt(4, '4+ Sterne', s.rating) + opt(4.5, '4,5+ Sterne', s.rating) + '</select><select data-f="sort" aria-label="Sortieren">' + opt('recommended', 'Empfohlen', s.sort) + opt('distance', 'Entfernung', s.sort) + opt('rating', 'Bewertung', s.sort) + opt('name', 'Name', s.sort) + '</select></div></div>' +
      '<ul class="mp-list">' + items.map(function (p, i) {
        return '<li><button data-i="' + i + '"><span><b>' + esc(p.name) + '</b><span class="mp-line">' + stars(p) + (p.type ? '<span>' + esc(p.type) + '</span>' : '') + (p.biz ? '<span class="mp-jds">JDS</span>' : '') + '</span><small>' + esc([p.address, dist(km(from, p))].filter(Boolean).join(' · ')) + '</small>' + ((p.open === true ? '<small class="ok">Geöffnet</small>' : p.open === false ? '<small class="no">Geschlossen</small>' : '') + (p.hours ? '<small>' + esc(p.hours) + '</small>' : '')) + '</span>' + (https(p.image) ? '<img src="' + esc(p.image) + '" alt="">' : '') + '</button></li>';
      }).join('') + '</ul>' + (items.length ? '' : '<p class="mp-text">' + esc(s.note || 'Hier wurde nichts gefunden. Verschiebe die Karte oder zoome heraus.') + '</p>'));
    results.clearLayers(); if (map.hasLayer(clusters)) map.removeLayer(clusters);
    items.forEach(function (p) { L.marker([p.lat, p.lng], { icon: icon(p.biz ? 'biz' : '', p.name.charAt(0).toUpperCase()), title: p.name }).bindTooltip(p.name, { direction: 'top' }).on('click', function () { showPlace(p, true); }).addTo(results); });
    if (!keep && items.length) map.fitBounds(results.getBounds(), Object.assign({ maxZoom: 16 }, padding()));
  }
  body.addEventListener('change', function (e) {
    if (e.target.dataset.avoid) { avoid[e.target.dataset.avoid] = e.target.checked; store.set('jds-maps-avoid', avoid); calculate(); return; }
    var f = e.target.dataset.f; if (!f || !listState) return;
    listState[f] = f === 'open' ? e.target.checked : f === 'rating' ? Number(e.target.value) : e.target.value; renderList(true);
  });

  /* --- opening hours of OpenStreetMap, e.g. "Mo-Fr 08:00-18:00; Sa 09:00-14:00; PH off" --- */
  var WEEK = ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'], GERMAN = { Tu: 'Di', We: 'Mi', Th: 'Do', Su: 'So', PH: 'Feiertage', SH: 'Schulferien', off: 'geschlossen', closed: 'geschlossen', Mar: 'Mär', May: 'Mai', Oct: 'Okt', Dec: 'Dez' };
  function hoursText(t) { return t === '24/7' ? 'Rund um die Uhr geöffnet' : t.replace(/\b(Tu|We|Th|Su|PH|SH|off|closed|Mar|May|Oct|Dec)\b/g, function (w) { return GERMAN[w]; }).replace(/,(?=\S)/g, ', '); }
  /* true, false, or null when the text is too complicated to be sure. */
  function openNow(text, now) {
    if (text === '24/7') return true;
    var days = [[], [], [], [], [], [], []], today = (now.getDay() + 6) % 7, minute = now.getHours() * 60 + now.getMinutes();
    var rules = text.split(';');
    for (var i = 0; i < rules.length; i++) {
      var rule = rules[i].trim(); if (!rule || /^(PH|SH)( |$)/.test(rule)) continue;
      var m = rule.match(/^((?:(?:Mo|Tu|We|Th|Fr|Sa|Su|PH)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?,? ?)+)?((?:\d\d?:\d\d-\d\d?:\d\d,? ?)+|off|closed)$/);
      if (!m) return null;
      var list = [];
      (m[1] || 'Mo-Su').trim().split(/, ?/).forEach(function (part) {
        var ends = part.split('-'), a = WEEK.indexOf(ends[0]), b = WEEK.indexOf(ends[1] || ends[0]);
        if (a >= 0) for (var d = a; ; d = (d + 1) % 7) { list.push(d); if (d === b) break; }
      });
      var times = (m[2].match(/\d\d?:\d\d-\d\d?:\d\d/g) || []).map(function (t) { return t.split('-').map(function (x) { var p = x.split(':'); return p[0] * 60 + +p[1]; }); });
      list.forEach(function (d) { days[d] = times; });
    }
    function inside(d, at) { return days[d].some(function (t) { return at >= t[0] && at < (t[1] <= t[0] ? t[1] + 1440 : t[1]); }); }
    return inside(today, minute) || inside((today + 6) % 7, minute + 1440);
  }
  var CUISINE = { italian: 'Italienisch', german: 'Deutsch', indian: 'Indisch', chinese: 'Chinesisch', japanese: 'Japanisch', greek: 'Griechisch', turkish: 'Türkisch', french: 'Französisch', asian: 'Asiatisch', vietnamese: 'Vietnamesisch', thai: 'Thailändisch', spanish: 'Spanisch', mexican: 'Mexikanisch', american: 'Amerikanisch', international: 'International', regional: 'Regional', bavarian: 'Bayerisch', burger: 'Burger', pizza: 'Pizza', sushi: 'Sushi', kebab: 'Döner', steak_house: 'Steakhaus', korean: 'Koreanisch', seafood: 'Fisch', fish: 'Fisch', coffee_shop: 'Kaffee', ice_cream: 'Eis', lebanese: 'Libanesisch', vegan: 'Vegan', tapas: 'Tapas' };

  /* --- surroundings --- */
  var area = null;
  function nearby(cat) {
    area = cat; listState = null; current = null; $('mpArea').hidden = true;
    if (map.getZoom() < 13) map.setZoom(13, { animate: false });
    $('mpChips').querySelectorAll('button').forEach(function (b) { b.classList.toggle('on', b.textContent === cat[0]); });
    input.value = cat[0]; showClear(); open('<div class="mp-head"><h2>' + esc(cat[0]) + '</h2></div><p class="mp-text">Suche in der Umgebung …</p>');
    var b = map.getBounds(), box = [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()].map(function (n) { return n.toFixed(4); }).join(',');
    var query = '[out:json][timeout:15];(' + cat[1].map(function (t) { var kv = t.split('='); return 'nwr["' + kv[0] + '"="' + kv[1] + '"](' + box + ');'; }).join('') + ');out center tags 80;';
    var own = businesses.filter(function (p) { return b.contains([p.lat, p.lng]) && cat[2].split(' ').some(function (w) { return p.tags.indexOf(w) >= 0; }); });
    either(function (wait) { return getJSON(OVERPASS, { method: 'POST', body: new URLSearchParams({ data: query }) }, Math.max(wait, 12000)); },
      function () { return offline('nearby', { kinds: cat[1].map(function (t) { return t.split('=')[1]; }).join(','), box: box }).then(function (d) { return { own: ownPlaces(d) }; }); }).then(function (d) {
      if (area !== cat) return;
      if (d.own) { showList(cat[0], own.concat(d.own), 'In deinen Offline-Karten ist hier nichts eingetragen.'); return; }
      var names = own.map(function (p) { return p.name.toLowerCase(); });
      showList(cat[0], own.concat(d.elements.map(function (e) {
        var t = e.tags || {}, at = e.center || e, kind = t.amenity || t.shop || t.tourism || t.railway || t.highway;
        return { id: 'o' + e.type.charAt(0).toUpperCase() + e.id, name: t.name || t.operator || t.brand || TYPES[kind] || cat[0], type: (TYPES[kind] || '') + (CUISINE[(t.cuisine || '').split(';')[0]] ? ' · ' + CUISINE[t.cuisine.split(';')[0]] : ''), address: [[t['addr:street'], t['addr:housenumber']].filter(Boolean).join(' '), [t['addr:postcode'], t['addr:city']].filter(Boolean).join(' ')].filter(Boolean).join(', '), lat: at.lat, lng: at.lon, phone: t.phone || t['contact:phone'], website: t.website || t['contact:website'], hours: t.opening_hours && hoursText(t.opening_hours), open: t.opening_hours ? openNow(t.opening_hours, new Date()) : null };
      }).filter(function (p) { return p.lat && names.indexOf(p.name.toLowerCase()) < 0; })));
    }).catch(function () { if (area === cat) showList(cat[0], own, navigator.onLine ? 'Der Umgebungsdienst antwortet gerade nicht. Bitte versuche es gleich noch einmal.' : 'Ohne Internet geht das nur in heruntergeladenen Gebieten.'); });
  }
  map.on('dragend zoomend', function () { if (area && listState && Date.now() > still) $('mpArea').hidden = false; });
  $('mpArea').onclick = function () { if (area) nearby(area); };
  CATS.forEach(function (c) { var b = document.createElement('button'); b.type = 'button'; b.textContent = c[0]; b.onclick = function () { nearby(c); }; $('mpChips').appendChild(b); });

  /* --- search with suggestions --- */
  var input = $('mapsSearch'), clear = $('mpClear');
  function showClear() { clear.hidden = !input.value && panel.hidden; }
  clear.onclick = function () { area = null; close(); input.focus(); };
  function suggest(field, box, done, withMe) {
    var timer, items = [], at = -1, last = 0;
    function hide() { clearTimeout(timer); last++; box.innerHTML = ''; box.hidden = true; at = -1; }
    function draw(list) {
      items = list; at = -1; box.hidden = !list.length;
      box.innerHTML = list.map(function (p, i) { return '<button type="button" data-i="' + i + '">' + svg(p.mine ? 'locate' : p.cat ? 'search' : p.biz ? 'store' : p.star ? 'star' : 'map') + '<span><b>' + esc(p.name) + '</b><small>' + esc(p.address || p.type || '') + '</small></span></button>'; }).join('');
    }
    function base() { return (withMe ? [{ mine: true, name: 'Mein Standort' }] : []).concat(saved().slice(0, 5).map(function (p) { return Object.assign({ star: true }, p); })); }
    field.addEventListener('input', function () {
      var q = field.value.trim(), run = ++last; clearTimeout(timer); field._place = null;
      if (q.length < 2) { draw(base()); return; }
      var cat = withMe ? null : category(q), own = (cat ? [{ cat: cat, name: cat[0], address: 'In der Umgebung' }] : []).concat(local(q).slice(0, 4));
      draw(own);
      timer = setTimeout(function () { photon(q).then(function (found) { if (run === last) draw(own.concat(found).slice(0, 8)); }).catch(function () {}); }, 350);
    });
    field.addEventListener('focus', function () { if (!field.value) draw(base()); });
    field.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') hide();
      else if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && items.length) {
        e.preventDefault(); at = (at + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
        box.querySelectorAll('button').forEach(function (b, i) { b.classList.toggle('on', i === at); });
      } else if (e.key === 'Enter') { e.preventDefault(); var p = items[at]; hide(); if (p) done(p); else done(null, field.value.trim()); }
    });
    box.addEventListener('mousedown', function (e) { var b = e.target.closest('button'); if (b) { e.preventDefault(); var p = items[b.dataset.i]; hide(); field.blur(); done(p); } });
    field.addEventListener('blur', function () { setTimeout(hide, 150); });
  }
  function search(q) {
    if (!q) return;
    area = null; listState = null;
    var point = coordinates(q), cat = category(q), own = local(q);
    if (point) { whatsHere(point); return; }
    /* "von Köln nach Bonn", "Route nach Bonn" */
    var way = q.match(/^(?:route\s+)?von\s+(.+?)\s+(?:nach|bis)\s+(.+)$/i) || q.match(/^(?:route|weg|navigation)\s+(?:nach|zum|zur|zu)\s+()(.+)$/i);
    if (way) { Promise.all([way[1] ? resolve(way[1]) : null, resolve(way[2])]).then(function (ends) { if (ends[1]) { trip.stops = [ends[0], ends[1]]; route(); } }); return; }
    if (cat) { nearby(cat); return; }
    open('<p class="mp-text">Suche „' + esc(q) + '“ …</p>');
    photon(q, 12).catch(function () { return []; }).then(function (found) {
      var all = own.concat(found);
      if (all.length === 1 || (all.length && !own.length && found[0].name.toLowerCase() === q.toLowerCase() && !/^(amenity|shop|highway|railway)$/.test(found[0].key))) showPlace(all[0]);
      else showList(q, all, 'Nichts gefunden. Prüfe die Schreibweise oder füge den Ort hinzu.');
      input.value = q; showClear();
    });
  }
  suggest(input, $('mpSuggest'), function (p, q) { if (!p) search(q); else if (p.cat) nearby(p.cat); else { area = null; listState = null; showPlace(p); } });
  input.addEventListener('input', showClear);
  $('mpForm').onsubmit = function (e) { e.preventDefault(); search(input.value.trim()); };
  $('mpGo').onclick = function () { input.blur(); search(input.value.trim()); };

  function whatsHere(point) {
    reverse(point.lat, point.lng).catch(function () { return null; }).then(function (p) {
      listState = null; area = null;
      showPlace({ id: 'c' + point.lat.toFixed(5) + ',' + point.lng.toFixed(5), name: point.name || (p ? p.name : 'Markierter Ort'), type: p && !point.name ? p.type : '', address: p ? p.address : '', lat: point.lat, lng: point.lng });
    });
  }
  map.on('contextmenu', function (e) {
    if (nav) return;
    if (ruler) { endRuler(); return; }
    var box = document.createElement('div'); box.className = 'mp-menu';
    [['Route hierher', function (p) { route(null, p); }], ['Route von hier', function (p) { route(p, null); }], ['Zwischenstopp', function (p) { trip.stops.splice(trip.stops.length - 1, 0, p); route(); }], ['Was ist hier?', whatsHere], ['Entfernung messen', measure]].filter(function (item) { return item[0] !== 'Zwischenstopp' || (document.body.classList.contains('mp-routing') && trip.stops.length < 8); }).forEach(function (item) {
      var b = document.createElement('button'); b.textContent = item[0];
      b.onclick = function () { map.closePopup(); item[1]({ lat: e.latlng.lat, lng: e.latlng.lng, name: item[1] === whatsHere ? '' : e.latlng.lat.toFixed(5) + ', ' + e.latlng.lng.toFixed(5) }); }; box.appendChild(b);
    });
    L.popup({ closeButton: false }).setLatLng(e.latlng).setContent(box).openOn(map);
  });

  /* --- own position --- */
  function locate(done, quiet) {
    if (!navigator.geolocation) { if (!quiet) toast('Dein Browser kann den Standort nicht bestimmen.'); if (done) done(null); return; }
    navigator.geolocation.getCurrentPosition(function (pos) {
      me = { lat: pos.coords.latitude, lng: pos.coords.longitude, name: 'Mein Standort' };
      if (meMarker) map.removeLayer(meMarker);
      meMarker = L.layerGroup([L.circle([me.lat, me.lng], { radius: Math.min(pos.coords.accuracy, 2000), weight: 1, color: '#1f63d6', fillOpacity: .1, interactive: false }), L.circleMarker([me.lat, me.lng], { radius: 8, color: '#fff', weight: 3, fillColor: '#1f63d6', fillOpacity: 1 })]).addTo(map);
      if (done) done(me);
    }, function (e) { if (!quiet) toast(e.code === 1 ? 'Dein Standort ist nicht freigegeben. Du kannst ihn in den Einstellungen erlauben.' : 'Dein Standort wurde noch nicht gefunden. Im Freien geht es schneller.'); if (done) done(null); }, { timeout: 30000, enableHighAccuracy: true, maximumAge: 60000 });
  }
  $('mapsNear').onclick = function () { locate(function (p) { if (p) map.setView([p.lat, p.lng], 16); }); };
  function toast(text) { var t = $('mpToast'); t.textContent = text; t.hidden = false; clearTimeout(t._t); t._t = setTimeout(function () { t.hidden = true; }, 4500); }

  /* --- routes (Valhalla) --- */
  var trip = { stops: [null, null], mode: (document.cookie.match(/(?:^|; )jds-travel=(car|transit|bike|foot)/) || [])[1] || store.get('jds-maps-mode', 'car') }, routes = [], chosen = 0, routeRun = 0, avoid = store.get('jds-maps-avoid', {});
  var MODES = [['car', 'car', 'Auto', 'auto'], ['transit', 'bus', 'Bus und Bahn'], ['bike', 'bike', 'Fahrrad', 'bicycle'], ['foot', 'walk', 'Zu Fuß', 'pedestrian']];
  if (APP && !document.querySelector('[data-transit]').dataset.transit) { MODES.splice(1, 1); if (trip.mode === 'transit') trip.mode = 'car'; }
  function time(s) { var m = Math.max(1, Math.round(s / 60)), h = Math.floor(m / 60); return h ? h + ' Std. ' + (m % 60) + ' Min.' : m + ' Min.'; }
  function clock(seconds) { return new Date(Date.now() + seconds * 1000).toLocaleTimeString('de', { hour: '2-digit', minute: '2-digit' }) + ' Uhr'; }
  function route(from, to) {
    if (from) trip.stops[0] = from;
    if (to) trip.stops[trip.stops.length - 1] = to;
    listState = null; area = null; $('mpArea').hidden = true; if (pin) { map.removeLayer(pin); pin = null; }
    results.clearLayers(); document.body.classList.add('mp-routing');
    var last = trip.stops.length - 1;
    open('<div class="mp-route"><div class="mp-modes">' + MODES.map(function (m) { return '<button data-mode="' + m[0] + '" title="' + m[2] + '" aria-label="' + m[2] + '" class="' + (trip.mode === m[0] ? 'on' : '') + '">' + svg(m[1]) + '</button>'; }).join('') + '<button data-do="close" class="mp-x" aria-label="Schließen">' + svg('x') + '</button></div>' +
      '<div class="mp-stops">' + trip.stops.map(function (p, i) {
        var label = i === 0 ? 'Startpunkt wählen' : i === last ? 'Ziel wählen' : 'Zwischenstopp wählen';
        return '<div><i class="dot' + (i === last ? ' end' : '') + '"></i><input id="stop' + i + '" placeholder="' + label + '" aria-label="' + label + '" autocomplete="off" value="' + esc(p ? p.name : '') + '">' + (last > 1 ? '<button class="del" data-del="' + i + '" aria-label="Stopp entfernen">' + svg('x') + '</button>' : '') + '<div class="mp-suggest" id="stop' + i + 'S" hidden></div></div>';
      }).join('') + '<button class="swap" data-do="swap" aria-label="Reihenfolge umkehren" title="Umkehren">' + svg('swap') + '</button></div>' +
      '<div class="mp-opts">' + (last < 7 ? '<button data-do="stop">' + svg('plus') + 'Stopp hinzufügen</button>' : '') + '<span id="rAvoid"></span></div></div><div id="rOut"></div>');
    trip.stops.forEach(function (_, i) {
      var field = $('stop' + i);
      suggest(field, $('stop' + i + 'S'), function (p, q) {
        function put(place) { if (!place) return; trip.stops[i] = place; field.value = place.name; calculate(); }
        if (p && p.mine) locate(put); else if (p) put(p); else if (q) resolve(q).then(put);
      }, true);
    });
    if (!trip.stops[0] && trip.stops[last]) {
      if (me) { trip.stops[0] = me; $('stop0').value = me.name; }
      else locate(function (p) { if (p && !trip.stops[0] && $('stop0')) { trip.stops[0] = p; $('stop0').value = p.name; calculate(); } }, true);
    }
    calculate();
  }
  /* The best place for a text, or null with a message. */
  function resolve(q) {
    var c = coordinates(q); if (c) { c.name = q; return Promise.resolve(c); }
    var own = local(q); if (own.length) return Promise.resolve(own[0]);
    return photon(q, 1).then(function (f) { if (!f[0]) toast('„' + q + '“ wurde nicht gefunden.'); return f[0] || null; }, function () { toast('Die Ortssuche antwortet gerade nicht.'); return null; });
  }
  function decode(text, precision) {
    var unit = Math.pow(10, precision || 6), out = [], i = 0, lat = 0, lng = 0;
    function next() { var b, shift = 0, n = 0; do { b = text.charCodeAt(i++) - 63; n |= (b & 31) << shift; shift += 5; } while (b >= 32); return n & 1 ? ~(n >> 1) : n >> 1; }
    while (i < text.length) { lat += next(); lng += next(); out.push([lat / unit, lng / unit]); }
    return out;
  }
  function sign(m, name) { return m.sign && m.sign[name] ? m.sign[name][0].text : ''; }
  /* One line and one list of steps for all legs. */
  function readTrip(t) {
    var r = { time: t.summary.time, length: t.summary.length, line: [], steps: [], ends: [], notes: [], via: '' }, roads = {};
    t.legs.forEach(function (leg) {
      var shape = decode(leg.shape), base = r.line.length ? r.line.length - 1 : 0;
      r.line = r.line.concat(r.line.length ? shape.slice(1) : shape); r.ends.push(r.line.length - 1);
      leg.maneuvers.forEach(function (m) {
        (m.street_names || []).slice(0, 1).forEach(function (n) { roads[n] = (roads[n] || 0) + m.length; });
        r.steps.push({ type: m.type, road: (m.street_names || [])[0] || '', toward: sign(m, 'exit_toward_elements') || sign(m, 'exit_branch_elements'), exit: sign(m, 'exit_number_elements'), count: m.roundabout_exit_count, lanes: (m.lanes || []).some(function (l) { return l.active; }) ? m.lanes : null, at: base + m.begin_shape_index, end: base + m.end_shape_index, length: m.length, time: m.time });
      });
    });
    r.via = Object.keys(roads).sort(function (a, b) { return roads[b] - roads[a]; }).slice(0, 2).join(', ');
    if (t.summary.has_toll) r.notes.push('Maut'); if (t.summary.has_ferry) r.notes.push('Fähre');
    return r;
  }
  /* On the continent every roundabout is entered to the right, however the road bends before it. */
  function rightHand(p) { return p[0] > 36 && p[0] < 72 && p[1] > 1.45 && p[1] < 45; }
  /* How a roundabout is left, seen from the way in: 0 is straight on, 90 to the right. */
  function rings(r) {
    function walk(i, step) { var from = i, sum = 0; while (r.line[i + step] && sum < 30) { sum += meters(r.line[i], r.line[i + step]); i += step; } return i === from ? null : step < 0 ? bearing(r.line[i], r.line[from]) : bearing(r.line[from], r.line[i]); }
    r.steps.forEach(function (s, i) {
      if (s.type !== 26) return;
      var out = r.steps[i + 1] && r.steps[i + 1].type === 27 ? r.steps[i + 1] : null, a = walk(s.at, -1), b = walk(out ? out.at : s.out || s.end, 1);
      if (a === null || b === null) return;
      var first = r.line[s.at + 1] ? toward(0, bearing(r.line[s.at], r.line[s.at + 1]) - a, 1) : 0;
      s.ring = { turn: Math.round(toward(0, b - a, 1)), left: first < -20 && !rightHand(r.line[s.at]), count: s.count || 1 }; if (out) out.ring = s.ring;
    });
    return r;
  }
  function askRoute(stops, alternatives) {
    var mode = MODES.filter(function (m) { return m[0] === trip.mode; })[0][3], options = { use_ferry: avoid.ferry ? 0 : 0.5 };
    if (mode === 'auto') { if (avoid.highway) options.use_highways = 0; if (avoid.toll) options.use_tolls = 0; }
    var ask = { locations: stops.map(function (p) { return { lat: +p.lat.toFixed(6), lon: +p.lng.toFixed(6) }; }), costing: mode, costing_options: {}, language: 'de-DE', units: 'kilometers', turn_lanes: mode === 'auto' };
    ask.costing_options[mode] = options;
    if (alternatives && stops.length === 2) ask.alternates = 2;
    return either(function (wait) {
      return getJSON(ROUTING + '?json=' + encodeURIComponent(JSON.stringify(ask)), null, wait).then(function (d) {
        return [d.trip].concat((d.alternates || []).map(function (a) { return a.trip; })).map(readTrip).map(rings);
      });
    }, function () {
      return offline('route', { mode: trip.mode, points: stops.map(function (p) { return p.lat.toFixed(6) + ',' + p.lng.toFixed(6); }).join(';'), avoid: Object.keys(avoid).filter(function (k) { return avoid[k]; }).join(','), alternatives: alternatives && stops.length === 2 ? 1 : 0 })
        .then(function (d) { return d.routes.map(function (r) { r.offline = true; return rings(r); }); });
    });
  }
  function calculate() {
    routeLayer.clearLayers(); routes = []; var out = $('rOut'); if (!out) return;
    var list = trip.mode === 'car' ? [['highway', 'Autobahn'], ['toll', 'Maut'], ['ferry', 'Fähre']] : trip.mode === 'transit' ? [] : [['ferry', 'Fähre']];
    $('rAvoid').innerHTML = list.length ? 'Vermeiden: ' + list.map(function (a) { return '<label><input type="checkbox" data-avoid="' + a[0] + '"' + (avoid[a[0]] ? ' checked' : '') + '> ' + a[1] + '</label>'; }).join('') : '';
    var set = trip.stops.filter(Boolean), run = ++routeRun;
    if (set.length < trip.stops.length) {
      set.forEach(function (p) { L.marker([p.lat, p.lng], { icon: icon('main') }).addTo(routeLayer); });
      if (set.length) look({ lat: set[set.length - 1].lat, lng: set[set.length - 1].lng }, 14);
      out.innerHTML = '<p class="mp-text">Wähle alle Punkte der Route. Rechtsklick oder langes Drücken auf die Karte geht auch.</p>'; return;
    }
    if (trip.mode === 'transit') { transit(set, out); return; }
    out.innerHTML = '<p class="mp-text">Route wird berechnet …</p>';
    askRoute(set, true).then(function (found) { if (run !== routeRun) return; routes = found; chosen = 0; drawRoute(true); })
      .catch(function (e) { if (run === routeRun && $('rOut')) $('rOut').innerHTML = '<p class="mp-text">' + (e.message === '400' ? 'Für diese Strecke wurde keine Route gefunden.' : navigator.onLine ? 'Der Routendienst antwortet gerade nicht. Bitte versuche es gleich noch einmal.' : 'Ohne Internet gibt es Routen nur innerhalb deiner Offline-Karten. Start und Ziel müssen in heruntergeladenen Gebieten liegen.') + '</p>'; });
  }
  /* --- bus and train (any MOTIS server, address in TRANSIT_API_URL) --- */
  var TRANSIT = document.querySelector('[data-transit]').dataset.transit, when = { kind: 'now', at: '' }, rides = [], pages = {}, ride = 0;
  var VEHICLE = { TRAM: 'Tram', BUS: 'Bus', COACH: 'Fernbus', SUBWAY: 'U-Bahn', SUBURBAN: 'S-Bahn', FERRY: 'Fähre', HIGHSPEED_RAIL: 'Fernzug', LONG_DISTANCE: 'Fernzug', NIGHT_RAIL: 'Nachtzug', REGIONAL_RAIL: 'Regionalzug', REGIONAL_FAST_RAIL: 'Regionalzug', FUNICULAR: 'Standseilbahn', AERIAL_LIFT: 'Seilbahn', ODM: 'Rufbus' };
  function hhmm(iso) { return new Date(iso).toLocaleTimeString('de', { hour: '2-digit', minute: '2-digit' }); }
  function late(real, planned) { var m = planned ? Math.round((new Date(real) - new Date(planned)) / 60000) : 0; return m > 0 ? ' <em class="late">+' + m + '</em>' : ''; }
  function color(c, other) { return /^[0-9a-f]{6}$/i.test(c || '') ? '#' + c : other; }
  function lineName(l) { return l.displayName || l.routeShortName || VEHICLE[l.mode] || 'Linie'; }
  function badge(l) { return l.mode === 'WALK' ? '<span class="walk">' + svg('walk') + Math.max(1, Math.round(l.duration / 60)) + '</span>' : '<span class="line" style="background:' + color(l.routeColor, '#1f63d6') + ';color:' + color(l.routeTextColor, '#ffffff') + '">' + esc(lineName(l)) + '</span>'; }
  function transit(stops, out) {
    if (!TRANSIT) { transitLinks(stops, out); return; }
    out.innerHTML = '<div class="mp-when"><select id="tKind" aria-label="Zeitpunkt"><option value="now">Jetzt los</option><option value="dep">Abfahrt um</option><option value="arr">Ankunft bis</option></select><input type="datetime-local" id="tAt" aria-label="Datum und Uhrzeit"></div><div id="tList"></div>';
    $('tKind').value = when.kind; $('tAt').value = when.at; $('tAt').hidden = when.kind === 'now';
    $('tKind').onchange = function () {
      when.kind = this.value;
      if (when.kind !== 'now' && !when.at) { var d = new Date(); when.at = new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); }
      $('tAt').value = when.at; $('tAt').hidden = when.kind === 'now'; askRides(stops);
    };
    $('tAt').onchange = function () { if (this.value) { when.at = this.value; askRides(stops); } };
    askRides(stops);
  }
  function askRides(stops, page) {
    var run = ++routeRun, a = stops[0], b = stops[stops.length - 1], list = $('tList');
    var ask = new URLSearchParams({ fromPlace: a.lat.toFixed(6) + ',' + a.lng.toFixed(6), toPlace: b.lat.toFixed(6) + ',' + b.lng.toFixed(6), numItineraries: 5, language: 'de' });
    if (when.kind !== 'now' && when.at) ask.set('time', new Date(when.at).toISOString());
    if (when.kind === 'arr') ask.set('arriveBy', 'true');
    if (page) ask.set('pageCursor', page);
    list.innerHTML = '<p class="mp-text">Verbindungen werden gesucht …</p>'; routeLayer.clearLayers();
    getJSON(TRANSIT + '/api/v5/plan?' + ask).then(function (d) {
      if (run !== routeRun || !$('tList')) return;
      var seen = {};
      rides = (d.itineraries || []).filter(function (r) { var key = r.startTime + r.endTime + r.legs.map(function (l) { return l.displayName || l.mode; }); if (seen[key]) return false; return seen[key] = true; }).sort(function (x, y) { return new Date(x.startTime) - new Date(y.startTime); });
      pages = { back: d.previousPageCursor, on: d.nextPageCursor };
      ride = Math.max(0, rides.reduce(function (best, r, i) { return new Date(r.endTime) < new Date(rides[best].endTime) ? i : best; }, 0));
      drawRide(true);
    }).catch(function () { if (run === routeRun && $('tList')) { routeLayer.clearLayers(); transitLinks(stops, $('tList'), 'Die Fahrplanauskunft antwortet gerade nicht. Diese Seiten kennen die Verbindung auch:'); } });
  }
  function drawRide(fit) {
    routeLayer.clearLayers(); if (!$('tList')) return;
    var stops = [trip.stops[0], trip.stops[trip.stops.length - 1]], now = rides[ride];
    if (now) {
      now.legs.forEach(function (l) {
        var walk = l.mode === 'WALK', line = decode(l.legGeometry.points, l.legGeometry.precision);
        L.polyline(line, walk ? { color: '#5f6b7a', weight: 5, dashArray: '1 9' } : { color: '#fff', weight: 10 }).addTo(routeLayer);
        if (!walk) {
          L.polyline(line, { color: color(l.routeColor, '#1f63d6'), weight: 6 }).addTo(routeLayer);
          [l.from, l.to].forEach(function (p) { L.circleMarker([p.lat, p.lon], { radius: 6, color: '#333', weight: 3, fillColor: '#fff', fillOpacity: 1 }).bindTooltip(esc(p.name)).addTo(routeLayer); });
        }
      });
    }
    L.circleMarker([stops[0].lat, stops[0].lng], { radius: 7, color: '#333', weight: 3, fillColor: '#fff', fillOpacity: 1 }).addTo(routeLayer);
    L.marker([stops[1].lat, stops[1].lng], { icon: icon('main') }).addTo(routeLayer);
    if (fit) map.fitBounds(routeLayer.getBounds(), padding());
    var more = '<div class="mp-more"><button class="mp-pill" data-t="back"' + (pages.back ? '' : ' disabled') + '>Früher</button><button class="mp-pill" data-t="on"' + (pages.on ? '' : ' disabled') + '>Später</button></div>';
    $('tList').innerHTML = (trip.stops.length > 2 ? '<p class="mp-text">Bei Bus und Bahn gelten nur Start und Ziel, Zwischenstopps werden ausgelassen.</p>' : '') + (rides.length ? '' : '<p class="mp-text">Für diese Zeit gibt es keine Verbindung.</p>') + rides.map(function (r, i) {
      var first = r.legs.filter(function (l) { return l.mode !== 'WALK'; })[0], off = r.legs.some(function (l) { return l.cancelled; });
      return '<div class="mp-ride' + (i === ride ? ' on' : '') + '"><button class="mp-option' + (i === ride ? ' on' : '') + '" data-t="' + i + '"><b>' + hhmm(r.startTime) + ' – ' + hhmm(r.endTime) + '</b><span>' + time(r.duration) + '</span><div class="mp-lines">' + r.legs.filter(function (l) { return l.mode !== 'WALK' || l.duration >= 60; }).map(badge).join('<i>›</i>') + '</div><small>' +
        (off ? '<em class="late">Fällt aus</em> · ' : '') + (first ? 'ab ' + esc(first.from.name) + ' ' + hhmm(first.startTime) + late(first.startTime, first.scheduledStartTime) + ' · ' : '') + (r.transfers ? r.transfers + (r.transfers === 1 ? ' Umstieg' : ' Umstiege') : first ? 'ohne Umstieg' : 'nur zu Fuß') + '</small></button>' + (i === ride ? legs(r) : '') + '</div>';
    }).join('') + more + '<p class="mp-text"><small>Fahrpläne: <a href="https://transitous.org/sources/" target="_blank" rel="noopener">Transitous und die Verkehrsunternehmen</a>. Angaben ohne Gewähr.</small></p>';
  }
  function legs(r) {
    return '<ol class="mp-legs">' + r.legs.map(function (l, i) {
      function stop(p) { return esc(p.name === 'START' ? trip.stops[0].name : p.name === 'END' ? trip.stops[trip.stops.length - 1].name : p.name); }
      if (l.mode === 'WALK') return l.duration < 60 && i && i < r.legs.length - 1 ? '' : '<li class="foot"><time>' + hhmm(l.startTime) + '</time><div>' + (i ? '' : '<b>' + stop(l.from) + '</b>') + '<small>' + svg('walk') + Math.max(1, Math.round(l.duration / 60)) + ' Min. zu Fuß' + (l.distance ? ', ' + dist(l.distance / 1000) : '') + '</small></div></li>';
      function track(p) { return p.track ? ' <u>' + (/^(TRAM|BUS|COACH)$/.test(l.mode) ? 'Steig ' : 'Gleis ') + esc(p.track) + '</u>' : ''; }
      var between = l.intermediateStops || [];
      return '<li style="--line:' + color(l.routeColor, '#1f63d6') + '"><time>' + hhmm(l.startTime) + late(l.startTime, l.scheduledStartTime) + '</time><div><b>' + stop(l.from) + '</b>' + track(l.from) + '<p>' + badge(l) + ' ' + esc(VEHICLE[l.mode] || '') + (l.headsign ? ' Richtung ' + esc(l.headsign) : '') + (l.cancelled ? ' <em class="late">Fällt aus</em>' : '') + '</p>' +
        (between.length ? '<details><summary>' + (between.length === 1 ? '1 Halt dazwischen' : between.length + ' Halte dazwischen') + ', ' + time(l.duration) + '</summary>' + between.map(function (p) { return '<span>' + hhmm(p.arrival || p.departure) + ' ' + esc(p.name) + '</span>'; }).join('') + '</details>' : '<small>Nächster Halt, ' + time(l.duration) + '</small>') + '</div></li><li class="off"><time>' + hhmm(l.endTime) + late(l.endTime, l.scheduledEndTime) + '</time><div><b>' + stop(l.to) + '</b>' + track(l.to) + '</div></li>';
    }).join('') + '<li class="end"><time>' + hhmm(r.endTime) + '</time><div><b>' + esc(trip.stops[trip.stops.length - 1].name) + '</b></div></li></ol>';
  }
  /* Without a timetable server the connection opens at a provider. */
  function transitLinks(stops, out, note) {
    var a = stops[0], b = stops[stops.length - 1];
    function at(p) { return p.lat.toFixed(6) + ',' + p.lng.toFixed(6); }
    stops.forEach(function (p) { L.marker([p.lat, p.lng], { icon: icon('main') }).addTo(routeLayer); });
    L.polyline(stops.map(function (p) { return [p.lat, p.lng]; }), { color: '#7d8794', weight: 3, dashArray: '4 10' }).addTo(routeLayer);
    map.fitBounds(routeLayer.getBounds(), Object.assign({ maxZoom: 15 }, padding()));
    var google = 'https://www.google.com/maps/dir/?api=1&travelmode=transit&origin=' + at(a) + '&destination=' + at(b);
    function name(p) { return (p.biz || !p.address ? p.address || p.name : p.name + ', ' + p.address); }
    var bahn = 'https://www.bahn.de/buchung/fahrplan/suche#sts=true&so=' + encodeURIComponent(name(a)) + '&zo=' + encodeURIComponent(name(b));
    out.innerHTML = '<p class="mp-text">' + (note || 'Die Fahrplanauskunft ist hier noch nicht eingerichtet. Diese Seiten kennen die Verbindung:') + '</p><a class="ios-btn ios-btn-blue mp-wide" target="_blank" rel="noopener noreferrer" href="' + esc(google) + '">Verbindung in Google Maps</a><a class="ios-btn mp-wide" target="_blank" rel="noopener noreferrer" href="' + esc(bahn) + '">Verbindung bei bahn.de</a>';
  }
  function drawn(paths, className) { return '<svg class="' + className + '" viewBox="0 0 24 24">' + paths + '</svg>'; }
  /* The way through a roundabout: against the clock, with the exit where it really is. */
  function ringArrow(g) {
    var turn = g.left ? -g.turn : g.turn, side = g.left ? -1 : 1;
    if (turn > 150 && g.count > 1) turn -= 360;
    turn = Math.max(-145, Math.min(145, turn));
    function at(deg, r) { var a = deg * Math.PI / 180; return (12 + side * r * Math.sin(a)).toFixed(2) + ' ' + (11.5 - r * Math.cos(a)).toFixed(2); }
    function wing(way) { var a = turn * Math.PI / 180, x = 10.5 * Math.sin(a), y = -10.5 * Math.cos(a), b = a + Math.PI + way * .75; return (12 + side * (x + 3.6 * Math.sin(b))).toFixed(2) + ' ' + (11.5 + y - 3.6 * Math.cos(b)).toFixed(2); }
    return drawn('<circle cx="12" cy="11.5" r="4.8" opacity=".35"/><path d="M12 23v-6.700A4.800 4.800 0 ' + (180 - turn > 180 ? 1 : 0) + ' ' + (g.left ? 1 : 0) + ' ' + at(turn, 4.8) + 'L' + at(turn, 10.5) + 'M' + wing(1) + 'L' + at(turn, 10.5) + 'L' + wing(-1) + '"/>', 'turn');
  }
  /* One arrow for each lane. The bits are those of Valhalla; the lanes to use are bright, the others pale. */
  var LANES = [[256, 'M15 21V10a4 4 0 00-8 0v7M4 14l3 3 3-3'], [4, 'M14 21V8l-8 8M6 10v6h6'], [8, 'M14 21v-8a3 3 0 00-3-3H5M8 7l-3 3 3 3'], [16, 'M13 21v-6L7 8M7 13V8h5'], [2, 'M12 21V4M8.500 7.500L12 4l3.500 3.500'], [32, 'M11 21v-6l6-7M12 8h5v5'], [64, 'M10 21v-8a3 3 0 013-3h6M16 7l3 3-3 3'], [128, 'M10 21V8l8 8M18 10v6h-6'], [512, 'M14 21v-6L8 8M8 13V8h5'], [1024, 'M10 21v-6l6-7M11 8h5v5']];
  function laneRow(lanes) {
    return lanes.map(function (l) {
      var all = l.directions & 2046 || 2, use = l.active || 0;
      return '<i' + (use ? ' class="on"' : '') + '>' + drawn(LANES.filter(function (p) { return (all | use) & p[0]; }).sort(function (a, b) { return (use & a[0] ? 1 : 0) - (use & b[0] ? 1 : 0); }).map(function (p) { return '<path d="' + p[1] + '"' + (use & p[0] ? ' class="use"' : '') + '/>'; }).join(''), 'lane') + '</i>';
    }).join('');
  }
  function laneText(lanes) {
    var use = lanes.map(function (l, i) { return l.active ? i + 1 : 0; }).filter(Boolean);
    return lanes.length + (lanes.length === 1 ? ' Spur' : ' Spuren') + ', nimm von links gezählt Spur ' + use.join(' oder ');
  }
  function arrow(s) {
    if (s.ring || s.type === 26) return ringArrow(s.ring || { turn: { 1: 90, 2: 0 }[s.count || 1] === undefined ? -90 : { 1: 90, 2: 0 }[s.count || 1], count: s.count || 1 });
    var type = s.type;
    var right = { 9: 1, 10: 2, 11: 3, 12: 4, 18: 1, 20: 1, 23: 1, 37: 1 }[type], left = { 16: 1, 15: 2, 14: 3, 13: 4, 19: 1, 21: 1, 24: 1, 38: 1 }[type];
    var path = type >= 4 && type <= 6 ? 'M6 21V4h12l-3 4.500 3 4.500H6' : type === 28 ? 'M4 14h16l-2.500 5h-11zM8 14V8h8v6M12 8V4' :
      ['M12 21V4M6 10l6-6 6 6', 'M7 21v-6l9-9M9 5h8v8', 'M6 21v-8a3 3 0 013-3h11M15 5l5 5-5 5', 'M6 21V6l11 11M17 9v8H9', 'M17 21V9a5 5 0 00-10 0v9M3 14l4 4 4-4'][right || left || 0];
    return '<svg class="turn" viewBox="0 0 24 24"' + (left ? ' style="scale:-1 1"' : '') + '><path d="' + path + '"/></svg>';
  }
  /* Seconds including the known delays. */
  function lasts(r) { return r.time + (r.delay || 0) * 60; }
  function drawRoute(fit) {
    routeLayer.clearLayers();
    routes.map(function (r, i) { return i; }).sort(function (a, b) { return (a === chosen) - (b === chosen); }).forEach(function (i) {
      var on = i === chosen;
      L.polyline(routes[i].line, { color: on ? '#1f63d6' : '#7d8794', weight: on ? 9 : 7, opacity: on ? 1 : .5, interactive: false }).addTo(routeLayer);
      var line = L.polyline(routes[i].line, { color: on ? '#4c8dff' : '#aeb6c1', weight: on ? 5 : 4, dashArray: trip.mode === 'foot' ? '1 9' : null }).on('click', function (e) { L.DomEvent.stop(e); chosen = i; routes.picked = true; drawRoute(); }).addTo(routeLayer);
      if (routes.length > 1) line.bindTooltip(time(lasts(routes[i])), { permanent: true, direction: 'center', className: 'mp-time' + (on ? ' on' : '') });
    });
    var last = trip.stops.length - 1;
    trip.stops.forEach(function (p, i) {
      if (i === last) L.marker([p.lat, p.lng], { icon: icon('main') }).addTo(routeLayer);
      else L.circleMarker([p.lat, p.lng], { radius: 7, color: '#333', weight: 3, fillColor: '#fff', fillOpacity: 1 }).bindTooltip(p.name).addTo(routeLayer);
    });
    if (fit) map.fitBounds(L.featureGroup(routes.map(function (r) { return L.polyline(r.line); })).getBounds(), padding());
    if (!$('rOut')) return;
    $('rOut').innerHTML = routes.map(function (r, i) {
      return '<button class="mp-option' + (i === chosen ? ' on' : '') + '" data-r="' + i + '"><b' + (r.delay ? ' class="slow"' : '') + '>' + time(lasts(r)) + '</b><span>' + dist(r.length) + '</span><small>' + esc([r.via && 'über ' + r.via, 'Ankunft ' + clock(lasts(r))].concat(r.notes).filter(Boolean).join(' · ')) + '</small>' + (r.delay ? '<em>davon ' + r.delay + ' Min. durch Verkehr</em>' : '') + '</button>';
    }).join('') + hazardList(routes[chosen]) + '<div class="mp-go"><button class="ios-btn ios-btn-blue" data-do="nav">' + svg('route') + 'Navigation starten</button><button class="ios-btn" data-do="shareroute">' + svg('share') + 'Teilen</button></div><div class="mp-voices" id="rVoice" role="radiogroup" aria-label="Stimme der Ansagen"></div>' +
      '<ol class="mp-steps">' + routes[chosen].steps.map(function (s, i) { return '<li><button data-s="' + i + '"><i>' + arrow(s) + '</i><span>' + esc(shown(s).what) + (shown(s).where ? '<small>' + esc(shown(s).where) + '</small>' : '') + '</span>' + (s.length ? '<small>' + dist(s.length) + '</small>' : '') + '</button></li>'; }).join('') + '</ol><p class="mp-text"><small>Verkehrsmeldungen: Autobahn GmbH (nur Autobahnen) und Nutzer von JDS Maps, ohne Gewähr. Tempolimits aus OpenStreetMap, sie können fehlen oder veraltet sein. Achte auf die Schilder vor Ort. Routen: Valhalla/FOSSGIS mit Daten von OpenStreetMap.</small></p>';
    drawVoice(); autoVoice();
    if (!nav && !routes[0].asked) { var set = routes; set[0].asked = true; checkRoutes(set).then(function () {
      if (routes !== set || nav || !$('rOut') || !set[0].hazards) return;
      /* The quickest route with the traffic, unless one was picked by hand. */
      if (!set.picked) chosen = set.reduce(function (best, r, i) { return lasts(r) < lasts(set[best]) ? i : best; }, 0);
      drawRoute();
    }); }
  }

  /* --- directions in the words a passenger would use --- */
  var TURNS = { 9: 'leicht rechts', 10: 'rechts', 11: 'scharf rechts', 14: 'scharf links', 15: 'links', 16: 'leicht links' }, NTH = ['', 'erste', 'zweite', 'dritte', 'vierte', 'fünfte', 'sechste', 'siebte', 'achte'];
  function side(type) { return [18, 20, 23, 37].indexOf(type) >= 0 ? 'rechts' : [19, 21, 24, 38].indexOf(type) >= 0 ? 'links' : ''; }
  /* "in die Dachauer Straße", "auf die B 2", "in den Neuen Weg" */
  function into(name) {
    if (!name) return '';
    if (/^[ABLKS] ?\d/.test(name)) return ' auf die ' + name;
    if (/(straße|str\.|allee|gasse|chaussee|brücke|promenade|twiete)$/i.test(name) || /^(Straße|Allee) /.test(name)) return ' in die ' + name;
    if (/(platz|weg|ring|damm|steig|pfad|markt|graben|wall|stieg)$/i.test(name) && !/^(Am|An|Im|In|Auf|Unter|Hinter|Vor|Zum|Zur) /.test(name)) return ' in den ' + name.replace(/^(Neu|Alt|Groß|Klein|Lang|Hoh|Ober|Unter|Breit|Grün)er /, '$1en ');
    return '';
  }
  function heading(s) { return s.toward ? ' Richtung ' + s.toward : ''; }
  /* Short text for the screen: what to do, and where. */
  function shown(s) {
    var t = s.type, where = s.toward ? 'Richtung ' + s.toward : s.road, what = 'Weiter geradeaus';
    if (t <= 3) what = 'Losfahren'; else if (t <= 6) { what = t === 5 ? 'Ziel auf der rechten Seite' : t === 6 ? 'Ziel auf der linken Seite' : 'Ziel erreicht'; where = ''; }
    else if (TURNS[t]) what = TURNS[t][0].toUpperCase() + TURNS[t].slice(1) + ' abbiegen';
    else if (t === 12 || t === 13) what = 'Wenden';
    else if (t === 18 || t === 19) what = 'Auffahrt ' + side(t); else if (t === 20 || t === 21) what = 'Ausfahrt ' + (s.exit ? s.exit + ' ' : '') + side(t);
    else if (t === 23 || t === 24) what = side(t) === 'rechts' ? 'Rechts halten' : 'Links halten';
    else if (t === 25 || t === 37 || t === 38) what = 'Einfädeln';
    else if (t === 26) what = 'Kreisverkehr, ' + (s.count || 1) + '. Ausfahrt'; else if (t === 27) what = 'Kreisverkehr verlassen';
    else if (t === 28) what = 'Auf die Fähre'; else if (t === 29) what = 'Fähre verlassen';
    if (t <= 3 && trip.mode === 'foot') what = 'Losgehen';
    return { what: what, where: where || '' };
  }
  /* Short, always the same words: "In 500 Metern rechts abbiegen in die Dachauer Straße." and "Biege jetzt rechts ab." */
  function ahead(s, brief) {
    var t = s.type, dir = side(t), where = brief ? '' : into(s.road), to = brief ? '' : heading(s);
    if (TURNS[t]) return TURNS[t] + ' abbiegen' + where;
    if (t === 12 || t === 13) return 'wenden';
    if (t === 18 || t === 19) return dir + ' auffahren' + (to || where);
    if (t === 20 || t === 21) return 'die Ausfahrt ' + dir + ' nehmen' + to;
    if (t === 23 || t === 24) return dir + ' halten' + to;
    if (t === 25 || t === 37 || t === 38) return 'einfädeln';
    if (t === 26) return 'im Kreisverkehr die ' + (NTH[s.count || 1] || s.count + '.') + ' Ausfahrt nehmen';
    if (t === 28) return 'auf die Fähre fahren';
    return t >= 4 && t <= 6 ? 'erreichst du dein Ziel' : '';
  }
  function now(s) {
    var t = s.type, dir = side(t);
    if (TURNS[t]) return 'Biege jetzt ' + TURNS[t] + ' ab';
    if (t === 12 || t === 13) return 'Jetzt wenden';
    if (t === 18 || t === 19) return 'Fahre jetzt ' + dir + ' auf';
    if (t === 20 || t === 21) return 'Nimm jetzt die Ausfahrt ' + dir;
    if (t === 23 || t === 24) return 'Halte dich jetzt ' + dir;
    if (t === 25 || t === 37 || t === 38) return 'Jetzt einfädeln';
    if (t === 26) return 'Nimm im Kreisverkehr die ' + (NTH[s.count || 1] || s.count + '.') + ' Ausfahrt';
    if (t === 27) return 'Verlasse jetzt den Kreisverkehr';
    if (t === 28) return 'Fahre jetzt auf die Fähre';
    return 'Weiter geradeaus';
  }
  function far(m) { return m < 1000 ? m + ' Metern' : m === 1000 ? 'einem Kilometer' : m / 1000 + ' Kilometern'; }
  function sentence(s, m, brief) { var text = ahead(s, brief); return text && 'In ' + far(m) + ' ' + text + '.'; }
  function order(s, then) {
    if (s.type >= 4 && s.type <= 6) return s.type === 5 ? 'Dein Ziel ist auf der rechten Seite.' : s.type === 6 ? 'Dein Ziel ist auf der linken Seite.' : 'Du bist gleich am Ziel.';
    var next = then && s.length < .15 && s.type !== 26 && TURNS[then.type];
    return now(s) + (next ? ', danach gleich ' + next : '') + '.';
  }
  function onward(s) {
    if (s.length < 1) return '';
    var way = s.length < 10 ? String(Math.round(s.length * 2) / 2).replace('.', ',') : String(Math.round(s.length));
    return 'Der Straße ' + (way === '1' ? 'einen Kilometer' : way + ' Kilometer') + ' folgen.';
  }

  /* --- voice: the natural one or the one of the device. Only the chosen one speaks, the other never steps in. --- */
  var pick = store.get('jds-maps-voice', '');
  /* Before anything was chosen: the natural one as soon as it is loaded, but the same one for a whole drive. */
  function natural() { return pick ? pick === 'natural' : nav ? nav.natural : voice.on; }
  var voice = { on: false, busy: false, clips: {}, waiting: {}, count: 0 }, mute = store.get('jds-maps-mute', false), sound = null, playing = null, turnOf = 0;
  var SAMPLE = 'In 500 Metern rechts abbiegen in die Dachauer Straße.', LOST = 'Die Route wird neu berechnet.', THERE = 'Du hast dein Ziel erreicht.';
  function canStore() { return !!(window.Worker && navigator.storage && navigator.storage.getDirectory); }
  function hasVoice() {
    if (!canStore()) return Promise.resolve(false);
    return navigator.storage.getDirectory().then(function (d) { return d.getDirectoryHandle('piper'); }).then(async function (d) { for await (var name of d.keys()) if (/thorsten-medium\.onnx$/.test(name)) return true; return false; }).catch(function () { return false; });
  }
  voice.known = hasVoice().then(function (there) { voice.on = there; drawVoice(); });
  function clip(text) {
    if (!voice.clips[text]) voice.clips[text] = new Promise(function (done, fail) {
      if (!voice.worker) {
        voice.worker = new Worker(new URL(document.querySelector('[data-voice]').dataset.voice, location.href).href.replace(/^https?:\/\/[^/]+/, location.origin));
        voice.worker.onmessage = function (e) {
          var d = e.data, w = voice.waiting[d.id];
          if (d.progress !== undefined) { voice.progress = d.progress; if (voice.busy) drawVoice(); return; }
          delete voice.waiting[d.id]; if (w) { if (d.error) w[1](Error(d.error)); else w[0](d.audio); }
        };
        voice.worker.onerror = function () { Object.values(voice.waiting).forEach(function (w) { w[1](Error('worker')); }); voice.waiting = {}; };
      }
      var id = ++voice.count; voice.waiting[id] = [done, fail]; voice.worker.postMessage({ id: id, text: text });
    }).then(function (data) { return audio().decodeAudioData(data); });
    voice.clips[text].catch(function () { delete voice.clips[text]; });
    var kept = Object.keys(voice.clips); if (kept.length > 40) delete voice.clips[kept[0]];
    return voice.clips[text];
  }
  /* Must be called once from a click, browsers block sound otherwise. */
  function audio() { sound = sound || new (window.AudioContext || window.webkitAudioContext)(); if (sound.state === 'suspended') sound.resume(); return sound; }
  function hush() { turnOf++; if (APP) APP.hush(); if (playing) { try { playing.stop(); } catch (e) {} playing = null; } if (window.speechSynthesis) speechSynthesis.cancel(); }
  function prepareSpeech(texts) { if (voice.on && natural() && !mute) texts.filter(Boolean).forEach(clip); }
  /* wanted: asked again just before it is heard, whether the sentence is still true. */
  function speak(text, patience, wanted) {
    if (mute || !text) return;
    hush(); var turn = turnOf; if (nav) nav.said = Date.now();
    if (!natural()) { speakSystem(text); return; }
    /* A direction that comes too late is useless, so it is left out. */
    var late = setTimeout(function () { if (turn === turnOf) turnOf++; }, Math.max(6000, patience || 0));
    clip(text).then(function (buffer) {
      clearTimeout(late); if (turn !== turnOf || (wanted && !wanted())) return;
      playing = audio().createBufferSource(); playing.buffer = buffer; playing.connect(sound.destination);
      if (APP && APP.duck) { APP.duck(true); playing.onended = function () { if (turn === turnOf) APP.duck(false); }; }
      playing.start();
    }, function () { clearTimeout(late); });
  }
  function speakSystem(text) {
    if (APP) { APP.speak(text); return; }
    if (!window.speechSynthesis) return;
    function rank(v) { return (/natural|neural|premium|enhanced|erweitert/i.test(v.name) ? 8 : 0) + (/google|siri/i.test(v.name) ? 4 : 0) + (/katja|anna|petra|markus/i.test(v.name) ? 2 : 0) + (/de.DE/i.test(v.lang) ? 1 : 0); }
    var best = speechSynthesis.getVoices().filter(function (v) { return /^de/i.test(v.lang); }).sort(function (a, b) { return rank(b) - rank(a); })[0];
    var u = new SpeechSynthesisUtterance(text); u.lang = 'de-DE'; if (best) u.voice = best; speechSynthesis.speak(u);
  }
  function drawVoice() {
    var state = voice.on ? 'Klingt wie ein Mensch' : voice.busy ? (voice.progress < 1 ? 'Wird geladen … ' + Math.round((voice.progress || 0) * 100) + ' %' : 'Wird vorbereitet …') : voice.failed ? 'Laden hat nicht geklappt' : 'Einmalig 63 MB laden';
    ['rVoice', 'sVoice'].forEach(function (id) {
      var box = $(id); if (!box) return;
      box.innerHTML = [['natural', 'Natürliche Stimme', state], ['device', 'Stimme des Geräts', 'Sofort bereit']].map(function (v) {
        var on = (v[0] === 'natural') === natural();
        return '<button type="button" role="radio" aria-checked="' + on + '" data-pick="' + v[0] + '"><b>' + v[1] + '</b><small>' + v[2] + '</small></button>';
      }).join('');
      box.onclick = function (e) { var b = e.target.closest('[data-pick]'); if (b) choose(b.dataset.pick); };
    });
  }
  function metered() { var c = navigator.connection; return !!c && (c.saveData || c.type === 'cellular'); }
  function hello(r) { return 'Die Route startet. Fahrzeit etwa ' + time(lasts(r)).replace('Std.', lasts(r) < 7200 ? 'Stunde' : 'Stunden').replace('Min.', 'Minuten').replace(/^1 S/, 'eine S') + '.'; }
  /* The natural voice is the standard: it loads by itself with the first route, but not at the cost of mobile data. */
  function autoVoice() {
    voice.known.then(function () {
      if (voice.on) {
        /* What comes right after the start has no time to be prepared later. */
        var first = !nav && routes[chosen], steps = first && first.steps;
        if (first) prepareSpeech([hello(first)].concat([1, 2, 3].map(function (i) { return steps[i] && order(steps[i], steps[i + 1]); }), LOST, THERE));
        return;
      }
      if (pick === 'device' || mute || voice.busy || voice.failed || !navigator.onLine || metered() || !routes.length || !canStore()) return;
      fetchVoice().catch(function () {});
    });
  }
  function fetchVoice() {
    voice.busy = true; voice.failed = false; voice.progress = 0; drawVoice();
    /* Without room on the device the voice would be loaded again for every sentence. */
    return clip(SAMPLE).then(hasVoice).then(function (there) { if (!there) throw Error('not stored'); voice.busy = false; voice.on = true; drawVoice(); if (nav) prepareSpeech([nav.near]); else autoVoice(); })
      .catch(function () { voice.busy = false; voice.failed = true; drawVoice(); throw Error('voice'); });
  }
  /* Choosing a voice plays it. */
  function choose(name) {
    pick = name; store.set('jds-maps-voice', name); hush(); audio(); drawVoice();
    function sample() { if (pick !== name) return; var before = mute; mute = false; speak(SAMPLE, 15000); mute = before; }
    if (name === 'device' || voice.on) { sample(); return; }
    if (!canStore()) { voice.failed = true; drawVoice(); toast('Dieser Browser kann die natürliche Stimme nicht speichern.'); return; }
    if (!voice.busy) fetchVoice().then(sample, function () { toast('Die natürliche Stimme konnte nicht geladen werden.'); });
  }
  if (navigator.connection && navigator.connection.addEventListener) navigator.connection.addEventListener('change', function () { drawVoice(); autoVoice(); });

  /* --- disturbances: official messages of the Autobahn GmbH and reports of the users --- */
  var REPORTS = document.querySelector('[data-reports]').dataset.reports, AUTOBAHN = 'https://verkehr.autobahn.de/o/autobahn/';
  var KINDS = { jam: ['Stau', 'jam', '#d93025'], accident: ['Unfall', 'crash', '#d93025'], closure: ['Sperrung', 'block', '#b3261e'], roadwork: ['Baustelle', 'cone', '#e37400'], hazard: ['Gefahrenstelle', 'warn', '#e37400'], weather: ['Glätte oder Nebel', 'snow', '#1f63d6'] };
  var hazardLayer = L.layerGroup().addTo(map), roadsKnown = {}, mine = {}, reports = [], hazardRun = 0;
  function kindOf(w) {
    var text = (w.description || []).join(' ');
    if (/unfall/i.test(text)) return 'accident';
    if (/^CLOSURE/.test(w.display_type)) return 'closure';
    if (/ROADWORKS/.test(w.display_type)) return 'roadwork';
    if (/glätte|glatt|nebel|schnee|aquaplaning/i.test(text)) return 'weather';
    return w.abnormalTrafficType || /stau|stockend/i.test(text) ? 'jam' : 'hazard';
  }
  function official(w) {
    var g = w.geometry || {}, line = (g.type === 'LineString' ? g.coordinates : g.type === 'MultiLineString' ? [].concat.apply([], g.coordinates) : []).map(function (c) { return [c[1], c[0]]; });
    var text = (w.description || []).join('\n').split('Ereignismeldung:'), notes = (text[1] || '').split('\n').map(function (t) { return t.replace(/^\s*-\s*/, '').trim(); }).filter(Boolean);
    return { id: w.identifier, official: true, kind: kindOf(w), lat: +w.coordinate.lat, lng: +w.coordinate.long, line: line, delay: +w.delayTimeValue || 0, title: String(w.title || '').replace(/\s*\|\s*/, ', '), way: String(w.subtitle || '').replace('->', '→').trim(), notes: notes,
      /* Ramps and works that leave the road open do not concern everybody who drives past. */
      minor: /ENTRY_EXIT/.test(w.display_type) || (/^CLOSURE/.test(w.display_type) && String(w.isBlocked) !== 'true') };
  }
  /* Messages of one motorway, asked again after three minutes. */
  function roadMessages(road, service) {
    var key = road + service, known = roadsKnown[key];
    if (known && Date.now() - known.at < 180000) return known.list;
    var list = getJSON(AUTOBAHN + road + '/services/' + service).then(function (d) { return (d[service] || []).filter(function (w) { return String(w.future) !== 'true' && w.coordinate; }).map(official); }).catch(function () { delete roadsKnown[key]; return []; });
    roadsKnown[key] = { at: Date.now(), list: list }; return list;
  }
  function motorways(names) { var seen = {}; names.forEach(function (n) { (String(n).match(/\bA ?\d{1,3}\b/g) || []).forEach(function (r) { seen[r.replace(' ', '')] = 1; }); }); return Object.keys(seen); }
  function messages(roads, services) {
    return Promise.all([].concat.apply([], roads.map(function (r) { return services.map(function (s) { return roadMessages(r, s); }); }))).then(function (lists) {
      var seen = {}; return [].concat.apply([], lists).filter(function (h) { return !seen[h.id] && (seen[h.id] = true); });
    });
  }
  function reported(b) {
    return getJSON(REPORTS + '?box=' + [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()].map(function (v) { return Math.max(-180, Math.min(180, v)).toFixed(4); }).join(',')).then(function (d) { return d.reports.map(function (r) { r.delay = 0; return r; }); }).catch(function () { return []; });
  }
  function ago(iso) { var m = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000)); return m < 1 ? 'gerade eben' : m < 60 ? 'vor ' + m + ' Min.' : m < 1440 ? 'vor ' + Math.round(m / 60) + ' Std.' : 'vor ' + Math.round(m / 1440) + (m < 2160 ? ' Tag' : ' Tagen'); }
  function hazardIcon(h) { return L.divIcon({ className: 'mp-haz', html: '<i style="background:' + KINDS[h.kind][2] + '">' + svg(KINDS[h.kind][1]) + '</i>', iconSize: [30, 30] }); }
  function hazardText(h) {
    return '<div class="mp-hazard"><b>' + KINDS[h.kind][0] + '</b>' + (h.delay ? '<em>+' + h.delay + ' Min.</em>' : '') + (h.title ? '<span>' + esc(h.title) + (h.way ? '<br>' + esc(h.way) : '') + '</span>' : '') + (h.notes && h.notes.length ? '<small>' + h.notes.map(esc).join('<br>') + '</small>' : '') +
      (h.official ? '<small>Quelle: Die Autobahn GmbH des Bundes</small>' : '<small>Gemeldet ' + ago(h.at) + (h.confirmations > 1 ? ', ' + h.confirmations + '-mal bestätigt' : '') + '</small><div><button data-vote="1" data-id="' + h.id + '">Noch da</button><button data-vote="0" data-id="' + h.id + '">Nicht mehr da</button></div>') + '</div>';
  }
  function drawHazards(list) {
    hazardLayer.clearLayers();
    list.forEach(function (h) {
      if (h.line && h.line.length > 1 && !h.minor && (h.kind === 'jam' || h.kind === 'accident')) L.polyline(h.line, { color: '#d93025', weight: 5, opacity: .85, interactive: false }).addTo(hazardLayer);
      L.marker([h.lat, h.lng], { icon: hazardIcon(h), title: KINDS[h.kind][0], zIndexOffset: 500 }).bindPopup(function () { return hazardText(h); }, { closeButton: false, maxWidth: 270 }).addTo(hazardLayer);
    });
  }
  function visibleMotorways() {
    var gl = LAYERS.map.getMaplibreMap && LAYERS.map.getMaplibreMap(), names = routes.length ? routes[chosen].steps.map(function (s) { return s.road; }) : [];
    try { if (layer === LAYERS.map && gl && gl.isStyleLoaded()) gl.queryRenderedFeatures({ layers: ['road-number'] }).forEach(function (f) { names.push(f.properties.ref); }); } catch (e) { /* the style is being replaced */ }
    return motorways(names).slice(0, 12);
  }
  var hazardTimer = null;
  function showHazards(wait) {
    clearTimeout(hazardTimer);
    hazardTimer = setTimeout(function () {
      var zoom = map.getZoom(), run = ++hazardRun, view = map.getBounds().pad(.2);
      if (zoom < 8) { hazardLayer.clearLayers(); return; }
      Promise.all([reported(view), messages(visibleMotorways(), zoom < 13 ? ['warning'] : ['warning', 'closure', 'roadworks'])]).then(function (found) {
        if (run !== hazardRun) return;
        reports = found[0];
        var popup = document.querySelector('.mp-hazard'); if (popup) return;  /* somebody is reading */
        drawHazards(found[1].filter(function (h) { return view.contains([h.lat, h.lng]); }).slice(0, 150).concat(reports));
      });
    }, wait || 700);
  }
  map.on('moveend', function () { if (!nav) showHazards(); });
  setInterval(function () { if (document.visibilityState === 'visible') { if (nav) checkRoutes([nav.route]).then(drawDrive); else showHazards(); } }, 120000);

  /* Where a point lies on a route: metres from its start, distance to it and direction of travel there. */
  function locateOn(r, p) {
    var line = r.line, k = Math.cos(p[0] * Math.PI / 180) * 111320, best = { away: 1e9 };
    if (!r.sums) { r.sums = [0]; for (var n = 1; n < line.length; n++) r.sums.push(r.sums[n - 1] + meters(line[n - 1], line[n])); }
    for (var i = 0; i < line.length - 1; i++) {
      var ax = (line[i][1] - p[1]) * k, ay = (line[i][0] - p[0]) * 111320;
      if (Math.abs(ax) > 5000 || Math.abs(ay) > 5000) continue;
      var dx = (line[i + 1][1] - line[i][1]) * k, dy = (line[i + 1][0] - line[i][0]) * 111320, t = Math.max(0, Math.min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy || 1))), away = Math.hypot(ax + dx * t, ay + dy * t);
      if (away < best.away) best = { away: away, done: r.sums[i] + (r.sums[i + 1] - r.sums[i]) * t, heading: (Math.atan2(dx, dy) * 180 / Math.PI + 360) % 360 };
    }
    return best;
  }
  /* The disturbance with its place on the route, or null when it is elsewhere or in the other direction. */
  function onRoute(r, h) {
    if (gone[h.id]) return null;
    if (h.minor) return null;
    if (h.line && h.line.length > 1) {
      var hits = [0, .2, .4, .6, .8, 1].map(function (t) { return locateOn(r, h.line[Math.round(t * (h.line.length - 1))]); }).filter(function (s) { return s.away < 45; });
      if (hits.length < 2 || hits[hits.length - 1].done <= hits[0].done) return null;
      return Object.assign({}, h, { done: hits[0].done, until: hits[hits.length - 1].done });
    }
    var s = locateOn(r, [h.lat, h.lng]);
    if (s.away > 45 || (h.heading != null && Math.abs((h.heading - s.heading + 540) % 360 - 180) > 90)) return null;
    return Object.assign({}, h, { done: s.done, until: s.done });
  }
  function checkRoutes(list) {
    var car = trip.mode === 'car', roads = car ? motorways([].concat.apply([], list.map(function (r) { return r.steps.map(function (s) { return s.road; }); }))) : [];
    var box = L.latLngBounds([].concat.apply([], list.map(function (r) { return r.line; }))).pad(.02);
    return Promise.all([reported(box), messages(roads, ['warning', 'closure', 'roadworks'])]).then(function (found) {
      var all = found[1].concat(found[0]);
      list.forEach(function (r) {
        r.hazards = all.map(function (h) { return onRoute(r, h); }).filter(Boolean).sort(function (a, b) { return a.done - b.done; });
        r.delay = r.hazards.reduce(function (sum, h) { return sum + h.delay; }, 0);
      });
    });
  }
  function hazardList(r) {
    if (!r.hazards) return '';
    var list = r.hazards.filter(function (h) { return h.kind !== 'roadwork'; }), works = r.hazards.length - list.length;
    if (!r.hazards.length) return trip.mode === 'car' ? '<p class="mp-clear">' + svg('car') + (r.offline || !navigator.onLine ? 'Ohne Internet berechnet, Verkehrsmeldungen fehlen' : 'Keine Störungen auf dieser Strecke gemeldet') + '</p>' : '';
    return '<div class="mp-hazards">' + list.map(function (h) { return '<button data-haz="' + h.lat + ',' + h.lng + '"><i style="background:' + KINDS[h.kind][2] + '">' + svg(KINDS[h.kind][1]) + '</i><span><b>' + KINDS[h.kind][0] + ' nach ' + dist(h.done / 1000) + '</b><small>' + esc(h.title || 'Gemeldet ' + ago(h.at)) + '</small></span>' + (h.delay ? '<em>+' + h.delay + ' Min.</em>' : '') + '</button>'; }).join('') +
      (works ? '<p class="mp-clear">' + svg('cone') + (works === 1 ? 'Eine Baustelle' : works + ' Baustellen') + ' auf der Strecke</p>' : '') + '</div>';
  }

  /* --- reporting --- */
  var sheet = $('mpSheet'), picking = '';
  function openSheet() {
    picking = '';
    sheet.innerHTML = '<div class="mp-card"><h2>Was ist passiert?</h2><div class="mp-kinds">' + Object.keys(KINDS).map(function (k) { return '<button data-kind="' + k + '"><i style="background:' + KINDS[k][2] + '">' + svg(KINDS[k][1]) + '</i>' + KINDS[k][0] + '</button>'; }).join('') + '</div>' +
      (nav ? '<p>Wird an deinem aktuellen Standort gemeldet. Bitte nur melden, wenn du nicht selbst fährst.</p>' : '<p>Andere sehen nur Art, Ort und Zeit der Meldung.</p>') + '<button class="mp-cancel" data-cancel>Abbrechen</button></div>';
    sheet.hidden = false;
  }
  function closeSheet() { sheet.hidden = true; }
  $('navVoice').onclick = function () {
    picking = ''; sheet.innerHTML = '<div class="mp-card"><h2>Stimme der Ansagen</h2><div class="mp-voices" id="sVoice" role="radiogroup" aria-label="Stimme der Ansagen"></div><button class="mp-cancel" data-cancel>Fertig</button></div>';
    sheet.setAttribute('aria-label', 'Stimme der Ansagen'); sheet.hidden = false; drawVoice();
  };
  $('mpReport').onclick = $('navReport').onclick = function () { sheet.setAttribute('aria-label', 'Störung melden'); openSheet(); };
  sheet.onclick = function (e) {
    var b = e.target.closest('button');
    if (e.target === sheet || (b && b.dataset.cancel !== undefined)) { closeSheet(); return; }
    if (!b) return;
    if (b.dataset.kind) {
      if (nav) { closeSheet(); if (nav.last) sendReport(b.dataset.kind, nav.last.at, nav.heading); else toast('Dein Standort ist noch nicht bekannt.'); return; }
      picking = b.dataset.kind;
      sheet.innerHTML = '<div class="mp-card"><h2>' + KINDS[picking][0] + ': Wo?</h2><button class="ios-btn ios-btn-blue" data-place="me">' + svg('locate') + 'An meinem Standort</button><button class="ios-btn" data-place="map">' + svg('map') + 'Auf der Karte antippen</button><button class="mp-cancel" data-cancel>Abbrechen</button></div>';
    } else if (b.dataset.place === 'me') { var kind = picking; picking = ''; closeSheet(); locate(function (p) { if (p) sendReport(kind, [p.lat, p.lng]); }); }
    else if (b.dataset.place === 'map') { closeSheet(); toast('Tippe auf die Stelle: ' + KINDS[picking][0]); }
  };
  function post(url, data) {
    var form = new FormData(); Object.keys(data).forEach(function (k) { if (data[k] != null) form.append(k, data[k]); });
    return fetch(url, { method: 'POST', body: form, headers: { 'X-CSRFToken': JDS.csrf() } }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw Error(d.error || ''); return d; }); });
  }
  function sendReport(kind, at, heading) {
    post(REPORTS, { kind: kind, lat: at[0].toFixed(5), lng: at[1].toFixed(5), heading: heading == null ? null : Math.round((heading + 360) % 360) }).then(function (d) {
      mine[d.report.id] = Date.now() + 300000; if (nav) checkRoutes([nav.route]).then(drawDrive); toast('Danke! ' + KINDS[kind][0] + ' ist gemeldet.'); map.closePopup(); showHazards(1);
      if (!nav && routes.length) checkRoutes(routes).then(function () { if (!nav && routes.length) drawRoute(); });
    }).catch(function (e) { toast(e.message || 'Die Meldung konnte nicht gesendet werden.'); });
  }
  function sendVote(id, there) {
    mine[id] = Date.now() + 3600000;
    post(REPORTS + id + '/', { there: there ? 1 : 0 }).then(function () { toast('Danke für die Rückmeldung!'); showHazards(1); }, function () { toast('Diese Meldung gibt es nicht mehr.'); showHazards(1); });
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-vote]'); if (!b) return;
    var id = b.dataset.id, there = b.dataset.vote === '1';
    map.closePopup(); $('navAsk').hidden = true;
    if (!there) {
      gone[id] = true;
      [nav && nav.route].concat(routes).forEach(function (r) { if (r && r.hazards) r.hazards = r.hazards.filter(function (h) { return String(h.id) !== id; }); });
      if (nav) drawDrive();
    }
    /* Official messages belong to the Autobahn GmbH: "no" hides them on this device only. */
    if (b.dataset.official) toast(there ? 'Danke für die Rückmeldung!' : 'Danke! Die Meldung wird dir nicht mehr angezeigt.'); else sendVote(id, there);
  });

  /* During the drive: warn in time, and ask afterwards whether it is still there. */
  function aheadText(h) { return KINDS[h.kind][0] + (h.delay ? ', etwa ' + (h.delay === 1 ? 'eine Minute' : h.delay + ' Minuten') + ' länger' : ''); }
  function guideHazards(turn) {
    var list = nav.route.hazards || [], lead = nav.speed > 22 ? 2000 : nav.speed > 12 ? 1000 : 500, next = null;
    list.forEach(function (h) {
      var d = h.done - nav.done;
      if (h.until + 60 > nav.done && d < lead * 1.5 && !next && (h.kind !== 'roadwork' || d < 1000)) next = h;
      var past = nav.done - h.until;
      if ((!h.official || h.kind !== 'roadwork') && past > -40 && past < 800 && $('navAsk').hidden && !(mine[h.id] > Date.now())) { mine[h.id] = Date.now() + 1800000; ask(h, turn); }
    });
    var chip = $('navAhead'), d = next ? next.done - nav.done : 0;
    chip.hidden = !next;
    if (!next) return;
    chip.style.setProperty('--haz', KINDS[next.kind][2]);
    chip.innerHTML = svg(KINDS[next.kind][1]) + '<b>' + KINDS[next.kind][0] + '</b> ' + (d > 30 ? 'in ' + dist(d / 1000) : 'hier') + (next.delay ? ' · +' + next.delay + ' Min.' : '');
    var text = 'Achtung, in ' + far(lead) + ' ' + aheadText(next) + '.';
    if (nav.warned[next.id]) return;
    prepareSpeech([text]);
    /* Turns come first: no warning while one is being announced or about to be. */
    if (d > lead || Date.now() - nav.said < 7000 || turn < Math.max(150, nav.speed * 12)) return;
    nav.warned[next.id] = true;
    if (d > 100) speak(d > lead * .8 ? text : 'Achtung, in ' + far(Math.max(100, Math.round(d / 100) * 100)) + ' ' + aheadText(next) + '.', 6000);
  }
  var STILL = { jam: 'Ist der Stau noch da?', accident: 'Ist der Unfall noch da?', closure: 'Ist hier noch gesperrt?', roadwork: 'Ist die Baustelle noch da?', hazard: 'Ist die Gefahrenstelle noch da?', weather: 'Ist es hier noch glatt oder neblig?' }, gone = {};
  function ask(h, turn) {
    var box = $('navAsk'), data = '" data-id="' + esc(h.id) + (h.official ? '" data-official="1' : '') + '">'; box.hidden = false;
    box.innerHTML = '<b>' + STILL[h.kind] + '</b><button data-vote="1' + data + 'Ja</button><button data-vote="0' + data + 'Nein</button>';
    clearTimeout(ask.timer); ask.timer = setTimeout(function () { box.hidden = true; }, 20000);
    if (Date.now() - nav.said > 5000 && turn > Math.max(150, nav.speed * 12)) speak(STILL[h.kind], 5000, function () { return !box.hidden; });
  }

  /* --- navigation: follows the position, speaks and finds a new route when leaving it --- */
  var nav = null;
  function meters(a, b) { return map.distance(a, b); }
  function prepare(r) {
    var sum = [0];
    for (var i = 1; i < r.line.length; i++) sum.push(sum[i - 1] + meters(r.line[i - 1], r.line[i]));
    nav.route = r; nav.sum = sum; nav.done = 0; nav.seg = 0; nav.step = -1; nav.off = 0;
    nav.limits = []; nav.limitsTo = 0; nav.asking = null;
  }
  /* Nearest point of the route: first close to the last position, so that crossings do not confuse it. */
  function snap(at) {
    var line = nav.route.line, best = null, scale = Math.cos(at[0] * Math.PI / 180);
    function scan(from, to) {
      for (var i = Math.max(0, from); i < Math.min(line.length - 1, to); i++) {
        var a = line[i], b = line[i + 1], dx = (b[1] - a[1]) * scale, dy = b[0] - a[0], px = (at[1] - a[1]) * scale, py = at[0] - a[0];
        var t = Math.max(0, Math.min(1, (px * dx + py * dy) / (dx * dx + dy * dy || 1))), p = [a[0] + dy * t, a[1] + (b[1] - a[1]) * t], d = meters(at, p);
        if (!best || d < best.away) best = { away: d, seg: i, point: p, done: nav.sum[i] + (nav.sum[i + 1] - nav.sum[i]) * t };
      }
    }
    scan(nav.seg - 5, nav.seg + 120);
    if (!best || best.away > 40) scan(0, line.length);
    return best;
  }
  /* --- the map while driving: turns with the direction of travel, the position stays at the bottom in the middle --- */
  function bearing(a, b) { return Math.atan2((b[1] - a[1]) * Math.cos(a[0] * Math.PI / 180), b[0] - a[0]) * 180 / Math.PI; }
  /* Turns an angle a part of the way to another one, on the shorter side. */
  function toward(from, to, part) { return from + ((to - from + 540) % 360 + 360) % 360 * part - 180 * part; }
  function segment(done) { var lo = 0, hi = nav.sum.length - 2; while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (nav.sum[mid] <= done) lo = mid; else hi = mid - 1; } return lo; }
  function pointAt(done) {
    var i = segment(done), a = nav.route.line[i], b = nav.route.line[i + 1] || a, t = Math.max(0, Math.min(1, (done - nav.sum[i]) / (nav.sum[i + 1] - nav.sum[i] || 1)));
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
  }
  function driveData() {
    function part(kind, line) { return { type: 'Feature', properties: { kind: kind }, geometry: { type: 'LineString', coordinates: line.map(function (p) { return [p[1], p[0]]; }) } }; }
    return { type: 'FeatureCollection', features: [part('route', nav.route.line)].concat((nav.route.hazards || []).filter(function (h) { return h.until > h.done && h.kind !== 'roadwork'; }).map(function (h) {
      return part('jam', [pointAt(h.done)].concat(nav.route.line.slice(segment(h.done) + 1, segment(h.until) + 1), [pointAt(h.until)]));
    })) };
  }
  /* White arrows on the route, only for real turns, not for keeping left or right: the next one, and the one after it when it follows at once. */
  function turnData() {
    var steps = nav.route.steps, total = nav.sum[nav.sum.length - 1], list = [], before = 0;
    for (var i = Math.max(1, nav.step); i < steps.length && list.length < 4; i++) {
      var s = steps[i], from = nav.sum[s.at];
      if (list.length && from - before > 120) break;
      if (s.type < 9 || [17, 22, 23, 24, 25, 27, 28, 29, 37, 38].indexOf(s.type) >= 0) { if (s.type !== 27) before = from; continue; }
      var out = s.type === 26 && steps[i + 1] && steps[i + 1].type === 27 ? steps[i + 1] : null, to = nav.sum[out ? out.at : s.type === 26 ? s.out || s.end : s.at];
      var wide = s.type >= 18 && s.type !== 26 ? 2.5 : 1, next = steps[i + (out ? 2 : 1)], gap = next ? nav.sum[next.at] - to : total - to;
      var a = Math.max(before, from - 24 * wide), b = Math.min(total, to + Math.min(30 * wide, Math.max(8, gap * .6)));
      var line = [pointAt(a)].concat(nav.route.line.slice(segment(a) + 1, segment(b) + 1), [pointAt(b)]).map(function (p) { return [p[1], p[0]]; });
      list.push({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: line } },
        { type: 'Feature', properties: { turn: bearing(pointAt(Math.max(a, b - 6)), pointAt(b)) }, geometry: { type: 'Point', coordinates: line[line.length - 1] } });
      before = b;
    }
    return { type: 'FeatureCollection', features: list };
  }
  function drawTurns() { var source = nav && nav.ready && nav.view.getSource('turns'); if (source) source.setData(turnData()); }
  function arrowHead() {
    var c = document.createElement('canvas'), x = c.getContext('2d'); c.width = c.height = 64;
    x.beginPath(); x.moveTo(32, 6); x.lineTo(58, 50); x.lineTo(32, 40); x.lineTo(6, 50); x.closePath();
    x.lineJoin = 'round'; x.lineWidth = 9; x.strokeStyle = '#123f94'; x.stroke(); x.fillStyle = '#fff'; x.fill();
    return x.getImageData(0, 0, 64, 64);
  }
  function driveStyle() {
    var style, name = store.get('jds-maps-layer', 'map'), o = LAYERS[name] && LAYERS[name].options;
    if (name === 'map' || !o) style = window.JDSMapStyle(isDark());
    else style = { version: 8, sources: { picture: { type: 'raster', tiles: [LAYERS[name]._url.replace('{s}', 'a')], tileSize: 256, maxzoom: o.maxNativeZoom, attribution: o.attribution } }, layers: [{ id: 'picture', type: 'raster', source: 'picture' }] };
    function line(id, kind, color, thin, thick) { return { id: id, type: 'line', source: 'drive', filter: ['==', ['get', 'kind'], kind], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': color, 'line-width': ['interpolate', ['linear'], ['zoom'], 11, thin, 18, thick] } }; }
    function stroke(id, color, thin, thick) { return { id: id, type: 'line', source: 'turns', minzoom: 13, filter: ['==', ['geometry-type'], 'LineString'], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': color, 'line-width': ['interpolate', ['linear'], ['zoom'], 14, thin, 18, thick] } }; }
    style.sources.turns = { type: 'geojson', data: turnData() };
    style.sources.drive = { type: 'geojson', data: driveData() };
    /* Below the names, so that they stay readable. */
    var first = style.layers.findIndex(function (l) { return l.type === 'symbol'; });
    style.layers.splice(first < 0 ? style.layers.length : first, 0, line('drive-edge', 'route', '#1f63d6', 7, 20), line('drive-line', 'route', '#4c8dff', 4, 14), line('drive-jam', 'jam', '#d93025', 4, 14),
      stroke('turn-edge', '#123f94', 5, 13), { id: 'turn-head', type: 'symbol', source: 'turns', minzoom: 13, filter: ['==', ['geometry-type'], 'Point'], layout: { 'icon-image': 'jds-head', 'icon-size': ['interpolate', ['linear'], ['zoom'], 14, .24, 18, .56], 'icon-rotate': ['get', 'turn'], 'icon-rotation-alignment': 'map', 'icon-pitch-alignment': 'map', 'icon-allow-overlap': true, 'icon-ignore-placement': true } }, stroke('turn-line', '#fff', 3, 8));
    return style;
  }
  function openDrive() {
    if (!LAYERS.map.getMaplibreMap) return;  /* without WebGL the usual map stays, it cannot turn */
    var box = document.createElement('div'), start = nav.route.line[0]; box.className = 'mp-map mp-drive'; $('mm').after(box);
    try {
      nav.view = new maplibregl.Map({ container: box, style: driveStyle(), center: [start[1], start[0]], zoom: 16.5, bearing: bearing(start, pointAt(30)), pitch: tilt(), padding: room(box), attributionControl: { compact: true }, fadeDuration: 150 });
    } catch (e) { box.remove(); nav.view = null; return; }
    var mine = nav;
    nav.box = box; nav.pins = [];
    var arrow = document.createElement('div'); arrow.className = 'mp-me'; arrow.innerHTML = '<b></b>';
    nav.arrow = new maplibregl.Marker({ element: arrow, rotationAlignment: 'map', pitchAlignment: 'map', subpixelPositioning: true });
    nav.view.on('styleimagemissing', function (e) { if (e.id === 'jds-head' && !mine.view.hasImage(e.id)) mine.view.addImage(e.id, arrowHead(), { pixelRatio: 1 }); });
    nav.view.on('load', function () { if (nav === mine) { nav.ready = true; drawDrive(); } });
    /* The sources stay behind the (i) after a few seconds. */
    setTimeout(function () { var note = box.querySelector('.maplibregl-compact-show'); if (note) { note.classList.remove('maplibregl-compact-show'); note.removeAttribute('open'); } }, 6000);
    /* A finger on the map: it stops following only when it is really moved. */
    box.addEventListener('pointerdown', function () { mine.hold = true; });
    ['pointerup', 'pointercancel'].forEach(function (name) { box.addEventListener(name, function () { mine.hold = false; }); });
    nav.view.on('movestart', function (e) { if (e.originalEvent) free(); });
    box.addEventListener('wheel', free, { passive: true });
    nav.theme = new MutationObserver(function () { mine.view.setStyle(driveStyle()); });
    nav.theme.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    document.body.classList.add('mp-turning');
  }
  function closeDrive() {
    cancelAnimationFrame(nav.raf); document.body.classList.remove('mp-turning');
    if (nav.marker) map.removeLayer(nav.marker);
    if (nav.view) { nav.theme.disconnect(); nav.view.remove(); nav.box.remove(); }
  }
  /* Route, traffic and pins again, after a new route or new messages. */
  function drawDrive() {
    if (!nav || !nav.ready) return;
    var source = nav.view.getSource('drive'); if (source) source.setData(driveData());
    drawTurns();
    nav.pins.forEach(function (m) { m.remove(); }); nav.pins = [];
    function put(p, shape, anchor) { var el = document.createElement('div'); el.className = shape.options.className; el.innerHTML = shape.options.html; el.style.width = shape.options.iconSize[0] + 'px'; el.style.height = shape.options.iconSize[1] + 'px'; nav.pins.push(new maplibregl.Marker({ element: el, anchor: anchor }).setLngLat([p.lng, p.lat]).addTo(nav.view)); }
    nav.rest.forEach(function (p) { put(p, icon('main'), 'bottom'); });
    (nav.route.hazards || []).forEach(function (h) { put(h, hazardIcon(h), 'center'); });
  }
  function free() { if (!nav || !nav.follow) return; nav.follow = false; $('navCenter').hidden = false; }
  function tilt() { return trip.mode === 'foot' ? 0 : 40; }
  /* Room above the position: it sits at about two thirds of the height, there is more to see ahead. */
  function room(box) { return { top: Math.round(box.clientHeight * .4), bottom: 0, left: 0, right: 0 }; }
  function closeness() {
    if (trip.mode !== 'car') return trip.mode === 'foot' ? 18 : 17.4;
    return 17.7 - Math.max(0, Math.min(2.6, (nav.speed * 3.6 - 25) / 40));
  }
  /* A new position arrives about once a second. In between the arrow drives on, and differences fade away instead of jumping. */
  function aim(on, s, at, heading) {
    var goal = { on: on, route: nav.route, t: performance.now(), v: nav.speed < .6 ? 0 : nav.speed, done: s.done, at: at, heading: heading, lead: 0, gap: [0, 0] }, was = nav.goal, base = on ? s.point : at;
    if (was && on && was.on && was.route === nav.route && Math.abs(nav.shown - s.done) < 200) goal.lead = nav.shown - s.done;
    else { nav.shown = null; if (was && meters(nav.spot, base) < 200) goal.gap = [nav.spot[0] - base[0], nav.spot[1] - base[1]]; }
    nav.goal = goal;
  }
  function frame(t) {
    if (!nav) return;
    nav.raf = requestAnimationFrame(frame);
    var g = nav.goal, step = Math.min(.1, (t - (nav.tick || t)) / 1000); nav.tick = t;
    if (!g || g.route !== nav.route) return;
    var age = Math.max(0, performance.now() - g.t) / 1000, run = g.v * Math.min(age, 2.5), fade = Math.exp(-age / .7), p, head = g.heading;
    if (g.on) {
      var done = Math.max(0, Math.min(nav.sum[nav.sum.length - 1], g.done + run + g.lead * fade));
      if (nav.shown !== null && done < nav.shown) done = Math.max(done, nav.shown - 2 * step);  /* hardly ever backwards */
      nav.shown = done; p = pointAt(done);
      /* Looks a little back and ahead, so that a corner becomes a curve. */
      var a = pointAt(Math.max(0, done - 5)), b = pointAt(done + 10); if (meters(a, b) > 1) head = bearing(a, b);
    } else {
      var rad = head * Math.PI / 180; p = [g.at[0] + Math.cos(rad) * run / 111320, g.at[1] + Math.sin(rad) * run / 111320 / Math.cos(g.at[0] * Math.PI / 180)];
    }
    p = nav.spot = [p[0] + g.gap[0] * fade, p[1] + g.gap[1] * fade];
    /* The arrow turns at once, the map follows calmly: in a bend first the arrow moves, then the map comes along. */
    nav.head = nav.head === undefined ? head : toward(nav.head, head, 1 - Math.exp(-step / .18));
    nav.turn = nav.turn === undefined ? head : toward(nav.turn, nav.head, 1 - Math.exp(-step / .9));
    nav.zoom = nav.zoom === undefined ? closeness() : nav.zoom + (closeness() - nav.zoom) * (1 - Math.exp(-step / 1.6));
    var now = [p[0].toFixed(7), p[1].toFixed(7), nav.head.toFixed(1), nav.turn.toFixed(1), nav.zoom.toFixed(3), nav.follow, nav.hold].join();
    if (now === nav.drawn) return;
    nav.drawn = now;
    if (nav.view) {
      nav.arrow.setLngLat([p[1], p[0]]).setRotation(nav.head); if (!nav.placed) { nav.placed = true; nav.arrow.addTo(nav.view); }
      if (nav.follow && !nav.hold) nav.view.jumpTo({ center: [p[1], p[0]], bearing: nav.turn, zoom: nav.zoom, pitch: tilt(), padding: room(nav.box) });
      return;
    }
    if (!nav.marker) nav.marker = L.marker(p, { icon: L.divIcon({ className: 'mp-me', html: '<b></b>', iconSize: [34, 34] }), zIndexOffset: 2000 }).addTo(map);
    nav.marker.setLatLng(p); nav.marker.getElement().firstChild.style.rotate = nav.head.toFixed(1) + 'deg';
    if (nav.follow && t - (nav.panned || 0) > 1000) {
      nav.panned = t; still = Date.now() + 1200; var z = Math.round(nav.zoom);
      map.setView(map.unproject(map.project(p, z).subtract([0, map.getSize().y * .2]), z), z, { pan: { duration: 1, easeLinearity: 1 } });
    }
  }

  /* --- speed limits along the route (OpenStreetMap, from Valhalla), always for the next 25 km --- */
  function askLimits() {
    var total = nav.sum[nav.sum.length - 1], r = nav.route, mine = nav;
    if (trip.mode !== 'car' || !navigator.onLine || nav.asking || nav.limitsTo > total - 50 || nav.limitsTo - nav.done > 5000 || Date.now() < (nav.limitsWait || 0)) return;
    var from = segment(nav.done), to = from + 1; while (to < r.line.length - 1 && nav.sum[to] - nav.sum[from] < 25000 && to - from < 4000) to++;
    var start = nav.sum[from], end = nav.sum[to]; nav.asking = r;
    getJSON(ROUTING.replace(/route$/, 'trace_attributes'), { method: 'POST', body: JSON.stringify({ shape: r.line.slice(from, to + 1).map(function (p) { return { lat: +p[0].toFixed(6), lon: +p[1].toFixed(6) }; }), costing: 'auto', shape_match: 'walk_or_snap', filters: { action: 'include', attributes: ['edge.speed_limit', 'edge.begin_shape_index', 'edge.end_shape_index', 'shape'] } }) }).then(function (d) {
      if (nav !== mine || nav.route !== r) return;
      var line = decode(d.shape), sum = [start], list = [];
      for (var i = 1; i < line.length; i++) sum.push(sum[i - 1] + meters(line[i - 1], line[i]));
      d.edges.forEach(function (e) {
        var a = sum[e.begin_shape_index], b = sum[e.end_shape_index], max = e.speed_limit || 0, last = list[list.length - 1];
        /* Short pieces at crossings often have no entry: there the limit before goes on. */
        if (last && (last.max === max || (!max && b - a < 60))) last.to = b; else list.push({ from: a, to: b, max: max });
      });
      nav.limits = list; nav.limitsTo = end; nav.asking = null; drawSpeed(true);
    }).catch(function () { if (nav === mine && nav.route === r) { nav.asking = null; nav.limitsWait = Date.now() + 20000; } });
  }
  function drawSpeed(on) {
    var kmh = Math.round(nav.speed * 3.6), here = on && nav.limits.filter(function (l) { return nav.done >= l.from && nav.done < l.to; })[0], max = here ? here.max : 0, sign = $('navLimit');
    $('navSpeed').hidden = trip.mode === 'foot'; $('navSpeed').firstChild.textContent = kmh; $('navSpeed').classList.toggle('fast', max > 0 && kmh > max + 3);
    sign.hidden = !max; if (!max) return;
    var open = max === 'unlimited'; sign.classList.toggle('open', open); sign.textContent = open ? '' : max;
    sign.setAttribute('aria-label', open ? 'Kein Tempolimit' : 'Erlaubt sind ' + max + ' Kilometer pro Stunde');
  }

  function startNav() {
    if (!navigator.geolocation) { toast('Dein Browser kann den Standort nicht bestimmen.'); return; }
    if (!routes[chosen]) return;
    nav = { follow: true, rest: trip.stops.slice(1), speed: 0, started: false, warned: {}, said: 0, natural: voice.on, shown: null };
    prepare(routes[chosen]); checkRoutes([nav.route]).then(drawDrive);
    $('navCenter').hidden = true; openDrive(); nav.raf = requestAnimationFrame(frame); askLimits();
    if (pick === 'natural' && !voice.on && !voice.busy) toast('Die natürliche Stimme ist noch nicht geladen. Tippe unten auf die Stimme, um sie zu laden.');
    document.body.classList.add('mp-nav'); $('mpNav').hidden = false; $('mpBar').hidden = false;
    $('navArrow').innerHTML = svg('locate'); $('navText').textContent = 'Einen Moment noch'; $('navDist').textContent = 'Standort wird gesucht'; $('navThen').textContent = ''; $('navLeft').textContent = time(lasts(nav.route)); $('navInfo').textContent = dist(nav.route.length);
    if (APP) APP.navigation(true);
    drawMute(); audio(); speak(hello(nav.route), 9000); autoVoice(); keepAwake();
    nav.watch = navigator.geolocation.watchPosition(moveTo, function (e) { if (nav && !nav.started) { stopNav(); toast(e.code === 1 ? 'Dein Standort ist nicht freigegeben. Du kannst ihn in den Einstellungen erlauben.' : 'Dein Standort wurde nicht gefunden.'); } }, { enableHighAccuracy: true, maximumAge: 1000, timeout: 60000 });
  }
  function stopNav(arrived) {
    if (!nav) return;
    if (APP) APP.navigation(false);
    navigator.geolocation.clearWatch(nav.watch); if (nav.lock) nav.lock.release().catch(function () {});
    closeDrive();
    var changed = nav.changed; nav = null; document.body.classList.remove('mp-nav'); $('mpNav').hidden = $('mpBar').hidden = $('navLanes').hidden = $('navAhead').hidden = $('navAsk').hidden = $('navSpeed').hidden = $('navLimit').hidden = $('navCenter').hidden = true; closeSheet();
    if (!arrived) hush();
    if (changed) route(); else if (routes[chosen]) drawRoute(true);
  }
  function keepAwake() {
    if (navigator.wakeLock && nav && document.visibilityState === 'visible') navigator.wakeLock.request('screen').then(function (l) { if (nav) nav.lock = l; else l.release(); }).catch(function () {});
  }
  document.addEventListener('visibilitychange', keepAwake);
  function moveTo(pos) {
    if (!nav) return;
    var c = pos.coords, at = [c.latitude, c.longitude], now = Date.now();
    if (c.accuracy > 150) return;
    me = { lat: at[0], lng: at[1], name: 'Mein Standort' };
    if (!nav.started) {
      nav.started = true;
      /* The route was planned from somewhere else: begin here. */
      if (snap(at).away > 80) { reroute('Route ab deinem Standort wird berechnet'); }
    }
    var s = snap(at), on = s.away < Math.max(45, c.accuracy + 20);
    nav.speed = c.speed != null && c.speed >= 0 ? c.speed : nav.last ? nav.speed * .5 + .5 * meters(nav.last.at, at) / Math.max(1, (now - nav.last.t) / 1000) : 0;
    var before = nav.last ? nav.last.at : at; nav.last = { at: at, t: now };
    var line = nav.route.line, n = s.seg + 1;
    /* The arrow looks 15 m ahead, so that short pieces at corners do not turn it. */
    while (n < line.length - 1 && nav.sum[n] < s.done + 15) n++;
    var a = s.point, b = line[n] || a;
    var heading = on ? Math.atan2((b[1] - a[1]) * Math.cos(a[0] * Math.PI / 180), b[0] - a[0]) * 180 / Math.PI : c.heading != null && !isNaN(c.heading) ? c.heading : meters(before, at) > 4 ? bearing(before, at) : nav.head || 0;
    aim(on, s, at, heading);
    if (!on) drawSpeed(false);
    if (!on) { if (++nav.off >= 3) reroute('Neue Route wird berechnet'); return; }
    nav.off = 0; nav.seg = s.seg; nav.done = s.done; nav.heading = heading;
    askLimits(); guide();
  }
  function guide() {
    var r = nav.route, total = nav.sum[nav.sum.length - 1], steps = r.steps, i = 0;
    while (i < steps.length - 1 && nav.sum[steps[i].at] <= nav.done + 5) i++;
    var next = steps[i], away = Math.max(0, nav.sum[next.at] - nav.done), prev = steps[i - 1] || next;
    /* Stops on the way that have been reached are left out of a new route. */
    r.ends.slice(0, -1).forEach(function (end, n) { if (nav.sum[end] <= nav.done + 20) nav.passed = Math.max(nav.passed || 0, n + 1); });
    var left = steps.slice(i).reduce(function (sum, s) { return sum + s.time; }, 0) + prev.time * Math.min(1, away / Math.max(1, nav.sum[next.at] - nav.sum[prev.at]));
    left += (r.hazards || []).reduce(function (sum, h) { return sum + h.delay * 60 * Math.max(0, Math.min(1, (h.until - nav.done) / Math.max(1, h.until - h.done))); }, 0);
    var see = shown(next), after = steps[i + 1];
    $('navArrow').innerHTML = arrow(next); $('navDist').textContent = dist(away / 1000); $('navText').textContent = see.where || see.what;
    $('navWhat').textContent = see.where ? see.what : '';
    var then = after && after.type === 27 && next.ring ? steps[i + 2] : after, gap = then === after ? next.length : next.length + after.length;
    $('navThen').innerHTML = then && gap < .3 ? 'Danach ' + arrow(then) : '';
    /* The lanes as soon as it is time to change to the right one. */
    var lanes = next.lanes && away < (nav.speed > 22 ? 2000 : nav.speed > 12 ? 1000 : 500) ? next.lanes : null, row = lanes ? laneRow(lanes) : '';
    if (row !== nav.row) { nav.row = row; $('navLanes').innerHTML = row; $('navLanes').hidden = !row; if (lanes) $('navLanes').setAttribute('aria-label', laneText(lanes)); }
    $('navLeft').textContent = time(left); $('navInfo').textContent = dist((total - nav.done) / 1000) + ' · ' + clock(left);
    var status = dist(Math.ceil(away / 50) * .05) + ': ' + see.what + (see.where ? ', ' + see.where : '');
    if (APP && status !== nav.status) { nav.status = status; APP.status(status, 'Noch ' + time(left) + ', Ankunft ' + clock(left)); }
    drawSpeed(true);
    if (total - nav.done < (trip.mode === 'car' ? 30 : 15)) { speak(THERE); stopNav(true); toast('Du hast dein Ziel erreicht.'); return; }
    /* The sentences of a step are fixed when it begins, so that the voice can prepare them. */
    var pace = prev.length * 1000 / Math.max(1, prev.time);
    if (nav.step !== i) {
      var marks = trip.mode === 'car' ? pace > 24 ? [2000, 500] : pace > 13 ? [1000, 300] : [500, 200] : [100];
      nav.step = i; drawTurns(); nav.marks = marks.filter(function (m) { return m <= away * 1.02; }).map(function (m, n) { return { at: m, text: sentence(next, m, n > 0) }; });
      nav.near = next.type === 27 && prev.length < .1 ? '' : order(next, after); nav.go = i > 1 && away > marks[0] + 500 ? onward(prev) : '';
      prepareSpeech([nav.go].concat(nav.marks.map(function (m) { return m.text; }), nav.near, after && order(after, steps[i + 2])));
    }
    var near = Math.max(trip.mode === 'car' ? 45 : 20, nav.speed * 5);
    if (away <= near) { if (nav.near) { speak(nav.near); nav.near = nav.go = ''; nav.marks = []; } }
    else if (nav.marks.length && away <= nav.marks[0].at * 1.02) {
      while (nav.marks[1] && away <= nav.marks[1].at * 1.02) nav.marks.shift();
      var mark = nav.marks.shift(); nav.go = ''; if (away > mark.at * .7) speak(mark.text);
    } else if (nav.go) { speak(nav.go, 6000); nav.go = ''; }
    guideHazards(away);
  }
  function reroute(text) {
    if (nav.busy || Date.now() - (nav.asked || 0) < 10000) return;
    nav.busy = true; nav.asked = Date.now(); $('navText').textContent = text + ' …'; $('navWhat').textContent = $('navThen').textContent = ''; 
    var mine = nav, rest = nav.rest.slice(nav.passed || 0);
    /* Mostly the new route is there at once. Then its directions are enough. */
    function waiting() { return nav === mine && mine.busy; }
    if (nav.last && nav.off) setTimeout(function () { if (waiting()) speak(LOST, 0, waiting); }, 2500);
    askRoute([me].concat(rest)).then(function (found) {
      if (nav !== mine) return;
      nav.busy = false; nav.passed = 0; nav.rest = rest; trip.stops = [me].concat(rest); routes = found; chosen = 0;
      nav.changed = true; prepare(found[0]); drawRoute(false); drawDrive(); checkRoutes([found[0]]).then(drawDrive);
      if (nav.last) { var s = snap(nav.last.at); nav.seg = s.seg; nav.done = s.done; aim(s.away < 45, s, nav.last.at, nav.head || 0); askLimits(); guide(); }
    }).catch(function () { if (nav === mine) { nav.busy = false; $('navText').textContent = 'Keine neue Route gefunden. Folge der blauen Linie.'; } });
  }
  function drawMute() { $('navMute').innerHTML = svg(mute ? 'mute' : 'sound'); $('navMute').setAttribute('aria-label', mute ? 'Ansagen einschalten' : 'Ansagen ausschalten'); }
  $('navMute').onclick = function () { mute = !mute; store.set('jds-maps-mute', mute); if (mute) hush(); else { audio(); autoVoice(); } drawMute(); };
  $('navEnd').onclick = function () { stopNav(); };
  $('navCenter').onclick = function () {
    if (!nav) return;
    var mine = nav; nav.follow = true; this.hidden = true; nav.panned = 0; nav.drawn = '';
    if (!nav.view || !nav.spot) return;
    nav.hold = true; nav.view.easeTo({ center: [nav.spot[1], nav.spot[0]], bearing: nav.turn, zoom: nav.zoom, pitch: tilt(), padding: room(nav.box), duration: 500 });
    setTimeout(function () { mine.hold = false; }, 520);
  };
  map.on('dragstart', free);

  /* --- the panel can be pulled up and down on a phone --- */
  var grab = $('mpGrab'), pull = null;
  function sheet(share) { $('mpPanel').style.setProperty('--h', share + 'dvh'); }
  grab.onpointerdown = function (e) { pull = { y: e.clientY, h: $('mpPanel').offsetHeight, moved: false }; grab.setPointerCapture(e.pointerId); $('mpPanel').classList.add('pull'); };
  grab.onpointermove = function (e) { if (!pull) return; if (Math.abs(e.clientY - pull.y) > 4) pull.moved = true; sheet(Math.max(14, Math.min(92, (pull.h + pull.y - e.clientY) / innerHeight * 100))); };
  grab.onpointerup = grab.onpointercancel = function () {
    if (!pull) return; var now = $('mpPanel').offsetHeight / innerHeight * 100, stops = [18, 52, 90];
    $('mpPanel').classList.remove('pull');
    sheet(pull.moved ? stops.sort(function (a, b) { return Math.abs(a - now) - Math.abs(b - now); })[0] : now > 70 ? 52 : 90); pull = null;
  };

  /* Back button of the Android app: true when Maps has handled it. */
  window.jdsBack = function () {
    if (nav) { stopNav(); return true; }
    if (listState && current) { current = null; if (pin) { map.removeLayer(pin); pin = null; } renderList(); return true; }
    if (!panel.hidden) { trip.stops = [null, null]; close(); return true; }
    return false;
  };

  /* --- offline maps of the app --- */
  if (APP) (function () {
    var SIZES = [[5, 'Ort'], [10, 'Stadt'], [20, 'Umland'], [30, 'Region']], size = 10, frame = null, timer = null, last = '';
    var button = document.createElement('button'); button.type = 'button'; button.id = 'mpOffline'; button.innerHTML = svg('down') + 'Offline-Karten';
    $('mpSaved').after(button); button.onclick = function () { area = null; listState = null; show(); };
    function shown() { return !panel.hidden && !!$('ofList'); }
    function middle() {
      var wide = innerWidth > 760, p = map.containerPointToLatLng(wide ? [(430 + innerWidth) / 2, innerHeight / 2] : [innerWidth / 2, (120 + innerHeight * .5) / 2]);
      return { lat: p.lat, lng: p.lng };
    }
    function boxAt(c) { var lat = size / 111.2, lng = lat / Math.cos(c.lat * Math.PI / 180); return [[c.lat - lat, c.lng - lng], [c.lat + lat, c.lng + lng]]; }
    function draw(fit) {
      if (frame) { map.removeLayer(frame); frame = null; } if (!shown()) return;
      var box = boxAt(middle());
      if (fit) map.fitBounds(box, padding());
      frame = L.rectangle(boxAt(middle()), { color: '#1f63d6', weight: 3, fillOpacity: .08, interactive: false }).addTo(map);
    }
    function mb(bytes) { return (bytes / 1048576).toFixed(bytes < 10485760 ? 1 : 0).replace('.', ',') + ' MB'; }
    function show() {
      close(); open('<div class="mp-head"><h2>Offline-Karten</h2></div><p class="mp-text">Karte, Ortssuche und Routen ohne Internet. Schiebe die Karte, bis dein Gebiet im blauen Rahmen liegt.</p>' +
        '<div class="mp-sizes" role="group" aria-label="Größe">' + SIZES.map(function (s) { return '<button type="button" data-size="' + s[0] + '"><b>' + s[1] + '</b><small>' + 2 * s[0] + ' × ' + 2 * s[0] + ' km</small></button>'; }).join('') + '</div>' +
        '<button type="button" class="mp-start mp-fetch" id="ofGet">' + svg('down') + 'Gebiet herunterladen</button><p class="mp-text"><small>Höchstens 50 MB je Gebiet, am besten im WLAN. Stau und Meldungen brauchen immer Internet.</small></p><div id="ofList"></div>');
      last = ''; mark(); draw(true); poll();
      $('ofGet').onclick = function () {
        if (!navigator.onLine) { toast('Zum Herunterladen brauchst du Internet.'); return; }
        var c = middle(), box = boxAt(c), get = this; get.disabled = true;
        reverse(c.lat, c.lng).catch(function () { return null; }).then(function (p) {
          var town = p && (p.address || '').split(', ').pop().replace(/^\d{4,5} /, '') || p && p.name || 'Gebiet';
          return offline('download', { name: town + ' (' + 2 * size + ' km)', box: box[0].concat(box[1]).map(function (v) { return v.toFixed(5); }).join(',') });
        }).then(poll, function () { toast('Das Herunterladen konnte nicht starten.'); }).then(function () { get.disabled = false; });
      };
    }
    function mark() { body.querySelectorAll('[data-size]').forEach(function (b) { b.classList.toggle('on', +b.dataset.size === size); }); }
    body.addEventListener('click', function (e) {
      var b = e.target.closest('button'); if (!b || !shown()) return; var d = b.dataset;
      if (d.size) { size = +d.size; mark(); draw(true); }
      else if (d.see) { var v = d.see.split(',').map(Number); map.fitBounds([[v[0], v[1]], [v[2], v[3]]], padding()); }
      else if (d.drop) { if (confirm('Diese Offline-Karte löschen?')) offline('delete', { id: d.drop }).then(poll); }
      else if (d.more) offline('resume', { id: d.more }).then(poll);
      else if (d.halt) offline('pause', { id: d.halt }).then(poll);
    });
    map.on('move', function () { if (frame) frame.setBounds(boxAt(middle())); });
    function poll() {
      clearTimeout(timer);
      return offline('areas', {}).then(function (d) {
        areas = d.areas.filter(function (a) { return a.state === 'done'; });
        if (!shown()) { draw(); return; }
        var html = d.areas.map(function (a) {
          var busy = a.state === 'loading' || a.state === 'waiting', part = Math.round(a.progress * 100);
          return '<div class="mp-offline"><button type="button" data-see="' + a.box.join(',') + '"><b>' + esc(a.name) + '</b><small>' + (a.state === 'done' ? mb(a.bytes) + ' · vom ' + new Date(a.at).toLocaleDateString('de') : busy ? (a.state === 'waiting' ? 'Wartet …' : part + ' % · ' + mb(a.bytes)) : 'Angehalten bei ' + part + ' %') + (a.note ? '<br>' + esc(a.note) : '') + '</small>' + (a.state === 'done' ? '' : '<i><u style="width:' + part + '%"></u></i>') + '</button>' +
            (a.state === 'done' ? '' : '<button type="button" class="mp-pill" data-' + (busy ? 'halt' : 'more') + '="' + a.id + '">' + (busy ? 'Anhalten' : 'Weiter') + '</button>') + '<button type="button" class="mp-bin" data-drop="' + a.id + '" aria-label="Löschen">' + svg('trash') + '</button></div>';
        }).join('') || '<p class="mp-text">Noch kein Gebiet heruntergeladen.</p>';
        if (html !== last) { last = html; $('ofList').innerHTML = html; }
        timer = setTimeout(poll, d.areas.some(function (a) { return a.state === 'loading' || a.state === 'waiting'; }) ? 700 : 4000);
      }).catch(function () {});
    }
    poll();
  })();

  /* --- measuring --- */
  var ruler = null;
  function measure(start) {
    close(); ruler = { points: [[start.lat, start.lng]], layer: L.featureGroup().addTo(map) };
    toast('Klicke weitere Punkte an. Rechtsklick oder Esc beendet das Messen.'); drawRuler();
  }
  function drawRuler() {
    ruler.layer.clearLayers(); var sum = 0;
    L.polyline(ruler.points, { color: '#e8453c', weight: 4, interactive: false }).addTo(ruler.layer);
    ruler.points.forEach(function (p, i) {
      if (i) sum += meters(ruler.points[i - 1], p);
      var dot = L.circleMarker(p, { radius: 5, color: '#e8453c', weight: 3, fillColor: '#fff', fillOpacity: 1, interactive: false }).addTo(ruler.layer);
      if (i && i === ruler.points.length - 1) dot.bindTooltip(sum < 1000 ? Math.round(sum) + ' m' : (sum / 1000).toFixed(2).replace('.', ',') + ' km', { permanent: true, direction: 'top', offset: [0, -8] });
    });
  }
  function endRuler() { if (ruler) { map.removeLayer(ruler.layer); ruler = null; } }
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') endRuler(); });

  /* --- a click on the map opens the place there --- */
  var clickTimer = null;
  map.on('dblclick', function () { clearTimeout(clickTimer); });
  map.on('click', function (e) {
    clearTimeout(clickTimer);
    if (picking && sheet.hidden) { sendReport(picking, [e.latlng.lat, e.latlng.lng]); picking = ''; return; }
    if (ruler) { ruler.points.push([e.latlng.lat, e.latlng.lng]); drawRuler(); return; }
    if (nav || document.body.classList.contains('mp-routing') || map.getZoom() < 15) return;
    clickTimer = setTimeout(function () {
      reverse(e.latlng.lat, e.latlng.lng).then(function (p) { if (p && km(p, e.latlng) < .06) { area = null; listState = null; showPlace(p, true); } }).catch(function () {});
    }, 280);
  });

  /* --- buttons in the panel --- */
  body.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    var d = b.dataset;
    if (d.i !== undefined && b.closest('.mp-list')) showPlace(listState.shown[d.i]);
    else if (d.mode) { trip.mode = d.mode; store.set('jds-maps-mode', d.mode); body.querySelectorAll('[data-mode]').forEach(function (x) { x.classList.toggle('on', x === b); }); calculate(); }
    else if (d.t !== undefined) { if (pages[d.t]) askRides(trip.stops, pages[d.t]); else { ride = +d.t; drawRide(true); } }
    else if (d.r !== undefined) { chosen = +d.r; routes.picked = true; drawRoute(); }
    else if (d.s !== undefined) map.setView(routes[chosen].line[routes[chosen].steps[d.s].at], 17);
    else if (d.del !== undefined) { trip.stops.splice(+d.del, 1); route(); }
    else if (d.haz) map.setView(d.haz.split(',').map(Number), 14);
    else if (d.do === 'stop') { trip.stops.splice(trip.stops.length - 1, 0, null); route(); $('stop' + (trip.stops.length - 2)).focus(); }
    else if (d.do === 'nav') startNav();
    else if (d.do === 'shareroute') shareLink('Route nach ' + trip.stops[trip.stops.length - 1].name, '?mode=' + trip.mode + '&route=' + encodeURIComponent(trip.stops.map(function (p) { return p.lat.toFixed(5) + ',' + p.lng.toFixed(5) + ',' + p.name.replace(/;/g, ' '); }).join(';')));
    else if (d.do === 'close') { trip.stops = [null, null]; close(); }
    else if (d.do === 'swap') { trip.stops.reverse(); route(); }
    else if (d.do === 'back') { current = null; if (pin) { map.removeLayer(pin); pin = null; } input.value = listState.title; renderList(true); }
    else if (d.do === 'route') { trip.stops = [null, current]; route(); }
    else if (d.do === 'near') { var p = current; map.setView([p.lat, p.lng], 15); nearby(CATS[0]); }
    else if (d.do === 'save') {
      var p2 = current, list = saved().filter(function (s) { return s.id !== p2.id; });
      if (list.length === saved().length) list.unshift({ id: p2.id, name: p2.name, type: p2.type, address: p2.address, lat: p2.lat, lng: p2.lng, phone: p2.phone, website: p2.website, url: p2.url });
      store.set('jds-maps-saved', list.slice(0, 200)); showPlace(p2, true);
    } else if (d.do === 'share') {
      shareLink(current.name, '?at=' + current.lat.toFixed(6) + ',' + current.lng.toFixed(6) + '&name=' + encodeURIComponent(current.name));
    }
  });
  /* The app is for maps only: nothing else of JDS opens there. */
  if (APP) document.addEventListener('click', function (e) {
    var a = e.target.closest('a[href]');
    if (a && a.origin === location.origin && a.pathname !== location.pathname) e.preventDefault();
  }, true);
  function shareLink(title, query) {
    var link = SITE + query;
    if (APP) { APP.share(title, link); return; }
    if (navigator.share) navigator.share({ title: title, url: link }).catch(function () {});
    else navigator.clipboard.writeText(link).then(function () { toast('Link kopiert.'); }, function () { prompt('Link zum Kopieren:', link); });
  }
  $('mpRoute').onclick = function () { trip.stops = [null, current]; route(); };
  $('mpSaved').onclick = function () { area = null; listState = null; var list = saved(); showList('Gemerkte Orte', list.map(function (p) { return businesses.filter(function (b) { return b.id === p.id; })[0] || p; }), 'Noch nichts gemerkt. Öffne einen Ort und tippe auf „Merken“. Die Liste bleibt ' + (APP ? 'auf diesem Handy.' : 'in diesem Browser.')); };

  /* --- start --- */
  var view = store.get('jds-maps-view', null), hash = location.hash.match(/^#([\d.]+)\/(-?[\d.]+)\/(-?[\d.]+)$/);
  if (hash) map.setView([+hash[2], +hash[3]], +hash[1]);
  else if (view) map.setView(view.slice(0, 2), view[2]);
  else map.setView([51.1657, 10.4515], innerWidth > 760 ? 6 : 5);
  setLayer(store.get('jds-maps-layer', 'map'));
  map.on('moveend', function () { var c = map.getCenter(), z = map.getZoom(); store.set('jds-maps-view', [c.lat, c.lng, z]); history.replaceState(null, '', '#' + z + '/' + c.lat.toFixed(5) + '/' + c.lng.toFixed(5)); });
  var to = coordinates(INIT.to || ''), at = coordinates(INIT.at || '');
  var shared = new URLSearchParams(location.search), wanted = (shared.get('route') || '').split(';').slice(0, 8).map(function (t) { var m = t.split(','), c = coordinates(m.slice(0, 2).join(',')); if (c) c.name = m.slice(2).join(',').slice(0, 200) || t; return c; }).filter(Boolean);
  if (wanted.length > 1) { if (MODES.some(function (m) { return m[0] === shared.get('mode'); })) trip.mode = shared.get('mode'); trip.stops = wanted; route(); }
  else if (to) { to.name = INIT.name || INIT.to; route(null, to); }
  else if (at) { at.name = INIT.name; whatsHere(at); }
  else if (INIT.q) { input.value = INIT.q; var own = local(INIT.q); if (own.length === 1) showPlace(own[0]); else if (own.length) showList(INIT.q, own); else search(INIT.q); }
  else if (INIT.cat || INIT.open || INIT.rating) showList(INIT.cat || 'Unternehmen', INIT.cat ? businesses.filter(function (p) { return p.type === INIT.cat; }) : businesses);
  showClear();
})();
