// map.js: everything Leaflet. The rest of the app never touches Leaflet directly.
import L from "leaflet";
import "leaflet/dist/leaflet.css";

import { iconSvg } from "./icons.js";

// OpenStreetMap's free tiles. style.css tints them to match the app (and darkens them in dark mode).
const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

const phone = window.matchMedia("(max-width: 800px)");
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
// How much of the map (from the left) the floating list covers on big screens: its width + its margin.
const panelCover = () =>
  parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--panel-w")) + 32;

let map;
let areaLayer;   // the search circle
let cafeLayer;   // the cafe pins
let markers = new Map(); // cafe id -> marker
let mapSettled = Promise.resolve(); // resolves when the map has stopped flying
let drawNumber = 0;

export function scoreColour(score) {
  if (score >= 70) return "#2f7d4f"; // green: great match
  if (score >= 55) return "#c27b1c"; // caramel: good match
  return "#8a7f76";                  // grey: the rest
}

export function initMap(element, center, onMoved) {
  map = L.map(element, { zoomControl: false }).setView([center.lat, center.lng], 15);
  L.control.zoom({ position: "bottomright" }).addTo(map);
  L.tileLayer(TILES, { maxZoom: 19, attribution: ATTRIBUTION, className: "map-tiles" }).addTo(map);
  areaLayer = L.layerGroup().addTo(map);
  cafeLayer = L.layerGroup().addTo(map);
  // "dragend" = only when YOU drag the map, not when the app pans to a cafe
  map.on("dragend", () => onMoved(map.getCenter()));
}

// The list panel covers part of the map, so keep things out from under it.
function visiblePadding() {
  if (phone.matches) return { paddingTopLeft: [20, 20], paddingBottomRight: [20, window.innerHeight * 0.45] };
  return { paddingTopLeft: [panelCover() + 20, 40], paddingBottomRight: [40, 40] };
}

// The middle of the part of the map you can actually see (not hidden under the list).
function visibleCentrePoint() {
  const size = map.getSize();
  return phone.matches ? L.point(size.x / 2, (size.y * 0.55) / 2) : L.point((panelCover() + size.x) / 2, size.y / 2);
}

function visibleCentre() {
  return map.containerPointToLatLng(visibleCentrePoint());
}

// Metres between the visible middle of the map and a point (used for "Search this area").
export function distanceFromMapCentre(point) {
  return map.distance(visibleCentre(), [point.lat, point.lng]);
}

export function getMapCentre() {
  const c = visibleCentre();
  return { lat: c.lat, lng: c.lng };
}

export function showSearchArea(center, radius) {
  areaLayer.clearLayers();
  const circle = L.circle([center.lat, center.lng], {
    radius, color: "#8b5a3c", weight: 1.5, dashArray: "6 6", fillColor: "#c27b1c", fillOpacity: 0.05,
    interactive: false,
  }).addTo(areaLayer);
  // Fly there smoothly, but only if the page is on screen (hidden tabs pause animations)
  // and the user hasn't asked their device for less motion. Otherwise jump straight there.
  const bounds = circle.getBounds();
  const jump = () => map.fitBounds(bounds, { ...visiblePadding(), animate: false });
  if (document.visibilityState !== "visible" || reducedMotion.matches) {
    jump();
    mapSettled = Promise.resolve();
    return;
  }
  // Pins added while the map is still flying end up in the wrong place, so wait until it lands.
  mapSettled = new Promise((resolve) => {
    let landed = false;
    map.once("moveend", () => { landed = true; resolve(); });
    // Safety net: if the animation can't run (e.g. the tab was hidden mid-flight), jump straight there.
    setTimeout(() => {
      if (landed) return;
      map.stop();
      jump();
      resolve();
    }, 2000);
  });
  map.flyToBounds(bounds, { ...visiblePadding(), duration: 0.8 });
}

function pinIcon(cafe) {
  return L.divIcon({
    className: "pin-wrap",
    html: `<div class="pin" style="--pin:${scoreColour(cafe.score)}">${iconSvg("cup", 14)}</div>`,
    iconSize: [30, 38],
    iconAnchor: [15, 36],
    tooltipAnchor: [0, -34],
  });
}

export function showCafes(cafes, onSelect, selectedId = null) {
  const thisDraw = ++drawNumber;
  mapSettled.then(() => {
    if (thisDraw !== drawNumber) return; // newer results arrived meanwhile
    cafeLayer.clearLayers();
    markers = new Map();
    for (const cafe of cafes) {
      const marker = L.marker([cafe.lat, cafe.lng], {
        icon: pinIcon(cafe), riseOnHover: true, keyboard: false, zIndexOffset: cafe.id === selectedId ? 1000 : 0,
      })
        .bindTooltip(`<strong>${escapeHtml(cafe.name)}</strong> · ${Math.round(cafe.score)}`,
          { direction: "top", className: "pin-tip" })
        .on("click", () => onSelect(cafe.id, { fromMap: true }))
        .addTo(cafeLayer);
      if (cafe.id === selectedId) marker.getElement()?.classList.add("selected");
      markers.set(cafe.id, marker);
    }
  });
}

export function focusCafe(id) {
  for (const [cafeId, marker] of markers) {
    marker.getElement()?.classList.toggle("selected", cafeId === id);
    marker.setZIndexOffset(cafeId === id ? 1000 : 0);
  }
  const marker = markers.get(id);
  if (!marker) return;
  // Move the pin to the middle of the VISIBLE map (the list covers the rest).
  const offset = map.getSize().divideBy(2).subtract(visibleCentrePoint());
  const target = map.project(marker.getLatLng()).add(offset);
  map.panTo(map.unproject(target), { animate: true, duration: 0.5 });
  marker.openTooltip();
}

// Cafe names come from OpenStreetMap, so never put them into HTML unescaped.
function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}