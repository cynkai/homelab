"""Check the existing page and an API response through the local Nginx listener."""
import argparse
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def get(path):
    for attempt in range(6):
        conn = HTTPConnection('127.0.0.1', 8080, timeout=4)
        try:
            conn.request('GET', path)
            res = conn.getresponse()
            body = res.read()
            if res.status == 200:
                return res.getheader('X-Request-ID', ''), body
            error = f'{path} → HTTP {res.status}'
            if res.status not in (502, 503, 504):
                break
        except (OSError, HTTPException) as exc:
            error = f'{path} → {exc}'
        finally:
            conn.close()
        if attempt < 5:
            time.sleep(1)
    raise SystemExit(f'확인 필요  {error}  |  sudo docker compose logs --tail=30 web app')


def check_logs(request_id):
    print('최근 web, app 로그에서 같은 요청 ID를 확인할게요.', flush=True)
    command = ['sudo', 'docker', 'compose', 'logs', '--no-color', '--no-log-prefix',
               '--since', '2m', '--tail', '100', 'web', 'app']
    seen = {}
    for attempt in range(4):
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        if result.returncode:
            raise SystemExit('로그를 불러올 수 없어요. Ubuntu에서 sudo docker compose logs --tail=20 web app 을 확인하세요.')
        for line in result.stdout.splitlines() + result.stderr.splitlines():
            if request_id not in line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            if (record.get('request_id') == request_id and record.get('status') == 200
                    and record.get('method') == 'GET' and record.get('path') == '/api/health'):
                seen[record.get('service')] = record
        if {'nginx', 'fastapi'} <= seen.keys():
            print('PASS  Nginx·FastAPI 로그의 요청 ID와 응답 코드 200 일치')
            return
        if attempt < 3:
            time.sleep(0.7)
    missing = ', '.join(sorted({'nginx','fastapi'} - seen.keys()))
    raise SystemExit(f'HTTP 검사는 통과했지만 {missing} 로그에서 해당 요청을 찾지 못했어요.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--logs', action='store_true',
                        help='sudo docker compose logs로 해당 요청을 대조합니다.')
    opts = parser.parse_args()

    homepage = ROOT / 'web' / 'public' / 'index.html'
    if not homepage.is_file():
        raise SystemExit('기존 web/public/index.html을 먼저 확인하세요.')
    _, page = get('/')
    if not page or page != homepage.read_bytes():
        raise SystemExit('기존 web/public/index.html과 / 에서 받은 본문이 달라요.')
    print('PASS  /  200  기존 웹페이지 일치')
    rid, content = get('/api/health')
    try:
        body = json.loads(content)
    except (ValueError, UnicodeError):
        raise SystemExit('API가 JSON을 보내지 않았어요. Nginx의 /api/ 설정을 확인하세요.')
    if not isinstance(body, dict) or body.get('status') != 'ok' or body.get('service') != 'fastapi':
        raise SystemExit('API 본문의 status 또는 service 값을 확인하세요.')
    if not re.fullmatch('[0-9a-f]{32}', rid) or body.get('request_id') != rid:
        raise SystemExit('Nginx의 X-Request-ID 헤더와 FastAPI 본문의 request_id가 일치하지 않아요.')
    print('PASS  /api/health  200  fastapi')
    print('X-Request-ID', rid)
    if opts.logs:
        check_logs(rid)


if __name__ == '__main__':
    main()
