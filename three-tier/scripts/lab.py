"""GP73 step 11-3. Run under the normal WSL user. Only Docker needs sudo."""
import argparse
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT.parent.parent / "homelab-local" / "secrets" / "gp73-pg18"
PROJECT = "gp73-three-tier"
VOLUME = PROJECT + "_pgdata18"
COMPOSE = ["compose", "-p", PROJECT, "-f", "compose.yaml", "-f", "compose.override.yaml",
           "-f", "compose.db.yaml"]
NETWORKS = {"web": {"frontend"}, "app": {"frontend", "backend"}, "db": {"backend"}}
DB_URL = "/api/db/health"


def require(ok, message):
    if not ok:
        raise SystemExit("확인 필요  " + message)


def docker(*args, capture=False):
    combine_logs = capture and args[:len(COMPOSE)+1] == (*COMPOSE, "logs")
    proc = subprocess.run(["sudo", "docker", *args], check=True, cwd=ROOT, text=True,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.STDOUT if combine_logs else None)
    if capture:
        return proc.stdout.strip()


def compose(*args, **opts):
    return docker(*COMPOSE, *args, **opts)


def prepare_secrets():
    require(os.geteuid() != 0, "sudo 없이 python3 scripts/lab.py up 을 실행하세요.")
    require(PRIVATE == Path.home() / "homelab-local/secrets/gp73-pg18",
            "Ubuntu의 ~/homelab/three-tier 에서 진행하세요.")
    for path in (PRIVATE.parent.parent, PRIVATE.parent, PRIVATE):
        path.mkdir(mode=0o700, exist_ok=True)
        require(not path.is_symlink() and path.is_dir() and path.stat().st_uid == os.getuid(),
                f"개인 디렉터리 경로와 소유자를 확인하세요. {path}")
    require(PRIVATE.stat().st_mode & 0o077 == 0, f"{PRIVATE} 권한은 700이어야 해요.")
    files = [PRIVATE / name for name in ("admin", "reader")]
    if not any(p.exists() or p.is_symlink() for p in files):
        volumes = docker("volume", "ls", "--format", "{{.Name}}", capture=True).splitlines()
        require(VOLUME not in volumes, "기존 DB 볼륨이 있어요. 원래 비밀번호 파일부터 복원하세요.")
        for path in files:
            # Directory mode 0700 protects the source. Separate file mounts must
            # also be readable by the non-root UIDs inside postgres and app.
            with path.open("x", encoding="ascii") as f:
                f.write(secrets.token_hex(32))
                os.fchmod(f.fileno(), 0o444)
        print("준비  저장소 밖에 관리자·조회 계정 비밀번호를 각각 만들었어요.", flush=True)
    for path in files:
        require(not path.is_symlink() and path.is_file() and path.stat().st_uid == os.getuid()
                and path.stat().st_nlink == 1 and path.stat().st_mode & 0o777 == 0o444
                and re.fullmatch(b"[0-9a-f]{64}", path.read_bytes()),
                f"원래 비밀번호 파일과 권한을 확인하세요. {path}  내용은 공유하지 마세요.")


def preflight():
    for filename in ("compose.yaml", "compose.override.yaml", "compose.db.yaml", "web/api.conf",
                     "web/public/index.html", "app/main.py", "app/requirements.txt",
                     "app/Dockerfile.db", "app/Dockerfile.db.dockerignore", "app/api_db.py",
                     "db/001-gp73.sql", "scripts/check-api.py"):
        require((ROOT / filename).is_file(), f"{filename} 파일이 없어요.")
    require((ROOT / "db/001-gp73.sql").stat().st_mode & 0o004,
            "PostgreSQL이 초기화 파일을 읽을 수 있게 chmod 644 db/001-gp73.sql 을 실행하세요.")
    prepare_secrets()
    model = json.loads(compose("config", "--format", "json", capture=True))
    services = model["services"]
    require(set(services) == set(NETWORKS), "web, app, db 구성을 확인하세요.")
    for service, expected in NETWORKS.items():
        require(set(services[service].get("networks", {})) == expected, f"{service} 네트워크 구성")
    require(model["networks"]["backend"].get("internal") is True, "backend 내부망 설정")
    require(model["volumes"]["pgdata18"].get("name") == VOLUME, "DB 볼륨 이름")
    require(not services["app"].get("ports") and not services["db"].get("ports"),
            "app 또는 db에 호스트 포트가 설정돼 있어요.")
    ports = services["web"].get("ports", [])
    require(len(ports) == 1 and ports[0].get("host_ip") == "127.0.0.1"
            and str(ports[0].get("published")) == "8080" and str(ports[0].get("target")) == "8080",
            "web의 포트는 127.0.0.1:8080만 사용해요.")
    print("PASS  Compose 설정과 포트 확인", flush=True)


