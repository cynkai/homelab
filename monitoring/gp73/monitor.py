"""Start and verify GP73's separate monitoring project. Use WSL Ubuntu without sudo."""
import argparse
import base64
from getpass import getpass
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent
PRIVATE = Path.home() / "homelab-local/secrets/gp73-monitoring"
SECRET = PRIVATE / "admin"
PROJECT = "gp73-monitoring"
FRONT = "gp73-three-tier_frontend"
METRICS = PROJECT + "_metrics"
COMPOSE = ["compose", "-p", PROJECT, "-f", str(ROOT / "compose.yaml")]
DB = "/api/db/health"
PATHS = {"web": "/", "app": "/api/health", "db": DB}
PORTS = {"prometheus": (9090, 9090), "grafana": (3001, 3000)}
DASHBOARD = "gp73-three-tier"
RULES = {"GP73HttpProbeFailed", "GP73ProbeScrapeFailed", "GP73TargetMissing"}


def say(text):
    print(text, flush=True)


def require(test, message):
    if not test:
        raise SystemExit("확인 필요  " + message)


def docker(*args, capture=False):
    proc = subprocess.run(["sudo", "docker", *args], cwd=ROOT, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None)
    if capture:
        return proc.stdout.strip()


def compose(*args, **opts):
    return docker(*COMPOSE, *args, **opts)


def inspect_container(cid):
    return json.loads(docker("container", "inspect", cid, capture=True))[0]


def request(port, path, auth=None):
    # Only loopback. Do not use proxy environment variables or follow redirects.
    conn = HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        conn.request("GET", path, headers={"Authorization": auth} if auth else {})
        res = conn.getresponse()
        data = res.read()
        return res.status, data
    finally:
        conn.close()


def api(port, path, auth=None):
    status, data = request(port, path, auth)
    if status in (401, 403) and auth:
        raise SystemExit("Grafana 인증을 확인하세요. 비밀번호나 볼륨을 삭제하지 마세요. README의 인증 항목을 참고하세요.")
    if status != 200:
        raise RuntimeError(f"127.0.0.1:{port} {path.split('?')[0]} HTTP {status}")
    return json.loads(data)


def retry(check, seconds):
    deadline = time.monotonic() + seconds
    while True:
        try:
            return check()
        except (OSError, HTTPException, RuntimeError, ValueError) as err:
            if time.monotonic() >= deadline:
                raise SystemExit(f"확인 필요  {err}\n상태 확인  python3 gp73/monitor.py ps") from None
            time.sleep(2)


def check_web():
    web = inspect_container("gp73-three-tier-web-1")
    require(web["State"]["Running"] and FRONT in web["NetworkSettings"]["Networks"],
            "기존 web 서비스와 frontend 네트워크를 먼저 확인하세요.")
    for name, path in PATHS.items():
        status, body = request(8080, path)
        require(status == 200, f"{path} HTTP {status}. 먼저 11-3 서비스를 점검하세요.")
        if name == "web":
            require(b"Web Tier OK" in body, "기존 첫 화면의 Web Tier OK 문구를 확인하세요.")
        else:
            obj = json.loads(body)
            key, wanted = ("service", "fastapi") if name == "app" else ("message", "GP73 DB OK")
            require(obj.get("status") == "ok" and obj.get(key) == wanted, f"{path} 응답 본문을 확인하세요.")
    say("PASS  기존 3계층 HTTP 200 및 본문 3개 확인")


def check_conflicts():
    for service, (port, _) in PORTS.items():
        with socket.socket() as conn:
            conn.settimeout(1)
            if conn.connect_ex(("127.0.0.1", port)) == 0:
                owned = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}",
                               "--filter", f"label=com.docker.compose.service={service}", capture=True)
                require(owned, f"{port}번 포트를 다른 프로그램이 사용 중이에요. 기존 서비스는 그대로 뒀어요.")


