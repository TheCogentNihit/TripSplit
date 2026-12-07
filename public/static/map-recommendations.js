(() => {
  const results = document.querySelector('#discovery-map-results');
  if (!results) return;
  try {
    sessionStorage.setItem(`tripsplit.recommendations:${results.dataset.scope}`, results.textContent);
  } catch {
    // The route's recommendations are still available without browser storage.
  }
})();

let previewMarker;
let previewTooltip;

function mountMapRecommendations(map) {
  const data = document.querySelector('#map-recommendation-data');
  const filter = document.querySelector('#recommendation-filter');
  const list = document.querySelector('#recommendation-list');
  const status = document.querySelector('#recommendation-status');
  const recent = readRecentRecommendations(data.dataset.scope);
  const items = new Map();

  for (const item of [...JSON.parse(data.textContent), ...recent]) {
    const location = item.precise && item.coords ? item.coords.join(',') : item.city.toLowerCase();
    const key = `${location}:${item.name.toLowerCase()}`;
    const previous = items.get(key);
    if (!previous) {
      items.set(key, item);
      continue;
    }
    previous.categories = [...new Set([...previous.categories, ...item.categories])];
    previous.saved = previous.saved || item.saved;
    previous.photo ||= item.photo;
    if (!previous.description && item.description) {
      previous.description = item.description;
      previous.generated = item.generated;
    }
  }

  const layer = L.layerGroup().addTo(map);
  const container = map.getContainer();

  function render() {
    layer.clearLayers();
    list.replaceChildren();

    const category = filter.value;
    const shown = [...items.values()].filter(item =>
      !category || (category === 'Saved' ? item.saved : item.categories.includes(category))
    );
    const groups = new Map();

    for (const item of shown) {
      if (!item.coords) continue;
      const key = item.coords.join(',');
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    }

    const markers = new Map();
    for (const group of groups.values()) {
      const [first] = group;
      const precise = group.some(item => item.precise);
      const title = group.length === 1 ? first.name : `${group.length} recommendations near ${first.city}`;
      const icon = L.divIcon({
        className: `recommendation-marker${precise ? '' : ' recommendation-marker-area'}`,
        html: String(group.length),
        iconSize: [28, 28],
        iconAnchor: precise ? [14, 39] : [-9, 31],
        popupAnchor: precise ? [0, -40] : [23, -32],
      });
      const marker = L.marker(first.coords, { icon, title, alt: title, zIndexOffset: 80 }).addTo(layer);
      for (const item of group) markers.set(item, marker);
      const size = map.getSize();
      let popup;
      marker.bindPopup(() => {
        if (popup) return popup;
        popup = document.createElement('div');
        popup.className = 'recommendation-popup';
        group.forEach(item => popup.append(recommendationDetails(item, 'popup')));
        popup.addEventListener('load', () => {
          if (marker.isPopupOpen()) marker.getPopup().update();
        }, { capture: true });
        return popup;
      }, {
        maxHeight: Math.min(250, size.y - 112),
        maxWidth: Math.min(280, size.x - 78),
        autoPanPaddingTopLeft: [14, 70],
        autoPanPaddingBottomRight: [14, 14],
      });
      attachMapPreview(map, marker, () => recommendationPreview(group, title), icon.options.popupAnchor);
    }

    for (const item of shown) {
      const row = document.createElement('li');
      row.append(recommendationDetails(item));
      const marker = markers.get(item);
      if (marker) {
        const show = document.createElement('button');
        show.type = 'button';
        show.textContent = 'Show pin';
        show.setAttribute('aria-label', `Show ${item.name} pin`);
        show.addEventListener('click', () => {
          if (!map.hasLayer(layer)) layer.addTo(map);
          container.scrollIntoView({ block: 'nearest' });
          map.setView(marker.getLatLng(), item.precise ? 15 : 12, { animate: false });
          marker.openPopup();
        });
        row.append(show);
      }
      list.append(row);
    }

    const unmapped = shown.length - markers.size;
    if (!shown.length) {
      status.textContent = category ? 'No recommendations in this category.' : 'Use Discover to find places for this trip.';
    } else {
      status.textContent = `${shown.length} ${shown.length === 1 ? 'recommendation' : 'recommendations'}${unmapped ? ` · ${unmapped} without a map location` : ''}`;
    }
  }

  render();
  filter.addEventListener('change', render);
  if (new URLSearchParams(location.search).has('recommendations')) {
    const bounds = L.latLngBounds(recent.filter(item => item.coords).map(item => item.coords));
    if (bounds.isValid()) map.fitBounds(bounds, { maxZoom: 14, padding: [40, 40], animate: false });
  }
  return layer;
}

