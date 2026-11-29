import hashlib, json, os, re, shutil, subprocess, sys, tempfile, threading, zipfile
from urllib.request import Request, urlopen
from PySide6.QtCore import QObject, Signal
from . import config
from .board import CTX

WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
FROZEN = bool(getattr(sys, "frozen", False))            # 패키징된 앱일 때만 자동 교체 (run.sh 개발 실행은 릴리즈 페이지 안내)

def _ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", s)[:3]) or (0,)

def _get(url, timeout=15):
    return urlopen(Request(url, headers={"User-Agent": "Grimmon", "Accept": "application/vnd.github+json"}), timeout=timeout, context=CTX)

def _target():                                          # 교체할 대상: 맥은 .app, 윈도우는 exe 가 있는 폴더
    exe = os.path.abspath(sys.executable)
    if MAC:
        t = os.path.dirname(os.path.dirname(os.path.dirname(exe)))
        return t if t.endswith(".app") else None
    return os.path.dirname(exe)

def _writable(path):
    try:
        d = path if os.path.isdir(path) else os.path.dirname(path)
        if MAC: return os.access(path, os.W_OK) and os.access(os.path.dirname(path), os.W_OK) and "AppTranslocation" not in path
        p = os.path.join(d, ".grimmon_w"); open(p, "w").close(); os.remove(p); return True
    except Exception:
        return False

def _pick(assets):                                      # 이 OS 용 zip 과 검증값(sha256) 찾기
    key = "mac" if MAC else "win"
    for a in assets:
        n = a.get("name", "").lower()
        if n.endswith(".zip") and key in n:
            sha = str(a.get("digest") or "")
            if sha.startswith("sha256:"): sha = sha[7:]
            else:
                sha = ""
                for b in assets:
                    if b.get("name") == a["name"] + ".sha256":
                        try: sha = _get(b["browser_download_url"]).read(300).decode().split()[0]
                        except Exception: pass
            return {"name": a["name"], "url": a["browser_download_url"], "size": a.get("size") or 0, "sha": sha.lower()}
    return None

class Updater(QObject):
    done = Signal(dict)                                 # 업데이트 확인 결과
    progress = Signal(int)                              # 내려받기 진행률 0~100
    applied = Signal(dict)                              # {"ok": True} 이면 교체 도우미가 시작됨 → 앱이 종료돼야 함

    def check(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        if config.GITHUB_OWNER == "YOUR_GITHUB_ID":
            self.done.emit({"ok": False, "err": "깃헙 주소가 아직 설정되지 않았어요 (geurimmon/config.py)"}); return
        url = f"https://api.github.com/repos/{config.GITHUB_OWNER}/{config.GITHUB_REPO}/releases/latest"
        try:
            d = json.load(_get(url, 10))
            tag = d.get("tag_name", "")
            asset = _pick(d.get("assets") or [])
            t = _target() if FROZEN else None
            auto = bool(FROZEN and asset and asset["sha"] and t and _writable(t))
            self.done.emit({"ok": True, "tag": tag, "url": d.get("html_url"), "newer": _ver(tag) > _ver(config.VERSION),
                            "notes": (d.get("body") or "")[:400], "asset": asset, "auto": auto})
        except Exception as e:
            self.done.emit({"ok": False, "err": str(e)})

    def install(self, r):
        threading.Thread(target=self._install, args=(r,), daemon=True).start()

    def _install(self, r):
        tmp = tempfile.mkdtemp(prefix="grimmon_upd_")
        try:
            a = r["asset"]; zp = os.path.join(tmp, "new.zip"); h = hashlib.sha256(); got = 0
            with _get(a["url"], 30) as resp, open(zp, "wb") as f:
                total = int(resp.headers.get("Content-Length") or a["size"] or 0)
                while True:
                    b = resp.read(262144)
                    if not b: break
                    f.write(b); h.update(b); got += len(b)
                    if total: self.progress.emit(min(99, got * 100 // total))
            if h.hexdigest().lower() != a["sha"]: raise RuntimeError("받은 파일이 올바르지 않아요 (검증 실패)")
            x = os.path.join(tmp, "x"); os.makedirs(x)
            tgt = _target()
            if not tgt or not _writable(tgt): raise RuntimeError("앱 폴더에 쓸 수 없어요. 응용 프로그램(또는 설치) 폴더로 옮긴 뒤 다시 시도해 주세요.")
            if MAC: self._mac(zp, x, tgt, tmp)
            else: self._win(zp, x, tgt, tmp)
            self.progress.emit(100); self.applied.emit({"ok": True})
        except Exception as e:
            shutil.rmtree(tmp, ignore_errors=True)
            self.applied.emit({"ok": False, "err": str(e)})

    def _mac(self, zp, x, tgt, tmp):
        subprocess.run(["/usr/bin/ditto", "-x", "-k", zp, x], check=True, timeout=300)
        new = next((os.path.join(x, n) for n in os.listdir(x) if n.endswith(".app")), None)
        if not new: raise RuntimeError("업데이트 파일에서 앱을 찾지 못했어요")
        if subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", new], capture_output=True).returncode != 0:
            raise RuntimeError("새 앱의 서명 검증에 실패했어요")
        sh = os.path.join(tmp, "swap.sh")
        with open(sh, "w", encoding="utf-8") as f:
            f.write('#!/bin/bash\nPID="$1"; NEW="$2"; TARGET="$3"; BAK="$4"; TMP="$5"\n'
                    'for i in $(seq 1 80); do kill -0 "$PID" 2>/dev/null || break; sleep 0.5; done\nsleep 0.5\n'
                    'mv "$TARGET" "$BAK" || { open "$TARGET"; exit 1; }\n'
                    'if ditto "$NEW" "$TARGET"; then xattr -dr com.apple.quarantine "$TARGET" 2>/dev/null; rm -rf "$BAK"\n'
                    'else rm -rf "$TARGET"; mv "$BAK" "$TARGET"; fi\n'
                    'open "$TARGET"\nrm -rf "$TMP"\n')
        subprocess.Popen(["/bin/bash", sh, str(os.getpid()), new, tgt, tgt + ".old", tmp], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _win(self, zp, x, tgt, tmp):
        with zipfile.ZipFile(zp) as z: z.extractall(x)
        exe = os.path.basename(sys.executable); src = None
        for root, _, files in os.walk(x):
            if exe in files: src = root; break
        if not src: raise RuntimeError("업데이트 파일에서 앱을 찾지 못했어요")
        bat = os.path.join(tmp, "swap.bat")
        with open(bat, "w", encoding="ascii") as f:                      # 경로는 인자로 넘김 (한글 사용자 이름 대응)
            f.write('@echo off\r\nset PID=%~1\r\n:wait\r\ntasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul\r\n'
                    'if not errorlevel 1 (ping 127.0.0.1 -n 2 >nul & goto wait)\r\n'
                    'robocopy "%~2" "%~3" /E /R:10 /W:1 /NFL /NDL /NJH /NJS >nul\r\n'
                    'start "" "%~3\\%~4"\r\n'
                    'ping 127.0.0.1 -n 3 >nul\r\nrmdir /s /q "%~5"\r\n')
        subprocess.Popen([bat, str(os.getpid()), src, tgt, exe, tmp], creationflags=0x08000000 | 0x00000200, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