def setup_secret(create):
    require(ROOT == Path.home() / "homelab/monitoring/gp73", "~/homelab/monitoring/gp73 위치를 확인하세요.")
    require(os.geteuid() != 0, "sudo 없이 python3 gp73/monitor.py 명령으로 실행하세요.")
    for folder in (PRIVATE.parent.parent, PRIVATE.parent, PRIVATE):
        if create:
            folder.mkdir(mode=0o700, exist_ok=True)
        require(folder.is_dir() and not folder.is_symlink() and folder.stat().st_uid == os.getuid(),
                "개인 설정 디렉터리의 경로와 소유자를 확인하세요.")
    require(PRIVATE.stat().st_mode & 0o077 == 0, f"개인 폴더의 권한은 700이어야 해요. {PRIVATE}")
    require(not SECRET.is_symlink(), "비밀번호 경로가 심볼릭 링크예요.")
    if not SECRET.exists():
        require(create, "Grafana 비밀번호 파일이 없어요. 기존 파일을 복원하세요.")
        vols = docker("volume", "ls", "--format", "{{.Name}}", capture=True).splitlines()
        require(PROJECT + "_grafanadata" not in vols,
                "기존 Grafana 데이터가 있어요. 원래 비밀번호 파일을 먼저 복원하세요.")
        require(sys.stdin.isatty(), "Ubuntu의 대화형 터미널에서 실행하세요.")
        password = getpass("새 Grafana admin 비밀번호 (12자 이상, 입력은 보이지 않음)  ")
        require(12 <= len(password) <= 128 and password.strip() == password and password.isprintable(),
                "앞뒤 공백 없이 12~128자로 입력한 뒤 up을 다시 실행하세요.")
        require(password == getpass("같은 비밀번호를 한 번 더 입력  "), "입력값이 달라요. up을 다시 실행하세요.")
        # The private 0700 directory limits host access. Grafana runs as a
        # different UID and receives only the single read-only file mount.
        with SECRET.open("x", encoding="utf-8") as f:
            f.write(password)
            f.flush()
            os.fchmod(f.fileno(), 0o444)
        say("준비  Grafana 초기 비밀번호를 Git 저장소 밖에 저장했어요.")
    info = SECRET.stat()
    require(SECRET.is_file() and info.st_uid == os.getuid() and info.st_nlink == 1
            and info.st_mode & 0o777 == 0o444 and 12 <= info.st_size <= 512,
            "기존 Grafana 비밀번호 파일의 소유자와 권한을 확인하세요. 내용은 공유하지 마세요.")


def validate():
    compose("config", "-q")
    run = ["run", "--rm", "--no-deps", "-T"]
    promtool = [*run, "-w", "/etc/prometheus/gp73", "--entrypoint", "/bin/promtool", "prometheus"]
    compose(*promtool, "check", "config", "prometheus.yml")
    compose(*promtool, "test", "rules", "gp73.test.yml")
    compose(*run, "blackbox", "--config.file=/etc/blackbox_exporter/gp73.yml", "--config.check")
    say("PASS  Compose·Prometheus·Blackbox 설정 및 경보 규칙 테스트")


def topology():
    for service in ("blackbox", "prometheus", "grafana"):
        cid = compose("ps", "-q", service, capture=True)
        require(re.fullmatch("[0-9a-f]{12,64}", cid), f"{service} 실행 상태를 확인하세요.")
        info = inspect_container(cid)
        ns = info["NetworkSettings"]
        nets = {METRICS, FRONT} if service == "blackbox" else {METRICS}
        require(set(ns["Networks"]) == nets, f"{service} 네트워크가 예상과 달라요.")
        expected = {}
        if service in PORTS:
            host, container = PORTS[service]
            expected[f"{container}/tcp"] = [{"HostIp": "127.0.0.1", "HostPort": str(host)}]
        require({k: v for k, v in (ns["Ports"] or {}).items() if v} == expected, f"{service}의 포트 설정을 확인하세요.")
        require(not any(m["Destination"].endswith("/docker.sock") for m in info["Mounts"]),
                "모니터링에 Docker 소켓은 필요하지 않아요.")
    say("PASS  127.0.0.1의 9090·3001만 게시  |  모니터링 컨테이너의 backend 연결 없음")


