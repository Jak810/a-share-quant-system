// Qiyun mobile PWA: network-first public app shell with offline fallback.
// Keep this worker when rolling back other frontend files.
const CACHE_PREFIX = "qiyun-mobile-";
const CACHE = "qiyun-mobile-v2";
const SCOPE = new URL(self.registration.scope);
const ROOT = new URL("./", SCOPE).href;
const INDEX = new URL("./index.html", SCOPE).href;
const MANIFEST = new URL("./manifest.webmanifest", SCOPE).href;
const ICON = new URL("./icon.svg", SCOPE).href;
const ASSETS = [INDEX, MANIFEST, ICON];
const NETWORK_TIMEOUT_MS = 4000;

function canonicalAsset(url) {
  const path = url.origin + url.pathname;
  if (path === ROOT || path === INDEX) return INDEX;
  if (path === MANIFEST || path === ICON) return path;
  return null;
}

function isCacheable(response) {
  if (!response || response.status !== 200 || response.type !== "basic") return false;
  const control = (response.headers.get("Cache-Control") || "").toLowerCase();
  return !/(^|,)\s*(private|no-store)(\s|,|=|$)/.test(control);
}

async function fetchPublic(url) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), NETWORK_TIMEOUT_MS);
  try {
    const response = await fetch(url, {
      method: "GET",
      cache: "no-store",
      credentials: "same-origin",
      signal: controller.signal
    });
    const body = await response.arrayBuffer();
    const copy = new Response([204, 205, 304].includes(response.status) ? null : body, {
      status: response.status,
      statusText: response.statusText,
      headers: response.headers
    });
    return {response: copy, cacheable: isCacheable(response)};
  } finally {
    clearTimeout(timer);
  }
}

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const entries = await Promise.all(ASSETS.map(async url => {
      const result = await fetchPublic(url);
      if (!result.cacheable) throw new Error("Cannot precache public asset: " + url);
      return [url, result.response];
    }));
    const cache = await caches.open(CACHE);
    await Promise.all(entries.map(([url, response]) => cache.put(url, response)));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    // jak810.github.io is shared with other project sites; delete only Qiyun caches.
    const keys = await caches.keys();
    await Promise.all(keys
      .filter(key => key.startsWith(CACHE_PREFIX) && key !== CACHE)
      .map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

async function networkFirst(asset) {
  let cachedResponse = async () => {
    try {
      const cache = await caches.open(CACHE);
      return await cache.match(asset);
    } catch (_) {
      return undefined;
    }
  };
  try {
    const result = await fetchPublic(asset);
    if (result.response.status >= 500) {
      const cached = await cachedResponse();
      if (cached) return markOffline(cached);
    }
    if (result.cacheable) {
      try {
        const cache = await caches.open(CACHE);
        await cache.put(asset, result.response.clone());
      } catch (error) {
        console.warn("Qiyun offline cache could not be updated", error);
      }
    }
    return result.response;
  } catch (error) {
    const cached = await cachedResponse();
    if (cached) return markOffline(cached);
    return new Response("Offline and no cached content is available.", {
      status: 503,
      headers: {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"}
    });
  }
}

function markOffline(cached) {
  const headers = new Headers(cached.headers);
  headers.set("X-Qiyun-Cache", "offline");
  return new Response(cached.body, {
    status: cached.status,
    statusText: cached.statusText,
    headers
  });
}

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;
  if (request.headers.has("Authorization") || request.headers.has("Range")) return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  const asset = canonicalAsset(url);
  // Only the public app shell is handled. APIs and all other paths go to the network.
  if (!asset) return;
  if (url.search && asset !== INDEX) return;
  event.respondWith(networkFirst(asset));
});

self.addEventListener("message", event => {
  if (event.data && event.data.type === "QIYUN_SKIP_WAITING") {
    self.skipWaiting();
    return;
  }
  if (event.data && event.data.type === "QIYUN_CACHE_INFO" && event.ports && event.ports[0]) {
    event.ports[0].postMessage({cache: CACHE, strategy: "network-first"});
  }
});
