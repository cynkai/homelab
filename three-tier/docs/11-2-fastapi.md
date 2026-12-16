# 11-2. Nginx를 거쳐 FastAPI 응답 확인하기

GP73의 WSL Ubuntu에서 진행하는 실습이다. 작업 위치는 `~/homelab/three-tier`다. 기존 `compose.yaml`의 `web` 서비스와 `frontend` 네트워크, `web/public/index.html`을 사용한다. 이 묶음에는 기존 파일과 비밀번호가 들어 있지 않다.

## 이번에 확인할 것

| 요청 | 경로 | 기대 결과 |
| --- | --- | --- |
| `GET /` | 브라우저 → Nginx → 저장한 HTML | 200과 기존 첫 화면 |
| `GET /api/health` | 브라우저 → Nginx → FastAPI | 200과 상태 JSON |
| `GET /api/missing` | 브라우저 → Nginx → FastAPI | 404와 같은 요청 ID를 가진 두 로그 |

기존 Nginx만 GP73의 `127.0.0.1:8080`에 포트를 연다. Nginx는 Docker 네트워크 안에서 서비스 이름 `app`을 찾아 8000번 포트로 전달한다. FastAPI는 호스트에 포트를 게시하지 않는다. 데이터베이스 상태 확인은 다음 단계에서 추가한다.

## 파일을 읽는 순서

1. `app/main.py`에서 상태 응답과 로그를 살펴본다. Nginx가 생성한 ID가 응답 본문과 FastAPI 로그에 남는다.
2. `app/Dockerfile`과 `app/requirements.txt`에서 이미지에 포함하는 코드와 의존성을 확인한다. 프로세스는 UID 10001로 동작한다. `app/.dockerignore`는 빌드에 필요한 파일만 전송하도록 제한한다.
3. `web/api.conf`의 `location /api/`를 확인한다. `proxy_pass`에 별도 URI를 붙이지 않아 요청 경로 `/api/health`를 그대로 전달한다. 요청자가 보낸 ID 대신 Nginx의 `$request_id`를 사용한다. 로그 형식에는 쿼리 문자열, 본문, 쿠키를 포함하지 않았다.
4. `compose.override.yaml`은 기존 Compose 파일에 `app` 서비스와 Nginx 설정 파일 마운트를 추가한다. FastAPI 상태 확인에 성공하면 Nginx를 시작한다. 이 구성은 GP73에서 확인한 Nginx 1.30.9와 Docker Compose 플러그인을 기준으로 작성했다.

## 실행 순서

Ubuntu 터미널에서 아래 블록을 실행한다. 기존 첫 화면을 유지하기 위해 앱부터 실행하고, 임시 Nginx 컨테이너에서 설정을 검사한 뒤 웹 컨테이너를 갱신한다. 이때 웹 연결이 잠시 끊길 수 있다.

```bash
cd ~/homelab/three-tier &&
sudo docker compose config -q &&
sudo docker compose up -d --build --wait app &&
sudo docker compose run --rm --no-deps web nginx -t &&
sudo docker compose up -d --wait web
```

`docker compose config --services`에 `web`과 `app`이 모두 보여야 한다. 기본 명령은 두 Compose 파일을 자동으로 합친다. 명시적으로 `-f compose.yaml`만 주면 이 단계의 추가 구성이 빠진다.

## 응답과 로그 확인

```bash
sudo docker compose ps
python3 scripts/check-api.py --logs
```

점검 스크립트는 기존 HTML과 실제 응답을 비교하고, Nginx의 응답 헤더와 FastAPI의 응답 본문에서 같은 요청 ID를 확인한다. `--logs`를 붙이면 `sudo docker compose logs`로 최근 2분간 서비스별 마지막 100줄을 읽어 같은 ID와 상태 코드 200이 있는지 검사한다. 출력에 적힌 요청 ID는 호출할 때마다 달라진다. 사용자가 스크립트를 실행할 때는 스크립트 전체에 sudo를 붙일 필요가 없다.

### 직접 추적하기

```bash
curl -i http://127.0.0.1:8080/api/health
curl -i http://127.0.0.1:8080/api/missing
sudo docker compose logs --since 2m --timestamps web app
```

두 요청의 ID가 서로 다른지 확인한다. 한 요청 안에서는 응답의 `X-Request-ID`와 두 로그의 `request_id`가 일치해야 한다. `/api/missing`의 404는 의도한 결과다. Nginx의 `upstream_status`와 FastAPI의 `status`가 모두 404라면 요청이 애플리케이션까지 도달했다. 첫 화면 `/`은 Nginx가 직접 처리하므로 FastAPI에 해당 기록이 없어도 정상이다.

## 문제가 생기면

| 증상 | 먼저 확인할 항목 |
| --- | --- |
| `no such service: app` | 현재 위치에서 `ls -l compose*.yaml`로 두 파일의 위치와 이름을 확인한다. |
| `app`이 unhealthy | `sudo docker compose logs --tail=30 app`으로 시작 오류를 확인한다. |
| Nginx 설정 검사 실패 | `web/api.conf`가 일반 파일인지 확인하고 출력된 첫 번째 오류와 줄 번호를 확인한다. |
| `/`만 403 | `ls -l web/public/index.html`과 `sudo docker compose exec web ls -l /usr/share/nginx/html/`을 확인한다. |
| API만 502 | `sudo docker compose ps`와 `sudo docker compose logs --tail=30 web app`으로 앱 상태를 확인한다. |
| 브라우저 연결 실패 | GP73의 Ubuntu에서 HTTP로 먼저 검사한다. 이 포트에는 TLS를 설정하지 않았다. |

### 웹 화면만 임시로 복구하기

기존 설정으로 웹 컨테이너를 다시 만들고 앱을 멈춘다. 추가한 파일은 그대로 남는다. 보통의 `docker compose up`으로 다음에 실행하면 두 설정을 다시 합친다.

```bash
cd ~/homelab/three-tier &&
sudo docker compose -f compose.yaml up -d --no-deps --force-recreate web &&
sudo docker compose stop app
```

### 실습을 마칠 때

```bash
sudo docker compose stop
```

다시 열 때는 같은 디렉터리에서 `sudo docker compose up -d --wait`을 실행한다. 앱 코드를 수정했다면 `--build`를 추가한다. 원격 저장소에 올리기 전에는 `git status --short -uall`로 변경 파일을 검토한다.
