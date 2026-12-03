# Code signing policy

현재 공개 EXE는 **미서명**입니다. 유지보수자는 GitHub [behong](https://github.com/behong)이며, 별도 서명 지원 신청은 중단했습니다. 인증서 발급·서명 완료·외부 기관의 안전성 승인을 주장하지 않습니다. 실행 시 Windows 경고와 다운로드 확인 방법은 [README](../README.md#windows의-pc-보호-경고가-표시될-때)를 참고하세요.

## 개인정보와 외부 접속

프로그램은 사용자가 시작한 로그인·목록 조회·무료 하트 응원을 위해 카카오같이가치, 카카오계정 및 해당 웹사이트가 불러오는 리소스에 접속합니다. 자체 수집 서버·원격 분석·자동 업데이트 서버는 없습니다. 카카오 웹사이트 자체의 처리는 [카카오 개인정보처리방침](https://www.kakao.com/policy/privacy)에 따릅니다.

전용 브라우저의 로그인 프로필은 사용자 PC의 `%LOCALAPPDATA%\KakaoTogetherV2\browser-profile`에 저장됩니다. 쿠키·토큰을 별도 파일로 내보내거나 빌드에 포함하지 않습니다. 응원 내역 대조 결과는 실행 중 메모리에서 사용하며 금액·날짜·기부자 이름을 저장하지 않습니다. 프로필 초기화와 프로그램 삭제 방법은 [사용 설명](../README.md#삭제)을 따릅니다.

## 빌드 정보

소스에서 새로 빌드하는 EXE의 제품명은 `KakaoTogether Helper`, 파일명은 `KakaoTogetherV2.exe`입니다. 파일 버전과 제품 버전은 `app/__init__.py`의 버전에서 생성합니다. 이 메타데이터는 인증서 서명과 별개이며 SmartScreen 경고 제거를 보장하지 않습니다. Chromium·Python 등 포함된 런타임은 각각의 원래 라이선스를 유지합니다.
