import hashlib, hmac, json, os, shutil
import sys
try:
    from . import config
except Exception:
    config = None
DIR = (os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Geurimmon") if sys.platform == "win32"
       else os.path.expanduser("~/Library/Application Support/Geurimmon"))
FILE = os.path.join(DIR, "save.json")
# 거리 서명용 비밀 값. 깃헙에 공개할 때는 이 줄의 값을 config.py(올리지 않는 파일)의 SEAL_KEY 로 옮기고, 한 번 정하면 바꾸지 말 것 (바뀌면 기존 저장 파일이 변조로 판정됨)
_KEY = (getattr(config, "SEAL_KEY", "") or "grimmon-seal-7f3a91c2e8b04d55a6c1").encode()

def _canon(s):                                       # 서명 대상: 총 거리 / 게이지 거리 / 날짜별 거리 / uid
    d = {str(k): round(float(v), 2) for k, v in (s.get("daily") or {}).items()}
    return json.dumps({"t": round(float(s.get("total_cm", 0)), 2), "g": round(float(s.get("gauge_cm", 0)), 2), "d": d, "u": str(s.get("uid", ""))},
                      sort_keys=True, separators=(",", ":"))

def sign(s): return hmac.new(_KEY, _canon(s).encode(), hashlib.sha256).hexdigest()

def _read(f):
    try:
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else None
    except Exception:
        return None

def _ok(st):                                         # 서명이 없으면(옛 저장 파일) 정상으로 인정, 있으면 맞아야 정상
    try:
        sig = st.get("_sig")
        return sig is None or hmac.compare_digest(str(sig), sign(st))
    except Exception:
        return False

class Store:
    def __init__(self):
        os.makedirs(DIR, exist_ok=True)
        self.tampered = False

    def load(self):
        first, bad = None, False
        for f in (FILE, FILE + ".bak"):
            st = _read(f)
            if st is None: continue
            first = first or st
            if _ok(st):
                st.pop("_sig", None); self.tampered = bad; return st      # 정상 파일 (본 파일이 변조됐으면 백업으로 복구)
            bad = True
        if first is not None:                                             # 본 파일·백업이 모두 변조 → 거리만 0으로, 나머지(캐릭터 등)는 유지
            first.pop("_sig", None)
            first.update(total_cm=0.0, daily={}, gauge_cm=0.0, gift_ready=False); self.tampered = True
            return first
        return None

    def save(self, state):
        os.makedirs(DIR, exist_ok=True)
        out = {k: v for k, v in state.items() if k != "_sig"}; out["_sig"] = sign(out)
        tmp = f"{FILE}.{os.getpid()}.tmp"                 # 프로세스마다 임시 파일 이름을 따로 씀 (동시 저장 충돌 방지)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False)
            fh.flush(); os.fsync(fh.fileno())
        try:
            cur = _read(FILE)
            if cur is not None and _ok(cur):              # 변조된 파일이 정상 백업을 덮어쓰지 않게 정상일 때만 백업
                shutil.copy2(FILE, FILE + ".bak")
        except Exception:
            pass
        os.replace(tmp, FILE)
