import "./style.css";
import * as api from "./api.js";
import { distanceFromMapCentre, focusCafe, getMapCentre, initMap, scoreColour, showCafes, showSearchArea } from "./map.js";

const DEFAULT_CENTRE = { lat: -6.8915, lng: 107.6107 }; // Dago, Bandung
const DEFAULT_WEIGHTS = { w_quality: 0.2, w_distance: 0.35, w_open: 0.15, w_pref: 0.3 };

const $ = (id) => document.getElementById(id);

const state = {
  where: null,                 // {lat, lng} of the last search
  cafes: [],                   // results from the backend, already ranked
  selected: null,              // id of the highlighted cafe
  favourites: new Map(),       // cafe id -> favourite id (needed to delete it)
  votes: JSON.parse(localStorage.getItem("votes") ?? "{}"), // cafe id -> true (👍) / false (👎)
  details: new Map(),          // cafe id -> detail from the backend
  openDetails: new Set(),      // cafe ids whose details are expanded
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

function setStatus(text, kind = "") {
  $("status").textContent = text;
  $("status").className = `status ${kind}`;
}

// ---------- searching ----------

function options() {
  const opts = {
    radius: $("radius").value,
    open_now: $("f-open").checked,
    wifi: $("f-wifi").checked,
    outdoor: $("f-outdoor").checked,
    sort: $("sort").value,
  };
  for (const name of Object.keys(DEFAULT_WEIGHTS)) opts[name] = $(name).value;
  return opts;
}

let latestSearch = 0;

// where = {lat, lng} or {q: "area name"}. quiet = re-rank without zooming or a loading screen.
async function runSearch(where, { quiet = false } = {}) {
  const searchNumber = ++latestSearch;
  if (!quiet) {
    setStatus("Searching… the first search in a new area can take up to a minute.", "loading");
    showSkeletons();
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
    if (!quiet) showSearchArea(centre, Number($("radius").value));
    $("search-here").hidden = true;
    render();
  } catch (err) {
    if (searchNumber !== latestSearch) return;
    if (!quiet) $("cafe-list").replaceChildren();
    setStatus(err.message, "error");
  }
}

function rerank() {
  if (state.where) runSearch(state.where, { quiet: true });
}

// ---------- showing results ----------

function visibleCafes() {
  return $("f-saved").checked ? state.cafes.filter((c) => state.favourites.has(c.id)) : state.cafes;
}

function render() {
  const cafes = visibleCafes();
  showCafes(cafes, selectCafe);
  $("cafe-list").replaceChildren(...cafes.map(cafeCard));
  if (cafes.length === 0) {
    setStatus($("f-saved").checked
      ? "None of your saved cafes are in this area."
      : "No cafes match. Try a bigger radius or fewer filters.");
  } else {
    const by = $("sort").value === "score" ? "best match" : "distance";
    setStatus(`${cafes.length} cafe${cafes.length === 1 ? "" : "s"}, sorted by ${by}.`);
  }
  if (state.selected) highlightCard(state.selected);
}

function showSkeletons() {
  $("cafe-list").replaceChildren(...[1, 2, 3].map(() => el("li", { class: "card skeleton", "aria-hidden": "true" })));
}

function cafeCard(cafe, index) {
  const saved = state.favourites.has(cafe.id);
  const vote = state.votes[cafe.id];
  const detailsBox = el("div", { class: "details", hidden: true });
  const detailsBtn = el("button", { type: "button", "aria-expanded": "false",
    onclick: () => toggleDetails(cafe, detailsBox, detailsBtn) }, "Details");

  const card = el("li", { class: "card", "data-id": cafe.id },
    el("div", { class: "card-head" },
      el("button", { type: "button", class: "name", onclick: () => selectCafe(cafe.id) },
        `${index + 1}. ${cafe.name}`),
      el("span", { class: "score", style: `background:${scoreColour(cafe.score)}`,
        title: scoreTitle(cafe) }, String(Math.round(cafe.score))),
    ),
    el("p", { class: "reasons" }, cafe.reasons.join(" · ")),
    cafe.address && el("p", { class: "address" }, cafe.address),
    el("p", { class: "tags" },
      cafe.wifi && el("span", { class: "tag" }, "Wi-Fi"),
      cafe.outdoor_seating && el("span", { class: "tag" }, "Outdoor seating"),
    ),
    el("div", { class: "actions" },
      el("button", { type: "button", "aria-pressed": String(saved), onclick: () => toggleSave(cafe) },
        saved ? "★ Saved" : "☆ Save"),
      el("button", { type: "button", "aria-pressed": String(vote === true), "aria-label": "Thumbs up",
        onclick: () => vote_(cafe, true) }, "👍"),
      el("button", { type: "button", "aria-pressed": String(vote === false), "aria-label": "Thumbs down",
        onclick: () => vote_(cafe, false) }, "👎"),
      detailsBtn,
      el("a", { href: `https://www.google.com/maps/dir/?api=1&destination=${cafe.lat},${cafe.lng}`,
        target: "_blank", rel: "noopener" }, "Directions"),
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
    const card = document.querySelector(`.card[data-id="${id}"]`);
    card?.scrollIntoView({ behavior: "smooth", block: "nearest" });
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
  ), el("a", { href: d.osm_url, target: "_blank", rel: "noopener" }, "View or fix on OpenStreetMap"));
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
    }
    state.selected = cafe.id;
    rerank(); // saving changes "your taste", so the order can change
  } catch (err) {
    setStatus(err.message, "error");
  }
}

async function vote_(cafe, liked) {
  if (state.votes[cafe.id] === liked) return; // same vote again: nothing new to tell the backend
  try {
    await api.sendFeedback(cafe.id, liked);
    state.votes[cafe.id] = liked;
    localStorage.setItem("votes", JSON.stringify(state.votes));
    state.selected = cafe.id;
    rerank();
  } catch (err) {
    setStatus(err.message, "error");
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
}

$("search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const q = $("area-input").value.trim();
  if (q.length < 2) return setStatus("Type an area name (at least 2 letters), or use your location.", "error");
  runSearch({ q });
});

$("locate-btn").addEventListener("click", async () => {
  setStatus("Finding your location…", "loading");
  try {
    runSearch(await api.getUserLocation());
  } catch (err) {
    setStatus(err.message, "error");
  }
});

$("radius").addEventListener("change", () => state.where && runSearch(state.where));
for (const id of ["f-open", "f-wifi", "f-outdoor", "sort"]) $(id).addEventListener("change", rerank);
$("f-saved").addEventListener("change", () => state.where && render());
$("search-here").addEventListener("click", () => runSearch(getMapCentre()));

// Show "Search this area" once the map has been moved away from the last search.
function onMapMoved() {
  if (!state.where) return;
  const radius = Number($("radius").value);
  $("search-here").hidden = distanceFromMapCentre(state.where) < radius * 0.3;
}

// ---------- start ----------

initMap($("map"), DEFAULT_CENTRE, onMapMoved);
setupWeights();
setStatus("Tap “Use my location” or type an area to find cafes.");
loadFavourites().catch((err) => setStatus(err.message, "error"));