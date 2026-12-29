/* 피프티 FIFTY · 마이선스파 — 통합 방문자 기록판 데이터 (읽기 전용)
 *
 * GET /api/visits
 *   → Apps Script 웹앱(?action=visits)에서 구글시트 기록을 읽어 지표를 계산해 돌려줍니다.
 *   오늘·어제·최근 7일·누적 / 사이트별 / 인기 페이지 TOP 10 / 유입 경로 / 기기·언어 / 최근 14일 추이 / 최근 방문 30건
 *   삭제·수정 기능은 없습니다(읽기 전용). 기록은 시트에만 있습니다.
 */

const VISIT_WEBHOOK_URL = 'https://script.google.com/macros/s/AKfycbxhPV6aZv2n8AQSpBrNTMXQ2HgcWBdNkGdlN_qun5FLTaU8ztwZY85oCeU_fuh1q9EI6Q/exec';
const KST_OFFSET_MS = 9 * 3600 * 1000;

function kstDay(shiftDays) {
  return new Date(Date.now() + KST_OFFSET_MS + (shiftDays || 0) * 86400000).toISOString().slice(0, 10);
}

function kstStamp() {
  return new Date(Date.now() + KST_OFFSET_MS).toISOString().replace('T', ' ').slice(0, 19);
}

function setCors(res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, OPTIONS');
}

async function fetchRows() {
  const url = VISIT_WEBHOOK_URL + '?action=visits&t=' + Date.now();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 9000);
  try {
    const r = await fetch(url, { redirect: 'follow', signal: ctrl.signal });
    const text = await r.text();
    let data;
    try { data = JSON.parse(text); } catch (err) {
      throw new Error('Apps Script 응답을 해석하지 못했습니다 (HTTP ' + r.status + ', ' + text.slice(0, 80).replace(/\s+/g, ' ') + ')');
    }
    if (!data || !data.ok) throw new Error((data && data.error) || 'Apps Script 오류');
    return data;
  } finally {
    clearTimeout(timer);
  }
}

function buildStats(data) {
  const rows = (Array.isArray(data.rows) ? data.rows : []).map((r) => ({
    ts: String(r.ts || ''),
    date: String(r.date || r.ts || '').slice(0, 10),
    site: String(r.site || ''),
    path: String(r.path || '/'),
    ref: String(r.ref || 'direct').toLowerCase(),
    device: String(r.device || ''),
    lang: String(r.lang || ''),
    utm: String(r.utm || '')
  }));
  const totalRecorded = Math.max(Number(data.total) || 0, rows.length);

  const today = kstDay(0);
  const yesterday = kstDay(-1);
  const d7Set = new Set();
  for (let i = 6; i >= 0; i -= 1) d7Set.add(kstDay(-i));
  const dailyMap = {};
  const daily = [];
  for (let i = 13; i >= 0; i -= 1) {
    const d = kstDay(-i);
    dailyMap[d] = { date: d, count: 0, fifty: 0, mysunspa: 0 };
    daily.push(dailyMap[d]);
  }

  const summary = { today: 0, yesterday: 0, d7: 0, total: totalRecorded };
  const bySite = {
    fifty: { today: 0, yesterday: 0, d7: 0, total: 0 },
    mysunspa: { today: 0, yesterday: 0, d7: 0, total: 0 }
  };
  const pageMap = new Map();
  const refMap = new Map();
  const deviceMap = { mobile: 0, desktop: 0, other: 0 };
  const langMap = new Map();
  let d7Count = 0;

  rows.forEach((r) => {
    const site = r.site === 'fifty' || r.site === 'mysunspa' ? r.site : '';
    if (!site) return;
    const isToday = r.date === today;
    const isYesterday = r.date === yesterday;
    const in7 = d7Set.has(r.date);

    if (isToday) summary.today += 1;
    if (isYesterday) summary.yesterday += 1;
    if (in7) summary.d7 += 1;

    const bs = bySite[site];
    bs.total += 1;
    if (isToday) bs.today += 1;
    if (isYesterday) bs.yesterday += 1;
    if (in7) bs.d7 += 1;

    const pk = site + '\u0000' + r.path;
    if (!pageMap.has(pk)) pageMap.set(pk, { site, path: r.path, d7: 0, total: 0 });
    const pg = pageMap.get(pk);
    pg.total += 1;
    if (in7) pg.d7 += 1;

    if (in7) {
      d7Count += 1;
      refMap.set(r.ref, (refMap.get(r.ref) || 0) + 1);
      if (r.device === 'mobile') deviceMap.mobile += 1;
      else if (r.device === 'desktop') deviceMap.desktop += 1;
      else deviceMap.other += 1;
      const lg = r.lang || '(없음)';
      langMap.set(lg, (langMap.get(lg) || 0) + 1);
    }

    if (dailyMap[r.date]) {
      dailyMap[r.date].count += 1;
      dailyMap[r.date][site] += 1;
    }
  });

  const topPages = Array.from(pageMap.values())
    .sort((a, b) => (b.d7 - a.d7) || (b.total - a.total) || a.path.localeCompare(b.path))
    .slice(0, 10);

  const referrers = Array.from(refMap.entries())
    .map(([ref, count]) => ({ ref, count, pct: d7Count ? Math.round((count / d7Count) * 1000) / 10 : 0 }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 12);

  const languages = Array.from(langMap.entries())
    .map(([lang, count]) => ({ lang, count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 6);

  const recent = rows.slice().sort((a, b) => (a.ts < b.ts ? 1 : (a.ts > b.ts ? -1 : 0))).slice(0, 30).map((r) => ({
    ts: r.ts, site: r.site, path: r.path, ref: r.ref, device: r.device, lang: r.lang, utm: r.utm
  }));

  return {
    ok: true,
    generated_at_kst: kstStamp(),
    today_kst: today,
    summary,
    by_site: bySite,
    top_pages: topPages,
    referrers,
    devices: { mobile: deviceMap.mobile, desktop: deviceMap.desktop, other: deviceMap.other, d7: d7Count },
    languages,
    daily,
    recent,
    window: { rows: rows.length, total_recorded: totalRecorded }
  };
}

module.exports = async function handler(req, res) {
  setCors(res);
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader('Content-Type', 'application/json; charset=utf-8');

  if (req.method === 'OPTIONS') { res.status(204).end(); return; }
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.status(405).send(JSON.stringify({ ok: false, error: 'method' }));
    return;
  }

  try {
    const data = await fetchRows();
    res.status(200).send(JSON.stringify(buildStats(data)));
  } catch (err) {
    res.status(502).send(JSON.stringify({ ok: false, error: String((err && err.message) || err) }));
  }
};
