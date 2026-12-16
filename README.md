# 마이선소프트 (MySunSoft)

마사지·스파 예약 O2O **`mysunspa`** 를 1호 레퍼런스로 하는 로컬 매장 상생 결제 · AI 전화응대 플랫폼입니다.
이 저장소에는 시연 웹앱 2종, AI 보이스 서버 1종, 기획·설계 문서 3편이 들어 있습니다.

## 구성

| 경로 | 내용 | 성격 |
| --- | --- | --- |
| `/` (`index.html`) | **mysunspa · 보이스 예약** — 위치 기반 실제 영업 매장 리스트, 지역 선택·말 한마디 검색, 매장 상세(코스·빈 방), 070 보이스 AI 통화 연결, 손금 패스 체크인·알림톡 후불·AI 대리 예약 시연 | 정적 웹앱 (빌드 없음) |
| `/erp/` | **마이선 초간편 ERP** — 사장님 장부. "김선생 아로마 12만원 카카오페이"처럼 말로 입력하면 매출/지출로 자동 분류해 장부에 쌓입니다. | 정적 웹앱 (빌드 없음) |
| `/voice-agent-gender-router/` | **070 AI 보이스 서버** — 한국AI통신 Voice Agent SDK 자체 호스팅. 손님의 첫 마디로 성별·톤을 판별해 말투·음성을 고르고, 필요하면 담당자에게 warm transfer(브리핑 whisper)로 연결합니다. | Python 3.9+ |
| `/docs/` | 기획·설계 문서 3편 (아래 참고) | 문서 |

```
mysunsoft/
├─ index.html                # / : mysunspa 보이스 예약 (배너·룸 이미지, 설치 버튼)
├─ icon.png                  # 512×512 앱 아이콘 원본
├─ banner.webp / room.webp   # 배너·룸 이미지 (1200px, WebP)
├─ icons/                    # icon-192 · icon-512 · apple-touch-icon(180)
├─ manifest.webmanifest      # PWA 설치 정보 (standalone · portrait)
├─ sw.js                     # 서비스 워커 (network-first 캐시)
├─ vercel.json               # 정적 배포·헤더 설정
├─ erp/index.html            # /erp/ : 초간편 장부
├─ voice-agent-gender-router/ # 070 AI 보이스 서버 (자체 README 참고)
└─ docs/
   ├─ 마이썬소프트_상생결제_손금패스_API_기획설계서_v2.md
   ├─ 로컬_O2O_후발개발_설계_및_스킬.md
   └─ 사장님_전화응대_전과정_업무플로우.md
```

## 공개 정보와 시연 기능

- 매장 상호·주소·전화·좌표는 **2026-12-15 기준 공개 정보(카카오맵·구글 지도)** 로 확인한 실제 영업 매장입니다.
  2026-12-15 v3.2에서 숙박·모텔·펜션·게스트하우스·단기숙박·대실 매장 86곳과 24시간 찜질방·사우나 6곳을 추가했습니다.
  모두 **비제휴 기본 등록**이며, 가격·빈 방·할인은 각 매장 전화로 확인해야 합니다.
- `070-5237-0744` 는 **공개 시연용 AI 보이스 번호**입니다. 화면의 "보이스 AI 통화" 버튼이 이 번호로 연결합니다.
- 손금 패스 체크인·알림톡 후불·릴레이 쿠폰·070 안심대리·AI 대리 예약은 **플랫폼 시연 기능**이며
  실제 결제·정산·예약이 일어나지 않습니다.
- 실제 키·계정 ID·개인 전화번호는 이 저장소에 포함되어 있지 않습니다. `voice-agent-gender-router/.env.example`
  의 값은 전부 플레이스홀더이며, 실제 값은 `.env`(gitignore 대상)에만 넣습니다.

## 🐰 토끼 비서 홍길동 (음성 검색)

