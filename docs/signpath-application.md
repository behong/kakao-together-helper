# 무료 서명 지원 신청 준비

요청 이해: 유료 결제 없이 SignPath Foundation 지원을 준비하고, 승인되면 소스 출처를 검증한 EXE를 수동 승인으로 서명·재배포한다. 지원 승인을 받은 것처럼 표시하거나 보안 경고를 우회하지 않는다.

상태: **자료·로컬 빌드 검증 완료 / GitHub 워크플로 권한 대기 / 신청 미제출 / 지원 미승인 / 현재 릴리스 미서명**. 기준일은 2026-12-03이다. [신청 페이지](https://signpath.org/apply.html)에서 실제 필드와 필수 동의를 확인했다.

## 준비 상태

| 항목 | 상태 |
| --- | --- |
| 공개 소스·MIT·기존 릴리스·사용 설명 | 제공됨 |
| 삭제 안내·개인정보 안내·서명 정책 | README와 Code signing policy에 추가 |
| EXE 제품명·버전 메타데이터 | 실제 빌드에서 제품명·0.1.3 버전·회사명·파일명 확인, 미서명 상태 유지 |
| 공식 GitHub 호스팅 빌드 및 선택적 서명 | actionlint 1.7.12 구문 검사 통과, 활성화에는 GitHub `workflow` 권한 필요 |
| 인증서 제품명·버전 제약 | XML 준비, SignPath 서버에서의 검증은 승인 후 가능 |
| 검증 가능한 커뮤니티 신뢰도 | 신규 프로젝트로 제한적. 지원 심사에서 불리할 수 있음 |
| 유지보수자 연락처·약관·개인정보 동의 | 사용자 입력과 동의 필요 |
| 계정 다중 인증·GitHub App·서명 승인 역할 | 사용자 계정에서 설정 필요 |

## 신청 양식에 사용할 초안

다음은 실제 신청 항목에 맞춘 영문 초안이다. 개인 연락처는 저장소에 넣지 않는다. 확인되지 않은 사용 실적이나 외부 보안 심사를 주장하지 않는다.

**Project Name:** KakaoTogether Helper

**Repository URL:** https://github.com/behong/kakao-together-helper

**Homepage URL:** https://github.com/behong/kakao-together-helper#readme

**Download URL:** https://github.com/behong/kakao-together-helper/releases/latest

**Privacy Policy URL:** https://github.com/behong/kakao-together-helper/blob/main/docs/code-signing.md

**Wikipedia URL:** Leave blank.

**Tagline:** Windows desktop helper for user-initiated free-heart participation on KakaoTogether.

**Category:** Productivity (offered by the current application form).

**Description:** This unofficial MIT-licensed application runs locally on Windows. Users log in on the official Kakao website, load the visible fundraising list and compare their current/previous-year cheer history. Only an explicit batch-start action begins sequential free-heart clicks through the normal website UI. The program does not process payments, post comments, share content or bypass access restrictions. Platform permission for automation is unconfirmed and is disclosed in the UI and documentation. No user credentials are included in releases. The single-file package contains upstream Python, Playwright and Chromium runtimes with their notices; only the outer application EXE is proposed for signing. Please confirm whether this packaging is acceptable for Foundation signing.

**Reputation:** The public repository was created on 2026-12-03. This is a newly released project without an established community reputation. Source, license, releases and local verification records are public. Tests use local fixtures; there is no claim of independent security certification. GitHub-hosted build preparation is included, but no signed build or Foundation approval exists yet. Please assess whether the project currently meets the reputation requirement.

**Maintainer Type:** Individual maintainer(s).

**Build System:** GitHub Actions after the hosted workflow has been activated and verified. Until then, describe it as prepared, not operational.

**First Name / Last Name / Email:** Enter the maintainer's own contact details directly in the form. Do not substitute the GitHub handle for a legal name without checking the form's requirements.

**Company Name:** Leave blank if applying as an individual.

**Primary Discovery Channel / exact source:** Select the truthful category; the service was found through web research during AI-assisted development. Do not invent a referral.

## 사용자 계정에서 필요한 마지막 단계

실제 신청에는 행동 규정 동의와 개인정보 저장·처리 동의가 포함된다. 별도의 홍보 수신 동의는 필수가 아니므로 임의 선택하지 않는다. 양식에는 reCAPTCHA가 있어 필요한 경우 사용자가 직접 완료한다. [공식 지원 조건](https://signpath.org/terms.html)을 읽은 뒤 제출해야 한다.

무료 지원 승인 후에는 SignPath가 안내한 조직·프로젝트·정책·아티팩트 설정을 GitHub에 연결한다. 계정에서 다중 인증을 설정하고, 필요한 GitHub App 권한은 해당 저장소 범위로 확인한다. 각 릴리스의 서명 요청은 유지보수자가 직접 승인한다.

## 워크플로 설정

`docs/signing/windows-release.yml`을 검토한 뒤 `.github/workflows/windows-release.yml`로 설치한다. GitHub CLI의 현재 인증에는 `workflow` 범위가 없어 추가 인증이 필요하다. 기본 실행의 `request_signing=false`는 빌드 검증만 하며 바이너리를 업로드하지 않는다.

무료 지원 승인 후에만 아래 값을 설정한다. 토큰은 대화·문서·소스에 붙여 넣지 말고 GitHub Actions secret으로 등록한다.

| 종류 | 이름 | 값 |
| --- | --- | --- |
| Secret | `SIGNPATH_API_TOKEN` | SignPath가 허용한 요청 제출용 토큰 |
| Variable | `SIGNPATH_ORGANIZATION_ID` | 지원 조직 ID |
| Variable | `SIGNPATH_PROJECT_SLUG` | 실제 프로젝트 slug |
| Variable | `SIGNPATH_SIGNING_POLICY_SLUG` | 수동 승인·출처 검증을 요구하는 릴리스 정책 slug |
| Variable | `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG` | 검토·등록한 ZIP/EXE 제약 설정 slug |
| Variable | `SIGNPATH_CERTIFICATE_THUMBPRINT` | 승인된 실제 서명 인증서의 Windows thumbprint |
| Variable | `SIGNPATH_FOUNDATION_APPROVED` | 실제 무료 지원 승인 후에만 `true` |
| Variable | `ZERO_SPEND_CONFIRMED` | GitHub 유료 사용 차단 설정을 확인한 후에만 `true` |

이후 `request_signing=true`로 수동 실행한다. 원본 아티팩트를 SignPath에 제출한 뒤 최대 30분간 수동 승인을 기다린다. 반환 EXE는 유효한 Authenticode 서명과 승인된 인증서 thumbprint, 제품명을 검증하고, 서명된 최종 바이트로 체크섬을 다시 계산한다. 아티팩트는 1일 보관하며 무료 할당량과 비용 차단 조건을 먼저 확인해야 한다. 새 릴리스로 게시하는 작업은 결과 검토 후 별도로 진행한다.

소스 기준: [지원 조건](https://signpath.org/terms.html), [공식 GitHub 연동](https://docs.signpath.io/trusted-build-systems/github), [아티팩트 설정 예제](https://docs.signpath.io/artifact-configuration/examples).

## 로컬 검증 기록

수정한 빌드가 기본 테스트 88개 통과·브라우저 선택 테스트 26개 건너뜀으로 완료됐다. Windows에서 생성한 EXE의 제품명 `KakaoTogether Helper`, 제품·파일 버전 `0.1.3`, 회사명 `behong`, 원본 파일명 `KakaoTogetherV2.exe`를 직접 확인했다. 실제 인증서는 포함하지 않았다.

미서명 EXE는 새 서명 검증 스크립트에서 `NotSigned`로 거절됐다. 단일 EXE만 복사한 별도 폴더에서도 창 표시, 포함된 Chromium 실행, 파일 교체 후 외부 프로필 유지가 확인됐다. XML은 구문과 단일 외부 EXE 범위를 검사했으며, SignPath 서버에서의 설정 검증·인증서 서명·서명된 반환 파일의 검증은 승인 후에만 가능하다.
