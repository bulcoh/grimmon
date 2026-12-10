import hashlib, hmac, json, os, shutil
import sys
try:
    from . import config
except Exception:
    config = None
DIR = (os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Geurimmon") if sys.platform == "win32"
       else os.path.expanduser("~/Library/Application Support/Geurimmon"))
FILE = os.path.join(DIR, "save.json")
MARK = os.path.join(DIR, ".g2")                      # 전체 서명(v2)으로 한 번이라도 저장했다는 표시: 이 뒤로는 옛 형식(v1) 파일을 받아주지 않음
# 서명용 비밀 값. 깃헙에 공개할 때는 이 줄의 값을 config.py(올리지 않는 파일)의 SEAL_KEY 로 옮기고, 한 번 정하면 바꾸지 말 것 (바뀌면 기존 저장 파일이 변조로 판정됨)
_KEY = (getattr(config, "SEAL_KEY", "") or "키 입력").encode()

def _canon(s):                                       # v1(옛 형식) 서명 대상: 총 거리 / 게이지 거리 / 날짜별 거리 / uid 만
    d = {str(k): round(float(v), 2) for k, v in (s.get("daily") or {}).items()}
    return json.dumps({"t": round(float(s.get("total_cm", 0)), 2), "g": round(float(s.get("gauge_cm", 0)), 2), "d": d, "u": str(s.get("uid", ""))},
                      sort_keys=True, separators=(",", ":"))

def sign(s): return hmac.new(_KEY, _canon(s).encode(), hashlib.sha256).hexdigest()

def _canon2(s):                                      # v2 서명 대상: _sig/_v 를 뺀 저장 내용 전부 (픽셀 수·그림·구매 여부 포함)
    return json.dumps({k: v for k, v in s.items() if k not in ("_sig", "_v")}, sort_keys=True, separators=(",", ":"), default=str)

def sign2(s): return hmac.new(_KEY, b"v2:" + _canon2(s).encode(), hashlib.sha256).hexdigest()

def seal(s):                                         # 저장/내보내기용: 전체 내용에 서명을 붙인 사본
    out = {k: v for k, v in s.items() if k not in ("_sig", "_v")}; out["_v"] = 2; out["_sig"] = sign2(out); return out

def verify2(st):                                     # v2 서명이 맞는가 (가져오기는 이것만 인정)
    try: return st.get("_v") == 2 and hmac.compare_digest(str(st.get("_sig")), sign2(st))
    except Exception: return False

def _read(f):
    try:
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else None
    except Exception:
        return None

def _legacy_ok(st):                                  # 옛 형식: 서명이 없으면(아주 옛 파일) 인정, 있으면 거리 서명이 맞아야 함
    try:
        sig = st.get("_sig")
        return sig is None or hmac.compare_digest(str(sig), sign(st))
    except Exception:
        return False

def _ok(st):                                         # v2 는 전체 서명 검사. 옛 형식은 아직 v2 로 저장한 적 없을 때(첫 업데이트)만 한 번 인정
    if st.get("_v") == 2: return verify2(st)
    return (not os.path.exists(MARK)) and _legacy_ok(st)

def _used(s):                                        # 그림에 실제로 쓰인 색별 픽셀 수 (변조로 판정됐을 때 보유 픽셀을 여기에 맞춤)
    c = [0] * 36; grids = [s.get("grid"), s.get("grid_click"), s.get("grid_full")]
    for p in s.get("presets") or []:
        if isinstance(p, dict): grids += [p.get("g"), p.get("c"), p.get("f")]
    for g in grids:
        for v in g or ():
            if isinstance(v, int) and 0 <= v < 36: c[v] += 1
    return c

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
                st.pop("_sig", None); st.pop("_v", None); self.tampered = bad; return st      # 정상 파일 (본 파일이 변조됐으면 백업으로 복구)
            bad = True
        if first is not None:                                             # 본 파일·백업이 모두 변조 → 거리는 0, 보유 픽셀은 그림에 쓰인 만큼만, 나머지(캐릭터 등)는 유지
            first.pop("_sig", None); first.pop("_v", None)
            first.update(total_cm=0.0, daily={}, gauge_cm=0.0, gift_ready=False, owned=_used(first)); self.tampered = True
            return first
        return None

    def save(self, state):
        os.makedirs(DIR, exist_ok=True)
        out = seal(state)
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
        try:
            if not os.path.exists(MARK):
                with open(MARK, "w") as fh: fh.write("2")
        except Exception:
            pass
