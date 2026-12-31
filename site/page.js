import * as maplibregl from './maplibre/maplibre-gl.mjs';
import { Models, STATUS, FIT, HEIGHT } from './models.js';
import { Trees } from './trees.js';

const $ = (id) => document.getElementById(id);
const REPO = 'https://github.com/jakaskerjanc/slovenia-lidar-roofs-and-trees';
// [longitude, latitude, zoom, bearing]
const PLACES = {
  'Ljubljana, old town': [14.5075, 46.0497, 16.6, -30],
  'Piran': [13.5683, 45.5283, 16.8, 20],
  'Mengeš': [14.572, 46.165, 16.3, 0],
  'Ljutomer': [16.197, 46.519, 16.3, 0],
  'Radeče': [15.183, 46.067, 16.3, 0],
  'Lovrenc na Pohorju': [15.393, 46.541, 16.3, 0],
  'Stara Fužina, Bohinj': [13.892, 46.288, 16.5, 0],
  'Dobrovo, Brda': [13.526, 45.997, 16.5, 0],
};
const MIN_ZOOM = 14;

const [index, style] = await Promise.all([
  fetch('models/index.json').then((r) => r.json()),
  fetch('https://tiles.openfreemap.org/styles/positron').then((r) => r.json()),
]).catch((e) => { $('note').textContent = 'The map did not load. Try again in a moment.'; throw e; });

const total = index.chunks.reduce((n, c) => n + Object.values(c.squares).reduce((m, s) => m + s.models, 0), 0);
const planted = index.trees?.tiles.length > 0;
$('count').textContent = `${total.toLocaleString('en')} models${planted ? ` and ${(index.trees.count / 1e6).toFixed(1)} million trees` : ''}, in the outlined squares.`;
$('trees').parentElement.hidden = !planted;

const first = PLACES['Ljubljana, old town'];
const map = new maplibregl.Map({
  container: 'map', style, hash: true, maxPitch: 80, center: first.slice(0, 2), zoom: first[2], bearing: first[3], pitch: 58,
  canvasContextAttributes: { antialias: true }, attributionControl: false,
});
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right');
map.addControl(new maplibregl.AttributionControl({
  compact: false,
  customAttribution: `Scan: GURS, CC BY 4.0 (copy by Flai) · Outlines: EUBUCCO, ODbL · <a href="${REPO}">Source and data</a>`,
}));

const failed = new Set();
const report = (what) => (bad) => {
  if (bad) failed.add(what); else failed.delete(what);
  $('note').textContent = failed.size ? `Some ${[...failed].join(' and ')} did not load. Move the map to try again.` : '';
};
const models = new Models(maplibregl, index, () => map.triggerRepaint(), report('models'));
const trees = new Trees(maplibregl, index.trees?.tiles ?? [], () => map.triggerRepaint(), report('trees'));

map.on('load', () => {
  const labels = map.getStyle().layers.find((l) => l.type === 'symbol')?.id;
  // The map's own 3D buildings would stand inside the models.
  for (const l of map.getStyle().layers) if (l.type === 'fill-extrusion') map.setLayoutProperty(l.id, 'visibility', 'none');
  map.addSource('aerial', {
    type: 'raster', tileSize: 256, maxzoom: 19, attribution: 'Aerial photo: Esri, Maxar, Earthstar Geographics',
    tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'],
  });
  map.addLayer({ id: 'aerial', type: 'raster', source: 'aerial', layout: { visibility: 'none' } }, labels);
  map.addSource('chunks', { type: 'geojson', data: { type: 'FeatureCollection', features: index.chunks.map((c) => (
    { type: 'Feature', properties: { name: c.name }, geometry: { type: 'Polygon', coordinates: [c.edge] } })) } });
  map.addLayer({ id: 'chunks', type: 'fill', source: 'chunks', maxzoom: MIN_ZOOM, paint: { 'fill-color': '#a94a33', 'fill-opacity': 0.18 } }, labels);
  map.addLayer({ id: 'chunk-edges', type: 'line', source: 'chunks', paint: { 'line-color': '#a94a33', 'line-width': 1.2, 'line-opacity': 0.7 } }, labels);
  // Street names lie on the ground, so under the models; names of places stay on top.
  const names = map.getStyle().layers.filter((l) => l.type === 'symbol' && l.layout?.['symbol-placement'] !== 'line' && /place|city|town|village|country|state/.test(l.id));
  map.addLayer(models, names[0]?.id);
  map.addLayer(trees, names[0]?.id);
  refresh();
});

