"""Run the 12-2 exercise from WSL. Only disposable resources belong to this project."""
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
PROJECT = 'gp73-drill-' + secrets.token_hex(6)
KST = timezone(timedelta(hours=9))
PHASES = (('start', 'inactive'), ('fail', 'pending'), ('hold', 'firing'), ('recover', 'inactive'))


def say(line):
    print(line, flush=True)


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def docker(*args, timeout=40):
    # Keep sudo's first password prompt on the terminal. The observation command
    # must never attach the terminal or wait for user input.
    stream = subprocess.DEVNULL if args[:2] == ('container', 'exec') else None
    return subprocess.run(['sudo', 'docker', *args], check=True, cwd=ROOT, text=True,
                          stdin=stream, stdout=subprocess.PIPE, timeout=timeout).stdout.strip()


def compose(*args, timeout=40):
    return docker('compose', '-p', PROJECT, '-f', str(ROOT / 'compose.yaml'), *args, timeout=timeout)


def live_db():
    # Loopback only. Check the real path using a single read-only GET.
    conn = HTTPConnection('127.0.0.1', 8080, timeout=8)
    try:
        conn.request('GET', '/api/db/health')
        res = conn.getresponse()
        require(res.status == 200, f'실제 GP73 DB 조회 HTTP {res.status}. 기존 서비스를 먼저 확인하세요.')
        obj = json.loads(res.read())
        require(obj.get('status') == 'ok' and obj.get('message') == 'GP73 DB OK'
                and obj.get('database') == 'postgresql' and not obj.get('simulation'),
                '실제 GP73 DB 응답 본문 확인 필요')
        return res.status
    finally:
        conn.close()


def check_scope():
    conf = json.loads(compose('config', '--format', 'json', timeout=120))
    require(conf.get('name') == PROJECT and set(conf['services']) == {'web', 'blackbox', 'prometheus'},
            '임시 프로젝트 이름과 서비스 목록을 확인하세요.')
    require(set(conf['networks']) == {'default'} and conf['networks']['default'].get('internal')
            and conf['networks']['default']['name'] == PROJECT + '_default', '격리 네트워크 설정 확인 필요')
    require(not any(conf.get(key) for key in ('secrets', 'volumes', 'configs')), '외부 저장소 설정 확인 필요')
    for s in conf['services'].values():
        require(not any(s.get(k) for k in ('ports', 'privileged', 'network_mode', 'secrets', 'container_name')),
                '예상하지 못한 서비스 설정')
        for v in s.get('volumes', []):
            require(v['type'] == 'tmpfs' or (v['type'] == 'bind' and v.get('read_only') and
                    Path(v['source']).resolve() in {ROOT / 'fixture.py', ROOT.parent / 'blackbox.yml',
                                                   ROOT.parent / 'prometheus'}), '마운트 확인 필요')


def verify_isolation():
    name = PROJECT + '_default'
    net = json.loads(docker('network', 'inspect', name))[0]
    ids = compose('ps', '-q').splitlines()
    require(net['Internal'] and len(ids) == 3, '임시 네트워크 또는 컨테이너 3개 확인 필요')
    endpoints = {}
    for info in json.loads(docker('container', 'inspect', *ids)):
        labels = info['Config']['Labels']
        service = labels['com.docker.compose.service']
        require(labels.get('com.docker.compose.project') == PROJECT and info['State']['Running']
                and re.fullmatch('[0-9a-f]{64}', info['Id']), '임시 컨테이너 소속과 실행 상태 확인 필요')
        ns = info['NetworkSettings']
        require(set(ns['Networks']) == {name} and not any((ns.get('Ports') or {}).values()),
                '격리 상태 또는 포트 공개 여부 확인 필요')
        endpoints[service] = (info['Id'], ns['Networks'][name]['IPAddress'])
    require(set(endpoints) == {'prometheus', 'blackbox', 'web'}, '실습 서비스 구성이 다릅니다.')
    prom_ip = str(IPv4Address(endpoints['prometheus'][1]))
    say('PASS  임시 컨테이너 3개  |  전용 내부 네트워크 1개  |  호스트 게시 포트 0개')
    return endpoints['web'][0], prom_ip


def write_record(folder, record):
    temp = folder / 'result.tmp'
    temp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temp.replace(folder / 'result.json')


def observe(web_id, prom_ip, phase, record, folder, limit=65):
    start = time.monotonic()
    next_update = start
    prev = ''
    last = '첫 조회 대기'
    timeouts = 0
    while time.monotonic() < start + limit:
        try:
            raw = docker('container', 'exec', web_id, 'python', '-I', '-S', '-B', '-u',
                         '/opt/drill.py', phase, prom_ip, timeout=12)
            data = json.loads(raw)
            require(isinstance(data, dict), '모의 서버의 점검 결과 형식 확인 필요')
            if 'wait' not in data:
                return data
            last = data['wait']
            if data.get('targets'):
                last += '  |  targets  ' + data['targets']
            timeouts = 0
        except subprocess.TimeoutExpired as err:
            # A successful result cannot be assumed from a timed-out invocation.
            timeouts += 1
            last = f'컨테이너 단일 조회 12초 초과 (연속 {timeouts}회, 출력 {len(err.output or b"")}바이트)'
        now = time.monotonic()
        elapsed = round(now - start, 1)
        if last != prev or now >= next_update:
            say(f'대기  {phase}  {elapsed:g}초  |  {last}')
            record['checks'].append({'phase': phase, 'elapsed_seconds': elapsed, 'detail': last})
            write_record(folder, record)
            prev, next_update = last, now + 10
        if timeouts >= 2:
            raise RuntimeError(f'{phase}  {last}')
        time.sleep(min(2, max(0, start + limit - now)))
    raise RuntimeError(f'{phase}  {limit}초 내 조건 미충족  |  마지막 관측  {last}')


