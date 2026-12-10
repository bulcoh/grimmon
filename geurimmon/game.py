import collections, threading, random, datetime, time, uuid
from . import config
from .sprites import BASE_COLOR, SHAPE_PIXELS, SHAPES

SIZE = 32
EMPTY = -1
FULL_COST = 50                                  # 게이지 상태(꽉 찼을 때 모습) 구매에 드는 픽셀 수
PALETTE = [round(255 - i * 255 / 15) for i in range(16)]  # 0=흰색 ... 15=검정
NPIX = 36                                       # 픽셀 종류: 0~15 흑백, 16~35 컬러
COLORS = ['#0A8304', '#13CC80', '#CBE544', '#D0F1C4', '#15788D', '#00D5FF', '#80FFEA', '#D4F1FF', '#A54B4B', '#F9392C', '#F37C54', '#FFC24D', '#4D1F4D', '#A53A82', '#FF5883', '#FFB2C6', '#283B73', '#266EFF', '#6E66CB', '#8CB1FF']   # 컬러 20색 (색 번호 16~35). 위→아래 색 계열(초록/청록/빨강/보라/파랑), 왼→오른 어두움→밝음
def to_gray(v):                                  # 컬러를 가장 가까운 흑백 번호로 (이전 버전 앱에는 이렇게 바꿔 보냄)
    if v < 16: return v
    h = COLORS[v - 16]; lum = 0.299 * int(h[1:3], 16) + 0.587 * int(h[3:5], 16) + 0.114 * int(h[5:7], 16)
    return max(0, min(15, round((255 - lum) * 15 / 255)))
def fix_state(s):                                # 옛 저장(픽셀 16칸)을 36칸으로 늘림
    for k, n in (("owned", NPIX), ("color_made", 20)):
        a = [int(v) if isinstance(v, (int, float)) else 0 for v in (s.get(k) or [])][:n]; s[k] = a + [0] * (n - len(a))

def defaults():
    return {"total_cm": 0.0, "daily": {}, "gauge_cm": 0.0, "gift_ready": False,
            "hatched": False, "owned": [0] * NPIX, "color_made": [0] * 20, "grid": [EMPTY] * (SIZE * SIZE),
            "name": "", "device": None, "always_on_top": False,
            "close_to_tray": True, "tray_hint_shown": False, "setup_done": False,
            "unseen": 0, "uid": uuid.uuid4().hex, "shape_done": False,
            "grid_click": [EMPTY] * (SIZE * SIZE), "click_on": False, "bob": False,
            "grid_full": [EMPTY] * (SIZE * SIZE), "full_on": False, "full_unlocked": False,      # 게이지 상태: 구매(full_unlocked)해야 편집 가능
            "presets": [None, None, None], "preset": 0}      # 프리셋 3칸: 쓰고 있는 칸(preset)의 그림은 grid/grid_click/click_on, 나머지 칸은 presets[i]={"g","c","on"} 에 보관

def fmt_distance(cm, hatched):
    return f"{cm / 100:.2f}m" if hatched else f"{int(cm)}cm"

