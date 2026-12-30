"""GP73 lab 11-4. Create a fresh dump, then test it off the live database."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
import lab  # The existing 11-3 Compose project and its three configuration files.

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
BASE = Path.home() / "homelab-local" / "backups" / "gp73-pg18"

# One statement returns only metadata. SET ROLE lasts for this psql session.
# The lab table is small. The hash covers both columns of every row in id order.
PROBE = """
SET ROLE gp73_reader;
SELECT current_user,
       count(*),
       count(*) FILTER (WHERE id = 1 AND message = 'GP73 DB OK'),
       has_table_privilege(current_user, 'lab.probe', 'INSERT,UPDATE,DELETE,TRUNCATE'),
       encode(sha256(convert_to(
           jsonb_agg(jsonb_build_array(id, message) ORDER BY id)::text, 'UTF8'
       )), 'hex')
FROM lab.probe;
"""

# Executed only inside a new, non-networked container. No host mounts,
# credentials, original entrypoint or initialization SQL are passed to it.
RESTORE = r"""
set -eu
umask 077
work=$(mktemp -d /tmp/gp73-restore.XXXXXXXX)
export PGHOST="$work" PGDATA="$work/data" PGUSER=postgres
cat > "$work/source.dump"
initdb -D "$PGDATA" -U postgres --auth-local=peer --auth-host=reject --encoding=UTF8 >/dev/null
echo "listen_addresses = ''" >> "$PGDATA/postgresql.conf"
if ! pg_ctl -D "$PGDATA" -w -t 45 -l "$work/server.log" -o "-k $work -c shared_buffers=32MB" start >/dev/null
then
    echo "Temporary PostgreSQL could not start." >&2
    exit 1