function readRecentRecommendations(scope) {
  try {
    const recent = JSON.parse(sessionStorage.getItem(`tripsplit.recommendations:${scope}`) || '[]');
    return Array.isArray(recent) ? recent.filter(item =>
      typeof item?.name === 'string' && typeof item.city === 'string' && Array.isArray(item.categories) &&
      (!item.coords || (Array.isArray(item.coords) && item.coords.length === 2 && item.coords.every(Number.isFinite)))
    ) : [];
  } catch {
    return [];
  }
}

function recommendationPreview(group, title) {
  if (group.length === 1) return recommendationDetails(group[0], 'preview');

  const preview = document.createElement('article');
  const heading = document.createElement('h3');
  heading.textContent = title;
  const names = document.createElement('p');
  names.textContent = group.map(item => item.name).slice(0, 3).join(' · ');
  preview.append(heading, names);
  const photo = mapPhoto(group.find(item => item.photo)?.photo);
  if (photo) preview.append(photo);
  if (group.length > 3) {
    const more = document.createElement('small');
    more.textContent = `+${group.length - 3} more · Select to view all`;
    preview.append(more);
  }
  return preview;
}

function attachMapPreview(map, marker, render, offset) {
  function hide() {
    if (previewMarker !== marker) return;
    previewTooltip.remove();
    previewMarker = undefined;
  }
  function show() {
    if (previewMarker === marker || marker.isPopupOpen()) return;
    const point = map.latLngToContainerPoint(marker.getLatLng()).add(L.point(offset));
    const size = map.getSize();
    let placement = { direction: 'auto', offset };
    if (point.y < 125 || point.y > size.y - 125) {
      const halfWidth = Math.min(124, size.x / 2);
      const center = Math.min(size.x - halfWidth, Math.max(halfWidth, point.x));
      const top = point.y >= size.y / 2;
      placement = { direction: top ? 'top' : 'bottom', offset: [offset[0] + center - point.x, top ? offset[1] : 16] };
    }
    previewTooltip ||= L.tooltip({ className: 'map-place-preview', opacity: 1 });
    L.setOptions(previewTooltip, placement);
    previewTooltip
      .setLatLng(marker.getLatLng())
      .setContent(render())
      .addTo(map);
    previewMarker = marker;
  }
  function bindKeyboard() {
    const element = marker.getElement();
    element?.addEventListener('focus', show);
    element?.addEventListener('blur', hide);
  }
  marker.on('mouseover', show).on('mouseout click popupopen remove', hide).on('add', bindKeyboard);
  bindKeyboard();
}

function mapPhoto(photo, showLinks = false) {
  if (!photo || !/^[a-z-]+\.webp$/.test(photo.filename)) return null;

  const figure = document.createElement('figure');
  figure.className = 'map-place-photo';
  const image = document.createElement('img');
  image.alt = photo.alt;
  image.decoding = 'async';
  image.addEventListener('error', () => figure.remove(), { once: true });
  image.src = `/static/assets/places/${photo.filename}`;
  const caption = document.createElement('figcaption');
  caption.append(`${photo.subject} · `);
  if (showLinks && typeof photo.source === 'string' && photo.source.startsWith('https://commons.wikimedia.org/') &&
      photo.license === 'https://creativecommons.org/licenses/by-sa/4.0/') {
    caption.append(externalMapLink(photo.source, photo.author), ' · ', externalMapLink(photo.license, 'CC BY-SA 4.0'));
  } else {
    caption.append(`${photo.author} · CC BY-SA 4.0`);
  }
  figure.append(image, caption);
  return figure;
}

function externalMapLink(url, label) {
  const link = document.createElement('a');
  link.href = url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  link.textContent = label;
  return link;
}

function recommendationDetails(item, display = 'list') {
  const article = document.createElement('article');
  const title = document.createElement('h3');
  title.textContent = item.name;
  const areaPin = item.coords && !item.precise;
  const location = item.precise ? 'Place pin' : areaPin ? `Area pin · ${item.city}` : 'No map location';
  const area = areaPin && item.area === item.city ? '' : item.area;
  const meta = document.createElement('small');
  meta.textContent = [...item.categories, area, location, item.saved && 'Saved', item.generated && 'AI idea']
    .filter(Boolean).join(' · ');
  article.append(title, meta);

  if (display !== 'list') {
    const figure = mapPhoto(item.photo, display === 'popup');
    if (figure) article.append(figure);
  }
  for (const text of display === 'preview' ? [item.description] : [item.description, item.tip]) {
    if (!text) continue;
    const paragraph = document.createElement('p');
    paragraph.textContent = text;
    article.append(paragraph);
  }

  if (display === 'preview') return article;
  for (const [url, label] of [[item.link, 'Open in Google Maps'], [item.source, 'Guide source']]) {
    if (typeof url !== 'string' || !url.startsWith('https://')) continue;
    article.append(externalMapLink(url, label));
  }
  return article;
}
