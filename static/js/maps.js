/* JDS Maps: places (Photon), surroundings (Overpass), routes (Valhalla) and JDS businesses on OpenStreetMap. */
(function () {
  'use strict';
  function $(id) { return document.getElementById(id); }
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
  var LAYERS = {
    map: L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: osm, maxZoom: 19, className: 'mp-tiles' }),
    satellite: L.tileLayer('https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg', { attribution: '<a href="https://s2maps.eu">Sentinel-2 cloudless</a> von EOX (Copernicus-Daten 2016)', maxNativeZoom: 14, maxZoom: 19 }),
    terrain: L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', { attribution: osm + ', SRTM | <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)', maxNativeZoom: 17, maxZoom: 19 })
  };
  var layer;
  function setLayer(name) {
    if (!LAYERS[name]) name = 'map';
    if (layer) map.removeLayer(layer);
    layer = LAYERS[name].addTo(map); layer.bringToBack(); store.set('jds-maps-layer', name);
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

  var businesses = DATA.map(function (b) {
    return { biz: true, id: 'b' + b.id, name: b.name, type: b.category, address: b.address, lat: b.lat, lng: b.lng, phone: b.phone, website: b.website, hours: b.today_hours && 'Heute ' + b.today_hours, allHours: b.hours, open: b.open_now, rating: b.rating, rating_text: b.rating_text, reviews: b.reviews, url: b.url, image: b.logo, text: b.description, review: b.review_snippet, tags: [b.name, b.category, b.address, b.city, (b.tags || []).join(' '), b.description].join(' ').toLowerCase() };
  });
  businesses.forEach(function (p) {
    L.marker([p.lat, p.lng], { icon: icon('biz', p.name.charAt(0).toUpperCase()), title: p.name }).bindTooltip(p.name, { direction: 'top' })
      .on('click', function () { showPlace(p); }).addTo(clusters);
  });

  /* --- data services --- */
  function getJSON(url, options) {
    var stop = new AbortController(), timer = setTimeout(function () { stop.abort(); }, 20000);
    return fetch(url, Object.assign({ signal: stop.signal }, options)).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).finally(function () { clearTimeout(timer); });
  }
  function fromPhoton(f) {
    var p = f.properties, c = f.geometry.coordinates;
    var street = p.street ? p.street + (p.housenumber ? ' ' + p.housenumber : '') : '', town = [p.postcode, p.city || p.county].filter(Boolean).join(' ');
    var address = [street, town, p.countrycode === 'DE' ? '' : p.country].filter(Boolean).join(', ');
    return { id: 'o' + p.osm_type + p.osm_id, name: p.name || street || town || 'Ort', type: TYPES[p.osm_value] || (p.name && p.type === 'house' ? '' : TYPES[p.type]) || '', key: p.osm_key, address: address, lat: c[1], lng: c[0], extent: p.extent };
  }
  function photon(q, limit) {
    var c = map.getCenter();
    return getJSON(PHOTON + 'api/?lang=de&limit=' + (limit || 6) + '&lat=' + c.lat.toFixed(3) + '&lon=' + c.lng.toFixed(3) + '&zoom=' + Math.round(map.getZoom()) + '&q=' + encodeURIComponent(q))
      .then(function (d) { var seen = {}; return d.features.map(fromPhoton).filter(function (p) { var k = p.name + p.address; return !seen[k] && (seen[k] = true); }); });
  }
  function reverse(lat, lng) {
    return getJSON(PHOTON + 'reverse?lang=de&limit=1&lat=' + lat + '&lon=' + lng).then(function (d) { return d.features[0] ? fromPhoton(d.features[0]) : null; });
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
    row('user', p.wheelchair);
    row('locate', p.lat.toFixed(5) + ', ' + p.lng.toFixed(5));
    var status = p.open === true ? '<span class="serp-status open">Geöffnet</span>' : p.open === false ? '<span class="serp-status closed">Geschlossen</span>' : '';
    open((listState ? '<button class="mp-back" data-do="back">' + svg('left') + 'Ergebnisse</button>' : '') +
      '<div class="mp-hero' + (https(p.image) ? '" style="background-image:url(&quot;' + esc(/%/.test(p.image) ? p.image : encodeURI(p.image)) + '&quot;)"' : ' none"') + '></div>' +
      '<div class="mp-head"><h2>' + esc(p.name) + '</h2><div class="mp-line">' + stars(p) + (p.type ? '<span>' + esc(p.type) + '</span>' : '') + status + (me ? '<span>' + dist(km(me, p)) + '</span>' : '') + '</div></div>' +
      '<div class="mp-acts"><button data-do="route" class="main">' + svg('route') + '<b>Route</b></button><button data-do="save" class="' + (isSaved(p) ? 'on' : '') + '">' + svg('star') + '<b>' + (isSaved(p) ? 'Gemerkt' : 'Merken') + '</b></button><button data-do="near">' + svg('search') + '<b>Umgebung</b></button><button data-do="share">' + svg('share') + '<b>Teilen</b></button></div>' +
      (p.text ? '<p class="mp-text">' + esc(p.text) + (p.wiki ? ' <a href="' + esc(p.wiki) + '" target="_blank" rel="noopener">Wikipedia</a>' + (p.photo ? ' · <a href="' + esc(p.photo) + '" target="_blank" rel="noopener">Foto: Urheber und Lizenz</a>' : '') : '') + '</p>' : '') + '<ul class="mp-rows">' + rows + '</ul>' +
      (p.review ? '<blockquote class="mp-quote">„' + esc(p.review) + '“</blockquote>' : '') + (p.url ? '<a class="ios-btn ios-btn-blue mp-wide" href="' + esc(p.url) + '">Profil und Bewertungen</a>' : ''));
    input.value = p.name; showClear();
    if (!p.biz && !p.known) { p.known = true; enrich(p); }
  }
  /* Opening hours, phone and website from OpenStreetMap, photo and text from Wikipedia. */
  function enrich(p) {
    var id = p.id.match(/^o([NWR])(\d+)$/);
    var tags = !id || p.hours || p.phone ? Promise.resolve({}) : getJSON(OVERPASS, { method: 'POST', body: new URLSearchParams({ data: '[out:json][timeout:10];' + { N: 'node', W: 'way', R: 'relation' }[id[1]] + '(' + id[2] + ');out tags;' }) }).then(function (d) { return (d.elements[0] || {}).tags || {}; }).catch(function () { return {}; });
    tags.then(function (t) {
      p.phone = p.phone || t.phone || t['contact:phone']; p.website = p.website || t.website || t['contact:website'];
      if (t.opening_hours && !p.hours) { p.hours = hoursText(t.opening_hours); p.open = openNow(t.opening_hours, new Date()); }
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
    getJSON(OVERPASS, { method: 'POST', body: new URLSearchParams({ data: query }) }).then(function (d) {
      if (area !== cat) return;
      var names = own.map(function (p) { return p.name.toLowerCase(); });
      showList(cat[0], own.concat(d.elements.map(function (e) {
        var t = e.tags || {}, at = e.center || e, kind = t.amenity || t.shop || t.tourism || t.railway || t.highway;
        return { id: 'o' + e.type.charAt(0).toUpperCase() + e.id, name: t.name || t.operator || t.brand || TYPES[kind] || cat[0], type: (TYPES[kind] || '') + (CUISINE[(t.cuisine || '').split(';')[0]] ? ' · ' + CUISINE[t.cuisine.split(';')[0]] : ''), address: [[t['addr:street'], t['addr:housenumber']].filter(Boolean).join(' '), [t['addr:postcode'], t['addr:city']].filter(Boolean).join(' ')].filter(Boolean).join(', '), lat: at.lat, lng: at.lon, phone: t.phone || t['contact:phone'], website: t.website || t['contact:website'], hours: t.opening_hours && hoursText(t.opening_hours), open: t.opening_hours ? openNow(t.opening_hours, new Date()) : null };
      }).filter(function (p) { return p.lat && names.indexOf(p.name.toLowerCase()) < 0; })));
    }).catch(function () { if (area === cat) showList(cat[0], own, 'Der Umgebungsdienst antwortet gerade nicht. Bitte versuche es gleich noch einmal.'); });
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
      meMarker = L.layerGroup([L.circle([me.lat, me.lng], { radius: Math.min(pos.coords.accuracy, 2000), weight: 1, color: '#007aff', fillOpacity: .1, interactive: false }), L.circleMarker([me.lat, me.lng], { radius: 8, color: '#fff', weight: 3, fillColor: '#007aff', fillOpacity: 1 })]).addTo(map);
      if (done) done(me);
    }, function (e) { if (!quiet) toast(e.code === 1 ? 'Dein Standort ist nicht freigegeben. Du kannst ihn in den Einstellungen erlauben.' : 'Dein Standort wurde noch nicht gefunden. Im Freien geht es schneller.'); if (done) done(null); }, { timeout: 30000, enableHighAccuracy: true, maximumAge: 60000 });
  }
  $('mapsNear').onclick = function () { locate(function (p) { if (p) map.setView([p.lat, p.lng], 16); }); };
  function toast(text) { var t = $('mpToast'); t.textContent = text; t.hidden = false; clearTimeout(t._t); t._t = setTimeout(function () { t.hidden = true; }, 4500); }

  /* --- routes (Valhalla) --- */
  var trip = { stops: [null, null], mode: store.get('jds-maps-mode', 'car') }, routes = [], chosen = 0, routeRun = 0, avoid = store.get('jds-maps-avoid', {});
  var MODES = [['car', 'car', 'Auto', 'auto'], ['transit', 'bus', 'Bus und Bahn'], ['bike', 'bike', 'Fahrrad', 'bicycle'], ['foot', 'walk', 'Zu Fuß', 'pedestrian']];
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
        r.steps.push({ type: m.type, road: (m.street_names || [])[0] || '', toward: sign(m, 'exit_toward_elements') || sign(m, 'exit_branch_elements'), exit: sign(m, 'exit_number_elements'), count: m.roundabout_exit_count, at: base + m.begin_shape_index, end: base + m.end_shape_index, length: m.length, time: m.time });
      });
    });
    r.via = Object.keys(roads).sort(function (a, b) { return roads[b] - roads[a]; }).slice(0, 2).join(', ');
    if (t.summary.has_toll) r.notes.push('Maut'); if (t.summary.has_ferry) r.notes.push('Fähre');
    return r;
  }
  function askRoute(stops, alternatives) {
    var mode = MODES.filter(function (m) { return m[0] === trip.mode; })[0][3], options = { use_ferry: avoid.ferry ? 0 : 0.5 };
    if (mode === 'auto') { if (avoid.highway) options.use_highways = 0; if (avoid.toll) options.use_tolls = 0; }
    var ask = { locations: stops.map(function (p) { return { lat: +p.lat.toFixed(6), lon: +p.lng.toFixed(6) }; }), costing: mode, costing_options: {}, language: 'de-DE', units: 'kilometers' };
    ask.costing_options[mode] = options;
    if (alternatives && stops.length === 2) ask.alternates = 2;
    return getJSON(ROUTING + '?json=' + encodeURIComponent(JSON.stringify(ask))).then(function (d) {
      return [d.trip].concat((d.alternates || []).map(function (a) { return a.trip; })).map(readTrip);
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
      .catch(function (e) { if (run === routeRun && $('rOut')) $('rOut').innerHTML = '<p class="mp-text">' + (e.message === '400' ? 'Für diese Strecke wurde keine Route gefunden.' : 'Der Routendienst antwortet gerade nicht. Bitte versuche es gleich noch einmal.') + '</p>'; });
  }
  /* --- bus and train (any MOTIS server, address in TRANSIT_API_URL) --- */
  var TRANSIT = document.querySelector('[data-transit]').dataset.transit, when = { kind: 'now', at: '' }, rides = [], pages = {}, ride = 0;
  var VEHICLE = { TRAM: 'Tram', BUS: 'Bus', COACH: 'Fernbus', SUBWAY: 'U-Bahn', SUBURBAN: 'S-Bahn', FERRY: 'Fähre', HIGHSPEED_RAIL: 'Fernzug', LONG_DISTANCE: 'Fernzug', NIGHT_RAIL: 'Nachtzug', REGIONAL_RAIL: 'Regionalzug', REGIONAL_FAST_RAIL: 'Regionalzug', FUNICULAR: 'Standseilbahn', AERIAL_LIFT: 'Seilbahn', ODM: 'Rufbus' };
  function hhmm(iso) { return new Date(iso).toLocaleTimeString('de', { hour: '2-digit', minute: '2-digit' }); }
  function late(real, planned) { var m = planned ? Math.round((new Date(real) - new Date(planned)) / 60000) : 0; return m > 0 ? ' <em class="late">+' + m + '</em>' : ''; }
  function color(c, other) { return /^[0-9a-f]{6}$/i.test(c || '') ? '#' + c : other; }
  function lineName(l) { return l.displayName || l.routeShortName || VEHICLE[l.mode] || 'Linie'; }
  function badge(l) { return l.mode === 'WALK' ? '<span class="walk">' + svg('walk') + Math.max(1, Math.round(l.duration / 60)) + '</span>' : '<span class="line" style="background:' + color(l.routeColor, '#0b57d0') + ';color:' + color(l.routeTextColor, '#ffffff') + '">' + esc(lineName(l)) + '</span>'; }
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
          L.polyline(line, { color: color(l.routeColor, '#0b57d0'), weight: 6 }).addTo(routeLayer);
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
      return '<li style="--line:' + color(l.routeColor, '#0b57d0') + '"><time>' + hhmm(l.startTime) + late(l.startTime, l.scheduledStartTime) + '</time><div><b>' + stop(l.from) + '</b>' + track(l.from) + '<p>' + badge(l) + ' ' + esc(VEHICLE[l.mode] || '') + (l.headsign ? ' Richtung ' + esc(l.headsign) : '') + (l.cancelled ? ' <em class="late">Fällt aus</em>' : '') + '</p>' +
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
  function arrow(type) {
    var right = { 9: 1, 10: 2, 11: 3, 12: 4, 18: 1, 20: 1, 23: 1, 37: 1 }[type], left = { 16: 1, 15: 2, 14: 3, 13: 4, 19: 1, 21: 1, 24: 1, 38: 1 }[type];
    var path = type >= 4 && type <= 6 ? 'M6 21V4h12l-3 4.500 3 4.500H6' : type === 26 ? 'M12 21v-5M12 16a5 5 0 110-10 5 5 0 014.500 7M20 11.500L16.300 13.200 14.600 9.500' : type === 28 ? 'M4 14h16l-2.500 5h-11zM8 14V8h8v6M12 8V4' :
      ['M12 21V4M6 10l6-6 6 6', 'M7 21v-6l9-9M9 5h8v8', 'M6 21v-8a3 3 0 013-3h11M15 5l5 5-5 5', 'M6 21V6l11 11M17 9v8H9', 'M17 21V9a5 5 0 00-10 0v9M3 14l4 4 4-4'][right || left || 0];
    return '<svg class="turn" viewBox="0 0 24 24"' + (left ? ' style="scale:-1 1"' : '') + '><path d="' + path + '"/></svg>';
  }
  function drawRoute(fit) {
    routeLayer.clearLayers();
    routes.map(function (r, i) { return i; }).sort(function (a, b) { return (a === chosen) - (b === chosen); }).forEach(function (i) {
      var on = i === chosen;
      L.polyline(routes[i].line, { color: on ? '#0b57d0' : '#7d8794', weight: on ? 9 : 7, opacity: on ? 1 : .5, interactive: false }).addTo(routeLayer);
      var line = L.polyline(routes[i].line, { color: on ? '#4c8dff' : '#aeb6c1', weight: on ? 5 : 4, dashArray: trip.mode === 'foot' ? '1 9' : null }).on('click', function (e) { L.DomEvent.stop(e); chosen = i; drawRoute(); }).addTo(routeLayer);
      if (routes.length > 1) line.bindTooltip(time(routes[i].time), { permanent: true, direction: 'center', className: 'mp-time' + (on ? ' on' : '') });
    });
    var last = trip.stops.length - 1;
    trip.stops.forEach(function (p, i) {
      if (i === last) L.marker([p.lat, p.lng], { icon: icon('main') }).addTo(routeLayer);
      else L.circleMarker([p.lat, p.lng], { radius: 7, color: '#333', weight: 3, fillColor: '#fff', fillOpacity: 1 }).bindTooltip(p.name).addTo(routeLayer);
    });
    if (fit) map.fitBounds(L.featureGroup(routes.map(function (r) { return L.polyline(r.line); })).getBounds(), padding());
    if (!$('rOut')) return;
    $('rOut').innerHTML = routes.map(function (r, i) {
      return '<button class="mp-option' + (i === chosen ? ' on' : '') + '" data-r="' + i + '"><b>' + time(r.time) + '</b><span>' + dist(r.length) + '</span><small>' + esc([r.via && 'über ' + r.via, 'Ankunft ' + clock(r.time)].concat(r.notes).filter(Boolean).join(' · ')) + '</small></button>';
    }).join('') + '<div class="mp-go"><button class="ios-btn ios-btn-blue" data-do="nav">' + svg('route') + 'Navigation starten</button><button class="ios-btn" data-do="shareroute">' + svg('share') + 'Teilen</button></div><div class="mp-voice" id="rVoice"></div>' +
      '<ol class="mp-steps">' + routes[chosen].steps.map(function (s, i) { return '<li><button data-s="' + i + '"><i>' + arrow(s.type) + '</i><span>' + esc(shown(s).what) + (shown(s).where ? '<small>' + esc(shown(s).where) + '</small>' : '') + '</span>' + (s.length ? '<small>' + dist(s.length) + '</small>' : '') + '</button></li>'; }).join('') + '</ol><p class="mp-text"><small>Ohne aktuelle Verkehrslage. Achte auf die Schilder vor Ort. Routen: Valhalla/FOSSGIS mit Daten von OpenStreetMap.</small></p>';
    drawVoice(); autoVoice();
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
  /* later: "biegst du rechts ab", now: "rechts abbiegen" */
  function said(s, later) {
    var t = s.type, go = trip.mode === 'foot' ? 'gehst' : 'fährst', dir = side(t);
    if (TURNS[t]) return later ? 'biegst du ' + TURNS[t] + ' ab' + (into(s.road) && ',' + into(s.road)) : TURNS[t] + ' abbiegen' + (into(s.road) && ',' + into(s.road));
    if (t === 12 || t === 13) return later ? 'drehst du um' : 'umdrehen';
    if (t === 18 || t === 19) return later ? go + ' du ' + dir + ' auf die Auffahrt' + heading(s) : dir + ' auf die Auffahrt' + heading(s);
    if (t === 20 || t === 21) return later ? 'nimmst du die Ausfahrt ' + dir + heading(s) : dir + ' raus' + heading(s);
    if (t === 23 || t === 24) return later ? 'hältst du dich ' + dir + heading(s) : dir + ' halten' + heading(s);
    if (t === 25 || t === 37 || t === 38) return later ? 'fädelst du dich ein' : 'einfädeln';
    if (t === 26) return (later ? 'kommt ein Kreisverkehr. Nimm dort' : 'in den Kreisverkehr, und dann') + ' die ' + (NTH[s.count || 1] || s.count + '.') + ' Ausfahrt';
    if (t === 27) return later ? '' : 'raus aus dem Kreisverkehr';
    if (t === 28) return later ? 'geht es auf die Fähre' : 'auf die Fähre';
    if (t >= 4 && t <= 6) return later ? 'bist du da' : '';
    return later ? '' : 'geradeaus weiter';
  }
  function far(m) { return m < 1000 ? m + ' Metern' : m === 1000 ? 'einem Kilometer' : m / 1000 + ' Kilometern'; }
  function sentence(s, m) { var text = said(s, true); return text && 'In ' + far(m) + ' ' + text + '.'; }
  function order(s, then) {
    if (s.type >= 4 && s.type <= 6) return 'Gleich bist du da.' + (s.type === 5 ? ' Dein Ziel ist auf der rechten Seite.' : s.type === 6 ? ' Dein Ziel ist auf der linken Seite.' : '');
    var next = then && s.length < .15 && s.type !== 26 && TURNS[then.type];
    return 'Jetzt ' + said(s) + (next ? ', und danach gleich ' + next : '') + '.';
  }
  function onward(s, i) {
    if (s.length < 1) return '';
    var way = s.length < 10 ? String(Math.round(s.length * 2) / 2).replace('.', ',') : String(Math.round(s.length)), text = way === '1' ? 'einen Kilometer' : way + ' Kilometer';
    return ['Jetzt geht es ' + text + ' so weiter.', 'Du bleibst jetzt ' + text + ' auf dieser Straße.', 'Und jetzt einfach ' + text + ' geradeaus.'][i % 3];
  }

  /* --- voice: neural voice as the standard, the best one of the device until it is loaded --- */
  var APP = window.JDSApp, voice = { on: false, busy: false, clips: {}, waiting: {}, count: 0 }, mute = store.get('jds-maps-mute', false), sound = null, playing = null, turnOf = 0;
  var SAMPLE = 'In 300 Metern biegst du rechts ab, in die Dachauer Straße.', LOST = 'Kein Problem, ich suche dir einen neuen Weg.', THERE = 'Geschafft, du bist da.';
  function canStore() { return !!(window.Worker && navigator.storage && navigator.storage.getDirectory); }
  function hasVoice() {
    if (!canStore()) return Promise.resolve(false);
    return navigator.storage.getDirectory().then(function (d) { return d.getDirectoryHandle('piper'); }).then(async function (d) { for await (var name of d.keys()) if (/thorsten-medium\.onnx$/.test(name)) return true; return false; }).catch(function () { return false; });
  }
  voice.known = hasVoice().then(function (there) { voice.on = there; drawVoice(); });
  function clip(text) {
    if (!voice.clips[text]) voice.clips[text] = new Promise(function (done, fail) {
      if (!voice.worker) {
        voice.worker = new Worker(document.querySelector('[data-voice]').dataset.voice);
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
  function prepareSpeech(texts) { if (voice.on && !mute) texts.filter(Boolean).forEach(clip); }
  function speak(text, patience) {
    if (mute || !text) return;
    hush(); var turn = turnOf;
    if (!voice.on) { speakSystem(text); return; }
    /* A direction that comes too late is useless: the device voice steps in. */
    var late = setTimeout(function () { if (turn === turnOf) { turn = -1; speakSystem(text); } }, patience || 2500);
    clip(text).then(function (buffer) {
      clearTimeout(late); if (turn !== turnOf) return;
      playing = audio().createBufferSource(); playing.buffer = buffer; playing.connect(sound.destination);
      if (APP && APP.duck) { APP.duck(true); playing.onended = function () { if (turn === turnOf) APP.duck(false); }; }
      playing.start();
    }, function () { clearTimeout(late); if (turn === turnOf) speakSystem(text); });
  }
  function speakSystem(text) {
    if (APP) { APP.speak(text); return; }
    if (!window.speechSynthesis) return;
    function rank(v) { return (/natural|neural|premium|enhanced|erweitert/i.test(v.name) ? 8 : 0) + (/google|siri/i.test(v.name) ? 4 : 0) + (/katja|anna|petra|markus/i.test(v.name) ? 2 : 0) + (/de.DE/i.test(v.lang) ? 1 : 0); }
    var best = speechSynthesis.getVoices().filter(function (v) { return /^de/i.test(v.lang); }).sort(function (a, b) { return rank(b) - rank(a); })[0];
    var u = new SpeechSynthesisUtterance(text); u.lang = 'de-DE'; if (best) u.voice = best; speechSynthesis.speak(u);
  }
  function drawVoice() {
    var box = $('rVoice'); if (!box) return;
    box.innerHTML = svg('sound') + '<div><b>Natürliche Stimme</b><small>' + (voice.on ? 'Spricht deine Ansagen.' : voice.busy ? (voice.progress < 1 ? 'Wird einmalig geladen … ' + Math.round((voice.progress || 0) * 100) + ' %' : 'Wird vorbereitet …') : voice.failed ? 'Konnte nicht geladen werden. Solange spricht dein Gerät.' : metered() ? 'Lädt im WLAN von selbst (63 MB). Solange spricht dein Gerät.' : 'Einmalig 63 MB. Solange spricht dein Gerät.') + '</small></div>' +
      (voice.busy ? '' : '<button class="mp-pill" data-do="voice">' + (voice.on ? 'Anhören' : voice.failed ? 'Nochmal' : 'Laden') + '</button>');
  }
  function metered() { var c = navigator.connection; return !!c && (c.saveData || c.type === 'cellular'); }
  function hello(r) { return 'Los geht es! Du bist in etwa ' + time(r.time).replace('Std.', r.time < 7200 ? 'Stunde und' : 'Stunden und').replace('Min.', 'Minuten') + ' da.'; }
  /* The natural voice is the standard: it loads by itself with the first route, but not at the cost of mobile data. */
  function autoVoice() {
    voice.known.then(function () {
      if (voice.on) {
        /* What comes right after the start has no time to be prepared later. */
        var first = !nav && routes[chosen], steps = first && first.steps;
        if (first) prepareSpeech([hello(first)].concat([1, 2, 3].map(function (i) { return steps[i] && order(steps[i], steps[i + 1]); }), LOST, THERE));
        return;
      }
      if (mute || voice.busy || voice.failed || metered() || !routes.length || !canStore()) return;
      fetchVoice().catch(function () {});
    });
  }
  function fetchVoice() {
    voice.busy = true; voice.failed = false; voice.progress = 0; drawVoice();
    /* Without room on the device the voice would be loaded again for every sentence. */
    return clip(SAMPLE).then(hasVoice).then(function (there) { if (!there) throw Error('not stored'); voice.busy = false; voice.on = true; drawVoice(); if (nav) prepareSpeech([nav.go, nav.far, nav.near]); else autoVoice(); })
      .catch(function () { voice.busy = false; voice.failed = true; drawVoice(); throw Error('voice'); });
  }
  function loadVoice() {
    audio();
    if (voice.on) { var before = mute; mute = false; speak(SAMPLE, 15000); mute = before; return; }
    fetchVoice().then(function () { if (!nav) loadVoice(); }, function () { toast('Die Stimme konnte nicht geladen werden. Es spricht die Stimme deines Geräts.'); });
  }
  if (navigator.connection && navigator.connection.addEventListener) navigator.connection.addEventListener('change', function () { drawVoice(); autoVoice(); });

  /* --- navigation: follows the position, speaks and finds a new route when leaving it --- */
  var nav = null;
  function meters(a, b) { return map.distance(a, b); }
  function prepare(r) {
    var sum = [0];
    for (var i = 1; i < r.line.length; i++) sum.push(sum[i - 1] + meters(r.line[i - 1], r.line[i]));
    nav.route = r; nav.sum = sum; nav.done = 0; nav.seg = 0; nav.step = -1; nav.off = 0;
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
  function startNav() {
    if (!navigator.geolocation) { toast('Dein Browser kann den Standort nicht bestimmen.'); return; }
    if (!routes[chosen]) return;
    nav = { follow: true, rest: trip.stops.slice(1), speed: 0, started: false };
    prepare(routes[chosen]);
    document.body.classList.add('mp-nav'); $('mpNav').hidden = false; $('mpBar').hidden = false;
    $('navArrow').innerHTML = svg('locate'); $('navText').textContent = 'Einen Moment noch'; $('navDist').textContent = 'Standort wird gesucht'; $('navThen').textContent = ''; $('navLeft').textContent = time(nav.route.time); $('navInfo').textContent = dist(nav.route.length);
    if (APP) APP.navigation(true);
    drawMute(); audio(); speak(hello(nav.route), 9000); autoVoice(); keepAwake();
    nav.watch = navigator.geolocation.watchPosition(moveTo, function (e) { if (nav && !nav.started) { stopNav(); toast(e.code === 1 ? 'Dein Standort ist nicht freigegeben. Du kannst ihn in den Einstellungen erlauben.' : 'Dein Standort wurde nicht gefunden.'); } }, { enableHighAccuracy: true, maximumAge: 1000, timeout: 60000 });
  }
  function stopNav(arrived) {
    if (!nav) return;
    if (APP) APP.navigation(false);
    navigator.geolocation.clearWatch(nav.watch); if (nav.lock) nav.lock.release().catch(function () {});
    if (nav.marker) map.removeLayer(nav.marker);
    var changed = nav.changed; nav = null; document.body.classList.remove('mp-nav'); $('mpNav').hidden = $('mpBar').hidden = true;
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
    nav.last = { at: at, t: now };
    var line = nav.route.line, n = s.seg + 1;
    /* The arrow looks 15 m ahead, so that short pieces at corners do not turn it. */
    while (n < line.length - 1 && nav.sum[n] < s.done + 15) n++;
    var a = s.point, b = line[n] || a;
    var heading = on ? Math.atan2((b[1] - a[1]) * Math.cos(a[0] * Math.PI / 180), b[0] - a[0]) * 180 / Math.PI : c.heading || 0;
    var spot = on ? s.point : at, html = '<b style="rotate:' + Math.round(heading) + 'deg"></b>';
    if (!nav.marker) nav.marker = L.marker(spot, { icon: L.divIcon({ className: 'mp-me', html: html, iconSize: [34, 34] }), zIndexOffset: 2000 }).addTo(map);
    else { nav.marker.setLatLng(spot); nav.marker.getElement().innerHTML = html; }
    if (nav.follow) { still = now + 1200; map.setView(spot, Math.max(map.getZoom(), trip.mode === 'car' ? 16 : 17)); }
    if (!on) { if (++nav.off >= 3) reroute('Neue Route wird berechnet'); return; }
    nav.off = 0; nav.seg = s.seg; nav.done = s.done;
    guide();
  }
  function guide() {
    var r = nav.route, total = nav.sum[nav.sum.length - 1], steps = r.steps, i = 0;
    while (i < steps.length - 1 && nav.sum[steps[i].at] <= nav.done + 5) i++;
    var next = steps[i], away = Math.max(0, nav.sum[next.at] - nav.done), prev = steps[i - 1] || next;
    /* Stops on the way that have been reached are left out of a new route. */
    r.ends.slice(0, -1).forEach(function (end, n) { if (nav.sum[end] <= nav.done + 20) nav.passed = Math.max(nav.passed || 0, n + 1); });
    var left = steps.slice(i).reduce(function (sum, s) { return sum + s.time; }, 0) + prev.time * Math.min(1, away / Math.max(1, nav.sum[next.at] - nav.sum[prev.at]));
    var see = shown(next), after = steps[i + 1];
    $('navArrow').innerHTML = arrow(next.type); $('navDist').textContent = dist(away / 1000); $('navText').textContent = see.where || see.what;
    $('navWhat').textContent = see.where ? see.what : '';
    $('navThen').innerHTML = after && next.length < .3 ? 'Danach ' + arrow(after.type) : '';
    $('navLeft').textContent = time(left); $('navInfo').textContent = dist((total - nav.done) / 1000) + ' · Ankunft ' + clock(left);
    var status = dist(Math.ceil(away / 50) * .05) + ': ' + see.what + (see.where ? ', ' + see.where : '');
    if (APP && status !== nav.status) { nav.status = status; APP.status(status, 'Noch ' + time(left) + ', Ankunft ' + clock(left)); }
    $('navSpeed').hidden = trip.mode === 'foot'; $('navSpeed').firstChild.textContent = Math.round(nav.speed * 3.6);
    if (total - nav.done < (trip.mode === 'car' ? 30 : 15)) { speak(next.type === 5 ? 'Du bist da. Dein Ziel ist auf der rechten Seite.' : next.type === 6 ? 'Du bist da. Dein Ziel ist auf der linken Seite.' : THERE); stopNav(true); toast('Du hast dein Ziel erreicht.'); return; }
    /* The sentences of a step are fixed when it begins, so that the voice can prepare them. */
    var pace = prev.length * 1000 / Math.max(1, prev.time);
    if (nav.step !== i) {
      var marks = trip.mode === 'car' ? pace > 24 ? [2000, 1000, 500, 200] : pace > 13 ? [500, 300, 200] : [300, 200, 100] : [100, 50];
      nav.step = i; nav.mark = marks.filter(function (m) { return m <= away * 1.02; })[0] || 0;
      nav.far = nav.mark ? sentence(next, nav.mark) : ''; nav.near = order(next, after); nav.go = i > 1 && away > 1000 ? onward(prev, i) : '';
      prepareSpeech([nav.go, nav.far, nav.near, after && order(after, steps[i + 2])]);
    }
    var near = Math.max(trip.mode === 'car' ? 45 : 20, nav.speed * 5);
    if (away <= near) { if (nav.near) { speak(nav.near); nav.near = nav.far = nav.go = ''; } }
    else if (nav.far && away <= nav.mark * 1.02) { if (away > nav.mark * .55) speak(nav.far); nav.far = nav.go = ''; }
    else if (nav.go) { speak(nav.go, 6000); nav.go = ''; }
  }
  function reroute(text) {
    if (nav.busy || Date.now() - (nav.asked || 0) < 10000) return;
    nav.busy = true; nav.asked = Date.now(); $('navText').textContent = text + ' …'; $('navWhat').textContent = $('navThen').textContent = ''; if (nav.last && nav.off) speak(LOST);
    var mine = nav, rest = nav.rest.slice(nav.passed || 0);
    askRoute([me].concat(rest)).then(function (found) {
      if (nav !== mine) return;
      nav.busy = false; nav.passed = 0; nav.rest = rest; trip.stops = [me].concat(rest); routes = found; chosen = 0;
      nav.changed = true; prepare(found[0]); drawRoute(false);
      if (nav.last) { var s = snap(nav.last.at); nav.seg = s.seg; nav.done = s.done; guide(); }
    }).catch(function () { if (nav === mine) { nav.busy = false; $('navText').textContent = 'Keine neue Route gefunden. Folge der blauen Linie.'; } });
  }
  function drawMute() { $('navMute').innerHTML = svg(mute ? 'mute' : 'sound'); $('navMute').setAttribute('aria-label', mute ? 'Ansagen einschalten' : 'Ansagen ausschalten'); }
  $('navMute').onclick = function () { mute = !mute; store.set('jds-maps-mute', mute); if (mute) hush(); else { audio(); autoVoice(); } drawMute(); };
  $('navEnd').onclick = function () { stopNav(); };
  $('navCenter').onclick = function () { if (!nav) return; nav.follow = true; this.hidden = true; if (nav.last) map.setView(nav.last.at, 17); };
  map.on('dragstart', function () { if (nav) { nav.follow = false; $('navCenter').hidden = false; } });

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
    else if (d.r !== undefined) { chosen = +d.r; drawRoute(); }
    else if (d.s !== undefined) map.setView(routes[chosen].line[routes[chosen].steps[d.s].at], 17);
    else if (d.del !== undefined) { trip.stops.splice(+d.del, 1); route(); }
    else if (d.do === 'stop') { trip.stops.splice(trip.stops.length - 1, 0, null); route(); $('stop' + (trip.stops.length - 2)).focus(); }
    else if (d.do === 'nav') startNav();
    else if (d.do === 'voice') loadVoice();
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
  function shareLink(title, query) {
    var link = location.origin + location.pathname + query;
    if (APP) { APP.share(title, link); return; }
    if (navigator.share) navigator.share({ title: title, url: link }).catch(function () {});
    else navigator.clipboard.writeText(link).then(function () { toast('Link kopiert.'); }, function () { prompt('Link zum Kopieren:', link); });
  }
  $('mpRoute').onclick = function () { trip.stops = [null, current]; route(); };
  $('mpSaved').onclick = function () { area = null; listState = null; var list = saved(); showList('Gemerkte Orte', list.map(function (p) { return businesses.filter(function (b) { return b.id === p.id; })[0] || p; }), 'Noch nichts gemerkt. Öffne einen Ort und tippe auf „Merken“. Die Liste bleibt in diesem Browser.'); };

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
