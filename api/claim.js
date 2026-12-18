/* 마이선소프트 · mysunspa — 사장님 무료 입점 신청 접수 API
 *
 * POST /api/claim   신청 접수
 * GET  /api/claim   어떤 저장 경로가 연결돼 있는지(비밀값 없이 연결 여부만) 확인
 *
 * 이 함수는 "저장됐다"고 거짓말하지 않습니다.
 *   - SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY(또는 SUPABASE_ANON_KEY) 가 있으면 Supabase 테이블에 저장
 *   - RESEND_API_KEY + CLAIM_NOTIFY_EMAIL 이 있으면 담당자에게 메일 발송
 *   - CLAIM_WEBHOOK_URL 이 있으면 그 주소로 JSON 전달(구글 시트·슬랙·노션 등)
 *     (지금 연결된 Apps Script 웹앱은 한 번 받아 기본 시트 + 백업 시트 + 관리자 메일로 이중 저장합니다)
 *   - CLAIM_BACKUP_WEBHOOK_URL 이 있으면 예비 웹훅으로도 같은 JSON을 한 번 더 보냅니다(2차 이중화)
 *   - 아무것도 없으면 200 + remoteSaved:false 로 답하고, 접수번호만 발급합니다.
 *     (화면은 이 값을 보고 "이 기기에 보관" 안내를 띄웁니다)
 */

const TIMEOUT_MS = 7000;

const SECTOR_LABEL = {
  spa: '마사지·스파',
  sauna: '사우나·찜질',
  stay: '숙박·대실',
  beauty: '이발·뷰티',
  etc: '기타'
};

const PLAN_LABEL = {
  free: '무료 기본 입점 (0원)',
  ai: '070 AI 전화응대 무료 체험 포함'
};

function env(name) {
  const value = process.env[name];
  return value && String(value).trim() ? String(value).trim() : '';
}

function config() {
  return {
    supabase: !!(env('SUPABASE_URL') && (env('SUPABASE_SERVICE_ROLE_KEY') || env('SUPABASE_ANON_KEY'))),
    email: !!(env('RESEND_API_KEY') && env('CLAIM_NOTIFY_EMAIL')),
    webhook: !!env('CLAIM_WEBHOOK_URL'),
    backupWebhook: !!env('CLAIM_BACKUP_WEBHOOK_URL')
  };
}

function pad(n) {
  return String(n).padStart(2, '0');
}

function makeReceipt(now) {
  const stamp = String(now.getFullYear()).slice(2) + pad(now.getMonth() + 1) + pad(now.getDate());
  /* MS-YYMMDD-XXXX 에서 4자리 난수(9000가지) 대신
     같은 밀리초에 동시에 들어와도 거의 겹치지 않도록 시각(36진수) 4자 + 영숫자 2자(혼동되는 0·O·1·I 제외)를 씁니다. */
  const timePart = now.getTime().toString(36).toUpperCase().slice(-4);
  const ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  let tail = '';
  for (let i = 0; i < 2; i += 1) tail += ALPHABET.charAt(Math.floor(Math.random() * ALPHABET.length));
  return 'MS-' + stamp + '-' + timePart + tail;
}

function readBody(req) {
  return new Promise((resolve) => {
    if (!req || !req.body) return resolve({});
    if (typeof req.body === 'object') return resolve(req.body);
    try {
      resolve(JSON.parse(String(req.body)));
    } catch (err) {
      resolve({});
    }
  });
}

async function postJson(url, headers, payload) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(url, {
      method: 'POST',
      headers: Object.assign({ 'Content-Type': 'application/json' }, headers),
      body: JSON.stringify(payload),
      signal: controller.signal
    });
    const text = await res.text().catch(() => '');
    return { ok: res.ok, status: res.status, body: text.slice(0, 400) };
  } catch (err) {
    return { ok: false, status: 0, body: String((err && err.message) || err).slice(0, 200) };
  } finally {
    clearTimeout(timer);
  }
}

async function saveToSupabase(record) {
  const base = env('SUPABASE_URL').replace(/\/+$/, '');
  const key = env('SUPABASE_SERVICE_ROLE_KEY') || env('SUPABASE_ANON_KEY');
  const table = env('SUPABASE_CLAIM_TABLE') || 'claim_requests';
  const result = await postJson(
    base + '/rest/v1/' + encodeURIComponent(table),
    {
      apikey: key,
      Authorization: 'Bearer ' + key,
      Prefer: 'return=minimal'
    },
    record
  );
  return { channel: 'supabase', table: table, ...result };
}

async function sendEmail(record) {
  const lines = [
    '[mysunspa] 사장님 무료 입점 신청이 접수되었습니다.',
    '',
    '접수번호 : ' + record.receipt,
    '상호명   : ' + record.name,
    '업종     : ' + (SECTOR_LABEL[record.sector] || record.sector || '-'),
    '주소     : ' + (record.addr || '미입력'),
    '연락처   : ' + record.phone,
    '희망 플랜: ' + (PLAN_LABEL[record.plan] || record.plan || '-'),
    '사업자등록증 : ' + (record.biz_file ? '나중에 제출 (' + record.biz_file + ')' : '나중에 제출'),
    '유입 매장: ' + (record.shop_id || '직접 신청'),
    '접수 시각: ' + record.created_at,
    '',
    '회신은 위 연락처로 부탁드립니다.'
  ];
  const result = await postJson(
    'https://api.resend.com/emails',
    { Authorization: 'Bearer ' + env('RESEND_API_KEY') },
    {
      from: env('CLAIM_FROM_EMAIL') || 'mysunspa <onboarding@resend.dev>',
      to: [env('CLAIM_NOTIFY_EMAIL')],
      subject: '[mysunspa 입점신청] ' + record.name + ' · ' + record.phone + ' · ' + record.receipt,
      text: lines.join('\n')
    }
  );
  return { channel: 'email', ...result };
}