앱(`/`)에 들어오면 오른쪽 아래 토끼 비서 패널이 **자동으로 열립니다**. 인사말("비서 홍길동입니다...")과 함께
`🎙 지금 바로 말로 찾기` 버튼·예시 칩·입력창이 바로 보이고, 버튼 한 번으로 `SpeechRecognition`(ko-KR)이 즉시 시작됩니다.

- 마이크 권한이 이미 허용된 환경에서는 진입 직후 **탭 없이 듣기 상태**로 들어갑니다.
- 브라우저가 자동재생(TTS)·마이크를 막아도 패널은 닫히거나 에러로 보이지 않고, 위 버튼 안내 상태로 남습니다.
- 위치 허용 안내 모달(`#geoModal`)이 떠 있으면 그 모달이 닫힌 **직후**에 패널이 열립니다.
- 인식문은 지역·업종·태그·특가로 파싱해 기존 검색 필터를 그대로 조작합니다(API 비용 0원).

## Vercel 정적 배포

이 저장소는 **빌드 단계 없이 정적 파일 그대로** 배포됩니다.
`vercel.json` 에 `framework: null`, `outputDirectory: "."` 를 지정해 두었습니다.

1. Vercel → **Add New… → Project** → `choiseokbin29/mysunsoft` Import
2. Framework Preset: **Other**, Build Command: **없음**, Output Directory: **`.`** → **Deploy**
3. 배포 주소에서 `/` = mysunspa 보이스 예약, `/erp/` = 초간편 장부

CLI로 배포할 때:

```bash
npx vercel --prod
```

`index.html` 은 루트의 `banner.webp` · `room.webp` 와 `icons/` 안의 아이콘을 상대 경로로 참조하므로,
이미지·아이콘을 함께 배포해야 화면과 홈 화면 아이콘이 정상으로 나옵니다.

## 사장님 무료 입점 신청 (`/claim`)

- **`/claim`** : 사장님 무료 입점 신청 화면 — ① 상호명 ② 업종·주소 ③ 휴대폰 번호 ④ 희망 플랜(`무료 기본 입점 0원` / `070 AI 전화응대 무료 체험 포함`) ⑤ 사업자등록증(선택, 나중에 제출) + 개인정보 수집 동의.
- **진입 경로**: 매장 카드마다 `🏪 이 가게 사장님이신가요? 무료 입점 신청` 링크(상호·주소·전화·업종을 `/claim` 으로 넘겨 자동 채움), 매장 상세 패널의 같은 버튼, 상단 `🏪 사장님 입점`, 목록 아래 배너.
- **주소 검색**: `지역 · 주소` 옆 `🔍 지번·도로명 주소 검색` 버튼 → 카카오(다음) 우편번호 서비스(`t1.kakaocdn.net/mapjsapi/bundle/postcode/prod/postcode.v2.js`, 키 불필요·무료)를 **버튼을 누를 때 지연 로딩**해 검색 레이어를 엽니다. 도로명/지번을 고르면 주소가 자동으로 채워지고 우편번호·지번이 힌트로 표시되며 `상세주소`(층·호) 칸이 나타나 접수 시 주소 뒤에 붙습니다. 검색 없이 동네 이름만 직접 적는 것도 그대로 됩니다. 모바일은 라이브러리가 UA로 판별해 같은 화면 전체 레이어로, 데스크톱은 팝업으로 열립니다. (구 `t1.daumcdn.net` 주소는 카카오 공지로 2026-12-20 종료 예정이라 `t1.kakaocdn.net` 사용)
- **접수 API**: `api/claim.js` (Vercel Serverless). `GET /api/claim` 은 어떤 저장 경로가 켜져 있는지만(비밀값 없이) 알려 줍니다.

### 접수 저장에 필요한 연결 (Vercel 환경변수)

