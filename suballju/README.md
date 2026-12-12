# 로컬허브 수발주관리 — 복제본 배포 안내

원본: https://mw44lee.github.io/localhub/ 의 2026-12-13 배포본을 복제했습니다.

## 폴더 구성
| 폴더 | 내용 |
|---|---|
| `suballju/site/` | 공개 사이트 그대로(빌드 완료본). 이 폴더만 올리면 원본과 똑같이 동작 |
| `suballju/source/` | 전체 소스(백엔드 FastAPI + 프론트엔드 React). 수정·재빌드용 |

`suballju/site/`에는 화면(JS/CSS), 사용 안내(guide.html + 스크린샷 22장), 브라우저용 파이썬 백엔드(`py/app.zip`), 10·11월 샘플로 학습한 기본 DB(`py/seed.db`)가 모두 들어 있습니다.

## A. 내 GitHub Pages에 올리기 (권장, 10분)
1. https://github.com/new 에서 저장소 이름(예: `localhub-copy`)을 정하고 **Public**으로 만듭니다.
2. 만든 저장소 화면에서 **Add file → Upload files**를 누르고, `suballju/site/` 폴더 **안의 내용 전부**(index.html, assets, py, guide 등)를 끌어다 놓은 뒤 **Commit changes**.
   - `.nojekyll` 파일이 숨김이라 안 보이면, Add file → Create new file로 이름 `.nojekyll`, 내용 비움으로 하나 만듭니다.
3. 저장소 **Settings → Pages** → Source: `Deploy from a branch`, Branch: `main` / `(root)` → **Save**.
4. 1~2분 뒤 `https://<내아이디>.github.io/localhub-copy/` 로 접속됩니다.
   - 처음 접속 시 파이썬 엔진을 받느라 약 20초 걸립니다(원본과 동일).

## B. 내 PC에서 바로 열어보기
`site/index.html`을 더블클릭하면 동작하지 않습니다(브라우저 보안 제한). 명령 프롬프트에서:
```
cd site
python -m http.server 8080
```
브라우저에서 `http://localhost:8080` 접속. 안 되면 Python 설치 여부(`python --version`)부터 확인합니다.

## C. 사무실 PC 버전(정식판) 실행
`suballju/source/start_localhub.bat` 더블클릭 → `http://localhost:8000`.
- 메일 발송을 쓰려면 `suballju/source/.env.example`을 `.env`로 복사해 Gmail 주소와 앱 비밀번호를 넣습니다(`MAIL_TEST_MODE=true`로 시작).
- 주의: 정식판의 첫 실행 학습에 쓰는 10·11월 원본 샘플 엑셀은 저장소에 없습니다. 체험판 DB(`site/py/seed.db`)는 이미 학습된 상태입니다.

## 수정 후 재빌드
```
cd source
backend\.venv\Scripts\python scripts\build_demo.py
```
`suballju/source/frontend/dist-demo`가 새 `suballju/site/`가 됩니다. 화면 색·글꼴은 `suballju/source/frontend/src/theme/tokens.css`에서 바꿉니다.
