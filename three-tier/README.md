# GP73 홈랩 · Docker로 구성한 웹, 앱, 데이터베이스

이 실습에서는 웹페이지, 앱, 데이터베이스를 따로 점검한다. **PostgreSQL을 중지하자 첫 화면과 앱 상태는 200을 유지했고 DB 조회만 503으로 바뀌었다.** DB를 다시 시작해 같은 데이터를 조회했고 두 서비스의 로그에서 요청 ID를 대조했다.

[구성도와 실험 결과 보기](docs/11-6-report.md) · [PostgreSQL 백업 기록](docs/11-4-verification.md) · [DB 중지 및 복구 절차](docs/11-5-recovery.md)

## GP73에서 실행

Windows 11의 WSL 2 Ubuntu 26.04, Docker Engine 및 Compose 플러그인, Python 3.11 이상을 사용한다. 저장소 위치는 `~/homelab`이다. 일반 사용자로 실행하면 필요한 Docker 명령에만 sudo가 붙는다.

이미 실행 중이라면 아래 명령으로 점검한다. 상태 검사 중에는 DB를 중지하지 않는다.

```bash
cd ~/homelab/three-tier &&
python3 scripts/lab.py check
```

| 작업 | 명령 |
| --- | --- |
| 최초 구축 또는 변경 반영 | `python3 scripts/lab.py up` |
| 서비스 상태와 포트 | `python3 scripts/lab.py ps` |
| 최근 서비스 로그 | `python3 scripts/lab.py logs` |
| 백업 생성 및 임시 복원 | `python3 scripts/verify-backup.py` |
| 소스 목록과 Git 제외 규칙 점검 | `python3 scripts/check-project.py` |
| 원래 GP73에 있는 2026년 12월 16일의 결과 JSON 두 개도 대조 | `python3 scripts/check-project.py --records` |
| 서비스 3개 중지 | `python3 scripts/lab.py stop` |

`lab.py`는 `compose.yaml`, `compose.override.yaml`, `compose.db.yaml`을 순서대로 적용한다. 기본 `docker compose up`으로 실행하면 세 번째 파일이 빠질 수 있다. DB를 실제로 중지하는 실습은 [별도 절차](docs/11-5-recovery.md)를 읽고 진행한다.

## 주소별 의미

| 주소 | 확인할 항목 |
| --- | --- |
| [첫 화면](http://127.0.0.1:8080/) | 기존 HTML과 응답 본문 일치 |
| [앱 상태](http://127.0.0.1:8080/api/health) | FastAPI가 보낸 상태와 요청 ID |
| [DB 조회](http://127.0.0.1:8080/api/db/health) | 조회 역할로 읽은 GP73 DB OK |

## Git에 보관할 자료

소스, Compose 설정, 초기화 SQL, 점검 스크립트와 결과 요약을 관리한다. 앱 비밀번호, DB 덤프, 전체 로그와 원본 JSON은 `~/homelab-local/`에 둔다. 이 경로가 저장소 바깥에 있는지 확인한다.

`scripts/check-project.py`는 현재 브랜치가 `main` 또는 `lab/gp73-three-tier`인지와 프로젝트 파일 목록을 확인한다. 예시 경로의 제외 규칙과 현재 추적 중인 파일을 별도로 살핀다. `--records`는 기존 결과 JSON을 읽으며 실험을 재실행하지 않는다. 점검 자체는 Git 스테이징, 커밋, 푸시를 수행하지 않는다.

점검 후 로컬 터미널에서 변경 내용을 검토할 수 있다.

```bash
git status --short --branch --untracked-files=all
git ls-files --cached --others --exclude-standard -- .
git diff --stat -- .
git diff --cached --stat
```

파일 목록 검사는 소스 안에 직접 적은 비밀번호나 이전 커밋의 비밀값을 탐지하지 않는다. 아직 추적하지 않는 파일은 별도로 열어 보고 커밋 전에 실제 변경 내용을 확인한다. 이미 추적 중인 파일은 `.gitignore`에 경로를 넣어도 추적이 유지된다.

[Compose 설정 병합](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/) · [Git 제외 규칙](https://git-scm.com/docs/gitignore) · [Git 파일 목록](https://git-scm.com/docs/git-ls-files)
