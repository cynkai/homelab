# GP73 홈랩 · Docker 3계층 구축 검증 기록

2026년 12월 16일 · Windows 11 / WSL 2 / Ubuntu 26.04 · Docker Compose 프로젝트 `gp73-three-tier`

## 무엇을 확인했나

GP73에서 웹 요청 한 건이 Nginx와 FastAPI를 거쳐 PostgreSQL의 테스트 행을 읽도록 구성했다. 호스트에 게시한 포트는 Nginx의 `127.0.0.1:8080` 하나였다. DB 조회 요청은 HTTP 200으로 끝났고 Nginx와 FastAPI 로그에서 같은 요청 ID를 확인했다.

## 구성과 설계 이유

| 계층 | 맡은 일 | Docker 네트워크 | 선택한 이유 |
| --- | --- | --- | --- |
| Nginx | 첫 화면 제공, 요청 ID 생성, API 전달 | frontend | 브라우저의 접속 지점을 하나로 모으고 정적 파일을 독립적으로 제공한다. |
| FastAPI | 요청 처리, DB 조회, 상태 응답과 로그 생성 | frontend 및 backend | 앱에서만 두 네트워크를 사용하고 조회에 필요한 DB 권한을 분리한다. |
| PostgreSQL 18 | 테스트 데이터 저장 및 권한 적용 | backend · internal | 웹과 DB가 같은 네트워크를 공유하지 않게 구성하고, 데이터 파일은 별도 볼륨에 보존한다. |

Nginx와 FastAPI 사이에는 `app:8000`, FastAPI와 PostgreSQL 사이에는 `db:5432`를 사용한다. `docker compose ps`의 `8000/tcp`와 `5432/tcp`는 컨테이너 쪽 포트다. 이번 검사에서는 두 포트 모두 호스트 바인딩이 없었다.

## 한 요청이 처리되는 순서

1. 클라이언트가 `GET /api/db/health`를 보낸다. Nginx는 요청 ID를 생성하고 `X-Request-ID` 헤더로 FastAPI에 전달한다.
2. FastAPI는 `gp73_reader` 계정으로 `homelab` DB에 접속해 `lab.probe`의 1번 행을 읽는다. 이 테이블의 INSERT, UPDATE, DELETE, TRUNCATE 권한도 검사한다.
3. 계정, 조회 결과, 권한이 예상과 일치하면 FastAPI가 `GP73 DB OK`와 요청 ID를 돌려준다. Nginx는 같은 ID를 응답 헤더에 넣는다.
4. 점검 스크립트가 Nginx와 FastAPI의 최근 로그에서 요청 ID, 메서드, 경로와 200 응답을 대조한다.

## 실제 실행 결과

| 검사 대상 | 관측한 결과 | 판정 |
| --- | --- | --- |
| `GET /` | 200, 기존 index.html과 응답 본문 일치 | 통과 |
| `GET /api/health` | 200, fastapi | 통과 |
| `GET /api/db/health` | 200, GP73 DB OK, gp73_reader | 통과 |
| DB 조회 요청 로그 | Nginx와 FastAPI가 같은 요청 ID와 200 기록 | 통과 |
| 실행 중인 컨테이너의 연결망 | web은 frontend, app은 두 네트워크, db는 내부 backend | 통과 |
| 호스트 포트 | 127.0.0.1:8080만 게시 | 통과 |
| PostgreSQL 저장소 | gp73-three-tier_pgdata18 볼륨을 /var/lib/postgresql에 연결 | 통과 |

**실행 출력에서 발췌한 증적**

```text
PASS  web = frontend  |  app = frontend + backend  |  db = backend (internal)
PASS  127.0.0.1:8080만 게시, PostgreSQL 데이터 볼륨 연결
PASS  /api/db/health  200  GP73 DB OK  (gp73_reader)
X-Request-ID 33336e385111f19b70c6bcd3ba838f51
PASS  DB 요청의 ID와 200 응답이 Nginx·FastAPI 로그에서 일치
PASS  /  200  기존 웹페이지 일치
PASS  /api/health  200  fastapi
X-Request-ID bf3b28403bb152badee85f00b3f0a562
PASS  11-3 완료
```

각 요청에 새 ID가 붙으므로 위 두 ID가 다른 것이 정상이다. DB 조회 요청을 추적할 때는 첫 번째 ID를 사용한다. 이번에 대조한 로그는 Nginx와 FastAPI 두 곳이다. PostgreSQL 서버 로그에 같은 ID가 기록되는지는 검사하지 않았다.

## 재현 방법과 검증 범위

서비스가 실행 중인 상태에서 다음 명령을 사용한다.

```bash
cd ~/homelab/three-tier &&
python3 scripts/lab.py check
```

점검 시점의 정상 조회, Docker 네트워크 소속과 포트 게시 상태를 확인했다. 웹 컨테이너에서 DB로 직접 연결을 시도하는 별도 실험, 호스트 관리자의 접근 통제, 재부팅 후 영속성, 백업 복원은 이번 검사의 범위 밖이다. 특히 볼륨이 연결됐다는 결과만으로 복구 가능 여부를 판단할 수 없다.

## 참고 자료

- [Docker의 포트 게시 방식](https://docs.docker.com/engine/network/port-publishing/)
- [Docker Compose의 네트워크 구성](https://docs.docker.com/compose/how-tos/networking/)