async function sendWebhook(record, url, channel) {
  const result = await postJson(url, {}, {
    type: 'mysunspa.claim',
    record: record
  });
  return { channel: channel || 'webhook', ...result };
}

function validate(body) {
  const errors = {};
  const name = String(body.name || '').trim();
  const digits = String(body.phone || '').replace(/\D/g, '');
  const sector = String(body.sector || 'spa');
  const plan = String(body.plan || 'free');

  if (!name) errors.name = '상호명을 입력해 주세요.';
  else if (name.length > 60) errors.name = '상호명이 너무 깁니다.';

  if (!/^[0-9]{8,11}$/.test(digits) || digits.charAt(0) !== '0') {
    errors.phone = '연락 가능한 전화번호를 입력해 주세요.';
  }
  if (!SECTOR_LABEL[sector]) errors.sector = '업종을 골라 주세요.';
  if (!PLAN_LABEL[plan]) errors.plan = '희망 플랜을 골라 주세요.';
  if (body.consent !== true) errors.consent = '개인정보 수집·이용 동의가 필요합니다.';

  return {
    errors: errors,
    data: {
      name: name.slice(0, 60),
      sector: sector,
      addr: String(body.addr || '').trim().slice(0, 120),
      phone: String(body.phone || '').trim().slice(0, 20),
      plan: plan,
      biz_file: String(body.bizFile || '').slice(0, 200),
      consent: true,
      shop_id: String(body.shopId || '').slice(0, 80),
      source: String(body.source || 'mysunspa-claim').slice(0, 60)
    }
  };
}

module.exports = async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader('Content-Type', 'application/json; charset=utf-8');

  if (req.method === 'GET' || req.method === 'HEAD') {
    const state = config();
    return res.status(200).send(JSON.stringify({
      ok: true,
      service: 'mysunspa-claim',
      configured: state,
      remoteReady: state.supabase || state.email || state.webhook || state.backupWebhook,
      redundancy: {
        appsScript: state.webhook
          ? '기본 시트 + 백업 시트 + 관리자 메일(웹훅 1회 호출로 3곳 기록)'
          : '',
        backupWebhook: state.backupWebhook ? '예비 웹훅 연결됨' : ''
      },
      note: state.supabase || state.email || state.webhook || state.backupWebhook
        ? '원격 접수가 켜져 있습니다.'
        : '원격 저장 경로가 아직 없습니다. SUPABASE_URL/SUPABASE_SERVICE_ROLE_KEY, RESEND_API_KEY/CLAIM_NOTIFY_EMAIL, CLAIM_WEBHOOK_URL 중 하나를 Vercel 환경변수로 넣으면 켜집니다.'
    }));
  }

  if (req.method !== 'POST') {
    res.setHeader('Allow', 'GET, POST');
    return res.status(405).send(JSON.stringify({ ok: false, error: 'method_not_allowed' }));
  }

  let body;
  try {
    body = await readBody(req);
  } catch (err) {
    return res.status(400).send(JSON.stringify({ ok: false, error: 'invalid_body' }));
  }

  // 봇이 아닌 사람의 신청인지 아주 가볍게 거르는 허니팟(값이 채워져 있으면 조용히 성공 응답만)
  if (String(body._hp || '').trim()) {
    return res.status(200).send(JSON.stringify({ ok: true, receipt: makeReceipt(new Date()), remoteSaved: false }));
  }

  const checked = validate(body);
  if (Object.keys(checked.errors).length) {
    return res.status(400).send(JSON.stringify({ ok: false, error: 'validation_failed', fields: checked.errors }));
  }

  const now = new Date();
  const receipt = makeReceipt(now);
  const record = Object.assign(checked.data, {
    receipt: receipt,
    status: 'new',
    created_at: now.toISOString(),
    user_agent: String((req.headers && req.headers['user-agent']) || '').slice(0, 200)
  });

  const state = config();
  const attempts = [];
  if (state.supabase) attempts.push(await saveToSupabase(record));
  if (state.email) attempts.push(await sendEmail(record));
  if (state.webhook) attempts.push(await sendWebhook(record, env('CLAIM_WEBHOOK_URL'), 'webhook'));
  if (state.backupWebhook) attempts.push(await sendWebhook(record, env('CLAIM_BACKUP_WEBHOOK_URL'), 'backup-webhook'));

  const delivered = attempts.filter((a) => a.ok);
  const remoteSaved = delivered.length > 0;

  return res.status(200).send(JSON.stringify({
    ok: true,
    receipt: receipt,
    remoteSaved: remoteSaved,
    delivered: delivered.map((a) => a.channel),
    failed: attempts.filter((a) => !a.ok).map((a) => ({ channel: a.channel, status: a.status })),
    note: remoteSaved
      ? '접수 내용이 원격으로 저장되었습니다.'
      : '원격 저장 경로가 아직 연결되지 않아 접수번호만 발급했습니다. 화면에서 이 기기 보관으로 표시됩니다.'
  }));
};
