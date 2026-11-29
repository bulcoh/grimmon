"""맥: 새 빌드를 처음 실행할 때, 입력 모니터링이 이 앱에 적용 안 돼 있으면 옛 항목을 자동으로 지우고(−와 같음) 허용 창을 다시 띄움.
- build_mac.command 가 빌드할 때마다 geurimmon/_build.py (BUILD = "시각") 를 만들어 넣어야 동작. 없으면(run.sh 개발 실행) 아무것도 안 함.
- 같은 빌드는 한 번만, 이미 허용돼 있으면 아무것도 안 함. main.py 에서 Tracker 시작 전에 permfix.run() 호출."""
import os, subprocess, sys

def run():
    if sys.platform != "darwin": return
    try:
        from ._build import BUILD
    except Exception:
        return
    try:
        import Quartz
        from Foundation import NSBundle
        from .store import DIR
        mark = os.path.join(DIR, "perm_build.txt")
        last = open(mark, encoding="utf-8").read().strip() if os.path.exists(mark) else ""
        if last == str(BUILD): return                       # 이미 처리한 빌드
        with open(mark, "w", encoding="utf-8") as f: f.write(str(BUILD))
        if Quartz.CGPreflightListenEventAccess(): return    # 이 빌드에 이미 적용돼 있음
        bid = str(NSBundle.mainBundle().bundleIdentifier() or "")
        if not bid or bid.lower().startswith("org.python") or "python" in bid.lower(): return   # 개발 실행은 제외
        subprocess.run(["/usr/bin/tccutil", "reset", "ListenEvent", bid], timeout=10, capture_output=True)
        Quartz.CGRequestListenEventAccess()                 # 허용 요청 새로 띄우기
    except Exception as ex:
        print("permfix:", ex)