function refresh() {
  const near = map.getZoom() >= MIN_ZOOM;
  models.want(near && $('models').checked ? map.getBounds() : null, map.getCenter());
  trees.want(near && $('trees').checked ? map.getBounds() : null, map.getCenter());
  if (!near) $('note').textContent = 'Click an outlined square, or zoom in, to see the models.';
  else if ($('note').textContent.startsWith('Click')) $('note').textContent = '';
}
map.on('moveend', refresh);

map.on('click', async (e) => {
  if (map.getZoom() < MIN_ZOOM) {
    const hit = map.queryRenderedFeatures(e.point, { layers: ['chunks'] })[0];
    if (hit) goToChunk(index.chunks.find((c) => c.name === hit.properties.name));
    return;
  }
  if ($('models').checked) show(await models.pick(e.point, map));
});
map.on('mousemove', 'chunks', () => { map.getCanvas().style.cursor = 'pointer'; });
map.on('mouseleave', 'chunks', () => { map.getCanvas().style.cursor = ''; });

/** To the square of the chunk with most buildings, as its middle is often forest. */
function goToChunk(chunk) {
  const [w, s, e, n] = Object.values(chunk.squares).sort((a, b) => b.models - a.models)[0].box;
  map.flyTo({ center: [(w + e) / 2, (s + n) / 2], zoom: 16, pitch: 58 });
}

const metres = (v, digits = 1) => (v === null ? 'not known' : `${v.toFixed(digits)} m`);
function show(b) {
  models.select(b);
  $('card').hidden = !b;
  if (!b) return;
  const [lon, lat] = b.at, chunk = index.chunks.find((c) => b.square in c.squares);
  $('title').textContent = STATUS[b.status].title;
  const facts = {
    'Height': metres(b.height), 'Highest in the scan': metres(b.scan_height), 'Distance from the scan': metres(b.fit, 2),
    'Ground above the sea': metres(b.ground), 'Floor area': `${Math.round(b.area)} m²`, 'Scan': b.scan.replace('_', ' '), 'ID': b.id,
  };
  $('facts').replaceChildren(...Object.entries(facts).flatMap(([k, v]) => {
    const dt = document.createElement('dt'), dd = document.createElement('dd');
    dt.textContent = k; dd.textContent = v;
    return [dt, dd];
  }));
  const link = (text, href) => Object.assign(document.createElement('a'), { textContent: text, href });
  $('links').replaceChildren(
    link(`CityJSON: ${chunk.name} in cityjson.tar`, `${REPO}/releases`),
    Object.assign(link('Google Maps', `https://www.google.com/maps/@?api=1&map_action=map&basemap=satellite&zoom=20&center=${lat},${lon}`), { target: '_blank', rel: 'noopener' }));
}
$('close').onclick = () => show(null);
addEventListener('keydown', (e) => { if (e.key === 'Escape') show(null); });

for (const name of Object.keys(PLACES)) $('places').add(new Option(name));
$('places').onchange = (e) => {
  const [lon, lat, zoom, bearing] = PLACES[e.target.value] ?? [];
  if (zoom) map.flyTo({ center: [lon, lat], zoom, bearing, pitch: 58 });
  // So that the same place can be chosen again.
  e.target.selectedIndex = 0;
};
$('aerial').onchange = (e) => map.setLayoutProperty('aerial', 'visibility', e.target.checked ? 'visible' : 'none');
$('models').onchange = (e) => { if (!e.target.checked) show(null); refresh(); };
$('trees').onchange = refresh;

function legend(mode) {
  const bar = (scale) => {
    const el = document.createElement('div');
    el.innerHTML = `<div class="bar" style="background:linear-gradient(90deg,${scale.colours.join()})"></div><div class="ends"><span>0 m</span><span>${scale.top} m or more</span></div>`;
    return [el];
  };
  if (mode === 'status') return ['measured', 'uncertain'].map((s) => {
    const el = document.createElement('div');
    el.className = 'key';
    el.innerHTML = `<i style="background:${STATUS[s].colour}"></i>${STATUS[s].text}`;
    return el;
  });
  if (mode === 'plain') return [];
  const out = bar(mode === 'fit' ? FIT : HEIGHT);
  if (mode === 'fit') out.push(Object.assign(document.createElement('div'), { className: 'key', innerHTML: `<i style="background:${FIT.unknown}"></i>not measured` }));
  return out;
}
$('colour').onchange = (e) => { models.colourBy(e.target.value); $('legend').replaceChildren(...legend(e.target.value)); };
// A browser may keep the choice from the last visit.
$('colour').dispatchEvent(new Event('change'));
window.demo = { map, models, trees };