class Game:
    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self.s = defaults()
        self.s.update(store.load() or {}); fix_state(self.s)
        if not (isinstance(self.s.get("presets"), list) and len(self.s["presets"]) == 3): self.s["presets"] = [None, None, None]
        self.s["preset"] = int(self.s.get("preset") or 0) % 3
        self.dirty = False
        self._win, self._wsum = collections.deque(), 0.0      # 속도 상한용: 최근 1초간 인정된 거리

    # 입력 스레드에서 호출됨: 메모리 갱신만 한다 (디스크 저장 금지)
    def add_distance(self, cm):
        now = time.monotonic(); win = self._win                # 어떤 1초 구간에서도 MAX_CM_PER_SEC(기본 140cm)까지만 인정
        while win and now - win[0][0] > 1.0: self._wsum -= win.popleft()[1]
        cm = min(cm, max(0.0, getattr(config, "MAX_CM_PER_SEC", 140.0) - self._wsum))
        if cm <= 0: return
        win.append((now, cm)); self._wsum += cm
        with self.lock:
            s = self.s
            s["total_cm"] += cm
            d = datetime.date.today().isoformat()
            s["daily"][d] = s["daily"].get(d, 0.0) + cm
            if s["hatched"] and not s["gift_ready"]:
                s["gauge_cm"] += cm
                if s["gauge_cm"] >= config.GIFT_CM:
                    s["gauge_cm"] = config.GIFT_CM
                    s["gift_ready"] = True
            self.dirty = True

    def today_cm(self):
        return self.s["daily"].get(datetime.date.today().isoformat(), 0.0)

    def _grant(self, n, color_chance=0.0):
        colors = [random.randrange(16) for _ in range(n)]
        if color_chance and n and random.random() < color_chance: colors[random.randrange(n)] = 16 + random.randrange(20)      # 한 번 터질 때 확률적으로 컬러 픽셀 1개가 섞임
        with self.lock:
            for c in colors:
                self.s["owned"][c] += 1
            self.dirty = True
        return colors

    def hatch(self):
        with self.lock:
            self.s["hatched"] = True
            self.s["gauge_cm"] = 0.0
        colors = self._grant(50)                    # 랜덤 픽셀 50개
        with self.lock:
            self.s["owned"][BASE_COLOR] += SHAPE_PIXELS   # 기본 도형(옅은 흰색) 재료
            self.s["unseen"] = 0
        return colors

    def claim_gift(self):
        """게이지 보상: 랜덤 5~7개. 지급·저장은 애니메이션과 무관하게 먼저 처리."""
        if not self.s["gift_ready"]:
            return []
        with self.lock:
            self.s["gift_ready"] = False
            self.s["gauge_cm"] = 0.0
        colors = self._grant(random.randint(5, 7), 1 / 50)
        with self.lock:
            self.s["unseen"] += len(colors)
        return colors

    def apply_shape(self, name):                 # 처음 고른 기본 도형으로 캐릭터 시작
        with self.lock:
            g, free = [EMPTY] * (SIZE * SIZE), self.s["owned"][BASE_COLOR]
            for i in SHAPES[name]:
                if free > 0: g[i] = BASE_COLOR; free -= 1
            self.s["grid"] = g; self.s["shape_done"] = True; self.dirty = True

    def reset_progress(self):                    # 디버그: 알부터 다시 (기기/프로그램 설정은 유지, uid 새로 발급)
        with self.lock:
            keep = {k: self.s[k] for k in ("device", "always_on_top", "close_to_tray", "tray_hint_shown", "setup_done")}
            self.s = defaults(); self.s.update(keep); self.dirty = True

    def placed(self):                            # 기본형 + 클릭형에 쓰인 픽셀 합계
        c = [0] * NPIX; act = self.s.get("preset", 0); grids = [self.s["grid"], self.s.get("grid_click") or (), self.s.get("grid_full") or ()]
        for i, p in enumerate(self.s.get("presets") or ()):             # 쓰고 있지 않은 프리셋에 놓인 픽셀도 같은 풀에서 차감
            if i != act and p: grids += [p.get("g") or (), p.get("c") or (), p.get("f") or ()]
        for gr in grids:
            for v in gr:
                if v >= 0:
                    c[v] += 1
        return c

    def preset_list(self):                       # 편집창용: 프리셋 3칸의 복사본 [{"base","click","on"}...]
        n, act, out = SIZE * SIZE, self.s.get("preset", 0), []
        fix = lambda g: list(g) if g and len(g) == n else [EMPTY] * n
        for i in range(3):
            p = self.s["presets"][i] if i != act else None
            if i == act: out.append({"base": fix(self.s["grid"]), "click": fix(self.s.get("grid_click")), "on": bool(self.s.get("click_on")), "full": fix(self.s.get("grid_full")), "fon": bool(self.s.get("full_on"))})
            else: out.append({"base": fix((p or {}).get("g")), "click": fix((p or {}).get("c")), "on": bool((p or {}).get("on")), "full": fix((p or {}).get("f")), "fon": bool((p or {}).get("fon"))})
        return out

    def set_presets(self, plist, active):        # 편집창 저장: 선택해 둔 프리셋이 지금 그림몬이 됨
        with self.lock:
            s, empty = self.s, (lambda g: all(v < 0 for v in g))
            for i in range(3):
                p = plist[i]
                s["presets"][i] = None if i == active or (empty(p["base"]) and empty(p["click"]) and empty(p["full"])) else {"g": list(p["base"]), "c": list(p["click"]), "on": bool(p["on"]), "f": list(p["full"]), "fon": bool(p["fon"])}
            a = plist[active]; s["preset"] = active
            s["grid"] = list(a["base"]); s["grid_click"] = list(a["click"]); s["click_on"] = bool(a["on"]); s["grid_full"] = list(a["full"]); s["full_on"] = bool(a["fon"])
            s["name"] = (s["name"] or "").strip() or "그림몬"
            self.dirty = True

    def buy_full(self, spend):                   # 게이지 상태 구매: spend = 색별로 쓸 픽셀 수(16칸, 합계 FULL_COST). 쓰고 있지 않은 픽셀에서만 차감
        with self.lock:
            s = self.s
            if s.get("full_unlocked") or len(spend) != 16 or sum(spend) != FULL_COST: return False
            pl = self.placed()
            for c in range(16):
                if spend[c] < 0 or s["owned"][c] - pl[c] < spend[c]: return False
            for c in range(16): s["owned"][c] -= spend[c]
            s["full_unlocked"] = True; self.dirty = True
        return True

    def summon_cost(self, ci):                   # 컬러 ci(0~19)를 지금 소환하는 데 드는 흑백 픽셀 수: 색마다 따로 센 소환 횟수 5번마다 2개씩 늘어남 (2,4,6…)
        return 2 * (int(self.s["color_made"][ci]) // 5 + 1)

    def summon(self, ci, offer):                 # 마계제단 소환: 흑백 offer(번호 리스트)를 바치고 컬러 ci(0~19) 1개를 얻음. 쓰고 있지 않은 픽셀에서만 차감
        with self.lock:
            s = self.s
            if not (0 <= ci < 20) or len(offer) != self.summon_cost(ci): return False
            cnt = [0] * 16
            for v in offer:
                if not (isinstance(v, int) and 0 <= v < 16): return False
                cnt[v] += 1
            pl = self.placed()
            for c in range(16):
                if s["owned"][c] - pl[c] < cnt[c]: return False
            for c in range(16): s["owned"][c] -= cnt[c]
            s["owned"][16 + ci] += 1; s["color_made"][ci] += 1; self.dirty = True
        return True

    def set_forms(self, base, click, on):
        with self.lock:
            self.s["grid"] = list(base); self.s["grid_click"] = list(click); self.s["click_on"] = bool(on)
            self.s["name"] = (self.s["name"] or "").strip() or "그림몬"
            self.dirty = True

    def set_character(self, grid, name):
        with self.lock:
            self.s["grid"] = list(grid)
            self.s["name"] = name.strip() or "그림몬"
            self.dirty = True

    def save(self):
        with self.lock:
            if self.dirty:
                self.store.save(self.s)
                self.dirty = False
