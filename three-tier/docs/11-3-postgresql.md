# 11-3. FastAPI로 PostgreSQL 데이터 조회하기

11-2에서 확인한 Nginx와 FastAPI를 그대로 사용한다. 이번 목표는 브라우저가 보낸 요청 한 건으로 PostgreSQL에 저장한 문장을 가져오는 것이다. GP73의 WSL Ubuntu에서 일반 사용자로 진행한다.

## 실행하기

`~/homelab/three-tier`에 압축 파일을 복사한 다음 아래 명령을 실행한다. `-n`은 이름이 겹치는 기존 파일을 유지한다. 스크립트가 Docker 명령에만 sudo를 붙인다.

```bash
cd ~/homelab/three-tier &&
unzip -n gp73-step11-3.zip &&
python3 scripts/lab.py up
```

기존 `compose.yaml`과 `compose.override.yaml`에 `compose.db.yaml`을 더한다. DB를 포함해 관리할 때는 아래 명령을 쓴다. 기본 `sudo docker compose up`은 세 번째 파일을 자동으로 읽지 않아 앱이 11-2 구성으로 바뀔 수 있다.

| 목적 | Ubuntu 명령 |
| --- | --- |
| 시작 또는 변경 사항 반영 후 점검 | `python3 scripts/lab.py up` |
| 실행 상태와 포트 확인 | `python3 scripts/lab.py ps` |
| 재빌드 없이 전체 점검 | `python3 scripts/lab.py check` |
| 서비스별 최근 로그 30줄 확인 | `python3 scripts/lab.py logs` |
| 세 서비스 중지 및 데이터 보존 | `python3 scripts/lab.py stop` |

스크립트는 새 앱 이미지로 임시 컨테이너를 실행해 DB 로그인을 검사한다. 조회 결과와 권한이 맞으면 기존 앱 컨테이너를 갱신한다. 앱의 주소가 바뀌면 Nginx가 새 주소를 확인하는 동안 API 연결이 몇 초 끊길 수 있다.

## 어느 구간이 동작하는지 확인하기

| 브라우저에서 열 주소 | 확인하는 부분 | 성공 기준 |
| --- | --- | --- |
| [첫 화면](http://127.0.0.1:8080/) | Nginx와 정적 파일 | 기존 HTML과 동일 |
| [앱 상태](http://127.0.0.1:8080/api/health) | Nginx와 FastAPI | 200과 `fastapi` |
| [DB 조회](http://127.0.0.1:8080/api/db/health) | Nginx, FastAPI, PostgreSQL | 200과 `GP73 DB OK` |

`app/api_db.py`는 11-2의 FastAPI 객체와 요청 ID 처리 코드를 가져온다. 앱은 `db:5432`에 조회 계정으로 접속해 `lab.probe` 테이블에서 1번 행을 읽고 주요 쓰기 권한도 검사한다. 응답의 `request_id`는 Nginx와 FastAPI 로그에서 같은 요청을 찾을 때 쓴다. SQL로 기록한 문장은 `db/001-gp73.sql`에서 확인할 수 있다.

```bash
curl -i http://127.0.0.1:8080/api/db/health
```

마지막에 `PASS  11-3 완료`가 나오면 기존 화면, 앱 응답, DB 조회, 요청 ID 대조와 아래 네트워크 점검을 모두 통과한 것이다.

## 네트워크와 계정

| 서비스 | 연결할 Docker 네트워크 | 호스트에 게시한 포트 | 비밀번호 파일 |
| --- | --- | --- | --- |
| web | frontend | 127.0.0.1:8080 | 없음 |
| app | frontend와 backend | 없음 | 조회 계정 |
| db | backend | 없음 | 초기 설정용 관리자 계정과 조회 계정 |

`backend`에 `internal: true`를 적용했다. web과 db가 직접 공유하는 네트워크는 없다. 점검 스크립트가 실행 중인 컨테이너의 연결망과 포트 바인딩, DB 볼륨을 Docker에서 읽어 대조한다. Docker 관리자나 WSL 호스트의 접근까지 차단하는 구성은 아니다.

첫 실행 때 서로 다른 난수 두 개를 `~/homelab-local/secrets/gp73-pg18/` 아래에 만든다. 이 디렉터리의 권한은 소유자만 접근할 수 있는 0700이다. Linux의 파일 마운트에서 서로 다른 컨테이너 사용자도 해당 파일을 읽을 수 있게 개별 파일을 0444로 만들고 필요한 서비스에만 연결한다. **디렉터리 권한은 0700으로 유지한다. 파일을 공개 폴더나 Git 저장소로 복사하거나 내용을 공유하지 않는다.**

## 데이터 보존과 문제 해결

PostgreSQL 18 데이터는 `gp73-three-tier_pgdata18` 볼륨을 `/var/lib/postgresql`에 연결해 저장한다. 컨테이너 중지와 재시작 후에도 유지된다. 별도 백업은 아직 구성하지 않았다. 초기화 SQL은 빈 데이터 디렉터리에서 한 번만 실행된다. 기존 데이터가 있으면 파일의 비밀번호를 바꿔도 DB 계정의 비밀번호는 그대로다.

| 증상 | 확인할 것 |
| --- | --- |
| DB를 시작하는 중에 멈춤 | `python3 scripts/lab.py logs`에서 db의 첫 오류를 찾는다. 초기화 오류가 있으면 볼륨과 비밀번호 파일을 보존한다. |
| `/api/health`는 200, DB 요청만 503 | 앱이 DB에서 기대한 값을 읽지 못했다. db 상태, 첫 초기화 로그, 조회 계정 권한 순으로 확인한다. |
| DB 요청만 404 | `python3 scripts/lab.py up`으로 세 Compose 파일이 모두 적용됐는지 확인한다. |
| 앱 갱신 직후 502 | 10초 정도 기다린 뒤 `python3 scripts/lab.py check`를 실행한다. |
| 기존 DB 볼륨이 있지만 비밀번호 파일이 사라짐 | 남아 있는 파일과 볼륨을 보존하고 원래 비밀번호 파일을 복원한다. |
| 요청 ID 대조만 실패 | `python3 scripts/lab.py check`로 한 번 더 요청한 뒤 최근 로그에서 같은 ID를 찾는다. |

### 11-2로 잠시 돌아가기

다음 명령은 DB를 중지하고 기존 두 Compose 파일로 웹과 앱을 다시 실행한다. DB 볼륨과 비밀번호 파일은 유지한다. 11-3으로 돌아올 때는 `python3 scripts/lab.py up`을 실행한다.

```bash
cd ~/homelab/three-tier &&
python3 scripts/lab.py stop &&
sudo docker compose -f compose.yaml -f compose.override.yaml up -d --build --wait
```

### 참고 자료

- [Docker Compose 설정 파일 병합](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/)
- [Docker 네트워크와 내부망](https://docs.docker.com/compose/how-tos/networking/)
- [Compose의 서비스별 비밀번호 파일 연결](https://docs.docker.com/compose/how-tos/use-secrets/)
- [PostgreSQL 공식 이미지의 데이터 디렉터리와 초기화](https://github.com/docker-library/docs/blob/master/postgres/README.md)
