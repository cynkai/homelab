# GP73 12-1 · 모니터링 구성 확인 기록

2026년 12월 16일 WSL Ubuntu 터미널에서 실행한 `python3 gp73/monitor.py up`의 출력 기준이다.

| 점검 항목 | 확인한 결과 |
| --- | --- |
| 설정 검사 | Prometheus 설정 유효, 규칙 파일 1개와 규칙 3개 확인, promtool 규칙 테스트 통과, Blackbox 설정 유효 |
| 버전 | Prometheus 3.13.7, Blackbox Exporter 0.30.0, Grafana 13.4.0 |
| 모니터링 포트 | 127.0.0.1의 9090과 3001만 게시, Blackbox 9115는 호스트에 게시하지 않음 |
| 네트워크 | 모니터링 컨테이너의 DB 전용 backend 연결 없음 |
| 경보 | Prometheus가 규칙 3개를 읽고 정상 평가 |
| Grafana | 대시보드 구성에서 패널 9개 확인, Grafana를 경유해 Prometheus의 경로별 시계열 3개 조회 성공 |

| 검사 경로 | HTTP | up | probe_success |
| --- | ---: | ---: | ---: |
| / | 200 | 1 | 1 |
| /api/health | 200 | 1 | 1 |
| /api/db/health | 200 | 1 | 1 |

자동 점검 당시 세 경로는 모두 정상 응답을 반환했다. 이 기록은 브라우저의 실제 화면이나 지속 장애 시 경보 전환을 확인한 결과까지 포함하지 않는다.
