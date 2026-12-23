/* mysunspa · 마이선스파 — Service Worker
 * - HTML · 화면(navigation): 네트워크 우선(network-first)
 *   → 배포 직후 앱을 열어도 항상 새 index.html 을 먼저 받아 옵니다. (오프라인일 때만 캐시)
 * - 이미지 · 아이콘 · 매니페스트 등 정적 자원: 캐시 우선(cache-first)
 *   → 두 번째 방문부터는 즉시 뜨고, 백그라운드에서 새 파일로 갱신합니다.
 */
const CACHE = 'mysunspa-v26';
const CORE = [
  '/',
  '/index.html',
  '/claim',
  '/download',
  '/privacy',
  '/terms',
  '/delete-account',
  '/manifest.webmanifest',
  '/banner.webp',
  '/room.webp',
  /* 자체 무드 이미지: 업종별 대표 1장씩만 미리 받아 두고, 나머지는 화면에 뜰 때 캐시 */
  '/assets/mood/spa-01.webp',
  '/assets/mood/spa-02.webp',
  '/assets/mood/stay-01.webp',
  '/assets/mood/beauty-01.webp',
  '/assets/mood/barber-01.webp',
  '/assets/mood/driver-01.webp',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/apple-touch-icon.png'
];

function isHTMLRequest(request, url) {
  if (request.mode === 'navigate') return true;
  if (url.pathname === '/' || url.pathname.endsWith('/')) return true;
  if (url.pathname.endsWith('.html')) return true;
  const accept = request.headers.get('accept') || '';
  return accept.includes('text/html');
}

async function networkFirst(request) {
  try {
    const response = await fetch(request);
    if (response && response.ok && response.type === 'basic') {
      const cache = await caches.open(CACHE);
      cache.put(request, response.clone()).catch(() => {});
    }
    return response;
  } catch (error) {
    const cached = await caches.match(request, { ignoreSearch: true });
    if (cached) return cached;
    const shell = await caches.match('/index.html', { ignoreSearch: true });
    if (shell) return shell;
    return new Response(
      '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
      '<body style="font-family:sans-serif;padding:24px;line-height:1.5">' +
      '<h2>지금은 오프라인입니다</h2><p>인터넷에 연결되면 최신 화면으로 자동으로 다시 열립니다.</p></body>',
      { status: 200, headers: { 'Content-Type': 'text/html; charset=utf-8' } }
    );
  }
}

async function cacheFirst(request) {
  const cached = await caches.match(request, { ignoreSearch: true });
  if (cached) {
    fetch(request).then((response) => {
      if (response && response.ok && response.type === 'basic') {
        caches.open(CACHE).then((cache) => cache.put(request, response.clone())).catch(() => {});
      }
    }).catch(() => {});
    return cached;
  }
  const response = await fetch(request);
  if (response && response.ok && response.type === 'basic') {
    const cache = await caches.open(CACHE);
    cache.put(request, response.clone()).catch(() => {});
  }
  return response;
}

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    await Promise.all(CORE.map((url) =>
      cache.add(new Request(url, { cache: 'reload' })).catch(() => {})
    ));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(
      keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))
    );
    await self.clients.claim();
  })());
});

self.addEventListener('message', (event) => {
  if (event.data === 'skip-waiting') self.skipWaiting();
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  /* APK 파일은 서비스 워커 캐시에 넣지 않고 브라우저가 직접 내려받게 둡니다. */
  if (url.pathname.endsWith('.apk')) return;

  event.respondWith(isHTMLRequest(request, url) ? networkFirst(request) : cacheFirst(request));
});
