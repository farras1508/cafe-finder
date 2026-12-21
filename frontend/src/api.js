// api.js: the frontend only ever talks to YOUR backend, never to OpenStreetMap directly.
// In development (npm run dev) the backend is on port 8000. In the built site, the backend
// serves the page itself, so the API is on the same address as the page.
const API = import.meta.env.VITE_API_URL || (import.meta.env.DEV ? "http://localhost:8000" : window.location.origin);
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone; // e.g. "Asia/Jakarta"

// A random ID made once per browser, so favourites and votes belong to "this device".
export function deviceId() {
  let id = localStorage.getItem("deviceId");
  if (!id) {
    id = crypto.randomUUID();
    localStorage.setItem("deviceId", id);
  }
  return id;
}

async function request(path, { method = "GET", params, body } = {}) {
  const url = new URL(path, API);
  for (const [key, value] of Object.entries(params ?? {})) url.searchParams.set(key, value);

  let res;
  try {
    res = await fetch(url, {
      method,
      headers: {
        "X-Device-Id": deviceId(),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error(`Can't reach the backend at ${API}. Is uvicorn running?`);
  }
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data.error === "upstream_failed") {
        message = "OpenStreetMap's cafe data service is busy right now. Please try again in a minute.";
      } else if (typeof data.detail === "string") message = data.detail;
      else if (data.error) message = `${data.error} (${res.status})`;
    } catch { /* body wasn't JSON: keep the default message */ }
    throw new Error(message);
  }
  return res.status === 204 ? null : res.json();
}

export const getCafes = ({ lat, lng, ...options }) =>
  request("/api/cafes", { params: { lat, lng, tz: TZ, ...options } });

export const searchArea = ({ q, ...options }) =>
  request("/api/cafes/search", { params: { q, tz: TZ, ...options } });

export const getCafeDetail = (cafeId) => // cafeId looks like "node/123"
  request(`/api/cafes/${cafeId}`, { params: { tz: TZ } });

export const listFavourites = () => request("/api/favourites");

export const addFavourite = (placeId) =>
  request("/api/favourites", { method: "POST", body: { place_id: placeId } });

export const removeFavourite = (favouriteId) =>
  request(`/api/favourites/${favouriteId}`, { method: "DELETE" });

export const sendFeedback = (placeId, liked) =>
  request("/api/feedback", { method: "POST", body: { place_id: placeId, liked } });

export function getUserLocation() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) return reject(new Error("Your browser can't share its location."));
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude }),
      () => reject(new Error("Couldn't get your location. Allow location access, or type an area instead.")),
      { enableHighAccuracy: true, timeout: 8000 },
    );
  });
}