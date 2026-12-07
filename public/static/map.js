const points = JSON.parse(document.querySelector('#map-data').textContent);
const map = L.map('map').setView([24,79],5);
const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'});
tiles.on('tileerror',()=>{document.querySelector('#gps').textContent='Some basemap tiles are unavailable. Stop markers and spending details are still here.'});
const route = points.filter(p=>p.coords && p.active);
const fitRoute = document.querySelector('#fit-route');
if(route.length) {
  L.polyline(route.map(p=>p.coords),{color:'#284685',dashArray:'8 6'}).addTo(map);
  const fit = () => {
    map.closePopup();
    map.fitBounds(route.map(p=>p.coords),{padding:[36,36],maxZoom:12,animate:false});
  };
  fit();
  fitRoute.hidden = false;
  fitRoute.addEventListener('click', fit);
}
const memories=L.layerGroup().addTo(map);
for (const point of points.filter(p=>p.coords)) {
  const detail=document.querySelector('#point-'+point.id);
  function inspect(){detail.open=true;detail.scrollIntoView({block:'nearest'});}
  const marker=L.marker(point.coords,{title:point.name,icon:L.divIcon({className:'stop-marker',html:String(point.index || '•'),iconSize:[30,30]})}).addTo(map);
  const label=document.createElement('span');label.textContent=point.name+' · '+point.total;
  marker.bindTooltip(label,{permanent:true,direction:'top',offset:[0,-12]}).on('click',inspect);
  attachMapPreview(map, marker, () => mapStopPreview(point), [12, 8]);
  if(point.memories) L.marker(point.coords,{title:point.name+' memories',icon:L.divIcon({className:'pin-marker',html:'✦',iconSize:[24,24],iconAnchor:[-12,0]})}).addTo(memories).on('click',inspect);
}

function mapStopPreview(point) {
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
const offline=L.layerGroup().addTo(map);
fetch('/static/world.json').then(r=>r.json()).then(world=>{
  L.geoJSON(world,{interactive:false,style:{color:'#a8b4a3',weight:1,fillColor:'#edf0df',fillOpacity:1}}).addTo(offline).bringToBack();
}).catch(()=>{status.textContent='Base map unavailable. Route and spending markers are still visible.';});
const recommendations = mountMapRecommendations(map);
L.control.layers(
  {'Offline atlas':offline,'Online street map':tiles},
  {'Memory pins':memories, Recommendations:recommendations},
  {collapsed:window.matchMedia('(max-width: 680px)').matches},
).addTo(map);
let watch=null, dot, accuracy;
const button=document.querySelector('#locate'), status=document.querySelector('#gps');
function stopWatch(){
  if(watch!==null) navigator.geolocation.clearWatch(watch);
  watch=null; button.textContent='Locate me';
  if(dot)map.removeLayer(dot);if(accuracy)map.removeLayer(accuracy);
}
button.addEventListener('click',()=>{
  if(watch!==null){stopWatch();status.textContent='Location stopped.';return;}
  if(!navigator.geolocation){status.textContent='This browser cannot provide your position.';return;}
  status.textContent='Waiting for location permission…';button.textContent='Stop location';
  let first=true;
  watch=navigator.geolocation.watchPosition(({coords})=>{
    const pos=[coords.latitude,coords.longitude];
    if(dot)map.removeLayer(dot);if(accuracy)map.removeLayer(accuracy);
    dot=L.circleMarker(pos,{radius:7,color:'#2157a4',fillOpacity:1}).addTo(map);
    accuracy=L.circle(pos,{radius:coords.accuracy,weight:1}).addTo(map);
    if(first){map.setView(pos,14);first=false;}
    status.textContent='Your location · accuracy '+Math.round(coords.accuracy)+' m';
  },()=>{stopWatch();status.textContent='Location unavailable. Select a stop below.';},{enableHighAccuracy:true,timeout:15000});
});
window.addEventListener('pagehide',stopWatch);
