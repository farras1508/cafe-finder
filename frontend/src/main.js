import "@fontsource-variable/dm-sans";
import "@fontsource-variable/fraunces";
import "./style.css";

import * as api from "./api.js";
import { fillIcons, icon } from "./icons.js";
import { distanceFromMapCentre, focusCafe, getMapCentre, initMap, scoreColour, showCafes, showSearchArea } from "./map.js";

const DEFAULT_CENTRE = { lat: -6.8915, lng: 107.6107 }; // Dago, Bandung
const DEFAULT_WEIGHTS = { w_quality: 0.2, w_distance: 0.35, w_open: 0.15, w_pref: 0.3 };
const phone = window.matchMedia("(max-width: 800px)");
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

const $ = (id) => document.getElementById(id);

const state = {
  where: null,                 // {lat, lng} of the last search
  cafes: [],                   // results from the backend, already ranked
  selected: null,              // id of the highlighted cafe
  favourites: new Map(),       // cafe id -> favourite id (needed to delete it)
  votes: JSON.parse(localStorage.getItem("votes") ?? "{}"), // cafe id -> true (thumbs up) / false (thumbs down)
  details: new Map(),          // cafe id -> detail from the backend
  openDetails: new Set(),      // cafe ids whose details are expanded
  pop: null,                   // {id, button} to animate after the next render
};

// ---------- small DOM helper: builds elements without innerHTML (safe for OSM names) ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.filter((c) => c != null && c !== false));
  return node;
}

// ---------- status line and pop-up messages ----------

function setStatus(text, kind = "") {
  $("status").textContent = text;
  $("status").className = `status ${kind}`;
}

function toast(message, kind = "error") {
  const close = el("button", { type: "button", "aria-label": "Dismiss" }, icon("close", 16));
  const box = el("div", { class: `toast ${kind}`, role: "alert" },
    icon(kind === "error" ? "alert" : "cup", 18), el("p", {}, message), close);
  const remove = () => {
    box.classList.add("leaving");
    box.addEventListener("animationend", () => box.remove(), { once: true });
  };
  close.addEventListener("click", remove);
  setTimeout(remove, 6000);
  $("toasts").append(box);
}

// ---------- phone bottom sheet ----------

function setSheet(position) {
  $("panel").dataset.sheet = position; // "peek", "half" or "full"
}

function setupSheet() {
  const panel = $("panel");
  const handle = $("sheet-handle");
  const order = ["peek", "half", "full"];
  let startY = null;
  let startTop = 0;
  let moved = false;

  handle.addEventListener("pointerdown", (event) => {
    if (!phone.matches) return;
    startY = event.clientY;
    startTop = panel.getBoundingClientRect().top;
    moved = false;
    panel.classList.add("dragging");
    handle.setPointerCapture(event.pointerId);
  });
  handle.addEventListener("pointermove", (event) => {
    if (startY === null) return;
    const delta = event.clientY - startY;
    if (Math.abs(delta) > 4) moved = true;
    const sheetTop = window.innerHeight * 0.08; // where the sheet sits when fully open
    const top = Math.max(sheetTop, startTop + delta);
    panel.style.setProperty("--sheet-y", `${top - sheetTop}px`);
  });
  handle.addEventListener("pointerup", (event) => {
    if (startY === null) return;
    panel.classList.remove("dragging");
    panel.style.removeProperty("--sheet-y");
    if (!moved) {
      const current = order.indexOf(panel.dataset.sheet);
      setSheet(order[(current + 1) % order.length]); // a tap: go to the next position
    } else {
      // a drag: snap to the position closest to where you let go
      const visible = window.innerHeight - event.clientY;
      const targets = { peek: 200, half: window.innerHeight * 0.55, full: window.innerHeight * 0.92 };
      const nearest = Object.entries(targets).sort((a, b) => Math.abs(a[1] - visible) - Math.abs(b[1] - visible))[0][0];
      setSheet(nearest);
    }
    startY = null;
  });
}

// ---------- searching ----------

function sortValue() {
  return document.querySelector('input[name="sort"]:checked').value;
}

function options() {
  const opts = {
    radius: $("radius").value,
    open_now: $("f-open").checked,
    wifi: $("f-wifi").checked,
    outdoor: $("f-outdoor").checked,
    sort: sortValue(),
  };
  for (const name of Object.keys(DEFAULT_WEIGHTS)) opts[name] = $(name).value;
  return opts;
}