fi
trap 'pg_ctl -D "$PGDATA" -w -t 30 -m fast stop >/dev/null' EXIT
psql -X -w -q -v ON_ERROR_STOP=1 -d postgres -c 'CREATE ROLE gp73_reader NOLOGIN'
createdb -w -T template0 gp73_restore
pg_restore -w --exit-on-error --single-transaction --dbname=gp73_restore "$work/source.dump"
psql -X -w -qAt -v ON_ERROR_STOP=1 -d gp73_restore -c "$1"
"""


def say(text):
    print(text, flush=True)


def require(ok, text):
    if not ok:
        raise RuntimeError(text)


def docker(*args, source=None, target=None):
    # Never allocate a TTY for the dump stream. sudo uses the terminal for its prompt.
    proc = subprocess.run(
        ["sudo", "docker", *args], cwd=ROOT, stdin=source,
        stdout=subprocess.PIPE if target is None else target, check=True
    )
    if target is None:
        return proc.stdout.decode("utf-8").strip()


def prepare_directory():
    require(os.geteuid() != 0, "일반 계정으로 실행하세요. Docker 명령에만 sudo가 붙어요.")
    require(ROOT == Path.home() / "homelab/three-tier", "~/homelab/three-tier 위치를 확인하세요.")
    os.umask(0o077)
    for folder in (BASE.parent.parent, BASE.parent, BASE):
        folder.mkdir(mode=0o700, exist_ok=True)
        require(not folder.is_symlink() and folder.is_dir() and folder.stat().st_uid == os.getuid(),
                f"개인 폴더 경로와 소유자를 확인하세요. {folder}")
    require(BASE.stat().st_mode & 0o077 == 0, f"이 폴더 권한은 700이어야 해요. {BASE}")
    stamp = datetime.now(KST).strftime("%Y%m%d-%H%M%S-KST")
    return Path(tempfile.mkdtemp(prefix=stamp + "-", dir=BASE))


def read_result(output):
    fields = output.splitlines()[-1].split("|") if output else []
    require(len(fields) == 5 and fields[0] == "gp73_reader", "조회 계정과 점검 쿼리 출력을 확인하세요.")
    require(fields[1].isdigit() and int(fields[1]) > 0 and fields[2] == "1",
            "lab.probe에서 1번 테스트 행을 찾지 못했어요.")
    require(fields[3] == "f", "조회 계정에 INSERT, UPDATE, DELETE, TRUNCATE 중 하나가 허용돼 있어요.")
    require(re.fullmatch("[0-9a-f]{64}", fields[4]), "테이블 SHA-256을 확인하지 못했어요.")
    return dict(role=fields[0], rows=int(fields[1]), probe_ok=True, dml_allowed=False,
                rows_sha256=fields[4])


def source_probe(cid):
    return read_result(docker("exec", "--user", "postgres", cid, "psql", "-X", "-w", "-qAt",
                              "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "homelab", "-c", PROBE))


def dump_db(cid, folder):
    partial, archive = folder / "homelab.dump.partial", folder / "homelab.dump"
    with partial.open("xb") as f:
        docker("exec", "--user", "postgres", cid, "pg_dump", "-w", "-U", "postgres",
               "--format=custom", "--lock-wait-timeout=5s", "--dbname=homelab", target=f)
        f.flush()
        os.fsync(f.fileno())
    with partial.open("rb") as f:
        require(f.read(5) == b"PGDMP", "정상적인 PostgreSQL 아카이브 헤더가 없어요.")
        f.seek(0)
        checksum = hashlib.file_digest(f, "sha256").hexdigest()
    partial.rename(archive)
    (folder / "homelab.dump.sha256").write_text(f"{checksum}  homelab.dump\n", encoding="ascii")
    return archive, checksum


def restore_probe(image, archive):
    # The image ID comes directly from the running db. Only the new container
    # receives pg_restore. No Compose services, named volumes or ports are added.
    with archive.open("rb") as f:
        result = docker(
            "run", "--rm", "--interactive", "--pull=never", "--network=none",
            "--user=postgres", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges=true",
            "--tmpfs", "/tmp:rw,nosuid,nodev,mode=1777,size=256m",
            "--entrypoint", "/bin/sh", image, "-c", RESTORE, "gp73-verify", PROBE,
            source=f
        )
    return read_result(result)


def main():
    step = "준비"
    folder = None
    try:
        folder = prepare_directory()
        say(f"저장 위치  {folder}")
        step = "원본 확인"
        cid = lab.compose("ps", "-q", "db", capture=True)
        require(re.fullmatch("[0-9a-f]{12,64}", cid), "11-3의 db 컨테이너 한 개가 실행 중이어야 해요.")
        image = docker("container", "inspect", "--format", "{{.Image}}", cid)
        require(re.fullmatch("sha256:[0-9a-f]{64}", image), "실행 중인 DB 이미지 ID를 확인할 수 없어요.")
        before = source_probe(cid)
        say(f"PASS  원본 lab.probe  {before['rows']}행  ·  GP73 DB OK")
        step = "백업"
        archive, checksum = dump_db(cid, folder)
        say(f"PASS  pg_dump  {archive.stat().st_size}바이트  ·  SHA-256 기록")
        step = "임시 DB 복원"
        restored = restore_probe(image, archive)
        require(before == restored, "테이블 내용이나 권한이 달라요. 백업 중 데이터가 변경됐는지 확인하세요.")
        say("PASS  임시 DB 복원  ·  전체 행 수와 내용 해시 일치")
        say("PASS  gp73_reader 조회 성공  ·  INSERT, UPDATE, DELETE, TRUNCATE 권한 없음")
        step = "원본 재확인"
        require(source_probe(cid) == before, "검사 도중 원본 테이블이 바뀌었어요. 변경을 마친 후 다시 실행하세요.")
        with archive.open("rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == checksum, "백업 파일의 체크섬이 바뀌었어요.")
        say("PASS  원본 재조회 및 백업 파일 체크섬 확인")
        step = "증적 저장"
        report = {
            "verified_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "database": "homelab", "table": "lab.probe", "archive_sha256": checksum,
            "postgres_image_id": image, "restore_database": "gp73_restore",
            "original_before_and_after": before, "restored": restored,
            "role_test": "SET ROLE gp73_reader (NOLOGIN on temporary cluster)",
            "not_tested": ["account passwords", "full cluster recovery", "off-device recovery"],
            "result": "PASS"
        }
        tmp = folder / "verified.json.partial"
        tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.rename(folder / "verified.json")
        say("PASS  11-4 완료")
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        reason = f"Docker 명령 종료 코드 {exc.returncode}" if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        print(f"확인 필요  {step}  ·  {reason}", file=sys.stderr)
        if folder:
            print("이번 실행은 검증 미완료예요. 기존 DB와 이전 백업은 보존하세요.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