| 환경변수 | 역할 |
| --- | --- |
| `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY`(또는 `SUPABASE_ANON_KEY`) | Supabase 테이블에 접수 저장 (기본 `claim_requests`, `SUPABASE_CLAIM_TABLE` 로 변경) |
| `RESEND_API_KEY` + `CLAIM_NOTIFY_EMAIL` | 접수 내용을 담당자 메일로 발송 (`CLAIM_FROM_EMAIL` 로 발신 주소 지정) |
| `CLAIM_WEBHOOK_URL` | 구글 시트·슬랙·노션 등으로 JSON 전달 |

위 값이 **하나도 없으면** 접수 API는 `remoteSaved:false` 로 답하고, 화면은 `접수번호 발급 · 이 기기(브라우저)에 보관`으로 안내합니다(서버에 저장된 것처럼 표시하지 않음).
환경변수를 넣고 다시 배포하면 같은 화면이 그대로 원격 접수로 바뀝니다.

```sql
-- Supabase 에 붙일 때 필요한 테이블
create table public.claim_requests (
  receipt text primary key,
  name text not null,
  sector text,
  addr text,
  phone text,
  plan text,
  biz_file text,
  status text default 'new',
  shop_id text,
  source text,
  created_at timestamptz default now(),
  user_agent text
);
```

사업자등록증 파일은 아직 업로드하지 않고 파일 이름만 기록합니다(접수 확인 때 담당자가 카톡·문자로 받음). Supabase Storage 를 붙이면 함께 올리도록 넓힐 수 있습니다.

## PWA 설치 (홈 화면에 앱처럼)

- `manifest.webmanifest` + `sw.js` 로 크롬·삼성 인터넷·사파리·엣지에서 **설치 가능한 PWA** 입니다.
- 화면 상단의 **📲 홈 화면에 앱 설치** 버튼이 `beforeinstallprompt` 를 잡아 네이티브 설치 창을 띄우고,
  설치 창이 없는 환경(아이폰 사파리, 카톡·네이버 인앱 브라우저)에서는 단계별 안내 패널로 대신합니다.
- 이미 설치되어 `standalone` 으로 열린 경우 버튼은 자동으로 숨겨집니다.
- 서비스 워커는 **network-first** 라 배포 후 수정 사항이 바로 반영되고, 네트워크가 끊기면 캐시로 응답합니다.

## voice-agent-gender-router (070 AI 보이스 서버)

```bash
cd voice-agent-gender-router
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # 키·계정 ID·담당자 번호를 .env 에만 채웁니다
python server.py --check  # 설정만 검사
python server.py          # Control WS 연결 후 070 번호 수신 대기
python -m unittest discover -s tests -t .   # 62개 단위 테스트 (키 없이 실행)
```

- 첫 마디(F0·톤)를 분석해 `남성/여성 × 차분한/다급한` 을 판정하고, 그에 맞는 인사·말투·음성으로 응대합니다.
- "사장 바꿔줘" 또는 같은 문의 2~3회 미해결 시 담당자에게 warm transfer 하며,
  판정 결과를 브리핑(whisper)으로 담당자에게만 들려줍니다.
- 설계 근거와 확인한 SDK 사실은 `voice-agent-gender-router/docs/verification.md` 에 정리되어 있습니다.

## docs

| 문서 | 내용 |
| --- | --- |
| `마이썬소프트_상생결제_손금패스_API_기획설계서_v2.md` | 상생 결제 · 손금 패스 · AI 전화응대 통합 플랫폼 API 기획·설계서 v2.0 (수익 구조, 규제 검토, 아키텍처·스키마·API, 미확인 항목) |
| `로컬_O2O_후발개발_설계_및_스킬.md` | 로컬 O2O 후발 개발 설계 — 일반 기술(기성 스택)과 핵심 기술의 분리, 로드맵, MVP, 개발 스킬 |
| `사장님_전화응대_전과정_업무플로우.md` | 사장님 전화응대 → 예약 확정 → 방문 체크인 → 시술·결제 → 자동 정산 → 단골 CRM 까지의 전 과정 플로우와 적용 기술 |