let latestSearch = 0;

// where = {lat, lng} or {q: "area name"}. quiet = re-rank without zooming or a loading screen.
async function runSearch(where, { quiet = false } = {}) {
  const searchNumber = ++latestSearch;
  if (!quiet) {
    $("welcome").hidden = true;
    setStatus("Finding cafes… the first search in a new area can take up to a minute.", "loading");
    showSkeletons();
    if (phone.matches) setSheet("half");
  }
  try {
    let cafes, centre;
    if (where.q) {
      const result = await api.searchArea({ q: where.q, ...options() });
      ({ cafes, center: centre } = result);
    } else {
      cafes = await api.getCafes({ ...where, ...options() });
      centre = where;
    }
    if (searchNumber !== latestSearch) return; // a newer search started meanwhile: ignore this one
    state.where = { lat: centre.lat, lng: centre.lng };
    state.cafes = cafes;
    if (!quiet) {
      state.selected = null;
      state.openDetails.clear();
      showSearchArea(centre, Number($("radius").value));
    }
    $("search-here").hidden = true;
    render({ animate: !quiet });
  } catch (err) {
    if (searchNumber !== latestSearch) return;
    if (!quiet) {
      $("cafe-list").replaceChildren();
      setStatus("");
      if (!state.where) $("welcome").hidden = false;
    }
    toast(err.message);
  }
}

function rerank() {
  if (state.where) runSearch(state.where, { quiet: true });
}

// ---------- showing results ----------

function visibleCafes() {
  return $("f-saved").checked ? state.cafes.filter((c) => state.favourites.has(c.id)) : state.cafes;
}

function render({ animate = false } = {}) {
  const cafes = visibleCafes();
  const list = $("cafe-list");
  showCafes(cafes, selectCafe, state.selected);
  list.classList.toggle("animate", animate);
  if (cafes.length === 0) {
    const saved = $("f-saved").checked;
    list.replaceChildren(el("li", { class: "empty" },
      icon(saved ? "heart" : "cup", 40),
      el("strong", {}, saved ? "No saved cafes here" : "No cafes match"),
      saved ? "Tap the heart on a cafe to save it." : "Try a bigger radius or fewer filters."));
    setStatus("");
  } else {
    list.replaceChildren(...cafes.map(cafeCard));
    const by = sortValue() === "score" ? "best match" : "distance";
    setStatus(`${cafes.length} cafe${cafes.length === 1 ? "" : "s"} · sorted by ${by}`);
  }
  if (state.selected) highlightCard(state.selected);
  state.pop = null;
}

function showSkeletons() {
  $("cafe-list").classList.remove("animate");
  $("cafe-list").replaceChildren(...[1, 2, 3].map(() => el("li", { class: "card skeleton", "aria-hidden": "true" })));
}

function formatDistance(metres) {
  return metres < 1000 ? `${metres} m` : `${(metres / 1000).toFixed(1)} km`;
}

const OPEN_LABEL = { true: ["open", "Open now"], false: ["closed", "Closed"], null: ["unknown", "Hours unknown"] };

