"""GP73 · Nginx에서 전달한 요청 ID로 두 서비스의 처리 기록을 연결한다."""
import json
import re
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def record_request(request: Request, call_next):
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if re.fullmatch(r"[0-9a-f]{32}", incoming) else uuid4().hex
    request.state.request_id = request_id
    start = perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        # 성공한 컨테이너 내부 상태 점검은 생략한다. 쿼리와 본문은 기록하지 않는다.
        internal = request.client is not None and request.client.host == "127.0.0.1"
        if not (internal and not incoming and request.url.path == "/api/health" and status == 200):
            print(json.dumps({
                "service": "fastapi",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": status,
                "duration_ms": round((perf_counter() - start) * 1000, 2),
            }), flush=True)


@app.api_route("/api/health", methods=["GET", "HEAD"])
async def health(request: Request):
    return {"status": "ok", "service": "fastapi", "request_id": request.state.request_id}
