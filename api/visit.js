/* 피프티 FIFTY · 마이선스파 — 익명 방문 기록 접수 (Vercel Serverless)
 *
 * POST /api/visit  { site:'fifty'|'mysunspa', path, ref, device, lang, utm }
 *   → Google Apps Script 웹앱(방문 기록 배포)으로 전달 → 구글시트 'fifty·mysunspa 방문자 기록'에 영구 저장
 *
 * 원칙
 *   - IP 주소 원문·쿠키는 기록하지 않습니다 (요청 본문의 익명 항목만 전달).
 *   - 방문자 화면에는 어떤 경우에도 영향이 없도록 항상 빠르게 200으로 답합니다.
 *   - 웹앱 주소는 방문자 화면에 노출되지 않고 서버에서만 씁니다.
 */

const VISIT_WEBHOOK_URL = 'https://script.google.com/macros/s/AKfycbxhPV6aZv2n8AQSpBrNTMXQ2HgcWBdNkGdlN_qun5FLTaU8ztwZY85oCeU_fuh1q9EI6Q/exec';
const ALLOW_ORIGINS = [
  'https://fifty-liard.vercel.app',
  'https://mysunspa.vercel.app',
  'https://mysunsoft-q58z.vercel.app'
];
const MAX_BODY = 4096;

function setCors(req, res) {
  const origin = String((req.headers && req.headers.origin) || '');
  const allow = ALLOW_ORIGINS.indexOf(origin) > -1 ? origin : '*';
  res.setHeader('Access-Control-Allow-Origin', allow);
  res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');
  res.setHeader('Vary', 'Origin');
}

function clean(value, max, fallback) {
  const s = String(value == null ? '' : value)
    .replace(/[\u0000-\u001f\u007f]/g, '')
    .trim()
    .slice(0, max);
  return s || (fallback || '');
}

function readBody(req) {
  return new Promise((resolve) => {
    if (req.body && typeof req.body === 'object' && !Buffer.isBuffer(req.body)) {
      return resolve(req.body);
    }
    if (typeof req.body === 'string') {
      try { return resolve(JSON.parse(req.body)); } catch (err) { return resolve({}); }
    }
    if (Buffer.isBuffer(req.body)) {
      try { return resolve(JSON.parse(req.body.toString('utf8'))); } catch (err) { return resolve({}); }
    }
    let data = '';
    let done = false;
    const finish = (obj) => { if (!done) { done = true; resolve(obj); } };
    req.on('data', (chunk) => {
      data += chunk;
      if (data.length > MAX_BODY) { finish({}); try { req.destroy(); } catch (err) {} }
    });
    req.on('end', () => { try { finish(JSON.parse(data)); } catch (err) { finish({}); } });
    req.on('error', () => finish({}));
    setTimeout(() => finish({}), 1500);
  });
}

function normalize(body) {
  const site = clean(body.site, 16).toLowerCase();
  if (site !== 'fifty' && site !== 'mysunspa') return null;
  let path = clean(body.path, 300, '/');
  if (path.charAt(0) !== '/') path = '/' + path;
  const ref = clean(body.ref, 80, 'direct').toLowerCase().replace(/[^a-z0-9._:-]/g, '') || 'direct';
  let device = clean(body.device, 10).toLowerCase();
  if (device !== 'mobile' && device !== 'desktop') device = 'desktop';
  const lang = clean(body.lang, 16).replace(/[^a-zA-Z0-9_-]/g, '');
  const utm = clean(body.utm, 60).toLowerCase().replace(/[^a-z0-9._-]/g, '');
  return { type: 'visit', site, path, ref, device, lang, utm };
}

module.exports = async function handler(req, res) {
  setCors(req, res);
  res.setHeader('Cache-Control', 'no-store');

  if (req.method === 'OPTIONS') { res.status(204).end(); return; }
  if (req.method !== 'POST') {
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    res.status(405).send(JSON.stringify({ ok: false, error: 'method' }));
    return;
  }

  let ok = false;
  try {
    const body = await readBody(req);
    const payload = normalize(body);
    if (payload) {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 8000);
      try {
        await fetch(VISIT_WEBHOOK_URL, {
          method: 'POST',
          headers: { 'Content-Type': 'text/plain;charset=utf-8' },
          body: JSON.stringify(payload),
          redirect: 'follow',
          signal: ctrl.signal
        });
        ok = true;
      } catch (err) {
        console.error('visit forward failed:', (err && err.message) || err);
      } finally {
        clearTimeout(timer);
      }
    }
  } catch (err) {
    console.error('visit handler error:', (err && err.message) || err);
  }

  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.status(200).send(JSON.stringify({ ok: ok }));
};