function cafeCard(cafe, index) {
  const saved = state.favourites.has(cafe.id);
  const vote = state.votes[cafe.id];
  const score = Math.round(cafe.score);
  const [openClass, openText] = OPEN_LABEL[cafe.open_now ?? null];
  // Reasons the meta row doesn't already show (e.g. "You saved this", "3 of 4 people liked this").
  const extra = cafe.reasons.slice(cafe.distance_m == null ? 1 : 2);
  const popClass = (name) => (state.pop?.id === cafe.id && state.pop.button === name ? " pop" : "");

  const detailsBox = el("div", { class: "details", hidden: true });
  const detailsBtn = el("button", { type: "button", class: "act more", "aria-expanded": "false",
    onclick: () => toggleDetails(cafe, detailsBox, detailsBtn) }, "Details", icon("chevron", 16));

  const card = el("li", { class: "card", "data-id": cafe.id, style: `--i:${index}` },
    el("div", { class: "card-head" },
      el("div", { class: "card-title" },
        el("span", { class: "rank" }, `#${index + 1}`),
        el("button", { type: "button", class: "name", onclick: () => selectCafe(cafe.id) }, cafe.name),
      ),
      el("div", { class: "ring", style: `--p:${score};--ring:${scoreColour(cafe.score)}`,
        title: scoreTitle(cafe), role: "img", "aria-label": `Match score ${score} out of 100` },
      el("span", { "aria-hidden": "true" }, String(score))),
    ),
    el("div", { class: "meta" },
      cafe.distance_m != null && el("span", { class: "dist" }, icon("pin", 14), formatDistance(cafe.distance_m)),
      el("span", { class: `pill ${openClass}` }, openText),
    ),
    extra.length > 0 && el("p", { class: "why" }, extra.join(" · ")),
    cafe.address && el("p", { class: "address", title: cafe.address }, cafe.address),
    el("div", { class: "tags" },
      cafe.wifi && el("span", { class: "tag" }, icon("wifi", 13), "Wi-Fi"),
      cafe.outdoor_seating && el("span", { class: "tag" }, icon("sun", 13), "Outdoor seating"),
    ),
    el("div", { class: "actions" },
      el("button", { type: "button", class: `act save${popClass("save")}`, "aria-pressed": String(saved),
        onclick: () => toggleSave(cafe) }, icon("heart", 16), saved ? "Saved" : "Save"),
      el("button", { type: "button", class: `act square up${popClass("up")}`, "aria-pressed": String(vote === true),
        "aria-label": "Thumbs up", title: "I like it", onclick: () => vote_(cafe, true) }, icon("thumb-up", 16)),
      el("button", { type: "button", class: `act square down${popClass("down")}`, "aria-pressed": String(vote === false),
        "aria-label": "Thumbs down", title: "Not for me", onclick: () => vote_(cafe, false) }, icon("thumb-down", 16)),
      el("span", { class: "spacer" }),
      detailsBtn,
      el("a", { class: "act square go", href: `https://www.google.com/maps/dir/?api=1&destination=${cafe.lat},${cafe.lng}`,
        target: "_blank", rel: "noopener", "aria-label": `Directions to ${cafe.name}`, title: "Directions" },
      icon("directions", 16)),
    ),
    detailsBox,
  );
  if (state.openDetails.has(cafe.id)) toggleDetails(cafe, detailsBox, detailsBtn);
  return card;
}

function scoreTitle(cafe) {
  const p = cafe.score_parts ?? {};
  return `Match score ${cafe.score}/100 = likes ${p.quality} + distance ${p.distance} + open ${p.open} + your taste ${p.pref}`;
}

function selectCafe(id, { fromMap = false } = {}) {
  state.selected = id;
  highlightCard(id);
  focusCafe(id);
  if (fromMap) {
    if (phone.matches && $("panel").dataset.sheet === "peek") setSheet("half");
    const card = document.querySelector(`.card[data-id="${CSS.escape(id)}"]`);
    card?.scrollIntoView({ behavior: reducedMotion.matches ? "auto" : "smooth", block: "nearest" });
    card?.querySelector(".name")?.focus({ preventScroll: true });
  }
}

function highlightCard(id) {
  for (const card of document.querySelectorAll(".card")) {
    card.classList.toggle("selected", card.dataset.id === id);
  }
}

async function toggleDetails(cafe, box, button) {
  if (!box.hidden) {
    box.hidden = true;
    button.setAttribute("aria-expanded", "false");
    state.openDetails.delete(cafe.id);
    return;
  }
  box.hidden = false;
  button.setAttribute("aria-expanded", "true");
  state.openDetails.add(cafe.id);
  if (!state.details.has(cafe.id)) {
    box.replaceChildren("Loading details…");
    try {
      state.details.set(cafe.id, await api.getCafeDetail(cafe.id));
    } catch (err) {
      box.replaceChildren(`Couldn't load details: ${err.message}`);
      return;
    }
  }
  const d = state.details.get(cafe.id);
  box.replaceChildren(el("dl", {},
    el("dt", {}, "Hours"), el("dd", {}, d.opening_hours ?? "Not listed"),
    d.phone && el("dt", {}, "Phone"), d.phone && el("dd", {}, el("a", { href: `tel:${d.phone}` }, d.phone)),
    d.website && el("dt", {}, "Website"),
    d.website && el("dd", {}, el("a", { href: d.website, target: "_blank", rel: "noopener" }, d.website)),
    d.cuisine && el("dt", {}, "Serves"), d.cuisine && el("dd", {}, d.cuisine.replaceAll(";", ", ")),
  ), el("a", { class: "osm", href: d.osm_url, target: "_blank", rel: "noopener" }, "View or fix on OpenStreetMap ↗"));
}