def check_topology():
    # Compose can give a network an explicit name in the base file.
    networks = json.loads(compose("config", "--format", "json", capture=True))["networks"]
    for service, expected in NETWORKS.items():
        cid = compose("ps", "-q", service, capture=True)
        require(len(cid.splitlines()) == 1, f"{service} 실행 상태를 확인하세요.")
        info = json.loads(docker("container", "inspect", cid, capture=True))[0]
        net = info["NetworkSettings"]
        names = {networks[name]["name"] for name in expected}
        require(set(net["Networks"]) == names, f"{service}의 실제 연결망이 예상과 달라요.")
        published = {k: v for k, v in (net["Ports"] or {}).items() if v}
        wanted = {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]} if service == "web" else {}
        require(published == wanted, f"{service}의 포트 게시 설정을 확인하세요.")
        if service == "db":
            require(any(m.get("Name") == VOLUME and m["Destination"] == "/var/lib/postgresql"
                        and m.get("RW") for m in info["Mounts"]), "PostgreSQL 데이터 볼륨")
    internal = docker("network", "inspect", "--format", "{{.Internal}}",
                      networks["backend"]["name"], capture=True)
    require(internal == "true", "backend 내부망 설정")
    print("PASS  web = frontend  |  app = frontend + backend  |  db = backend (internal)")
    print("PASS  127.0.0.1:8080만 게시, PostgreSQL 데이터 볼륨 연결", flush=True)


def check_db():
    # Allow Nginx to refresh its cached address after the app is replaced.
    rid = None
    for attempt in range(16):
        conn = HTTPConnection("127.0.0.1", 8080, timeout=7)
        try:
            conn.request("GET", DB_URL)
            res = conn.getresponse()
            raw = res.read()
            if res.status == 200:
                rid = res.getheader("X-Request-ID", "")
                break
            reason = f"HTTP {res.status}"
            if res.status not in (404, 502, 503, 504):
                break
        except (OSError, HTTPException) as error:
            reason = str(error)
        finally:
            conn.close()
        if attempt < 15:
            time.sleep(1)
    if rid is None:
        raise SystemExit(f"확인 필요  {DB_URL}  {reason}  |  python3 scripts/lab.py logs")
    data = json.loads(raw)
    require(re.fullmatch("[0-9a-f]{32}", rid) and data == {
        "status": "ok", "database": "postgresql", "message": "GP73 DB OK", "request_id": rid
    }, "DB 응답 또는 요청 ID가 예상과 달라요.")
    print("PASS  /api/db/health  200  GP73 DB OK  (gp73_reader)")
    print("X-Request-ID", rid, flush=True)
    for attempt in range(5):
        log = compose("logs", "--no-color", "--no-log-prefix", "--since", "2m",
                      "--tail", "100", "web", "app", capture=True)
        services = set()
        for line in log.splitlines():
            if rid not in line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if (isinstance(event, dict) and event.get("request_id") == rid
                    and event.get("path") == DB_URL and event.get("status") == 200
                    and event.get("method") == "GET"):
                services.add(event.get("service"))
        if {"nginx", "fastapi"} <= services:
            print("PASS  DB 요청의 ID와 200 응답이 Nginx·FastAPI 로그에서 일치", flush=True)
            return
        time.sleep(0.6)
    raise SystemExit("DB 조회 성공. 두 로그에서 같은 ID를 확인하지 못했어요. python3 scripts/lab.py check")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["up", "check", "ps", "logs", "stop"])
    action = parser.parse_args().action
    if action in ("ps", "logs", "stop"):
        compose(action, *(["--tail=30", "--no-color", "web", "app", "db"] if action == "logs" else []))
        return
    if action == "up":
        preflight()
        compose("build", "app")
        compose("up", "-d", "--wait", "--wait-timeout", "150", "db")
        # Check the new image, DB login and SELECT before replacing the live app.
        compose("run", "--rm", "--no-deps", "-T", "app", "python", "-c",
                "from api_db import read_probe\n"
                "raise SystemExit(0 if read_probe() == 'GP73 DB OK' else 'DB probe failed')")
        print("PASS  새 앱에서 DB 조회 성공. 실행 중인 앱을 갱신해요.", flush=True)
        compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "120")
    compose("ps")
    check_topology()
    check_db()
    subprocess.run([sys.executable, "scripts/check-api.py"], cwd=ROOT, check=True)
    print("PASS  11-3 완료")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"명령이 종료 코드 {exc.returncode}로 멈췄어요. 위 오류를 확인하세요. "
                         "DB 볼륨과 비밀번호 파일은 보존하세요.") from None
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit(f"확인 필요  {exc}") from None