def exercise(record, folder):
    check_scope()
    say(f'임시 프로젝트  {PROJECT}')
    try:
        compose('up', '-d', '--pull', 'never', timeout=90)
        web_id, prom_ip = verify_isolation()
        for phase, expected in PHASES:
            if phase == 'fail':
                say('모의 DB 조회 경로에만 HTTP 503을 설정합니다.')
            if phase == 'hold':
                say('경보 조건이 30초 동안 유지되는지 기다립니다.')
            if phase == 'recover':
                say('모의 응답을 HTTP 200으로 복원하고 경보 해제를 기다립니다.')
            record['phase'] = phase
            write_record(folder, record)
            event = observe(web_id, prom_ip, phase, record, folder)
            event['phase'] = phase
            event['observed_at_kst'] = datetime.now(KST).isoformat(timespec='milliseconds')
            require(event['state'] == expected, '예상한 경보 상태와 달라요.')
            record['events'].append(event)
            write_record(folder, record)
            db = event['metrics']['db']
            say(f"모의 DB  HTTP {db['probe_http_status_code']:.0f}  |  up={db['up']:.0f}  "
                f"|  probe_success={db['probe_success']:.0f}  |  {expected.upper()}")
            if phase == 'hold':
                require(event['activeAt'] and event['activeAt'] == record['events'][1]['activeAt'],
                        '대기와 발동 시점의 경보가 다릅니다.')
                record['live_http']['at_firing'] = live_db()
                say('PASS  모의 경보 발동 시 실제 /api/db/health HTTP 200')
                write_record(folder, record)
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        record['error'] = str(exc)
        say(f"중단  {record['phase']}  |  {exc}")
        try:
            logs = compose('logs', '--no-color', '--tail', '8', timeout=15)
            if logs:
                say('임시 실습 컨테이너의 마지막 로그')
                say(logs)
        except (OSError, subprocess.SubprocessError):
            pass
        raise
    finally:
        try:
            compose('down', '--timeout', '5', timeout=60)
            require(not docker('ps', '-aq', '--filter', 'label=com.docker.compose.project=' + PROJECT)
                    and not docker('network', 'ls', '-q', '--filter', 'label=com.docker.compose.project=' + PROJECT),
                    '임시 자원이 남아 있습니다.')
            record['cleaned'] = True
            say('PASS  임시 컨테이너와 네트워크 정리')
        except BaseException:
            say(f'임시 프로젝트 정리 재시도 명령  sudo docker compose -p {PROJECT} -f {ROOT / "compose.yaml"} down')
            raise


def main():
    require(os.geteuid() != 0, 'sudo 없이 python3 gp73/drill/run.py 로 실행하세요.')
    require(ROOT == Path.home() / 'homelab/monitoring/gp73/drill', '압축을 ~/homelab/monitoring 에 풀어 주세요.')
    for rel in ('blackbox.yml', 'prometheus/prometheus.yml', 'prometheus/gp73.rules.yml'):
        require((ROOT.parent / rel).is_file(), f'12-1 파일 확인 필요  {rel}')
    logs = Path.home() / 'homelab-local/logs/gp73-alerts'
    logs.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=logs, prefix=datetime.now(KST).strftime('%Y%m%d-%H%M%S-KST-')))
    record = {'scenario': 'synthetic HTTP 503 on isolated Docker network', 'project': PROJECT,
              'live_http': {}, 'events': [], 'cleaned': False, 'passed': False}
    record.update(revision='12-2.1', checks=[], phase='precheck')
    say('12-2.1  |  임시 Prometheus 상태를 짧게 나누어 확인합니다.')
    say(f"점검 기록  {folder / 'result.json'}")
    try:
        record['live_http']['before'] = live_db()
        say('PASS  시작 전 실제 /api/db/health HTTP 200')
        exercise(record, folder)
        record['live_http']['after'] = live_db()
        record.update(passed=True, phase='complete')
    finally:
        write_record(folder, record)
    say('PASS  모의 웹·앱 정상  |  DB 조회 200 → 503 → 200  |  실제 DB 조회 3회 모두 200')
    say('PASS  GP73HttpProbeFailed  INACTIVE → PENDING → FIRING → INACTIVE')
    say('PASS  12-2 완료')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('실습을 중단했습니다. 임시 프로젝트 정리 결과를 확인하세요.')
    except (OSError, HTTPException, ValueError, KeyError, subprocess.SubprocessError, RuntimeError) as exc:
        sys.exit(f'확인 필요  {exc}')
