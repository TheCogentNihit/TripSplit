/**
 * Interactive trip route map: stop markers, offline atlas fallback,
 * recommendation layer mounting, and opt-in browser geolocation tracking.
 */

// Read server-serialized stop data from a JSON script node (rendered via Jinja |tojson)
// so untrusted stop text stays inert outside executable JS.
const points = JSON.parse(document.querySelector('#map-data').textContent);
const button = document.querySelector('#locate');
const status = document.querySelector('#gps');
const map = L.map('map').setView([24, 79], 5);
const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 19,
  attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
});
tiles.on('tileerror', () => {
  status.textContent = 'Some basemap tiles are unavailable. Stop markers and spending details are still here.';
});
const route = points.filter(p => p.coords && p.active);
const fitRoute = document.querySelector('#fit-route');
if (route.length) {
  L.polyline(route.map(p => p.coords), { color: '#284685', dashArray: '8 6' }).addTo(map);
  const fit = () => {
    map.closePopup();
    map.fitBounds(route.map(p => p.coords), { padding: [36, 36], maxZoom: 12, animate: false });
  };
  fit();
  fitRoute.hidden = false;
  fitRoute.addEventListener('click', fit);
}
const memories = L.layerGroup().addTo(map);
for (const point of points.filter(p => p.coords)) {
  const detail = document.querySelector('#point-' + point.id);
  /**
   * Expand and scroll to the stop's spending breakdown, announcing it in #gps.
   */
  function inspect() {
    detail.open = true;
    detail.scrollIntoView({ block: 'nearest' });
    status.textContent = `Showing ${point.name} details below.`;
  }
  const markerIndex = Number.isInteger(point.index) && point.index > 0 ? point.index : '•';
  const marker = L.marker(point.coords, {
    title: point.name,
    icon: L.divIcon({
      className: 'stop-marker',
      html: `<span aria-hidden="true">${markerIndex}</span>`,
      iconSize: [30, 30],
    }),
  });
  // Use createElement + textContent rather than HTML strings to prevent XSS in stop labels.
  const label = document.createElement('span');
  label.textContent = `${point.name} · ${point.total}`;
  marker
    .on('add', () => marker.getElement()?.setAttribute('aria-label', point.name))
    .bindTooltip(label, { permanent: true, direction: 'top', offset: [0, -12] })
    .on('click', inspect)
    .addTo(map);
  attachMapPreview(map, marker, () => mapStopPreview(point), [12, 8]);
  if (point.memories) {
    const memoryTitle = `${point.name} memories`;
    const memoryMarker = L.marker(point.coords, {
      title: memoryTitle,
      icon: L.divIcon({
        className: 'pin-marker',
        html: '<span aria-hidden="true">✦</span>',
        iconSize: [24, 24],
        iconAnchor: [-12, 0],
      }),
    });
    memoryMarker
      .on('add', () => memoryMarker.getElement()?.setAttribute('aria-label', memoryTitle))
      .on('click', inspect)
      .addTo(memories);
  }
}

/**
 * Build an accessible, XSS-safe DOM preview card for a trip stop marker.
 * @param {object} point
 * @returns {HTMLElement}
 */
function mapStopPreview(point) {
  // Construct preview nodes with createElement + textContent so stop names cannot inject HTML.
  const article = document.createElement('article');
  const title = document.createElement('h3');
  title.textContent = point.name;
  const summary = document.createElement('p');
  summary.textContent = `${point.total} spent · ${point.memories} ${point.memories === 1 ? 'memory' : 'memories'}`;
  article.append(title, summary);
  const photo = mapPhoto(point.photo);
  if (photo) article.append(photo);
  return article;
}
const offline = L.layerGroup().addTo(map);
fetch('/static/world.json').then(r => r.json()).then(world => {
  L.geoJSON(world, {
    interactive: false,
    style: { color: '#a8b4a3', weight: 1, fillColor: '#edf0df', fillOpacity: 1 },
  }).addTo(offline).bringToBack();
}).catch(() => {
  status.textContent = 'Base map unavailable. Route and spending markers are still visible.';
});
const recommendations = mountMapRecommendations(map);
const layerControl = L.control.layers(
  { 'Offline atlas': offline, 'Online street map': tiles },
  { 'Memory pins': memories, Recommendations: recommendations },
  { collapsed: window.matchMedia('(max-width: 680px)').matches },
).addTo(map);
// Give the collapsed mobile control a visible label alongside its keyboard support.
layerControl.getContainer().querySelector('.leaflet-control-layers-toggle').textContent = 'Layers';
let watch = null;
let dot;
let accuracy;
/**
 * Stop active browser geolocation tracking and remove accuracy overlays.
 */
// Keep coordinates in this page and release the browser watch when the page closes.
function stopWatch() {
  if (watch !== null) navigator.geolocation.clearWatch(watch);
  watch = null;
  button.textContent = 'Locate me';
  if (dot) map.removeLayer(dot);
  if (accuracy) map.removeLayer(accuracy);
}
button.addEventListener('click', () => {
  if (watch !== null) {
    stopWatch();
    status.textContent = 'Location stopped.';
    return;
  }
  if (!navigator.geolocation) {
    status.textContent = 'This browser cannot provide your position.';
    return;
  }
  status.textContent = 'Waiting for location permission…';
  button.textContent = 'Stop location';
  let first = true;
  watch = navigator.geolocation.watchPosition(({ coords }) => {
    const pos = [coords.latitude, coords.longitude];
    if (dot) map.removeLayer(dot);
    if (accuracy) map.removeLayer(accuracy);
    dot = L.circleMarker(pos, { radius: 7, color: '#2157a4', fillOpacity: 1 }).addTo(map);
    accuracy = L.circle(pos, { radius: coords.accuracy, weight: 1 }).addTo(map);
    if (first) {
      map.setView(pos, 14);
      first = false;
    }
    status.textContent = 'Your location · accuracy ' + Math.round(coords.accuracy) + ' m';
  }, () => {
    stopWatch();
    status.textContent = 'Location unavailable. Select a stop below.';
  }, { enableHighAccuracy: true, timeout: 15000 });
});
window.addEventListener('pagehide', stopWatch);
