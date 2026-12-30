"""Read-only Git inventory. --records also compares the two 2026-12-16 lab records."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
GROUP = "three-tier/"
BRANCHES = ("main", "lab/gp73-three-tier")
FAILURE_ID = "13fad5df0f866a0c1bc77cc0f083869e"
FILES = set("""
.gitignore README.md compose.yaml compose.override.yaml compose.db.yaml
web/public/index.html web/api.conf
app/.dockerignore app/Dockerfile app/Dockerfile.db app/Dockerfile.db.dockerignore
app/requirements.txt app/main.py app/api_db.py db/001-gp73.sql
docs/11-2-fastapi.md docs/11-3-postgresql.md docs/11-3-verification.md
docs/11-4-restore.md docs/11-4-verification.md docs/11-5-recovery.md docs/11-6-report.md
scripts/check-api.py scripts/lab.py scripts/verify-backup.py scripts/check-recovery.py
scripts/check-project.py
""".split())


def need(test, msg):
    if not test:
        raise ValueError(msg)


def git(*args):
    # No optional index refresh, no network operations, staging or commits.
    out = subprocess.run(["git", "--no-optional-locks", *args], cwd=REPO,
                         stdout=subprocess.PIPE, check=True).stdout
    return os.fsdecode(out)


def list_paths(*args):
    return {s for s in git("ls-files", "-z", *args, "--", GROUP).split("\0") if s}


def inventory():
    need(ROOT.name == "three-tier" and Path(git("rev-parse", "--show-toplevel").strip()).resolve() == REPO,
         "homelab 저장소 아래의 three-tier 폴더에서 실행하세요.")
    branch = git("branch", "--show-current").strip()
    statuses = [s for s in git("status", "--porcelain=v1", "-z", "--untracked-files=all",
                               "--no-renames").split("\0") if s]
    tracked = list_paths("--cached")
    untracked = list_paths("--others", "--exclude-standard")
    present = {s[len(GROUP):] for s in tracked | untracked}
    outside = [s for s in statuses if not s[3:].startswith(GROUP) and s[0] not in " ?"]
    inside = [s for s in statuses if s[3:].startswith(GROUP)]
    staged = [s for s in inside if s[0] not in " ?"]
    unexpected = sorted(s for s in present - FILES if Path(s).name != ".gitkeep")
    missing = sorted(FILES - present)
    changed = [s for s in inside if 'D' in s[:2] or 'U' in s[:2] or s[:2] == 'AA' or 'T' in s[:2]]
    unsafe = []
    for path in sorted(FILES):
        p = ROOT / path
        if not p.is_file() or p.is_symlink() or p.resolve() != p or p.stat().st_size == 0:
            unsafe.append(path)
    probes = ['.env', 'secrets/admin', 'backups/homelab.dump', 'logs/result.json',
              'gp73-step11-6.zip', 'homelab.dump', 'verified.json']
    check = subprocess.run(["git", "--no-optional-locks", "check-ignore", "--no-index", "-z", "--stdin"],
                           cwd=REPO, input="".join(GROUP + p + "\0" for p in probes).encode(),
                           stdout=subprocess.PIPE)
    need(check.returncode in (0, 1), "Git 제외 규칙을 읽지 못했어요.")
    ignored = set(os.fsdecode(check.stdout).split("\0"))
    not_ignored = [p for p in probes if GROUP + p not in ignored]
    print("브랜치 ", repr(branch or "detached HEAD"))
    print(f"three-tier  필수 파일 {len(FILES & present)}/{len(FILES)}  |  미추적 {len(untracked)}개  |  스테이징된 변경 {len(staged)}개")
    print(f"저장소의 다른 경로에 스테이징된 변경  {len(outside)}개")
    issues = []
    if branch not in BRANCHES:
        issues.append("예상 브랜치는 " + " 또는 ".join(BRANCHES) + "예요. 현재 작업 위치를 검토하세요.")
    if outside:
        issues.append("다른 경로의 스테이징 내역도 다음 커밋에 포함될 수 있어요.")
    if missing:
        issues.append("누락 또는 Git 제외  " + ", ".join(missing))
    if unsafe:
        issues.append("일반 파일 여부·빈 파일·심볼릭 링크 확인  " + ", ".join(unsafe))
    if unexpected:
        # Keep private filenames out of shared terminal summaries.
        issues.append(f"목록 밖 파일 {len(unexpected)}개가 추적 중이거나 Git에 추가 가능해요. 로컬에서 git status --short -uall -- . 로 검토하세요.")
    if changed:
        issues.append(f"삭제·충돌·파일 유형 변경 {len(changed)}건을 확인하세요.")
    if not_ignored:
        issues.append("제외 규칙이 적용되지 않은 예시  " + ", ".join(not_ignored))
    if issues:
        for warning in issues:
            print("검토 필요 ", warning)
        return False
    print("PASS  Git 파일 목록과 기본 제외 규칙 확인")
    return True


def record(folder, pattern):
    paths = list(folder.glob(pattern))
    need(len(paths) == 1, f"{pattern} 기록 한 개를 찾지 못했어요. 기존 실험은 다시 실행하지 마세요.")
    path = paths[0]
    need(path.resolve() == path and path.is_file() and path.stat().st_size < 2_000_000,
         "기록 파일의 경로나 크기를 확인하세요.")
    data = json.loads(path.read_text(encoding="utf-8"))
    need(isinstance(data, dict) and data.get("result") == "PASS", "점검 완료 기록이 아니에요.")
    return data


def records():
    # These timestamps identify the runs documented in docs/11-6-report.md.
    # No database contact, dump files or secret files are needed.
    base = Path.home() / "homelab-local"
    backup = record(base / "backups/gp73-pg18", "20261216-191028-KST-*/verified.json")
    check = backup["restored"]
    need(backup["database"] == "homelab" and backup["table"] == "lab.probe"
         and backup["restore_database"] == "gp73_restore" and check == backup["original_before_and_after"]
         and check["rows"] == 1 and check["role"] == "gp73_reader" and check["probe_ok"] is True
         and check["dml_allowed"] is False and re.fullmatch("[a-f0-9]{64}", check["rows_sha256"])
         and re.fullmatch("[a-f0-9]{64}", backup["archive_sha256"]), "11-4 기록과 보고서의 값이 달라요.")
    print("PASS  11-4 기록  |  1행 복원, 내용 해시와 조회 권한 확인")
    recovery = record(base / "logs/gp73-recovery", "20261216-192002-KST-*/result.json")
    need(recovery["web_app_unchanged"] is True and recovery["start_command_ok"] is True,
         "11-5 컨테이너 재시작 확인 항목이 달라요.")
    ids = []
    for label, code in (("정상", 200), ("중지 중", 503), ("복구 후", 200)):
        rows = recovery["phases"][label]
        need(len(rows) == 3 and [(item["path"], item["status"]) for item in rows] ==
             [("/", 200), ("/api/health", 200), ("/api/db/health", code)]
             and all(item["ok"] is True for item in rows), f"{label} HTTP 응답 기록을 확인하세요.")
        rid = rows[-1]["request_id"]
        need(re.fullmatch("[0-9a-f]{32}", rid)
             and set(recovery["log_matches"][rid]) == {"fastapi", "nginx"}, f"{label} 로그 대조 기록을 확인하세요.")
        ids.append(rid)
    elapsed = recovery["first_good_db_response_s"]
    # Console and JSON were rounded separately to 2 and 3 decimal places.
    need(len(set(ids)) == 3 and ids[1] == FAILURE_ID and math.isclose(elapsed, 0.79, abs_tol=0.00501),
         "11-5 요청 ID 또는 관측 시간이 보고서와 달라요.")
    print(f"PASS  11-5 기록  |  200 → 503 → 200, 요청 ID 3건 대조, JSON 기록 {elapsed:.3f}초")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", action="store_true", help="2026-12-16의 실습 기록 JSON 두 개도 대조합니다.")
    args = parser.parse_args()
    ok = inventory()
    if args.records:
        records()
    print("읽기 전용 점검  |  파일 내용 전체의 비밀값 검사는 별도로 필요해요.")
    if not ok:
        raise SystemExit(1)
    print("PASS  11-6 문서·Git 점검 완료" if args.records else "PASS  11-6 Git 목록 점검 완료")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Git 명령 종료 코드 {exc.returncode}. 위 오류를 확인하세요.") from None
    except (KeyError, ValueError, OSError, TypeError, IndexError) as exc:
        raise SystemExit(f"확인 필요  {exc}") from None
