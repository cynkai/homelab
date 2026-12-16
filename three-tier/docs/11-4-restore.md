# 11-4. 백업을 임시 PostgreSQL에 복원하기

## 실행

GP73의 Ubuntu에서 11-3 서비스를 실행한 상태로 진행한다. 처음에는 ZIP을 `~/homelab/three-tier`에 복사하고 아래 명령을 실행한다. 일반 사용자로 실행하면 스크립트가 Docker 명령에만 sudo를 사용한다.

```bash
cd ~/homelab/three-tier &&
unzip -n gp73-step11-4.zip &&
python3 scripts/verify-backup.py
```

이미 압축을 풀었다면 마지막 Python 명령만 실행한다. 실행할 때마다 새 백업을 만들고 그 백업을 검증한다. 기존 백업은 유지된다.

## 무엇을 확인하나

| 단계 | 작업 | 확인 기준 |
| --- | --- | --- |
| 1. 원본 조회 | `gp73_reader` 역할로 `lab.probe`를 읽는다. | 1번 행이 GP73 DB OK이며 주요 쓰기 권한이 없다. |
| 2. 백업 | 실행 중인 DB 안의 `pg_dump`로 `homelab` DB를 custom 형식으로 내보낸다. | 명령 성공, 아카이브 헤더 확인, 파일 SHA-256 기록 |
| 3. 임시 복원 | 같은 PostgreSQL 이미지로 별도 컨테이너를 시작한다. 빈 `gp73_restore` DB에 `pg_restore`로 복원한다. | 복원 명령이 오류 없이 끝난다. |
| 4. 대조 | 복원된 테이블에 대해 계정, 테스트 행, 전체 행 수, 내용 해시와 권한을 비교한다. | 원본과 복원본의 결과가 일치한다. |
| 5. 재확인 | 원본 테이블과 백업 파일을 다시 읽어 비교한다. | 내용이 동일하고 `verified.json` 저장을 마치면 `PASS  11-4 완료`가 출력된다. |

행 내용의 해시는 id 순서로 정렬한 모든 행의 id와 message로 계산한다. 백업 파일의 SHA-256은 아카이브 바이트를 대상으로 한다. 두 해시는 목적과 입력이 다르므로 서로 비교하지 않는다.

## 원본 보호와 테스트 범위

임시 컨테이너는 네트워크를 `none`으로 설정하고 내부 Unix 소켓을 사용한다. 호스트 디렉터리, 원본 데이터 볼륨, 운영 중인 DB의 비밀번호 파일을 연결하지 않는다. 백업 파일은 표준 입력으로 전달한다. 초기화 SQL을 재실행하지 않으므로 테스트 행은 백업에서 복원해야만 생긴다. 검사가 끝나면 임시 컨테이너는 자동으로 제거된다.

`pg_dump`는 한 데이터베이스를 백업한다. 클러스터 전체의 역할이나 비밀번호는 포함하지 않는다. 임시 DB에는 `gp73_reader`를 로그인할 수 없는 역할로 생성하고 `SET ROLE`로 권한을 확인한다. 따라서 이번 검사는 복원된 테이블의 SELECT 가능 여부와 INSERT, UPDATE, DELETE, TRUNCATE 권한 부재를 확인한다. 계정 비밀번호를 이용한 재로그인, 전체 서버 복구, 실제 전원 장애 복구는 별도 항목이다.

## 결과 파일

실행 첫 줄에 표시되는 `~/homelab-local/backups/gp73-pg18/` 아래의 실행별 폴더에서 확인한다. 파일은 저장소 밖에 보관한다.

| 파일 | 사용 방법 |
| --- | --- |
| `homelab.dump` | DB 내용이 포함된 백업이다. 채팅이나 공개 저장소에 올리지 않는다. |
| `homelab.dump.sha256` | 해당 폴더에서 `sha256sum -c homelab.dump.sha256`으로 파일 변화를 확인한다. |
| `verified.json` | 검증 시각, 이미지 ID, 원본과 복원본 비교 결과가 담긴 성공 기록이다. |

백업은 같은 GP73 내부에 저장되며 암호화된 외부 사본은 생성하지 않는다. 장비나 디스크 전체 손실에 대비하려면 별도의 안전한 저장소에 복사해 보관해야 한다. 이 실습은 작은 테스트 DB에 맞춰 임시 작업 공간을 256 MiB로 제한했다.

## 중간에 멈췄다면

- `원본 확인`에서 멈추면 `python3 scripts/lab.py ps`로 db 상태를 확인한다.
- `.partial`만 남았거나 `verified.json`이 없으면 해당 실행의 복원 검증은 미완료다. 기존 백업은 유지한다.
- DB를 삭제하거나 초기화하지 않는다. 첫 오류와 단계 이름을 확인한다. 원본이 변경된 경우 쓰기 작업이 끝난 뒤 다시 실행한다.
- 과제에는 실제로 출력된 PASS 항목과 검사 범위를 함께 기록한다.

## 참고 자료

- [PostgreSQL 18의 pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html)
- [PostgreSQL 18의 pg_restore](https://www.postgresql.org/docs/18/app-pgrestore.html)
- [백업 범위와 클러스터 역할](https://www.postgresql.org/docs/18/backup-dump.html)
- [Docker의 none 네트워크](https://docs.docker.com/engine/network/drivers/none/)
