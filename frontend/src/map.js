// map.js: everything Leaflet. The rest of the app never touches Leaflet directly.
import L from "leaflet";
import "leaflet/dist/leaflet.css";

let map;
let areaLayer;   // the search circle
let cafeLayer;   // the cafe pins
let markers = new Map(); // cafe id -> marker

export function scoreColour(score) {
  if (score >= 70) return "#15803d"; // green
  if (score >= 55) return "#d97706"; // amber
  return "#6b7280";                  // grey
}

export function initMap(element, center, onMoved) {
  map = L.map(element).setView([center.lat, center.lng], 15);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map);
  areaLayer = L.layerGroup().addTo(map);
  cafeLayer = L.layerGroup().addTo(map);
  // "dragend" = only when YOU drag the map, not when the app pans to a cafe
  map.on("dragend", () => onMoved(map.getCenter()));
}

// Metres between the middle of the map and a point (used for "Search this area").
export function distanceFromMapCentre(point) {
  return map.distance(map.getCenter(), [point.lat, point.lng]);
}

export function getMapCentre() {
  const c = map.getCenter();
  return { lat: c.lat, lng: c.lng };
}

export function showSearchArea(center, radius) {
  areaLayer.clearLayers();
  const circle = L.circle([center.lat, center.lng], {
    radius, color: "#2563eb", weight: 1, fillOpacity: 0.04, interactive: false,
  }).addTo(areaLayer);
  map.fitBounds(circle.getBounds());
}

export function showCafes(cafes, onSelect) {
  cafeLayer.clearLayers();
  markers = new Map();
  for (const cafe of cafes) {
    const marker = L.circleMarker([cafe.lat, cafe.lng], {
      radius: 8, color: "#fff", weight: 2, fillColor: scoreColour(cafe.score), fillOpacity: 0.95,
    })
      .bindTooltip(`${escapeHtml(cafe.name)} · ${Math.round(cafe.score)}`)
      .on("click", () => onSelect(cafe.id, { fromMap: true }))
      .addTo(cafeLayer);
    markers.set(cafe.id, marker);
  }
}

export function focusCafe(id) {
  for (const [cafeId, marker] of markers) {
    marker.setStyle({ radius: cafeId === id ? 12 : 8, weight: cafeId === id ? 3 : 2 });
  }
  const marker = markers.get(id);
  if (!marker) return;
  marker.bringToFront();
  map.panTo(marker.getLatLng());
  marker.openTooltip();
}

// Cafe names come from OpenStreetMap, so never put them into HTML unescaped.
function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}