import json, os, ssl
from urllib.request import Request, urlopen
from . import config

def _ctx():                                   # 인증서: certifi → 맥 시스템 번들 → 기본값 순
    paths = []
    try:
        import certifi; paths.append(certifi.where())
    except Exception:
        pass
    paths += ["/etc/ssl/cert.pem", "/opt/homebrew/etc/ca-certificates/cert.pem", "/opt/homebrew/etc/openssl@3/cert.pem"]
    for p in paths:
        if os.path.exists(p):
            try: return ssl.create_default_context(cafile=p)
            except Exception: pass
    return None
CTX = _ctx()
ROOM = ""                                     # 서버 입장 키 (메뉴 '서버 입장'에서 입력, 모든 요청에 X-Room 으로 실림)

def enc(grid): return "".join("." if v < 0 else "0123456789abcdef"[v] for v in grid)
def dec(s): return [-1 if c == "." else int(c, 16) for c in s]

def sync(snap, tab="all", submit=True):
    """submit=True 면 내 기록을 먼저 올린다. tab: all(전체) / today(오늘)."""
    url = getattr(config, "SERVER_URL", "").rstrip("/")
    if not url: raise RuntimeError("SERVER_URL 미설정")
    if not ROOM: raise RuntimeError("메뉴 '서버 입장'에서 키를 넣어주세요")
    h = {"Content-Type": "application/json", "X-Key": getattr(config, "SERVER_KEY", ""), "X-Room": ROOM, "User-Agent": "Geurimmon"}
    if submit:
        body = json.dumps({"uid": snap["uid"], "name": snap["name"], "cm": snap["total_cm"], "grid": enc(snap["grid"]),
                           "day": snap["day"], "today": snap["today"]}).encode()
        urlopen(Request(url + "/submit", body, h), timeout=8, context=CTX).read()
    return json.load(urlopen(Request(f"{url}/board?tab={tab}&day={snap['day']}", headers=h), timeout=8, context=CTX))

def _post(path, d, timeout):
    url = getattr(config, "SERVER_URL", "").rstrip("/")
    if not url: raise RuntimeError("SERVER_URL 미설정")
    h = {"Content-Type": "application/json", "X-Key": getattr(config, "SERVER_KEY", ""), "X-Room": ROOM, "User-Agent": "Geurimmon"}
    return json.load(urlopen(Request(url + path, json.dumps(d).encode(), h), timeout=timeout, context=CTX))

def ping(snap):
    """내 기록을 올리고, 지금 접속 중인 친구 목록(uid,name,cm,grid)을 받는다."""
    return _post("/ping", {"uid": snap["uid"], "name": snap["name"], "cm": snap["total_cm"], "grid": enc(snap["grid"]),
                           "day": snap["day"], "today": snap["today"], "full": 1 if snap.get("full") else 0, "gauge": float(snap.get("gauge") or 0),
                           "gridc": enc(snap["gridc"]) if snap.get("gridc") else ""}, 8)

def bye(uid): _post("/bye", {"uid": uid}, 2)

def check(key):
    """입장 키가 맞는지 서버에 확인 (틀리면 HTTP 403 예외)."""
    url = getattr(config, "SERVER_URL", "").rstrip("/")
    h = {"X-Key": getattr(config, "SERVER_KEY", ""), "X-Room": key, "User-Agent": "Geurimmon"}
    return json.load(urlopen(Request(url + "/auth", headers=h), timeout=8, context=CTX))

def assist(uid, name):
    """접속 중인 친구의 꽉 찬 게이지를 대신 눌러준다."""
    _post("/assist", {"uid": uid, "name": name}, 5)

def live(uid):
    """지금 접속 중인 친구들 [{uid, full, gauge}] (읽기 전용, 가벼움)."""
    url = getattr(config, "SERVER_URL", "").rstrip("/")
    h = {"X-Key": getattr(config, "SERVER_KEY", ""), "X-Room": ROOM, "User-Agent": "Geurimmon"}
    return json.load(urlopen(Request(f"{url}/live?uid={uid}", headers=h), timeout=5, context=CTX))

def fulls():
    """지금 게이지가 꽉 찬 접속 중인 친구들 [{uid, gauge}] (읽기 전용, 가벼움. 눌러줘서 비워진 걸 빨리 알아채는 용도)."""
    url = getattr(config, "SERVER_URL", "").rstrip("/")
    h = {"X-Key": getattr(config, "SERVER_KEY", ""), "X-Room": ROOM, "User-Agent": "Geurimmon"}
    return json.load(urlopen(Request(f"{url}/fulls", headers=h), timeout=5, context=CTX))

def poll(uid):
    """꽉 찬 내 게이지를 누가 눌러줬는지 확인 (읽기 전용, 가벼움)."""
    url = getattr(config, "SERVER_URL", "").rstrip("/")
    h = {"X-Key": getattr(config, "SERVER_KEY", ""), "X-Room": ROOM, "User-Agent": "Geurimmon"}
    return json.load(urlopen(Request(f"{url}/poll?uid={uid}", headers=h), timeout=5, context=CTX))
