# 11-5. PostgreSQL을 중지했을 때 웹과 앱의 응답 확인하기

## 실습 목적

첫 화면이 열려도 데이터 조회는 실패할 수 있다. 이 차이를 확인하기 위해 세 주소를 DB 중지 전, 중지 중, 재시작 후에 각각 호출한다. Nginx와 FastAPI의 로그를 대조해 오류를 돌려준 요청이 어디까지 도달했는지도 확인한다.

**영향 범위**  GP73의 `gp73-three-tier-db-1`을 실제로 잠시 중지한다. 진행 중인 DB 연결이 끊길 수 있으므로 다른 작업에서 이 실습 DB를 쓰지 않을 때 실행한다. 강제 전원 차단이나 데이터 삭제는 수행하지 않는다. 11-4의 백업, 원본 볼륨, 기존 Compose 파일을 그대로 둔다.

## 실행

기존 11-3 서비스가 실행 중인 상태에서 WSL Ubuntu의 일반 사용자로 진행한다. ZIP을 `~/homelab/three-tier`에 복사했다면 다음을 실행한다.

```bash
cd ~/homelab/three-tier &&
unzip -n gp73-step11-5.zip &&
python3 scripts/check-recovery.py --stop-db
```

실습 중에는 터미널을 열어 둔다. `--stop-db`가 없으면 사용법만 출력하고 종료한다. 대상 컨테이너와 DB 볼륨을 확인하고 시작 전 HTTP 검사를 모두 통과해야 중지 명령을 내린다.

## 예상 결과

아래 표는 실행 전에 정한 판정 기준이다. 실제 결과는 GP73에서 실행한 뒤 생성되는 기록에서 확인한다.

| 요청 | 정상 | DB 중지 중 | 복구 후 | 확인하는 기능 |
| --- | --- | --- | --- | --- |
| `/` | 200 | 200 | 200 | Nginx가 기존 HTML을 제공하는지 확인 |
| `/api/health` | 200 | 200 | 200 | Nginx를 거쳐 FastAPI가 응답하는지 확인 |
| `/api/db/health` | 200 | 503 | 200 | FastAPI에서 PostgreSQL 테스트 행까지 조회하는지 확인 |

DB 중지 중에는 `/api/db/health` 한 건의 503과 본문의 `unavailable`을 기대한다. 502 또는 504가 발생하면 의도한 오류 응답을 확인할 수 없으므로 실습을 통과로 처리하지 않는다. 재시작 직후에는 DB가 요청을 받을 준비가 될 때까지 조회를 재시도한다.

## 로그와 시간 읽기

1. `정상`, `중지 중`, `복구 후`의 DB 요청은 서로 다른 요청 ID를 가진다. 각 요청 안에서 Nginx의 응답 헤더, FastAPI의 본문, 두 서비스 로그의 ID가 같은지 대조한다.
2. Nginx의 `upstream_status`와 `status`, FastAPI의 `status`가 503으로 일치하면 해당 요청이 앱에 도달했고 앱이 503을 반환했음을 확인할 수 있다. 다른 상황에서는 503 하나만으로 DB 중단을 단정할 수 없다.
3. `first_good_db_response_s`는 스크립트가 Docker 시작 명령을 호출하기 직전부터 첫 정상 DB 조회를 확인한 시점까지의 관측값이다. Docker 명령 시간과 재시도 간격이 포함된다. 전체 장애 시간 또는 보장된 복구 시간으로 해석하지 않는다.
4. 실습 전후 web과 app의 컨테이너 ID와 시작 시각을 비교한다. 각 시점의 요청은 표본이므로 실습 시간 내내 모든 요청의 성공을 보장하지 않는다.

실행 결과는 `~/homelab-local/logs/gp73-recovery/` 아래 실행별 폴더의 `result.json`에 남는다. 맨 위의 `점검 기록`에 정확한 경로가 표시된다. `phases`에는 단계별 상태와 요청 ID, `recovery_probes`에는 복구 확인 시도, `log_matches`에는 요청별로 로그를 확인한 서비스 이름이 들어간다. 비밀번호, 응답 본문, 전체 로그는 기록하지 않는다.

## 실행이 중단되거나 예상과 다르면

스크립트는 중지 구간의 검사가 실패해도 같은 DB 컨테이너의 시작을 시도한다. 전원 차단, WSL 종료 또는 Docker 오류로 재시작을 완료하지 못할 수 있다. 아래 명령은 이미 존재하는 DB 컨테이너를 다시 시작하고 상태를 점검한다.

```bash
cd ~/homelab/three-tier &&
sudo docker start gp73-three-tier-db-1 &&
python3 scripts/lab.py check
```

- `PASS  11-3 완료`는 현재 서비스가 정상이라는 뜻이다. 장애 당시의 로그 검증 성공 여부는 `PASS  11-5 완료`와 기록 파일에서 확인한다.
- DB가 이미 정상이고 로그 대조만 실패했다면 점검 기록에 남은 요청 ID와 `python3 scripts/lab.py logs` 출력부터 비교한다. 로그 대조 실패만으로 백업 복원이나 DB 초기화를 할 이유는 없다.
- 중지 명령은 `--timeout=-1`을 적용해 종료 시간 초과에 따른 강제 종료를 피한다. 중지가 길어지면 별도 터미널에서 `sudo docker ps -a`로 상태를 확인한다.

[Docker의 컨테이너 중지 방식](https://docs.docker.com/reference/cli/docker/container/stop/) · [기존 컨테이너 시작](https://docs.docker.com/reference/cli/docker/container/start/) · [서비스 로그 조회](https://docs.docker.com/reference/cli/docker/container/logs/)
