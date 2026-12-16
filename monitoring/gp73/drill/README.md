# GP73 12-2 · HTTP 503 경보 발생과 해제

## 실습 질문

DB 조회가 HTTP 503을 돌려주는데도 Prometheus의 수집 상태가 정상일 수 있을까? 이 실습에서는 Blackbox Exporter가 실패한 HTTP 점검 결과를 Prometheus에 전달하는 과정을 관찰한다.

## 실행

12-1의 세 경로가 모두 정상인 상태에서 진행한다. 필요한 이미지는 11-3과 12-1에서 이미 사용했다. Ubuntu 터미널에서 다음 명령을 실행한다.

```bash
cd ~/homelab/monitoring
python3 gp73/drill/run.py
```

sudo가 물어보는 경우 Ubuntu 비밀번호를 입력한다. 스크립트는 Grafana 비밀번호를 읽지 않는다. 일반적으로 1~2분이 걸린다. 대기 중에는 그대로 두면 된다.

## 작동 방식

- 스크립트가 매번 별도 이름으로 내부 Docker 네트워크와 컨테이너 세 개를 만든다. 호스트에 포트를 게시하지 않는다.
- 임시 web 컨테이너는 기존 앱 이미지에 들어 있는 Python으로 모의 HTTP 서버를 실행한다. 세 응답 중 `/api/db/health`만 503으로 바꾼다. 실제 PostgreSQL에 접속할 정보는 제공하지 않는다.
- 임시 Blackbox Exporter와 Prometheus는 12-1의 설정과 경보 규칙을 읽기 전용으로 사용한다. 이 네트워크에서 `web`은 모의 서버를 가리킨다.
- WSL 스크립트는 실습 시작 전, 경보 발동 시점, 정리 후에 실제 GP73의 `http://127.0.0.1:8080/api/db/health`에 한 번씩 GET 요청을 보내 HTTP 200과 본문을 확인한다. 세 시점 사이의 연속 가용성까지 입증하지는 않는다.

## 정상 결과

| 단계 | 모의 DB 경로 HTTP | up | probe_success | GP73HttpProbeFailed |
| --- | ---: | ---: | ---: | --- |
| 시작 | 200 | 1 | 1 | INACTIVE |
| 실패 확인 | 503 | 1 | 0 | PENDING |
| 실패 조건 30초 지속 | 503 | 1 | 0 | FIRING |
| 정상 응답 복원 | 200 | 1 | 1 | INACTIVE |

`up=1`은 Prometheus가 Blackbox Exporter의 점검 결과를 수집했다는 뜻이다. `probe_success=0`은 대상의 HTTP 응답이 점검 기준을 통과하지 못했다는 뜻이다. 두 지표를 함께 보면 조회 실패와 수집 실패를 구분할 수 있다.

점검과 규칙 평가 주기는 각각 10초다. 경보가 대기 상태에 들어간 후 30초간 조건이 유지돼야 발동한다. 모의 서버가 503으로 바뀐 후 경보가 발동하기까지 걸린 시간과 규칙의 유지 시간은 다를 수 있다. 정상 응답을 수집한 뒤 규칙을 다시 평가하면 경보가 해제된다. 스크립트는 대기와 발동 상태에서 같은 경보의 `activeAt` 값을 확인한다.

기존 Grafana와 9090번 Prometheus에는 모의 장애가 표시되지 않는다. 실습 결과는 터미널과 `~/homelab-local/logs/gp73-alerts/` 아래 실행별 `result.json`에 남는다. `passed`와 `cleaned`가 모두 true인지 확인한다. 파일의 `observed_at_kst`는 스크립트가 해당 상태를 읽은 시각이다.

이 실습은 HTTP 점검과 경보 규칙을 검증한다. 실제 DB 중지 및 복구는 11-5에서 별도로 시험했다. 외부 메시지 전송은 실습 범위에 포함되지 않는다.

## 문제가 생기면

- 실제 DB 경로 확인에 실패하면 `~/homelab/monitoring`에서 `python3 gp73/monitor.py check`로 상태를 확인한다.
- 임시 컨테이너가 시작되지 않으면 터미널 첫 오류와 이미지 이름을 확인한다. 스크립트는 로컬 이미지만 사용한다.
- 정상 종료와 일반적인 오류, Ctrl+C 시 임시 프로젝트 정리를 시도한다. 정리에 실패하면 화면에 출력된 해당 프로젝트 전용 명령을 사용한다. 강제 종료 후에는 `sudo docker compose ls -a`에서 실행 기록에 적힌 임시 프로젝트 이름과 일치하는지 확인한다.
- [Prometheus 경보 규칙](https://prometheus.io/docs/prometheus/3.13/configuration/alerting_rules/)과 [수집 대상 및 점검 지표](https://prometheus.io/docs/guides/multi-target-exporter/)에서 동작 원리를 확인할 수 있다.
