# GP73 12-1 · 3계층 HTTP 모니터링

11단계에서 만든 웹, 앱, DB 조회 경로를 10초마다 확인한다. 모니터링용 Compose 프로젝트 이름은 `gp73-monitoring`이다. 기존 `monitoring/compose.yaml`, Windows Exporter 설정, 3계층 서비스는 그대로 둔다.

## 설치와 확인

WSL Ubuntu에서 `~/homelab/monitoring`에 압축을 풀어 이 문서가 `gp73/README.md`에 있는지 확인한다. 기존 3계층이 실행 중이어야 한다.

```bash
cd ~/homelab/monitoring
python3 gp73/monitor.py up
```

Python 명령은 일반 사용자로 실행한다. Docker를 호출할 때만 스크립트가 sudo를 사용한다. sudo가 요청하면 Ubuntu 계정 비밀번호를 입력한다. 첫 실행 시 Grafana의 admin 계정에 쓸 새 비밀번호를 두 번 입력한다. 입력은 화면에 표시되지 않는다.

스크립트가 먼저 기존 웹 응답을 검사한다. 이어서 Compose, Prometheus, Blackbox Exporter 설정을 검증하고 promtool로 가상 장애와 복구를 시험한다. 모니터링 컨테이너를 시작한 후 새 측정값 3개, 경보 규칙 3개, Grafana 패널 9개와 데이터 소스 연결을 확인한다. 성공하면 `PASS  12-1 완료`가 나온다.

- [Grafana 대시보드](http://127.0.0.1:3001/d/gp73-three-tier/gp73)에서 `admin`으로 로그인한다. 목록에서는 **GP73 → GP73 · 3계층 상태**를 연다.
- [Prometheus 수집 대상](http://127.0.0.1:9090/targets)에서 `gp73_http`의 세 경로를 확인한다.
- [Prometheus 경보](http://127.0.0.1:9090/alerts)에서 규칙별 상태를 확인한다. 외부 알림은 설정하지 않았다.

## 대시보드 읽기

| 경로 | HTTP 200과 함께 확인하는 내용 | 확인 범위 |
| --- | --- | --- |
| `/` | Web Tier OK | Nginx의 정적 페이지 |
| `/api/health` | status가 ok, service가 fastapi | Nginx를 거쳐 FastAPI에 도달 |
| `/api/db/health` | status가 ok, message가 GP73 DB OK | FastAPI가 PostgreSQL에서 시험 행을 읽고 권한을 점검 |

상단에는 세 경로의 성공 여부와 HTTP 코드가 표시된다. 하단 그래프는 점검 성공 여부, 전체 요청 시간, Prometheus의 수집 상태를 보여 준다. 첫 측정 직후에는 그래프에 점이 몇 개만 보인다.

| 수집 상태 `up` | 점검 결과 `probe_success` | 해석 |
| --- | --- | --- |
| 1 | 1 | 응답 코드와 본문이 모두 일치한다. |
| 1 | 0 | 결과 수집에는 성공했다. HTTP 코드와 본문, 웹·앱 로그를 확인한다. |
| 0 또는 누락 | 확인 불가 | Prometheus의 수집 대상과 Blackbox Exporter를 먼저 확인한다. |

DB 조회에서만 503이 보이면 앱이 정상 조회를 확인하지 못한 것이다. DB 실행 상태, 연결, 조회 권한과 데이터도 원인이 될 수 있다. 점검 시간에는 네트워크와 앱 처리 시간도 들어간다.

점검 실패와 수집 실패가 각각 30초간 지속되면 해당 경보가 발동한다. 시계열이 사라진 상태가 1분간 지속되면 대상 누락 경보가 발동한다. 10초 간격보다 짧은 장애는 놓칠 수 있다. 11-5의 0.789초는 DB 시작 요청부터 첫 정상 조회까지 걸린 시간이다. 이번 단계에서는 DB를 중지할 필요가 없다.

## 실행 및 문제 해결

`~/homelab/monitoring`에서 필요한 명령 하나를 실행한다.

| 명령 | 동작 |
| --- | --- |
| `python3 gp73/monitor.py ps` | 모니터링 컨테이너 상태 확인 |
| `python3 gp73/monitor.py check` | 새 점검 결과와 대시보드 다시 확인 |
| `python3 gp73/monitor.py logs` | 모니터링 서비스별 최근 로그 30줄 확인 |
| `python3 gp73/monitor.py stop` | 모니터링 서비스만 중지하고 볼륨 유지 |
| `python3 gp73/monitor.py up` | 초기 설정 재사용, 시작 및 검사 |

- 첫 검사에서 기존 web을 찾지 못하면 `http://127.0.0.1:8080/`을 확인한다. WSL 재시작 후 3계층이 꺼져 있으면 `python3 ~/homelab/three-tier/scripts/lab.py up`으로 먼저 복구한다.
- 9090 또는 3001이 사용 중이면 `sudo docker ps`에서 기존 서비스의 포트를 확인한다. 이 폴더의 상위 경로에서 별도 파일 지정 없이 Docker Compose를 실행하면 기존 Windows용 구성이 선택된다.
- Grafana 인증에 실패하면 처음 만든 비밀번호로 브라우저 로그인을 확인한다. 초기 비밀번호는 저장소 밖 `~/homelab-local/secrets/gp73-monitoring/admin`에 보관한다. 자체 검사에도 이 파일을 사용한다. 초기화 이후 파일만 바꿔도 기존 Grafana 계정의 비밀번호는 유지된다. 분실 시 원래 파일을 복원하고 데이터 볼륨을 보존한다. 비밀번호, 파일 내용, 인증 헤더는 공유하지 않는다.

## 구성

- Blackbox Exporter v0.30.0이 기존 `gp73-three-tier_frontend`에서 `http://web:8080`에 요청한다. 호스트에 점검용 포트를 공개하지 않는다. Windows 브라우저에서 웹까지의 연결은 별도로 확인할 수 있다.
- Prometheus v3.13.7과 Grafana 13.4.0은 별도 `gp73-monitoring_metrics` 네트워크를 사용한다. 모니터링 서비스는 DB 전용 네트워크에 연결하지 않는다. 호스트의 9090과 3001은 127.0.0.1에만 연결한다.
- Prometheus와 Grafana가 각각 전용 볼륨을 사용한다. Prometheus의 보관 기준은 7일과 1GB다. 기록 중인 데이터와 로그 등으로 실제 디스크 사용량은 더 클 수 있다.

[Prometheus 다중 대상 점검](https://prometheus.io/docs/guides/multi-target-exporter/) · [경보 규칙 단위 테스트](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/) · [Grafana 파일 기반 설정](https://grafana.com/docs/grafana/latest/administration/provisioning/)
