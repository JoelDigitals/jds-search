/* Look of the JDS map: calm colours, white streets, few symbols. Vector tiles of OpenFreeMap (OpenMapTiles schema). */
window.JDSMapStyle = function (dark) {
  'use strict';
  var files = window.JDSApp ? new URL('./', location.href).href.split('#')[0] : '';
  var c = dark ? {
    land: '#1f2329', town: '#242930', green: '#1f382d', wood: '#1b3128', sand: '#332f26', water: '#0f2a38', building: '#2b3038', edge: '#363c46',
    road: '#3c434e', casing: '#1b1f25', main: '#48505d', fast: '#75673f', fastCasing: '#332e20', path: '#39404a', rail: '#3f4650', border: '#69717d',
    label: '#e3e6ea', small: '#b4bbc6', street: '#a7afbb', halo: '#1f2329', blue: '#6fa9c4', runway: '#2e343d'
  } : {
    land: '#f7f6f3', town: '#f2f1ee', green: '#d2f0d4', wood: '#c6e8cb', sand: '#f8f0d5', water: '#9cd7ea', building: '#eaeaec', edge: '#dcdce0',
    road: '#ffffff', casing: '#dadee4', main: '#ffffff', fast: '#ffe08f', fastCasing: '#eebf57', path: '#ffffff', rail: '#cfd3d9', border: '#a7abb3',
    label: '#2f3337', small: '#5a6068', street: '#686e77', halo: '#ffffff', blue: '#33788f', runway: '#e4e6ea'
  };
  function is() { return ['match', ['get', 'class'], [].slice.call(arguments), true, false]; }
  function zoomed() { return ['interpolate', ['exponential', 1.4], ['zoom']].concat([].slice.call(arguments)); }
  function plus(width) { return width.map(function (v, i) { return i > 3 && i % 2 === 0 ? v * 1.12 + 1.4 : v; }); }
  var name = ['coalesce', ['get', 'name:de'], ['get', 'name:latin'], ['get', 'name']], round = { 'line-cap': 'round', 'line-join': 'round' };
  function fill(id, layer, color, filter, more) { return Object.assign({ id: id, type: 'fill', source: 'map', 'source-layer': layer, paint: { 'fill-color': color, 'fill-antialias': false } }, filter && { filter: filter }, more); }
  function line(id, layer, color, width, filter, more, paint) { return Object.assign({ id: id, type: 'line', source: 'map', 'source-layer': layer, layout: round, paint: Object.assign({ 'line-color': color, 'line-width': width }, paint) }, filter && { filter: filter }, more); }
  function text(id, layer, color, layout, filter, more, paint) {
    return Object.assign({ id: id, type: 'symbol', source: 'map', 'source-layer': layer, layout: Object.assign({ 'text-field': name, 'text-font': ['Noto Sans Regular'], 'text-max-width': 8 }, layout),
      paint: Object.assign({ 'text-color': color, 'text-halo-color': c.halo, 'text-halo-width': 1.4 }, paint) }, filter && { filter: filter }, more);
  }
  var wide = {
    fast: zoomed(5, .7, 8, 1.6, 11, 3, 14, 7, 17, 16, 20, 40), link: zoomed(11, .8, 14, 3.5, 17, 10, 20, 26), main: zoomed(7, .4, 10, 1.3, 13, 3.2, 16, 11, 20, 38),
    middle: zoomed(9, .4, 12, 1.4, 14, 4, 16, 9, 20, 34), minor: zoomed(12, .4, 14, 2.2, 16, 7, 20, 28), service: zoomed(14, .4, 16, 3, 20, 14)
  };
  var fast = ['all', is('motorway'), ['!=', ['get', 'ramp'], 1]], link = ['all', is('motorway', 'trunk', 'primary', 'secondary', 'tertiary'), ['==', ['get', 'ramp'], 1]], main = ['all', is('trunk', 'primary'), ['!=', ['get', 'ramp'], 1]],
    middle = ['all', is('secondary', 'tertiary'), ['!=', ['get', 'ramp'], 1]], minor = is('minor'), service = is('service', 'track');
  function road(id, color, width, filter, minzoom) { return line(id, 'transportation', color, width, filter, { minzoom: minzoom }, ['service', 'path'].indexOf(id) < 0 ? { 'line-opacity': ['case', ['==', ['get', 'brunnel'], 'tunnel'], .45, 1] } : null); }
  return {
    version: 8, sprite: files ? files + 'sprite/ofm' : 'https://tiles.openfreemap.org/sprites/ofm_f384/ofm', glyphs: (files || 'https://tiles.openfreemap.org/') + 'fonts/{fontstack}/{range}.pbf',
    /* The Android app keeps tiles, letters and symbols itself. */
    sources: { map: files ? { type: 'vector', tiles: [files + 'tiles/{z}/{x}/{y}.pbf'], maxzoom: 14, attribution: '<a href="https://openfreemap.org">OpenFreeMap</a> &copy; <a href="https://openmaptiles.org">OpenMapTiles</a> &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' } : { type: 'vector', url: 'https://tiles.openfreemap.org/planet' } },
    layers: [
      { id: 'land', type: 'background', paint: { 'background-color': c.land } },
      fill('town', 'landuse', c.town, is('residential', 'commercial', 'industrial', 'retail')),
      fill('grass', 'landcover', c.green, is('grass')), fill('wood', 'landcover', c.wood, is('wood')), fill('sand', 'landcover', c.sand, is('sand')),
      fill('park', 'park', c.green, null, { minzoom: 9, paint: { 'fill-color': c.green, 'fill-opacity': .55 } }),
      fill('field', 'landuse', c.green, is('cemetery', 'pitch', 'stadium', 'zoo')),
      line('river', 'waterway', c.water, zoomed(8, .6, 12, 1.4, 16, 6, 20, 24)),
      { id: 'water', type: 'fill', source: 'map', 'source-layer': 'water', paint: { 'fill-color': c.water } },
      line('runway', 'aeroway', c.runway, zoomed(10, 1, 14, 14, 18, 90), is('runway', 'taxiway')),
      fill('building', 'building', c.building, null, { minzoom: 14, paint: { 'fill-color': c.building, 'fill-outline-color': c.edge, 'fill-opacity': ['interpolate', ['linear'], ['zoom'], 14, 0, 15, 1] } }),
      line('rail', 'transportation', c.rail, zoomed(9, .5, 14, 1.2, 18, 3), is('rail', 'transit')),
      line('path', 'transportation', dark ? c.path : c.casing, zoomed(15, .8, 18, 3), is('path'), { minzoom: 15 }, { 'line-dasharray': [2, 1.5] }),
      road('service-edge', c.casing, plus(wide.service), service, 15), road('minor-edge', c.casing, plus(wide.minor), minor, 13), road('middle-edge', c.casing, plus(wide.middle), middle, 10),
      road('main-edge', c.casing, plus(wide.main), main, 8), road('link-edge', c.fastCasing, plus(wide.link), link, 12), road('fast-edge', c.fastCasing, plus(wide.fast), fast, 6),
      road('service', c.road, wide.service, service, 15), road('minor', c.road, wide.minor, minor, 12), road('middle', c.main, wide.middle, middle, 9),
      road('main', c.main, wide.main, main, 7), road('link', c.fast, wide.link, link, 11), road('fast', c.fast, wide.fast, fast, 5),
      line('state', 'boundary', c.border, ['interpolate', ['linear'], ['zoom'], 5, .5, 10, 1.2], ['all', ['==', ['get', 'admin_level'], 4], ['!=', ['get', 'maritime'], 1]], { maxzoom: 12 }, { 'line-dasharray': [3, 2], 'line-opacity': .5 }),
      line('country', 'boundary', c.border, ['interpolate', ['linear'], ['zoom'], 3, .7, 10, 2.2], ['all', ['==', ['get', 'admin_level'], 2], ['!=', ['get', 'maritime'], 1]]),
      text('river-name', 'waterway', c.blue, { 'symbol-placement': 'line', 'text-size': 12, 'text-font': ['Noto Sans Italic'], 'symbol-spacing': 400 }, null, { minzoom: 12 }),
      text('lake-name', 'water_name', c.blue, { 'text-size': 12.5, 'text-font': ['Noto Sans Italic'] }, null, { minzoom: 9 }),
      text('street-small', 'transportation_name', c.street, { 'symbol-placement': 'line', 'text-size': 11.5, 'symbol-spacing': 350 }, is('minor', 'service', 'track'), { minzoom: 15 }),
      text('street', 'transportation_name', c.street, { 'symbol-placement': 'line', 'text-size': ['interpolate', ['linear'], ['zoom'], 12, 11, 17, 14], 'symbol-spacing': 400 }, is('primary', 'secondary', 'tertiary', 'trunk'), { minzoom: 12 }),
      text('poi', 'poi', c.small, { 'icon-image': ['get', 'class'], 'icon-size': .9, 'text-anchor': 'top', 'text-offset': [0, .75], 'text-size': 11.5, 'text-max-width': 9 },
        ['all', ['has', 'name'], ['<=', ['get', 'rank'], ['step', ['zoom'], 3, 16, 7, 17, 14, 18, 30]], is('hospital', 'railway', 'museum', 'park', 'castle', 'stadium', 'zoo', 'attraction', 'college', 'town_hall', 'restaurant', 'cafe', 'fast_food', 'grocery', 'lodging', 'fuel', 'pharmacy', 'shop', 'theatre', 'cinema', 'library')], { minzoom: 15 }, { 'icon-opacity': .85 }),
      text('road-number', 'transportation_name', dark ? '#ffffff' : '#333333', { 'text-field': ['to-string', ['get', 'ref']], 'icon-image': ['concat', 'road_', ['get', 'ref_length']], 'icon-rotation-alignment': 'viewport', 'text-rotation-alignment': 'viewport', 'symbol-placement': ['step', ['zoom'], 'point', 11, 'line'], 'symbol-spacing': 320, 'text-size': 10 },
        ['all', ['has', 'ref'], ['<=', ['get', 'ref_length'], 6], ['any', is('motorway'), ['all', is('trunk', 'primary'), ['>=', ['zoom'], 11]]]], { minzoom: 7 }, { 'text-color': '#333333', 'text-halo-width': 0 }),
      text('village', 'place', c.small, { 'text-size': ['interpolate', ['linear'], ['zoom'], 11, 11, 15, 15] }, is('village', 'hamlet', 'suburb', 'quarter', 'neighbourhood'), { minzoom: 11, maxzoom: 17 }),
      text('town-name', 'place', c.label, { 'text-size': ['interpolate', ['linear'], ['zoom'], 7, 11.5, 13, 17] }, is('town'), { minzoom: 7, maxzoom: 16 }),
      text('city', 'place', c.label, { 'text-font': ['Noto Sans Bold'], 'text-size': ['interpolate', ['linear'], ['zoom'], 4, 11.5, 11, 20], 'symbol-sort-key': ['get', 'rank'] }, is('city'), { minzoom: 4, maxzoom: 15 }),
      text('country-name', 'place', c.label, { 'text-font': ['Noto Sans Bold'], 'text-size': ['interpolate', ['linear'], ['zoom'], 2, 11, 7, 17] }, is('country'), { maxzoom: 8 })
    ]
  };
};