// ---------- favourites and votes ----------

async function loadFavourites() {
  const favourites = await api.listFavourites();
  state.favourites = new Map(favourites.map((f) => [f.place_id, f.id]));
}

async function toggleSave(cafe) {
  try {
    const favouriteId = state.favourites.get(cafe.id);
    if (favouriteId) {
      await api.removeFavourite(favouriteId);
      state.favourites.delete(cafe.id);
    } else {
      const favourite = await api.addFavourite(cafe.id);
      state.favourites.set(cafe.id, favourite.id);
      state.pop = { id: cafe.id, button: "save" };
    }
    state.selected = cafe.id;
    rerank(); // saving changes "your taste", so the order can change
  } catch (err) {
    toast(err.message);
  }
}

async function vote_(cafe, liked) {
  if (state.votes[cafe.id] === liked) return; // same vote again: nothing new to tell the backend
  try {
    await api.sendFeedback(cafe.id, liked);
    state.votes[cafe.id] = liked;
    localStorage.setItem("votes", JSON.stringify(state.votes));
    state.selected = cafe.id;
    state.pop = { id: cafe.id, button: liked ? "up" : "down" };
    rerank();
  } catch (err) {
    toast(err.message);
  }
}

// ---------- wiring up the controls ----------

function setupWeights() {
  for (const [name, value] of Object.entries(DEFAULT_WEIGHTS)) {
    const slider = $(name);
    const output = slider.nextElementSibling;
    slider.value = value;
    output.textContent = value;
    slider.addEventListener("input", () => { output.textContent = slider.value; });
    slider.addEventListener("change", rerank); // fires when you let go of the slider
  }
  $("reset-weights").addEventListener("click", () => {
    for (const [name, value] of Object.entries(DEFAULT_WEIGHTS)) {
      $(name).value = value;
      $(name).nextElementSibling.textContent = value;
    }
    rerank();
  });
  $("tune-btn").addEventListener("click", () => {
    const open = $("weights").hidden;
    $("weights").hidden = !open;
    $("tune-btn").setAttribute("aria-expanded", String(open));
  });
}

async function searchMyLocation(button) {
  button.classList.add("busy");
  setStatus("Finding your location…", "loading");
  try {
    await runSearch(await api.getUserLocation());
  } catch (err) {
    setStatus("");
    toast(err.message);
  } finally {
    button.classList.remove("busy");
  }
}

$("search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const q = $("area-input").value.trim();
  if (q.length < 2) return toast("Type an area name (at least 2 letters), or use your location.");
  $("area-input").blur(); // closes the keyboard on phones
  runSearch({ q });
});

$("locate-btn").addEventListener("click", () => searchMyLocation($("locate-btn")));
$("welcome-locate").addEventListener("click", () => searchMyLocation($("welcome-locate")));
for (const button of document.querySelectorAll(".suggestion")) {
  button.addEventListener("click", () => {
    $("area-input").value = button.textContent;
    runSearch({ q: button.textContent });
  });
}

$("radius").addEventListener("change", () => state.where && runSearch(state.where));
for (const id of ["f-open", "f-wifi", "f-outdoor"]) $(id).addEventListener("change", rerank);
for (const radio of document.querySelectorAll('input[name="sort"]')) radio.addEventListener("change", rerank);
$("f-saved").addEventListener("change", () => state.where && render({ animate: true }));
$("search-here").addEventListener("click", () => runSearch(getMapCentre()));

// Show "Search this area" once the map has been moved away from the last search.
function onMapMoved() {
  if (!state.where) return;
  const radius = Number($("radius").value);
  $("search-here").hidden = distanceFromMapCentre(state.where) < radius * 0.3;
}

// ---------- start ----------

fillIcons();
setSheet("half"); // phones: start half open, so the welcome message shows
setupSheet();
initMap($("map"), DEFAULT_CENTRE, onMapMoved);
setupWeights();
loadFavourites().catch((err) => toast(err.message));