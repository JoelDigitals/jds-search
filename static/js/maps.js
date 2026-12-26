/* JDS Maps: places (Photon), surroundings (Overpass), routes (OSRM) and JDS businesses on OpenStreetMap. */
(function () {
  'use strict';
  function $(id) { return document.getElementById(id); }
  var esc = JDS.esc, DATA = JSON.parse($('maps-data').textContent || '[]'), INIT = JSON.parse($('maps-initial').textContent || '{}');
  var PHOTON = 'https://photon.komoot.io/', OVERPASS = 'https://overpass-api.de/api/interpreter', OSRM = 'https://routing.openstreetmap.de/routed-';
  var CATS = [
    ['Restaurants', ['amenity=restaurant'], 'restaurant pizzeria essen gastronomie'], ['Cafés', ['amenity=cafe'], 'cafe café kaffee'],
    ['Supermärkte', ['shop=supermarket'], 'supermarkt einkaufen'], ['Hotels', ['tourism=hotel'], 'hotel unterkunft'],
    ['Tankstellen', ['amenity=fuel'], 'tankstelle tanken'], ['Ladesäulen', ['amenity=charging_station'], 'ladesäule ladestation'],
    ['Apotheken', ['amenity=pharmacy'], 'apotheke'], ['Geldautomaten', ['amenity=atm', 'amenity=bank'], 'geldautomat bank'],
    ['Parkplätze', ['amenity=parking'], 'parkplatz parkhaus parken'], ['Ärzte', ['amenity=doctors', 'amenity=hospital'], 'arzt krankenhaus'],
    ['Museen', ['tourism=museum'], 'museum'], ['Haltestellen', ['railway=station', 'highway=bus_stop'], 'haltestelle bahnhof bus']
  ];
  var TYPES = { restaurant: 'Restaurant', cafe: 'Café', supermarket: 'Supermarkt', hotel: 'Hotel', fuel: 'Tankstelle', charging_station: 'Ladesäule', pharmacy: 'Apotheke', atm: 'Geldautomat', bank: 'Bank', parking: 'Parkplatz', doctors: 'Arztpraxis', hospital: 'Krankenhaus', museum: 'Museum', station: 'Bahnhof', bus_stop: 'Bushaltestelle', city: 'Stadt', town: 'Stadt', village: 'Ort', suburb: 'Stadtteil', street: 'Straße', house: 'Adresse', residential: 'Straße', square: 'Platz', school: 'Schule', university: 'Universität', park: 'Park', attraction: 'Sehenswürdigkeit', bakery: 'Bäckerei', fast_food: 'Schnellimbiss', bar: 'Bar', pub: 'Kneipe', cinema: 'Kino', theatre: 'Theater', aerodrome: 'Flughafen', country: 'Land', state: 'Bundesland', county: 'Landkreis', townhall: 'Rathaus', place_of_worship: 'Gotteshaus' };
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
    return { id: 'o' + p.osm_type + p.osm_id, name: p.name || street || town || 'Ort', type: TYPES[p.osm_value] || TYPES[p.type] || '', address: address, lat: c[1], lng: c[0], extent: p.extent };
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
  function padding() { still = Date.now() + 1200; return innerWidth > 760 ? { paddingTopLeft: [430, 90], paddingBottomRight: [60, 40] } : { paddingTopLeft: [30, 120], paddingBottomRight: [30, innerHeight * 0.48] }; }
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
    row('locate', p.lat.toFixed(5) + ', ' + p.lng.toFixed(5));
    var status = p.open === true ? '<span class="serp-status open">Geöffnet</span>' : p.open === false ? '<span class="serp-status closed">Geschlossen</span>' : '';
    open((listState ? '<button class="mp-back" data-do="back">' + svg('left') + 'Ergebnisse</button>' : '') +
      '<div class="mp-hero"' + (https(p.image) ? ' style="background-image:url(&quot;' + esc(encodeURI(p.image)) + '&quot;)"' : '') + '>' + (p.image ? '' : svg(p.biz ? 'store' : 'map')) + '</div>' +
      '<div class="mp-head"><h2>' + esc(p.name) + '</h2><div class="mp-line">' + stars(p) + (p.type ? '<span>' + esc(p.type) + '</span>' : '') + status + (me ? '<span>' + dist(km(me, p)) + '</span>' : '') + '</div></div>' +
      '<div class="mp-acts"><button data-do="route" class="main">' + svg('route') + '<b>Route</b></button><button data-do="save" class="' + (isSaved(p) ? 'on' : '') + '">' + svg('star') + '<b>' + (isSaved(p) ? 'Gemerkt' : 'Merken') + '</b></button><button data-do="near">' + svg('search') + '<b>Umgebung</b></button><button data-do="share">' + svg('share') + '<b>Teilen</b></button></div>' +
      (p.text ? '<p class="mp-text">' + esc(p.text) + '</p>' : '') + '<ul class="mp-rows">' + rows + '</ul>' +
      (p.review ? '<blockquote class="mp-quote">„' + esc(p.review) + '“</blockquote>' : '') + (p.url ? '<a class="ios-btn ios-btn-blue mp-wide" href="' + esc(p.url) + '">Profil und Bewertungen</a>' : ''));
    input.value = p.name; showClear();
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
    if (cat) { nearby(cat); return; }
    open('<p class="mp-text">Suche „' + esc(q) + '“ …</p>');
    photon(q, 12).catch(function () { return []; }).then(function (found) {
      var all = own.concat(found);
      if (all.length === 1 || (all.length && !own.length && found[0].name.toLowerCase() === q.toLowerCase() && found[0].extent)) showPlace(all[0]);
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
    var box = document.createElement('div'); box.className = 'mp-menu';
    [['Route hierher', function (p) { route(null, p); }], ['Route von hier', function (p) { route(p, null); }], ['Was ist hier?', whatsHere]].forEach(function (item) {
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
    }, function () { if (!quiet) toast('Dein Standort ist nicht freigegeben. Du kannst ihn im Browser erlauben.'); if (done) done(null); }, { timeout: 10000, enableHighAccuracy: true, maximumAge: 60000 });
  }
  $('mapsNear').onclick = function () { locate(function (p) { if (p) map.setView([p.lat, p.lng], 16); }); };
  function toast(text) { var t = $('mpToast'); t.textContent = text; t.hidden = false; clearTimeout(t._t); t._t = setTimeout(function () { t.hidden = true; }, 4500); }

  /* --- routes --- */
  var trip = { from: null, to: null, mode: store.get('jds-maps-mode', 'car') }, routes = [], chosen = 0, routeRun = 0;
  var MODES = [['car', 'car', 'Auto'], ['bike', 'bike', 'Fahrrad'], ['foot', 'walk', 'Zu Fuß']];
  function time(s) { var m = Math.max(1, Math.round(s / 60)), h = Math.floor(m / 60); return h ? h + ' Std. ' + (m % 60) + ' Min.' : m + ' Min.'; }
  function route(from, to) {
    if (from) trip.from = from; if (to) trip.to = to;
    listState = null; area = null; $('mpArea').hidden = true; if (pin) { map.removeLayer(pin); pin = null; }
    results.clearLayers(); document.body.classList.add('mp-routing');
    open('<div class="mp-route"><div class="mp-modes">' + MODES.map(function (m) { return '<button data-mode="' + m[0] + '" title="' + m[2] + '" aria-label="' + m[2] + '" class="' + (trip.mode === m[0] ? 'on' : '') + '">' + svg(m[1]) + '</button>'; }).join('') + '<button data-do="close" class="mp-x" aria-label="Schließen">' + svg('x') + '</button></div>' +
      '<div class="mp-stops"><div><i class="dot"></i><input id="rFrom" placeholder="Startpunkt wählen" aria-label="Start" autocomplete="off"><div class="mp-suggest" id="rFromS" hidden></div></div><div><i class="dot end"></i><input id="rTo" placeholder="Ziel wählen" aria-label="Ziel" autocomplete="off"><div class="mp-suggest" id="rToS" hidden></div></div><button data-do="swap" aria-label="Start und Ziel tauschen" title="Tauschen">' + svg('swap') + '</button></div></div><div id="rOut"></div>');
    ['from', 'to'].forEach(function (key) {
      var field = $(key === 'from' ? 'rFrom' : 'rTo'); field.value = trip[key] ? trip[key].name : '';
      suggest(field, $(field.id + 'S'), function (p, q) {
        function set(place) { if (!place) return; trip[key] = place; field.value = place.name; calculate(); }
        if (p && p.mine) locate(set);
        else if (p) set(p);
        else if (q) { var c = coordinates(q); if (c) { c.name = q; set(c); } else photon(q, 1).then(function (f) { if (f[0]) set(f[0]); else toast('„' + q + '“ wurde nicht gefunden.'); }).catch(function () { toast('Die Ortssuche antwortet gerade nicht.'); }); }
      }, true);
    });
    if (!trip.from && trip.to) { if (me) { trip.from = me; $('rFrom').value = me.name; } else locate(function (p) { if (p && !trip.from && $('rFrom')) { trip.from = p; $('rFrom').value = p.name; calculate(); } }, true); }
    calculate();
  }
  function calculate() {
    routeLayer.clearLayers(); var out = $('rOut'); if (!out) return;
    if (!trip.from || !trip.to) {
      var only = trip.to || trip.from;
      if (only) { L.marker([only.lat, only.lng], { icon: icon('main') }).addTo(routeLayer); look({ lat: only.lat, lng: only.lng }, 14); }
      out.innerHTML = '<p class="mp-text">Wähle Start und Ziel. Rechtsklick oder langes Drücken auf die Karte geht auch.</p>'; return;
    }
    var run = ++routeRun; out.innerHTML = '<p class="mp-text">Route wird berechnet …</p>';
    getJSON(OSRM + trip.mode + '/route/v1/driving/' + [trip.from, trip.to].map(function (p) { return p.lng.toFixed(6) + ',' + p.lat.toFixed(6); }).join(';') + '?overview=full&geometries=geojson&steps=true&alternatives=true')
      .then(function (d) { if (run !== routeRun) return; if (d.code !== 'Ok' || !d.routes.length) throw new Error(); routes = d.routes; chosen = 0; drawRoute(true); })
      .catch(function () { if (run === routeRun && $('rOut')) $('rOut').innerHTML = '<p class="mp-text">Für diese Strecke wurde keine Route gefunden.</p>'; });
  }
  var TURN = { left: 'links', right: 'rechts', 'slight left': 'leicht links', 'slight right': 'leicht rechts', 'sharp left': 'scharf links', 'sharp right': 'scharf rechts', straight: 'geradeaus' };
  function say(s) {
    var m = s.maneuver, t = TURN[m.modifier] || 'geradeaus', on = s.name || s.ref ? ' auf ' + (s.name || s.ref) : '';
    if (m.type === 'depart') return 'Starte' + on;
    if (m.type === 'arrive') return 'Ziel erreicht' + (m.modifier === 'left' ? ', es liegt links' : m.modifier === 'right' ? ', es liegt rechts' : '');
    if (m.type === 'roundabout' || m.type === 'rotary') return 'Im Kreisverkehr' + (m.exit ? ' die ' + m.exit + '. Ausfahrt nehmen' : ' weiterfahren') + on;
    if (/exit r/.test(m.type)) return 'Kreisverkehr verlassen' + on;
    if (m.modifier === 'uturn') return 'Wenden' + on;
    if (m.type === 'merge') return 'Einfädeln' + on;
    if (m.type === 'on ramp') return 'Auffahrt ' + t + ' nehmen' + on;
    if (m.type === 'off ramp') return 'Ausfahrt ' + t + ' nehmen' + on;
    if (m.type === 'fork') return (t === 'geradeaus' ? 'Geradeaus halten' : t.charAt(0).toUpperCase() + t.slice(1) + ' halten') + on;
    if (t === 'geradeaus' || m.type === 'new name') return 'Weiter' + (on || ' geradeaus');
    return t.charAt(0).toUpperCase() + t.slice(1) + ' abbiegen' + on;
  }
  function drawRoute(fit) {
    routeLayer.clearLayers();
    routes.map(function (r, i) { return i; }).sort(function (a) { return a === chosen ? 1 : -1; }).forEach(function (i) {
      var line = routes[i].geometry.coordinates.map(function (c) { return [c[1], c[0]]; }), on = i === chosen;
      L.polyline(line, { color: on ? '#0b57d0' : '#7d8794', weight: on ? 9 : 7, opacity: on ? 1 : .5, interactive: false }).addTo(routeLayer);
      L.polyline(line, { color: on ? '#4c8dff' : '#aeb6c1', weight: on ? 5 : 4, dashArray: trip.mode === 'foot' ? '1 9' : null }).on('click', function () { chosen = i; drawRoute(); }).addTo(routeLayer);
    });
    L.circleMarker([trip.from.lat, trip.from.lng], { radius: 7, color: '#333', weight: 3, fillColor: '#fff', fillOpacity: 1 }).addTo(routeLayer);
    L.marker([trip.to.lat, trip.to.lng], { icon: icon('main') }).addTo(routeLayer);
    if (fit) map.fitBounds(routeLayer.getBounds(), padding());
    $('rOut').innerHTML = routes.map(function (r, i) {
      var via = r.legs[0].summary, end = new Date(Date.now() + r.duration * 1000);
      return '<button class="mp-option' + (i === chosen ? ' on' : '') + '" data-r="' + i + '"><b>' + time(r.duration) + '</b><span>' + dist(r.distance / 1000) + '</span><small>' + (via ? 'über ' + esc(via) + ' · ' : '') + 'Ankunft ' + end.toLocaleTimeString('de', { hour: '2-digit', minute: '2-digit' }) + ' Uhr</small></button>';
    }).join('') + '<ol class="mp-steps">' + routes[chosen].legs[0].steps.map(function (s, i) { return '<li><button data-s="' + i + '"><span>' + esc(say(s)) + '</span>' + (s.distance ? '<small>' + dist(s.distance / 1000) + '</small>' : '') + '</button></li>'; }).join('') + '</ol><p class="mp-text"><small>Ohne aktuelle Verkehrslage. Achte auf die Schilder vor Ort.</small></p>';
  }

  /* --- buttons in the panel --- */
  body.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    var d = b.dataset;
    if (d.i !== undefined && b.closest('.mp-list')) showPlace(listState.shown[d.i]);
    else if (d.mode) { trip.mode = d.mode; store.set('jds-maps-mode', d.mode); body.querySelectorAll('[data-mode]').forEach(function (x) { x.classList.toggle('on', x === b); }); calculate(); }
    else if (d.r !== undefined) { chosen = +d.r; drawRoute(); }
    else if (d.s !== undefined) { var at = routes[chosen].legs[0].steps[d.s].maneuver.location; map.setView([at[1], at[0]], 17); }
    else if (d.do === 'close') { trip.from = trip.to = null; close(); }
    else if (d.do === 'swap') { var t = trip.from; trip.from = trip.to; trip.to = t; route(); }
    else if (d.do === 'back') { current = null; if (pin) { map.removeLayer(pin); pin = null; } input.value = listState.title; renderList(true); }
    else if (d.do === 'route') { trip.from = null; route(null, current); }
    else if (d.do === 'near') { var p = current; map.setView([p.lat, p.lng], 15); nearby(CATS[0]); }
    else if (d.do === 'save') {
      var p2 = current, list = saved().filter(function (s) { return s.id !== p2.id; });
      if (list.length === saved().length) list.unshift({ id: p2.id, name: p2.name, type: p2.type, address: p2.address, lat: p2.lat, lng: p2.lng, phone: p2.phone, website: p2.website, url: p2.url });
      store.set('jds-maps-saved', list.slice(0, 200)); showPlace(p2, true);
    } else if (d.do === 'share') {
      var link = location.origin + location.pathname + '?at=' + current.lat.toFixed(6) + ',' + current.lng.toFixed(6) + '&name=' + encodeURIComponent(current.name);
      if (navigator.share) navigator.share({ title: current.name, url: link }).catch(function () {});
      else navigator.clipboard.writeText(link).then(function () { toast('Link kopiert.'); }, function () { prompt('Link zum Kopieren:', link); });
    }
  });
  $('mpRoute').onclick = function () { trip.from = null; trip.to = current; route(); };
  $('mpSaved').onclick = function () { area = null; listState = null; var list = saved(); showList('Gemerkte Orte', list.map(function (p) { return businesses.filter(function (b) { return b.id === p.id; })[0] || p; }), 'Noch nichts gemerkt. Öffne einen Ort und tippe auf „Merken“. Die Liste bleibt in diesem Browser.'); };

  /* --- start --- */
  var view = store.get('jds-maps-view', null), hash = location.hash.match(/^#([\d.]+)\/(-?[\d.]+)\/(-?[\d.]+)$/);
  if (hash) map.setView([+hash[2], +hash[3]], +hash[1]);
  else if (view) map.setView(view.slice(0, 2), view[2]);
  else map.setView([51.1657, 10.4515], innerWidth > 760 ? 6 : 5);
  setLayer(store.get('jds-maps-layer', 'map'));
  map.on('moveend', function () { var c = map.getCenter(), z = map.getZoom(); store.set('jds-maps-view', [c.lat, c.lng, z]); history.replaceState(null, '', '#' + z + '/' + c.lat.toFixed(5) + '/' + c.lng.toFixed(5)); });
  var to = coordinates(INIT.to || ''), at = coordinates(INIT.at || '');
  if (to) { to.name = INIT.name || INIT.to; route(null, to); }
  else if (at) { at.name = INIT.name; whatsHere(at); }
  else if (INIT.q) { input.value = INIT.q; var own = local(INIT.q); if (own.length === 1) showPlace(own[0]); else if (own.length) showList(INIT.q, own); else search(INIT.q); }
  else if (INIT.cat || INIT.open || INIT.rating) showList(INIT.cat || 'Unternehmen', INIT.cat ? businesses.filter(function (p) { return p.type === INIT.cat; }) : businesses);
  showClear();
})();
