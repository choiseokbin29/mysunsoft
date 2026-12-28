# 마이선스파 TWA (Trusted Web Activity)

`https://mysunspa.vercel.app`를 감싸는 Android 앱입니다.

- 패키지명: `com.mysunsoft.mysunspa`
- 앱 이름: `마이선스파`
- 버전: `1.0.0` (`versionCode 1`)
- compileSdk / targetSdk: `36` / `36` (minSdk `24`)
- 생성: Bubblewrap CLI `1.28.1` 템플릿

## 로컬 빌드 (JDK 17 + Android SDK 36)

```bash
export JAVA_HOME=<JDK 17>
export ANDROID_HOME=<Android SDK: platform 36, build-tools 36.0.0>
printf 'sdk.dir=%s\n' "$ANDROID_HOME" > local.properties
cd twa && ./gradlew --no-daemon clean bundleRelease assembleDebug
```

- `twa/app/build/outputs/bundle/release/app-release.aab` — 미서명 AAB (TWA_KEYSTORE_FILE 등 서명 환경변수가 없을 때)
- `twa/app/build/outputs/apk/debug/app-debug.apk` — debug 키로 서명된 설치용 APK

## GitHub Actions 자동 빌드

워크플로 예시: **`twa/ci-workflow-example.yml`** (`Build TWA AAB (mysunspa)`)

> Pickle의 GitHub App에는 `workflows` 권한이 없어 `.github/workflows/` 아래 파일을 푸시할 수 없습니다.
> 이 파일을 쓰려면 GitHub 웹에서 `.github/workflows/build-twa-aab.yml`로 복사해 올린 뒤 실행하세요 (복사한 뒤에는 이 예시를 지워도 됩니다).

1. GitHub 저장소 → **Actions** 탭 → **Build TWA AAB (mysunspa)** 선택
2. **Run workflow** → `main` 브랜치로 실행
3. 완료 후 실행 결과의 **Artifacts**에서 `mysunspa-twa-<run_number>` 다운로드

### 키스토어 시크릿이 없을 때

자동으로 검증 빌드로 실행됩니다.

- `mysunspa-<version>-<code>-unsigned.aab` — Android App Bundle (미서명, 빌드 검증용이며 Play Console 업로드 불가)
- `mysunspa-<version>-<code>-debug.apk` — 설치해서 테스트할 수 있는 debug 서명 APK

### Play Console 업로드용 정식 서명 빌드

저장소 → **Settings → Secrets and variables → Actions**에 다음 시크릿을 등록합니다.

| 시크릿 | 필수 | 설명 |
| --- | --- | --- |
| `KEYSTORE_BASE64` | 필수 | 업로드 키스토어 파일의 base64 문자열 |
| `KEYSTORE_PASS` | 필수 | 키스토어 비밀번호 |
| `KEY_ALIAS` | 선택 | 키 alias (기본값 `android`) |
| `KEY_PASS` | 선택 | 키 비밀번호 (없으면 `KEYSTORE_PASS` 사용) |

시크릿이 등록되면 같은 워크플로가 자동으로:

- `mysunspa-<version>-<code>-signed.aab` — Play Console 업로드용 서명된 AAB
- `mysunspa-<version>-<code>-signed.apk` — 같은 업로드 키로 서명한 테스트 APK

를 만들어 Artifacts로 올리고, 빌드 로그에 업로드 인증서의 SHA-256 지문을 출력합니다.

> 키스토어 파일과 비밀번호는 저장소에 절대 커밋하지 마세요. `twa/.gitignore`가 `*.keystore`, `*.jks`를 제외합니다.
> 키스토어를 잃어버리면 Play Console 업로드 키를 재설정해야 하므로 별도의 안전한 곳에 백업하세요.

base64 문자열 만들기 (macOS/Linux):

```bash
base64 -i upload-keystore.jks | pbcopy   # macOS
base64 -w 0 upload-keystore.jks           # Linux(출력 복사)
```

## TWA 디지털 자산 링크 (Play Console 등록 후)

앱이 전체화면 TWA로 열리려면 `https://mysunspa.vercel.app/.well-known/assetlinks.json`에
Play App Signing 인증서 지문과 업로드 키 지문을 `delegate_permission/common.handle_all_urls` 관계로
등록해야 합니다. 현재 사이트의 `/.well-known/assetlinks.json`에는 debug 서명 지문 1개만 들어 있으므로, Play Console 등록 후 Play App Signing 지문과 업로드 키 지문으로 교체·배포가 필요합니다.

## 버전 올리기

`twa/twa-manifest.json`의 `appVersion`/`appVersionName`과 `appVersionCode`를 올린 뒤,
`twa/app/build.gradle`의 `versionCode`, `versionName`도 함께 올립니다.
(Bubblewrap CLI의 `update` 명령을 쓸 경우 Android 프로젝트가 재생성되므로 서명 설정을 다시 확인하세요.)