def query(expr, auth=None):
    path = "/api/v1/query?" + urlencode({"query": expr})
    if auth:
        result = api(3001, "/api/datasources/proxy/uid/gp73-prom" + path, auth)
    else:
        result = api(9090, path)
    if result.get("status") != "success" or result.get("data", {}).get("resultType") != "vector":
        raise RuntimeError("Prometheus 조회를 확인하세요.")
    series = result["data"]["result"]
    if len(series) != 3:
        raise RuntimeError(f"HTTP 점검 시계열 {len(series)}/3")
    answer = {}
    for row in series:
        endpoint = row["metric"].get("endpoint")
        if endpoint not in PATHS or row["metric"].get("instance") != "http://web:8080" + PATHS[endpoint]:
            raise RuntimeError("점검 대상 URL이 예상과 달라요.")
        answer[endpoint] = float(row["value"][1])
    if set(answer) != set(PATHS):
        raise RuntimeError("중복되거나 누락된 점검 대상이 있어요.")
    return answer


def probes(started):
    job = '{job="gp73_http"}'
    up = query("up" + job)
    if any(v != 1 for v in up.values()):
        raise RuntimeError("Prometheus가 점검 결과를 받지 못했어요. http://127.0.0.1:9090/targets 확인")
    times = query("timestamp(probe_success" + job + ")")
    if min(times.values()) < max(started - 1, time.time() - 35):
        raise RuntimeError("새 점검 결과를 기다리는 중이에요.")
    status = query("probe_http_status_code" + job)
    success = query("probe_success" + job)
    for endpoint, path in PATHS.items():
        if status[endpoint] != 200 or success[endpoint] != 1:
            raise RuntimeError(f"{path} HTTP {status[endpoint]:g}, probe_success={success[endpoint]:g}")
    rules = api(9090, "/api/v1/rules?type=alert")["data"]["groups"]
    names = {rule["name"] for g in rules for rule in g["rules"] if rule.get("health") == "ok"}
    if not RULES <= names:
        raise RuntimeError("Prometheus 경보 규칙 3개의 로드 및 첫 평가를 확인하세요.")
    for path in PATHS.values():
        say(f"PASS  {path}  HTTP 200  |  up=1  probe_success=1")
    say("PASS  Prometheus 경보 규칙 3개 로드 및 평가 확인")


def grafana():
    status = api(3001, "/api/health")
    if status.get("database") != "ok":
        raise RuntimeError("Grafana 초기화 중이에요.")
    token = base64.b64encode(b"admin:" + SECRET.read_bytes()).decode("ascii")
    auth = "Basic " + token
    resource = api(3001, "/apis/dashboard.grafana.app/v1/namespaces/default/dashboards/" + DASHBOARD, auth)
    spec = resource.get("spec", {})
    if spec.get("title") != "GP73 · 3계층 상태" or len(spec.get("panels", [])) != 9:
        raise RuntimeError("Grafana 대시보드 구성을 확인하세요.")
    values = query('probe_success{job="gp73_http"}', auth)
    if any(v != 1 for v in values.values()):
        raise RuntimeError("Grafana에서 경로별 결과를 확인하세요.")
    say("PASS  Grafana 대시보드 9개 패널 및 Grafana 경유 Prometheus 조회 3건 확인")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("up", "check", "ps", "stop", "logs"))
    action = parser.parse_args().action
    if action in ("ps", "stop", "logs"):
        compose(action, *(["--tail=30", "--no-color"] if action == "logs" else []))
        return
    if action == "up":
        check_web()
        check_conflicts()
    setup_secret(action == "up")
    if action == "up":
        validate()
        compose("up", "-d", "--wait", "--wait-timeout", "120")
    compose("ps")
    topology()
    say("새 점검 결과와 대시보드를 확인합니다. 첫 실행은 잠시 걸릴 수 있어요.")
    start = time.time()
    retry(lambda: probes(start), 75)
    retry(grafana, 90)
    say("PASS  12-1 완료")
    say("Grafana  http://127.0.0.1:3001/d/gp73-three-tier/gp73  |  계정 admin")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Docker 명령이 종료 코드 {exc.returncode}로 중단됐어요. 위 오류를 확인하세요.") from None
    except (OSError, HTTPException, ValueError, KeyError, EOFError) as exc:
        raise SystemExit(f"확인 필요  {exc}  |  11-3 서비스와 Docker 실행 상태를 확인하세요.") from None
