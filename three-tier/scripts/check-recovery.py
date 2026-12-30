"""GP73 lab 11-5. Briefly stop ONLY the verified local db, then restart it."""
import argparse
from datetime import datetime, timedelta, timezone
import fcntl
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import lab  # 11-3 Compose project

ROOT = Path(__file__).resolve().parents[1]
LOGS = Path.home() / "homelab-local/logs/gp73-recovery"
KST = timezone(timedelta(hours=9))
DB = "/api/db/health"
PATHS = ("/", "/api/health", DB)
MANUAL = "복구 확인  sudo docker start gp73-three-tier-db-1  이후  python3 scripts/lab.py check"


def say(msg):
    print(msg, flush=True)


def ensure(condition, message):
    if not condition:
        raise RuntimeError(message)


def now():
    return datetime.now(KST).isoformat(timespec="milliseconds")


def lock_run():
    ensure(os.geteuid() != 0, "sudo 없이 일반 계정으로 실행하세요.")
    ensure(ROOT == Path.home() / "homelab/three-tier", "Ubuntu의 ~/homelab/three-tier에서 실행하세요.")
    os.umask(0o077)
    for folder in (LOGS.parent.parent, LOGS.parent, LOGS):
        folder.mkdir(mode=0o700, exist_ok=True)
        ensure(not folder.is_symlink() and folder.is_dir() and folder.stat().st_uid == os.getuid(),
               "로그 디렉터리의 경로와 소유자를 확인하세요.")
    ensure(LOGS.stat().st_mode & 0o077 == 0, f"권한 700이 필요해요. {LOGS}")
    # The descriptor remains open until the drill exits.
    lock = os.open(LOGS, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError("다른 복구 실습이 진행 중이에요.") from None
    return lock


def inspect(*ids):
    return json.loads(lab.docker("container", "inspect", *ids, capture=True))


def targets():
    ids = []
    for name in ("web", "app", "db"):
        cid = lab.compose("ps", "-q", name, capture=True)
        ensure(re.fullmatch("[a-f0-9]{12,64}", cid), f"실행 중인 {name} 컨테이너 한 개가 필요해요.")
        ids.append(cid)
    web, app, db = inspect(*ids)
    for name, info in zip(("web", "app", "db"), (web, app, db)):
        labels = info["Config"]["Labels"]
        ensure(labels.get("com.docker.compose.project") == "gp73-three-tier"
               and labels.get("com.docker.compose.service") == name and info["State"]["Running"],
               f"{name} 대상이 일치하지 않아요.")
    ensure(db["Name"] == "/gp73-three-tier-db-1" and db["State"]["Health"]["Status"] == "healthy",
           "기존 gp73-three-tier-db-1이 healthy 상태인지 확인하세요.")
    ensure(any(m.get("Name") == "gp73-three-tier_pgdata18" and m["Destination"] == "/var/lib/postgresql"
               for m in db["Mounts"]), "기존 DB 볼륨을 확인할 수 없어요.")
    return db["Id"], [(item["Id"], item["State"]["StartedAt"]) for item in (web, app)]


def request(path, expected, html):
    start = time.monotonic()
    item = {"time_kst": now(), "path": path, "expected": expected, "status": None,
            "request_id": "", "ok": False}
    conn = HTTPConnection("127.0.0.1", 8080, timeout=13 if path == DB else 4)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        item["status"] = response.status
        rid = response.getheader("X-Request-ID", "")
        raw = response.read()
        if re.fullmatch("[0-9a-f]{32}", rid):
            item["request_id"] = rid
        if path == "/":
            valid = raw == html
        else:
            if path == "/api/health":
                wanted = {"status": "ok", "service": "fastapi"}
            elif expected == 503:
                wanted = {"status": "unavailable"}
            else:
                wanted = {"status": "ok", "database": "postgresql", "message": "GP73 DB OK"}
            valid = bool(item["request_id"]) and json.loads(raw) == dict(wanted, request_id=rid)
        item["ok"] = response.status == expected and valid
    except (OSError, HTTPException, ValueError) as exc:
        item["error"] = type(exc).__name__
    finally:
        conn.close()
    item["elapsed_ms"] = round(1000 * (time.monotonic() - start))
    return item


def sample(phase, html, recovered=None):
    rows = [request("/", 200, html), request("/api/health", 200, html)]
    rows.append(recovered if recovered is not None else request(DB, 503 if phase == "중지 중" else 200, html))
    status = "  ".join(f"{r['path']} {r['status'] or '응답 없음'}" for r in rows)
    say(f"{phase}  {status}")
    return rows


def check_logs(phases):
    # Compare the DB-backed request at each stage. Never store unrelated log lines.
    wanted = {rows[-1]["request_id"]: rows[-1]["status"] for rows in phases.values()}
    ensure(len(wanted) == 3 and "" not in wanted, "세 DB 요청의 ID를 구분할 수 없어요.")
    hits = {key: set() for key in wanted}
    for _ in range(5):
        lines = lab.compose("logs", "--no-color", "--no-log-prefix", "--since", "5m",
                            "--tail", "250", "web", "app", capture=True)
        for line in lines.splitlines():
            if not any(key in line for key in wanted):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            rid, service = event.get("request_id"), event.get("service")
            if (rid in wanted and event.get("path") == DB and event.get("method") == "GET"
                    and event.get("status") == wanted[rid]):
                if service == "fastapi" or (service == "nginx" and str(event.get("upstream_status")) == str(wanted[rid])):
                    hits[rid].add(service)
        if all(s == {"nginx", "fastapi"} for s in hits.values()):
            break
        time.sleep(0.5)
    return {key: sorted(value) for key, value in hits.items()}


def cycle(db, html, report):
    # Keep the interruption short. Record all HTTP results, then evaluate after restart.
    phases = report["phases"]
    report["stop_requested_kst"] = now()
    try:
        lab.docker("stop", "--timeout=-1", db, capture=True)
        ensure(inspect(db)[0]["State"]["Status"] == "exited", "DB 중지 상태를 확인하지 못했어요.")
        report["stop_observed_kst"] = now()
        phases["중지 중"] = sample("중지 중", html)
    finally:
        # Do not let a second Ctrl+C interrupt this short restart attempt.
        old = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
        try:
            report["start_requested_kst"] = now()
            started = time.monotonic()
            lab.docker("start", db, capture=True)
            report["start_command_ok"] = True
        finally:
            for sig, handler in old.items():
                signal.signal(sig, handler)
    attempts = report["recovery_probes"]
    while True:
        row = request(DB, 200, html)
        attempts.append(row)
        elapsed = time.monotonic() - started
        if row["ok"]:
            report["first_good_db_response_s"] = round(elapsed, 3)
            break
        ensure(elapsed < 60, "재시작 후 DB 조회가 정상으로 돌아오지 않았어요.")
        time.sleep(0.5)
    phases["복구 후"] = sample("복구 후", html, row)
    say(f"DB 시작 요청부터 첫 정상 조회까지  {elapsed:.2f}초")


def validate(report, before):
    phases = report["phases"]
    current = inspect(*(cid for cid, _ in before))
    report["web_app_unchanged"] = all(
        (info["Id"], info["State"]["StartedAt"]) == prev and info["State"]["Running"]
        for prev, info in zip(before, current, strict=True))
    ensure(report["web_app_unchanged"], "web 또는 app이 실습 도중 재시작되었어요.")
    ensure(all(row["ok"] for rows in phases.values() for row in rows),
           "응답 코드·본문·요청 ID 중 예상과 다른 값이 있어요. 결과 파일을 확인하세요.")
    matches = check_logs(phases)
    report["log_matches"] = matches
    ensure(all(v == ["fastapi", "nginx"] for v in matches.values()),
           "DB 조회는 복구됐지만 두 서비스 로그를 모두 대조하지 못했어요.")
    say("PASS  web·app 재시작 없음  ·  DB 조회 200 → 503 → 200")
    say("PASS  세 요청의 ID와 응답 코드가 Nginx·FastAPI 로그에서 일치")
    say("장애 요청 ID  " + phases["중지 중"][-1]["request_id"])


def interrupted(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop-db", action="store_true", required=True,
                        help="GP73 실습 DB만 잠시 중지하고 같은 컨테이너를 다시 시작합니다.")
    parser.parse_args()
    lock = lock_run()
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    html = (ROOT / "web/public/index.html").read_bytes()
    ensure(html, "기존 웹페이지가 비어 있어요.")
    report = {"result": "INCOMPLETE", "phases": {}, "recovery_probes": []}
    stamp = datetime.now(KST).strftime("%Y%m%d-%H%M%S-KST")
    folder = Path(tempfile.mkdtemp(prefix=stamp + "-", dir=LOGS))
    output = folder / "result.json"
    say(f"점검 기록  {output}")
    try:
        db, before = targets()
        report["phases"]["정상"] = sample("정상", html)
        ensure(all(r["ok"] for r in report["phases"]["정상"]),
               "시작 전 검사를 통과하지 못해 DB를 중지하지 않았어요. python3 scripts/lab.py check")
        say("실습 DB만 잠시 중지합니다. 중지 중 DB 조회의 예상 응답은 503입니다.")
        cycle(db, html, report)
        validate(report, before)
        report["result"] = "PASS"
    finally:
        if "stop_requested_kst" in report and "first_good_db_response_s" not in report:
            print(MANUAL, file=sys.stderr, flush=True)
        report["finished_at_kst"] = now()
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.close(lock)
    say("PASS  11-5 완료")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("실습 중단  python3 scripts/lab.py check 로 상태를 확인하세요.") from None
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Docker 명령이 종료 코드 {exc.returncode}로 끝났어요. 위 메시지를 확인하세요.") from None
    except (OSError, RuntimeError, KeyError, ValueError) as exc:
        raise SystemExit(f"확인 필요  {exc}") from None
