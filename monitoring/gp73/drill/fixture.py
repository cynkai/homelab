"""Runs inside the temporary web container. No production address or DB credentials."""
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
import json
from pathlib import Path
import sys
from urllib.parse import urlencode

MARKER = Path('/tmp/gp73-drill-db-503')
ROUTES = {'web': '/', 'app': '/api/health', 'db': '/api/db/health'}
HEALTHY = {'up': 1, 'probe_success': 1, 'probe_http_status_code': 200}
FAILED = {'up': 1, 'probe_success': 0, 'probe_http_status_code': 503}
ALERT = 'GP73HttpProbeFailed'
OTHERS = {'GP73ProbeScrapeFailed', 'GP73TargetMissing'}
PHASES = {'start': 'inactive', 'fail': 'pending', 'hold': 'firing', 'recover': 'inactive'}
PROM = None  # Set from this drill's verified network, without a DNS lookup.


class Web(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        code = 200
        if self.path == ROUTES['web']:
            data = b'GP73 simulation - Web Tier OK'
        elif self.path == ROUTES['app']:
            data = b'{"status":"ok","service":"fastapi","simulation":true}'
        elif self.path == ROUTES['db']:
            if MARKER.is_file():
                code, data = 503, b'{"status":"unavailable","simulation":true}'
            else:
                data = b'{"status":"ok","message":"GP73 DB OK","simulation":true}'
        else:
            code, data = 404, b'{}'
        self.send_response(code)
        self.send_header('Content-Type', 'text/plain' if self.path == '/' else 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def api(path):
    conn = HTTPConnection(*PROM, timeout=2)
    try:
        conn.request('GET', '/api/v1/' + path)
        response = conn.getresponse()
        if response.status != 200:
            reason = response.read(1024).decode('utf-8', 'replace').strip()
            raise RuntimeError(f"Prometheus {path.split('?')[0]} HTTP {response.status} {reason[:160]}")
        result = json.loads(response.read())
        if result.get('status') != 'success':
            raise RuntimeError('Prometheus API 응답 확인 필요')
        return result['data']
    finally:
        conn.close()


def sample():
    expr = '{job="gp73_http",__name__=~"up|probe_success|probe_http_status_code"}'
    rows = api('query?' + urlencode({'query': expr}))['result']
    metrics = {key: {} for key in ROUTES}
    for row in rows:
        labels = row['metric']
        key, name = labels['endpoint'], labels['__name__']
        if (labels.get('job') != 'gp73_http' or labels['instance'] != 'http://web:8080' + ROUTES[key]
                or name in metrics[key]):
            raise RuntimeError('점검 대상 또는 시계열 중복 확인 필요')
        metrics[key][name] = float(row['value'][1])
    missing = [key + '/' + k for key, data in metrics.items() for k in HEALTHY if k not in data]
    if missing:
        raise RuntimeError('시계열 %d/9  대기 %s' % (9 - len(missing), ', '.join(missing[:3])))
    groups = api('rules?type=alert')['groups']
    rules = {r['name']: r for g in groups if g['name'] == 'gp73-http' for r in g['rules']}
    if set(rules) != OTHERS | {ALERT} or any(r.get('health') != 'ok' for r in rules.values()):
        detail = ', '.join(f"{key}={rule.get('health')}" for key, rule in rules.items())
        raise RuntimeError('규칙 평가 대기  ' + (detail or '규칙 0개'))
    if any(rules[k]['state'] != 'inactive' for k in OTHERS):
        detail = ', '.join(f"{k}={rules[k]['state']}" for k in sorted(OTHERS))
        raise RuntimeError('수집 상태 확인  ' + detail)
    rule = rules[ALERT]
    if rule['duration'] != 30:
        raise RuntimeError('기존 경보의 30초 유지 조건 확인 필요')
    alerts = rule.get('alerts') or []
    active = None
    if rule['state'] != 'inactive' or alerts:
        if len(alerts) != 1:
            raise RuntimeError('DB 조회 경보 1건 대기')
        alert = alerts[0]
        labels = alert['labels']
        if (labels.get('endpoint') != 'db' or labels.get('job') != 'gp73_http'
                or labels.get('instance') != 'http://web:8080/api/db/health'
                or alert['state'] != rule['state'] or not alert.get('activeAt')):
            raise RuntimeError('DB 조회 경보의 라벨과 상태 확인 필요')
        active = alert['activeAt']
    return {'metrics': metrics, 'state': rule['state'], 'activeAt': active,
            'for_seconds': rule['duration'], 'rule': ALERT, 'other_alerts': 'inactive'}


def targets():
    """Summarise only the three test scrapes, never dump config or headers."""
    try:
        active = api('targets?state=active')['activeTargets']
        rows = []
        for target in active:
            labels = target['labels']
            if labels.get('job') == 'gp73_http':
                error = (target.get('lastError') or '')[:180]
                rows.append(f"{labels.get('endpoint')}={target['health']} {error}".strip())
        return ' | '.join(sorted(rows)) or 'gp73_http 대상 0개'
    except (OSError, HTTPException, ValueError, RuntimeError, KeyError) as err:
        return f'대상 조회 실패  {err}'


def observe_once(phase):
    # Retrying a short request cannot invert the simulated state twice.
    if phase == 'fail':
        MARKER.touch(exist_ok=True)
    elif phase == 'recover':
        MARKER.unlink(missing_ok=True)
    elif MARKER.is_file() != (phase == 'hold'):
        raise SystemExit('모의 응답 상태가 예상과 달라요.')
    target = PHASES[phase]
    wanted = {'web': HEALTHY, 'app': HEALTHY, 'db': FAILED if phase in ('fail', 'hold') else HEALTHY}
    try:
        current = sample()
    except (OSError, HTTPException, ValueError, RuntimeError, KeyError) as err:
        return {'wait': str(err)[:300], 'targets': targets()}
    if current['state'] == target and current['metrics'] == wanted:
        return current
    detail = []
    for k, values in current['metrics'].items():
        if k == 'db' or values != wanted[k]:
            detail.append(f"{k} HTTP {values['probe_http_status_code']:g} up={values['up']:g} "
                          f"probe_success={values['probe_success']:g}")
    waiting = {'wait': f"{current['state']} → {target}  " + ' | '.join(detail)}
    if phase == 'start' or any(v['up'] != 1 for v in current['metrics'].values()):
        waiting['targets'] = targets()
    return waiting


if __name__ == '__main__':
    arg = sys.argv[1]
    if arg == 'serve':
        with ThreadingHTTPServer(('0.0.0.0', 8080), Web) as server:
            server.serve_forever()
    elif arg in PHASES and len(sys.argv) == 3:
        PROM = (str(IPv4Address(sys.argv[2])), 9090)
        print(json.dumps(observe_once(arg), ensure_ascii=True, allow_nan=False), flush=True)
    else:
        raise SystemExit('알 수 없는 실습 단계 또는 주소')
