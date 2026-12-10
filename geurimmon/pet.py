"""배경화면에 떠 있는 투명 캐릭터 창 (bongocat 스타일).
- 왼쪽 클릭: 꿈틀 + 이름/거리 말풍선 (말풍선을 누르면 최근 7일 그래프)
- 오른쪽 클릭: 메뉴 말풍선 (성형 / 수집 픽셀 / 마계 제단 / 던전 랭크 / 설정)
- 왼쪽 드래그: 캐릭터 위치 이동 (위치는 저장됨)
- 게이지: 가득 차면 클릭해서 선물 받기"""
import datetime, math, os, sys, threading, time
from .store import DIR
from PySide6.QtCore import Qt, QTimer, QPoint, QPointF, QRect, QRectF, QObject, Signal
from PySide6.QtGui import QPainter, QColor, QGuiApplication, QPolygonF, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QWidget, QVBoxLayout, QGridLayout, QPushButton, QLabel, QInputDialog, QLineEdit, QMessageBox
from . import board, config
import random
from .game import fmt_distance, SIZE, PALETTE
from .ui import clamp, draw_gauge, sprite_hit, draw_outline, PixelGauge, friendly, grid_image, outline_image, CharView, PixelGauge, ClaimOverlay, TAIL, GH, tail_pts, top_flags, float_all_spaces, sprite_region, hm_set, hm_poll

PW, PH = 220, 236
GAUGE_GAP = 28                                  # 캐릭터 맨 윗 픽셀 ~ 게이지 중심 거리 (클수록 게이지가 위로)
BUBBLE_GAP = 5                                  # 게이지 위쪽 끝 ~ 말꼬리 끝 거리 (클수록 말풍선이 위로)
HIT_A = 1 if sys.platform == "win32" else 3      # 클릭을 받기 위한 거의 투명한 영역의 알파 (0이면 클릭이 뒤로 통과)
SLOP = 5                                          # 이 픽셀 이상 움직이면 클릭이 아니라 드래그

def _screen_at(x, y): return QGuiApplication.screenAt(QPoint(x, y)) or QGuiApplication.primaryScreen()

def _gap(el):                                  # 꽉 찬 지 얼마나 됐는지에 따른 확인 간격(초): 1분 미만 3초 / 5분 미만 7초 / 그 뒤 15초
    return 3.0 if el < 60 else 7.0 if el < 300 else 15.0

class Bubble(QWidget):                            # 캐릭터 위에 뜨는 작은 말풍선 (정보 / 메뉴용)
    def __init__(self):
        super().__init__(None, top_flags())
        self.setAttribute(Qt.WA_TranslucentBackground); self.tail_x = 0; self.cb = None
        self.body = QWidget(self); self.lay = QVBoxLayout(self.body); self.lay.setContentsMargins(14, 8, 14, 8); self.lay.setSpacing(0)
    def clear(self):
        self.cb = None
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w: w.hide(); w.deleteLater()
    def label(self, text, size, color="#e6e6e6"):
        l = QLabel(text); l.setAlignment(Qt.AlignCenter); l.setStyleSheet(f"font-size:{size}px;color:{color};"); self.lay.addWidget(l); return l
    def popup(self, cx, ty, quiet=False):         # (cx, ty) = 꼬리 끝 위치(화면 좌표). quiet=True: 자동 안내용 (다른 앱의 창 활성화를 뺏지 않음)
        if quiet: self.setAttribute(Qt.WA_ShowWithoutActivating, True); self.setWindowFlag(Qt.WindowDoesNotAcceptFocus, True)
        self.body.ensurePolished()
        for c in self.body.findChildren(QWidget): c.ensurePolished()
        self.lay.invalidate(); sz = self.lay.sizeHint(); w, h = max(sz.width(), 150), sz.height()
        self.body.setGeometry(0, 0, w, h); self.setFixedSize(w, h + TAIL)
        for c in self.body.findChildren(QWidget): c.show()
        g = _screen_at(cx, ty - 10).availableGeometry()
        x = max(g.left(), min(cx - w // 2, g.right() - w + 1)); y = max(g.top(), ty - self.height())
        self.tail_x = max(12, min(w - 12, cx - x)); self.move(x, y); self.show()
        if not quiet: self.raise_()
    def mousePressEvent(self, e):
        if self.cb: self.cb()
    def showEvent(self, e): float_all_spaces(self)
    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); w, h, t = self.width(), self.height() - TAIL, self.tail_x
        path = QPainterPath(); path.addRect(QRectF(1, 1, w - 2, h - 2)); tail = QPainterPath()
        pts = tail_pts(w, h); tail.addPolygon(QPolygonF([QPointF(pts[0][0], pts[0][1] - 2), QPointF(pts[1][0], pts[1][1] - 2), QPointF(pts[2][0], pts[2][1] - 1)])); tail.closeSubpath()
        p.setPen(QPen(QColor("#555555"), 2, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin)); p.setBrush(QColor("#1E1E1E")); p.drawPath(path.united(tail))

FW, FH, FSC = 132, 180, 4                         # 친구 캐릭터도 내 캐릭터와 같은 크기(4배)
AX, AY = 120, 100                                 # 자동정렬 간격: 좌우 / 위아래 (작을수록 촘촘). 나~첫 친구 사이도 같은 간격

class ArrowBtn(QPushButton):                      # 방향 화살표 버튼 (글꼴에 상관없이 도형으로 그림)
    def __init__(self, d):
        super().__init__(); self.d = d; self.setObjectName("mi"); self.setFixedSize(40, 26)
    def paintEvent(self, e):
        super().paintEvent(e); p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); cx, cy, r = self.width() / 2, self.height() / 2, 6.0
        pts = {"u": [(0, -r), (r, r * .8), (-r, r * .8)], "d": [(0, r), (r, -r * .8), (-r, -r * .8)], "l": [(-r, 0), (r * .8, r), (r * .8, -r)], "r": [(r, 0), (-r * .8, r), (-r * .8, -r)]}[self.d]
        p.setPen(Qt.NoPen); p.setBrush(QColor("#e6e6e6")); p.drawPolygon(QPolygonF([QPointF(cx + x, cy + y) for x, y in pts]))
class FriendPet(QWidget):                         # 접속 중인 친구의 캐릭터
    def __init__(self, owner, uid):
        super().__init__(None, top_flags()); self.owner, self.uid = owner, uid; self._gs = None; self.img = self.ol = self.gd = None; self.gdc = self.imgc = self.olc = self._gcs = self._form = None; self.gdf = self.imgf = self.olf = self._gfs = None; self.click_until = 0.0
        self._press = None; self._moved = self.drag = False; self.full = False; self.gauge = 0.0; self.show_until = 0.0; self.ignore_full = 0.0; self.tr = 8; self._rc = self._grc = None; self.fx = []; self.fx_until = 0.0
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating); self.setFixedSize(FW, FH)
        self.name, self.cm, self.wig, self.ph = "그림몬", 0.0, -10.0, (hash(uid) % 628) / 100
        self.mt = QTimer(self); self.mt.timeout.connect(self.fit_mask); self.mt.start(100)
    def fit_mask(self):                           # 캐릭터·게이지 모양만 클릭 영역 (나머지는 뒤 창으로 통과)
        if self.gd is None: return
        on = self.gauge_on(); cy = self.top_px() - GAUGE_GAP; fx = time.time() < self.fx_until
        def build():
            if fx: return QRegion(0, 0, FW, FH)                                   # 픽셀 연출 중에는 창 전체
            reg = sprite_region(self.gd, self.ol, 32 * FSC, (FW - 32 * FSC) // 2, FH - 8 - 32 * FSC)
            if self.gdc is not None: reg = reg.united(sprite_region(self.gdc, self.olc, 32 * FSC, (FW - 32 * FSC) // 2, FH - 8 - 32 * FSC))
            if self.gdf is not None: reg = reg.united(sprite_region(self.gdf, self.olf, 32 * FSC, (FW - 32 * FSC) // 2, FH - 8 - 32 * FSC))
            return reg.united(QRect(int(FW / 2 - PixelGauge.GW / 2 - 10), cy - 12, PixelGauge.GW + 20, 24)) if on else reg
        hm_set(self, (self._gs, self._gcs, on, cy, fx), build); hm_poll(self, self._press is not None)
    def burst(self):                              # 눌러줬을 때: 게이지에서 픽셀이 튀어나와 캐릭터로 빨려 들어감
        t = time.time(); gy = self.top_px() - GAUGE_GAP
        self.fx = [(FW / 2 + (k - 3) * 9 + random.uniform(-3, 3), gy + random.uniform(-3, 3), random.randrange(16), t + k * 0.04) for k in range(7)]
        self.fx_until = t + 0.95; self.fit_mask()
    def set_data(self, d):
        self.name = str(d.get("name") or "그림몬")[:12]; self.cm = float(d.get("cm") or 0); sf = bool(d.get("gfull"))
        if time.time() < self.ignore_full:          # 방금 눌러준 친구: 서버가 아직 꽉 찼다고 해도 잠시 비어 있는 걸로 보임
            if sf: sf = False
            else: self.ignore_full = 0.0
        self.full = sf; self.gauge = float(d.get("gauge") or 0)
        gxp = (d.get("gx") or "").split("|") if isinstance(d.get("gx"), str) else []; gxp += ["", "", ""]          # 컬러 포함 그림 [기본|클릭|게이지] (이전 버전 친구는 없음)
        g = gxp[0] if len(gxp[0]) == 1024 else d.get("grid")
        if g != self._gs and isinstance(g, str) and len(g) == 1024:
            self._gs = g; self.gd = board.dec2(g); self.img = grid_image(self.gd); self.ol = outline_image(self.gd)
            self.tr = next((i // SIZE for i, v in enumerate(self.gd) if v >= 0), 8)
        gc = gxp[1] if len(gxp[1]) == 1024 else (d.get("gridc") or "")                                                  # 친구의 '클릭했을 때 모습'
        if gc != self._gcs:
            self._gcs = gc
            if isinstance(gc, str) and len(gc) == 1024: self.gdc = board.dec2(gc); self.imgc = grid_image(self.gdc); self.olc = outline_image(self.gdc)
            else: self.gdc = self.imgc = self.olc = None
        gf = gxp[2] if len(gxp[2]) == 1024 else (d.get("gridf") or "")                                                  # 친구의 '게이지가 꽉 찼을 때 모습'
        if gf != self._gfs:
            self._gfs = gf
            if isinstance(gf, str) and len(gf) == 1024: self.gdf = board.dec2(gf); self.imgf = grid_image(self.gdf); self.olf = outline_image(self.gdf)
            else: self.gdf = self.imgf = self.olf = None
    def gauge_on(self): return self.full or time.time() < self.show_until          # 꽉 찼거나, 방금 눌렀을 때
    def top_px(self): return FH - 136 + self.tr * FSC                              # 캐릭터 맨 윗 픽셀의 창 안 y
    def tip_y(self): return self.y() + self.top_px() - GAUGE_GAP - 7 - BUBBLE_GAP   # 말풍선 꼬리 끝 (게이지 위)
    def showEvent(self, e): float_all_spaces(self)
    def hit(self, x, y):                          # 캐릭터 픽셀이나 게이지 위만 클릭 인정 (그림자 제외)
        if self.img is None: return False
        gd, ol = self._form or (self.gd, self.ol)
        if self._rc is not None and sprite_hit(self._rc, gd, ol, x, y): return True
        return self._grc is not None and self._grc.contains(x, y)
    def closeEvent(self, e):
        if e.spontaneous(): e.ignore()                                         # Alt+F4 로 친구 창이 사라지지 않게
        else: e.accept()
    def paintEvent(self, _):
        if self.img is None: return
        p = QPainter(self); t = time.time(); wt = t - self.wig; wg = 0 <= wt < 0.7; k = 1 - wt / 0.7 if wg else 0.0
        wx = round(math.sin(wt * 38) * 5 * k) if wg else 0; sq = 1 - 0.1 * abs(math.sin(wt * 19)) * k
        by = int(-abs(math.sin(t * 3 + self.ph)) * 4) if self.owner.game.s.get("bob") else 0; ih = 32 * FSC * sq
        rc = QRectF((FW - 32 * FSC) // 2 + wx, FH - 8 + by - ih, 32 * FSC, ih); self._rc = rc
        gd, img, ol = self.gd, self.img, self.ol
        if self.gdc is not None and t < self.click_until: gd, img, ol = self.gdc, self.imgc, self.olc       # 눌렀을 때 친구의 클릭 모습 (1초)
        elif self.full and self.gdf is not None: gd, img, ol = self.gdf, self.imgf, self.olf                # 게이지가 꽉 찬 동안 친구의 게이지 모습
        self._form = (gd, ol); draw_outline(p, rc, ol); p.drawImage(rc, img)
        self._grc = None
        if self.gauge_on():                         # 친구 게이지 (꽉 차면 계속 표시: 눌러서 대신 받아줄 수 있음)
            ready = self.full; frac = 1.0 if ready else clamp(self.gauge / config.GIFT_CM); cy = self.top_px() - GAUGE_GAP
            kk = 1 + (0.06 * (0.5 + 0.5 * math.sin(t * 5)) if ready else 0)
            p.setRenderHint(QPainter.Antialiasing); draw_gauge(p, FW / 2, cy, frac, ready, kk, PixelGauge.GW, PixelGauge.GHT, PixelGauge.GB)
            self._grc = QRectF(FW / 2 - PixelGauge.GW / 2 - 4, cy - 9, PixelGauge.GW + 8, 18)
        if t < self.fx_until:
            p.setRenderHint(QPainter.Antialiasing, False); ex, ey = FW / 2, FH - 8 - 16 * FSC
            for x0, y0, ci, ts in self.fx:
                a = (t - ts) / 0.6
                if not 0 <= a < 1: continue
                q = a * a * (3 - 2 * a); x = x0 + (ex - x0) * q; y = y0 + (ey - y0) * q - 14 * math.sin(math.pi * q); v = PALETTE[ci]
                p.setPen(QPen(QColor(0, 0, 0), 1)); p.setBrush(QColor(v, v, v)); p.drawRect(int(x) - 3, int(y) - 3, 6, 6)
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self.hit(e.position().x(), e.position().y()): e.ignore(); return
        self.owner.win.bus.hold = True; self._press = e.globalPosition().toPoint(); self._origin = self.pos(); self._moved = False
    def mouseMoveEvent(self, e):
        if self._press is None or not (e.buttons() & Qt.LeftButton): return
        d = e.globalPosition().toPoint() - self._press
        if not self._moved and d.manhattanLength() > SLOP: self._moved = self.drag = True; self.owner._kill("fbubble")
        if self._moved: self.move(self._origin + d)
    def mouseReleaseEvent(self, e):
        self.owner.win.bus.hold = False
        if e.button() != Qt.LeftButton or self._press is None: return
        self._press = None; self.drag = False
        if self._moved: self.owner.friend_drop(self)
        else: self.owner.friend_click(self)

class FriendNet(QObject):
    got = Signal(object); auth = Signal(object); polled = Signal(object); peeked = Signal(object)

class PetWindow(QWidget):
    def __init__(self, game, win):
        super().__init__(None, top_flags())
        self.game, self.win = game, win; self._press = None; self._moved = False
        self.setAttribute(Qt.WA_TranslucentBackground); self.setFixedSize(PW, PH); self.setWindowTitle("그림몬")
        self.view = CharView(game, self); self.view.setGeometry(0, 84, PW, 150); self.view.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._tg = None; self._tr = 8; self.anchor = 50; self.gauge = PixelGauge(game, self); self.gauge.setGeometry(40, 54, 140, 38); self.gauge.clicked.connect(self.claim)
        self.overlay = ClaimOverlay(self)
        self.overlay.done.connect(lambda: setattr(win, "busy", False)); self.overlay.absorbing.connect(lambda: win.sfx.play("tap_up"))
        self.info = self.menu = None
        self.itimer = QTimer(self); self.itimer.setSingleShot(True); self.itimer.timeout.connect(lambda: self._kill("info"))
        self.tm = QTimer(self); self.tm.timeout.connect(self._tick); self.tm.start(50)
        self._restore()
        self.friends = {}; self._miss = {}; self._all = False; self._forig = {}; self._assist = ""; self._was_full = False; self.fbubble = None; self._pinging = False; self.net = FriendNet(); self.net.got.connect(self.on_friends); self.net.auth.connect(self.on_auth); self.net.polled.connect(self.on_polled); self._polling = False; self._pollat = 0.0; self._fullat = None; self._fs = {}; self.qtimer = QTimer(self); self.qtimer.timeout.connect(self._poll); self.qtimer.start(1000); self._peeking = False; self._lastpk = 0.0; self.net.peeked.connect(self.on_peeked); self.pk = QTimer(self); self.pk.timeout.connect(self._peek); self.pk.start(1000); board.ROOM = self.game.s.get("room_key", "")
        self.fhide = QTimer(self); self.fhide.setSingleShot(True); self.fhide.timeout.connect(lambda: self._kill("fbubble"))
        self.ptimer = QTimer(self); self.ptimer.timeout.connect(self.ping); self.ptimer.start(60000); QTimer.singleShot(3000, self.ping)

    # --- 위치 ---
    def _restore(self):
        pos = self.game.s.get("pet_pos")
        if pos and any(sc.availableGeometry().contains(QPoint(pos[0] + PW // 2, pos[1] + PH // 2)) for sc in QGuiApplication.screens()):
            self.move(pos[0], pos[1])
        else:
            g = QGuiApplication.primaryScreen().availableGeometry(); self.move(g.right() - PW - 30, g.bottom() - PH - 10)
    def showEvent(self, e):
        self._log("내 창 표시"); float_all_spaces(self)
        for f in self.friends.values(): f.show()
    def hideEvent(self, e):
        self._log("내 창 숨김")
        for f in self.friends.values(): f.hide()
        self._kill("fbubble")
    def closeEvent(self, e):
        if e.spontaneous(): e.ignore(); self.win.request_quit()               # Alt+F4: 설정의 [종료]와 같게 동작
        else: e.accept()
    def moveEvent(self, e): self.layout_friends()
    # --- 친구 (60초마다 핑: 내 기록 올리고 접속 중인 친구 받기) ---
    def ping(self):
        s = self.game.s
        if (self._pinging and time.time() - getattr(self, "_pst", 0) < 20) or not s.get("online") or not s["hatched"] or not s["name"] or all(v < 0 for v in s["grid"]): return
        self._pinging = True; self._pst = time.time()           # 20초 넘게 응답이 없으면(DNS 멈춤 등) 새 핑을 허용
        snap = {"uid": s["uid"], "name": s["name"], "total_cm": s["total_cm"], "grid": list(s["grid"]),
                "day": datetime.date.today().isoformat(), "today": self.game.today_cm(), "full": s["gift_ready"], "gauge": s["gauge_cm"],
                "gridc": list(s["grid_click"]) if s.get("click_on") and any(v >= 0 for v in (s.get("grid_click") or ())) else None,      # 클릭형은 켜져 있고 그림이 있을 때만 전송
                "gridf": list(s["grid_full"]) if s.get("full_on") and any(v >= 0 for v in (s.get("grid_full") or ())) else None}      # 게이지 상태도 같은 방식
        def run():
            try: self.net.got.emit(board.ping(snap))
            except Exception as ex: print("ping:", ex); self._log(f"핑 실패 {str(ex)[:60]}"); self.net.got.emit(None)
        threading.Thread(target=run, daemon=True).start()
    def bye(self):                                # 앱 종료 시 (2초 제한)
        if not self.game.s.get("online"): return
        try: board.bye(self.game.s["uid"])
        except Exception: pass
    def on_friends(self, res):
        self._pinging = False
        if res is None:                            # 핑 실패: 다음 60초 핑까지 기다리면 서버의 접속 표시가 끊길 수 있어 짧게 다시 시도 (10→20→30초)
            self._pfail = getattr(self, "_pfail", 0) + 1; QTimer.singleShot(min(30, 10 * self._pfail) * 1000, self.ping); return
        self._pfail = 0
        if isinstance(res, dict):
            if res.get("assist"): self._assist = str(res["assist"])[:12]          # 친구가 내 게이지를 눌러줌
            res = res.get("friends")
        if not isinstance(res, list): return
        seen = set()
        for d in sorted((x for x in res if isinstance(x, dict) and x.get("uid")), key=lambda x: x["uid"]):
            seen.add(d["uid"]); f = self.friends.get(d["uid"])
            if f is None:
                f = self.friends[d["uid"]] = FriendPet(self, d["uid"])
            f.set_data(d)
        self._prune(seen, "ping")
        self.layout_friends(); self._set_interval()
        for f in self.friends.values():
            if self.isVisible() and f.img is not None and not f.isVisible(): f.show()
    def _free(self): return self.game.s.setdefault("friend_free", {})          # 열에서 떼어 둔 친구들의 위치 {uid: [x, y]}
    def _slot(self, i, mode):                      # 내 캐릭터 기준 i번째 자리 (mode: l 왼쪽 / r 오른쪽 / u 위 / d 아래). 처음 나타난 친구의 자리와 자동정렬에만 쓰임
        cx = self.x() + PW // 2
        if mode in ("l", "r"): return cx + (-1 if mode == "l" else 1) * AX * (i + 1) - FW // 2, self.y() + PH - 2 - FH
        if mode == "u": return cx - FW // 2, self.y() + 72 - FH - AY * i              # 위쪽은 내 게이지가 가려지지 않게 첫 친구만 조금 띄움
        return cx - FW // 2, self.y() + 54 + AY * (i + 1)                              # 아래쪽: 나~첫 친구도 친구끼리와 같은 간격
    def layout_friends(self):                      # 친구는 각자 저장된 자리에 그대로 있음 (내 캐릭터를 움직여도 따라오지 않고, 한 명이 빠져도 줄이 당겨지지 않음). 자리가 없는 새 친구만 처음 한 번 옆에 놓음
        free = self._free(); fs = [self.friends[u] for u in sorted(self.friends)]; scr = QGuiApplication.screens()
        ok = lambda v: any(sc.availableGeometry().contains(QPoint(v[0] + FW // 2, v[1] + FH // 2)) for sc in scr)
        new = [f for f in fs if f.uid not in free or not ok(free[f.uid])]
        if new:
            n0 = len(fs) - len(new); g = _screen_at(self.x() + PW // 2, self.y() + PH // 2).availableGeometry()
            mode = "l" if self.x() + PW // 2 - AX * (n0 + len(new)) - FW // 2 >= g.left() else "r"
            for k, f in enumerate(new): free[f.uid] = list(self._slot(n0 + k, mode))
            self.game.dirty = True
        for f in fs:
            if not f.drag: f.move(*free[f.uid])
    def friend_drop(self, f):                      # 놓은 자리에 그대로 둠 (스냅 없음)
        self._free()[f.uid] = [f.x(), f.y()]; self.game.dirty = True; self.layout_friends()
    def align(self, mode):                         # 자동정렬: 모든 친구를 내 캐릭터에서 mode 방향으로 한 번 줄 세움 (이후엔 각자 자리에 그대로)
        free = self._free()
        for i, u in enumerate(sorted(self.friends)): free[u] = list(self._slot(i, mode))
        self.game.dirty = True; self._kill("menu"); self.win.sfx.play("tap_up"); self.layout_friends()
    def _log(self, msg):                           # 친구가 사라지는 원인 확인용 기록 (저장 폴더의 friend_log.txt, 100KB 넘으면 새로 시작)
        try:
            p = os.path.join(DIR, "friend_log.txt")
            if os.path.exists(p) and os.path.getsize(p) > 100000: os.remove(p)
            with open(p, "a", encoding="utf-8") as fh: fh.write(time.strftime("%m-%d %H:%M:%S ") + msg + "\n")
        except Exception: pass
    def _prune(self, present, src=""):             # 목록에서 12초 넘게 계속 빠져 있고 2번 이상 확인된 친구만 지움 (서버가 잠깐 짧은 목록을 줘도 안 사라지게)
        now = time.time(); gone = []
        for u in list(self.friends):
            m = self._miss.get(u)
            if u in present:
                if m: self._log(f"복귀 {u[:6]} ({now - m[0]:.0f}초 만에, {src})")
                self._miss.pop(u, None); continue
            if m is None: m = self._miss[u] = [now, 0]; self._log(f"빠짐 {u[:6]} ({src}: 목록 {len(present)}명 / 화면 {len(self.friends)}명)")
            m[1] += 1
            if now - m[0] >= 12 and m[1] >= 2: gone.append(u)
        for u in gone: self._miss.pop(u, None); f = self.friends.pop(u); f.close(); f.deleteLater(); self._log(f"삭제 {u[:6]} ({src})")
        return bool(gone)
    def friend_click(self, f):
        if self.win.busy:
            if self.overlay.timer.isActive(): self.overlay.absorb_now()     # 내 픽셀이 좌르륵 떠 있으면 바로 흡수시키고 이 클릭도 처리
            else: return
        f.wig = time.time()
        if f.gdc is not None: f.click_until = f.wig + 1.0                          # 내 캐릭터를 눌렀을 때처럼 꿈틀 + 클릭 모습 1초
        if f.full:                                     # 꽉 찬 게이지 눌러주기 → 서버가 그 친구에게 전달 (말풍선 없이 소리 + 픽셀 연출)
            f.full = False; f.ignore_full = time.time() + 45; f.show_until = time.time() + 0.6; uid, me = f.uid, self.game.s["name"]
            def run():
                try: board.assist(uid, me)
                except Exception as ex: print("assist:", ex)
            threading.Thread(target=run, daemon=True).start(); self._kill("fbubble"); self.win.sfx.play("pop"); f.burst(); return
        self.win.sfx.play("beep"); b = self._make("fbubble"); b.label(f.name, 19); b.label(fmt_distance(f.cm, True), 22, "#9a9a9a")
        f.show_until = time.time() + 3; b.popup(f.x() + FW // 2, f.tip_y()); self.fhide.start(3000)
    def _set_interval(self):                      # 핑 간격: 평소 60초. 내 게이지나 친구 게이지가 막 꽉 찼으면 10초, 1분 넘게 꽉 찼으면 30초, 5분 넘으면 다시 60초 (방치된 사람은 줄임. 접속 표시는 90초 안에 유지돼야 해서 60초가 상한)
        now = time.time(); el = []
        if self.game.s["gift_ready"]: el.append(now - self._fullat if self._fullat else 0.0)
        el += [now - t for u, t in self._fs.items() if u in self.friends and self.friends[u].full]
        m = min(el) if el else None
        iv = 60000 if m is None else 10000 if m < 60 else 30000 if m < 300 else 60000
        if self.ptimer.interval() != iv: self.ptimer.setInterval(iv)
    def _peek(self):                              # 접속 중인 친구 목록/꽉 참 상태를 가볍게 확인 (읽기 전용): 평소 5초, 꽉 찬 친구가 보이면 _gap 간격
        s = self.game.s; now = time.time()
        for f in self.friends.values():                # 친구별로 꽉 찬 지 얼마나 됐는지 기록 (비워지면 지움)
            if f.full: self._fs.setdefault(f.uid, now)
            else: self._fs.pop(f.uid, None)
        for u in [u for u in self._fs if u not in self.friends]: self._fs.pop(u, None)
        self._set_interval()                           # 꽉 찬 지 오래될수록 핑 간격이 바뀌므로 1초마다 다시 계산
        if self._peeking or not s.get("online"): return
        fl = [now - self._fs[f.uid] for f in self.friends.values() if f.uid in self._fs]
        gap = _gap(min(fl)) if fl else 5.0             # 막 꽉 찬 친구가 있으면 빠르게, 오래 꽉 찬 친구만 있으면 느리게
        if now - self._lastpk < gap - 0.2: return
        self._peeking = True; self._lastpk = now; uid = s["uid"]
        def run():
            try: self.net.peeked.emit(board.live(uid))
            except Exception: self.net.peeked.emit(None)
        threading.Thread(target=run, daemon=True).start()
    def on_peeked(self, r):
        self._peeking = False
        if not isinstance(r, list): return
        ids = {d["uid"]: d for d in r if isinstance(d, dict) and d.get("uid")}; now = time.time()
        if self._prune(set(ids), "live"): self.layout_friends()                                  # 종료한 친구는 연속 두 번 빠졌을 때 지움
        if any(u not in self.friends for u in ids) and not self._pinging: self.ping()    # 새로 들어온 친구는 전체 정보를 받아옴
        for f in self.friends.values():
            sf = bool(ids[f.uid].get("full")) if f.uid in ids else False
            if now < f.ignore_full:                    # 방금 눌러준 친구는 서버가 아직 꽉 찼다고 해도 비어 있는 걸로 보임
                if sf: sf = False
                else: f.ignore_full = 0.0
            f.full = sf
            if sf: f.gauge = float(ids[f.uid].get("gauge") or 0)
        self._set_interval()
    def _poll(self):                              # 게이지가 꽉 차 있는 동안 '눌러줬는지' 가볍게 확인 (읽기 전용). 간격은 _gap: 오래 꽉 찰수록 느려지고, 터뜨리면 다시 3초부터
        s = self.game.s
        if not s["gift_ready"]: self._fullat = None; return
        now = time.time()
        if self._fullat is None: self._fullat = now
        if self._polling or not s.get("online") or now - self._pollat < _gap(now - self._fullat) - 0.2: return
        self._polling = True; self._pollat = now; uid = s["uid"]
        def run():
            try: self.net.polled.emit(board.poll(uid))
            except Exception: self.net.polled.emit(None)
        threading.Thread(target=run, daemon=True).start()
    def on_polled(self, r):
        self._polling = False
        if isinstance(r, dict) and r.get("assist"): self._assist = str(r["assist"])[:12]
    def notice(self, *lines, ms=6000):             # 캐릭터 위 안내 말풍선
        b = self._make("info")
        for t in lines: b.label(t, 16)
        b.popup(*self._tip(), quiet=True); self.itimer.start(ms)
    def _try_assist(self):
        a = self._assist
        if not a: return
        if not self.game.s["gift_ready"]: self._assist = ""; return
        if self.win.busy or self.win.isVisible(): return
        self._assist = ""; self.claim()
        b = self._make("info"); b.label(f"{a}님이", 17); b.label("게이지를 눌러줬어요!", 17); b.popup(*self._tip(), quiet=True); self.itimer.start(3500)
    def _tick(self):
        for f in self.friends.values(): f.update()
        rd = self.game.s["gift_ready"]
        if rd != self._was_full:
            self._was_full = rd; self._set_interval()
            QTimer.singleShot(200, self.ping)          # 꽉 참/비움 상태를 서버에 바로 알림 (친구 화면에 빨리 반영)
        self._try_assist()
        s = self.game.s; hat = s["hatched"]
        if hat:                                   # 게이지는 캐릭터 맨 윗 픽셀 바로 위에 붙음 (그림 바뀌면 같이 이동)
            g = s["grid"]
            if g is not self._tg: self._tg = g; self._tr = next((i // SIZE for i, v in enumerate(g) if v >= 0), 8)
            cy = 98 + self._tr * 4 - GAUGE_GAP; self.anchor = cy - 7 - BUBBLE_GAP
            if self.gauge.y() != cy - 10: self.gauge.move(40, cy - 10)
        else: self.anchor = 84
        if self.gauge.isVisible() != hat: self.gauge.setVisible(hat)
        self.gauge.setCursor(Qt.PointingHandCursor if s["gift_ready"] else Qt.ArrowCursor)
        self.view.update(); self.gauge.update(); self.fit_mask()
    def fit_mask(self):                           # 캐릭터·게이지 모양만 클릭 영역. 옆/뒤 빈 곳은 뒤 창으로 클릭이 통과
        s = self.game.s; ov = self.overlay.isVisible(); gv = self.gauge.isVisible(); gg = self.gauge.geometry()
        gc = s.get("grid_click") if s.get("click_on") else None; gf = s.get("grid_full") if s.get("full_on") else None
        def build():
            if ov: return QRegion(0, 0, PW, PH)                                   # 보상 연출 중에는 창 전체
            if not s["hatched"]:
                eg = self.view._egg; pg = [0 if eg.pixelColor(x, y).alpha() > 0 else -1 for y in range(32) for x in range(32)]
                return sprite_region(pg, None, 128, (PW - 128) // 2, 98)
            if all(v < 0 for v in s["grid"]): return QRegion(PW // 2 - 70, 84 + 50, 140, 50)
            reg = sprite_region(s["grid"], self._ol_of(s["grid"]), 128, (PW - 128) // 2, 98)
            if gc and any(v >= 0 for v in gc): reg = reg.united(sprite_region(gc, self._ol_of(gc), 128, (PW - 128) // 2, 98))
            if gf and any(v >= 0 for v in gf): reg = reg.united(sprite_region(gf, self._ol_of(gf), 128, (PW - 128) // 2, 98))
            return reg.united(QRect(gg.x(), gg.y(), gg.width(), gg.height())) if gv else reg
        hm_set(self, (ov, s["hatched"], id(s["grid"]), id(gc), id(gf), gv, gg.y()), build); hm_poll(self, self._press is not None or self.win.bus.hold or ov)
    def _ol_of(self, g): return outline_image(g)
    # --- 마우스 ---
    def mousePressEvent(self, e):
        q = self.view.mapFromParent(e.position().toPoint())
        if not self.view.hit(q.x(), q.y()): e.ignore(); return        # 캐릭터 픽셀이 아니면(그림자·빈 곳) 무시
        self.win.bus.hold = True                  # 이 창을 누르고 있는 동안은 거리로 안 침
        if e.button() == Qt.RightButton: self.toggle_menu()
        elif e.button() == Qt.LeftButton:
            self._press = e.globalPosition().toPoint(); self._origin = self.pos(); self._moved = False
            self._all = bool(e.modifiers() & Qt.ShiftModifier)                 # Shift 를 누른 채 드래그하면 떼어 둔 친구들도 함께 이동
            self._forig = {u: list(v) for u, v in self._free().items()} if self._all else {}
    def mouseMoveEvent(self, e):
        if self._press is None or not (e.buttons() & Qt.LeftButton): return
        d = e.globalPosition().toPoint() - self._press
        if not self._moved and d.manhattanLength() > SLOP: self._moved = True; self.close_popups(); self.win.close_panel(False)
        if self._moved:
            if self._all:
                free = self._free()
                for u, (ox, oy) in self._forig.items():
                    if u in free: free[u] = [ox + d.x(), oy + d.y()]
            self.move(self._origin + d)
    def mouseReleaseEvent(self, e):
        self.win.bus.hold = False
        if e.button() != Qt.LeftButton or self._press is None: return
        self._press = None; self._all = False
        if self._moved: self.game.s["pet_pos"] = [self.x(), self.y()]; self.game.dirty = True
        else: self.on_click()

    # --- 동작 ---
    def _kill(self, name):                        # 말풍선은 닫을 때마다 창을 완전히 없애고, 열 때 새로 만듦 (잔상 방지)
        b = getattr(self, name, None)
        if b is not None: b.hide(); b.deleteLater(); setattr(self, name, None)
    def _make(self, name): self._kill(name); b = Bubble(); setattr(self, name, b); return b
    def _open(self, name): b = getattr(self, name, None); return b is not None and b.isVisible()
    def close_popups(self): self._kill("info"); self._kill("menu"); self._kill("fbubble"); self.itimer.stop()
    def _tip(self): return self.x() + PW // 2, self.y() + self.anchor
    def on_click(self):
        w = self.win
        if w.busy: return
        if not self.game.s["setup_done"]: w.start_setup(); return           # 기기 선택 전에는 기기 선택창부터
        if w.isVisible(): w.close_panel(); return
        if self._open("menu"): self._kill("menu"); w.sfx.play("tap_down"); return
        self.view.wig = self.view.cform = time.time(); w.sfx.play("beep"); self.show_info()
    def show_info(self):
        s = self.game.s; hat = s["hatched"]; b = self._make("info")
        b.label((s["name"] or "그림몬") if hat else "알", 19)
        b.label(fmt_distance(s["total_cm"], hat), 34, "#ffffff")
        if hat: b.label(f"오늘 {self.game.today_cm() / 100:.2f}m", 14, "#8a8a8a")
        b.cb = self.open_graph if hat else None
        b.popup(*self._tip()); self.itimer.start(3500)
    def open_graph(self): self._kill("info"); self.win.open_page(self.win.graph, GH)
    def toggle_menu(self):
        w = self.win
        if w.busy: return
        if w.isVisible(): w.close_panel(False)
        if self._open("menu"): self._kill("menu"); w.sfx.play("tap_down"); return
        self._kill("info"); self.itimer.stop(); self.build_menu(); w.sfx.play("tap_up"); self.menu.popup(*self._tip())
    def reopen_menu(self):                        # 패널의 '<' 로 돌아올 때 메뉴 말풍선을 다시 띄움
        if self.win.busy: return
        self._kill("info"); self.build_menu(); self.menu.popup(*self._tip())
    def build_menu(self):
        w = self.win; s = self.game.s; hat = s["hatched"]; m = self._make("menu")
        for k, text, fn in (("edit", "그림몬 성형", w.edit), ("altar", "마계 제단", w.open_altar), ("inv", "수집 픽셀", w.open_inv), ("lb", "던전 랭크", w.open_lb), ("srv", "서버 나가기" if s.get("online") else "서버 입장", self.toggle_server), ("align", "자동정렬", self.build_align), ("set", "설정", w.open_settings)):
            if not hat and k != "set": continue
            if k == "align" and not s.get("online"): continue
            b = QPushButton(text); b.setObjectName("mi"); b.setFixedSize(150, 22); b.setStyleSheet("padding:0px;"); b.clicked.connect(lambda _=False, fn=fn: self._go(fn)); m.lay.addWidget(b)
            if k == "edit" and s["unseen"] > 0:
                n = s["unseen"]; bd = QLabel("9+" if n > 9 else str(n), b); bd.setAlignment(Qt.AlignCenter); bd.setFixedSize(22, 18)
                bd.setStyleSheet("background:#eeeeee;color:#1E1E1E;"); bd.setAttribute(Qt.WA_TransparentForMouseEvents)
                bd.move((150 + b.fontMetrics().horizontalAdvance(text)) // 2 + 8, 2); bd.show()
    def build_align(self):                        # 자동정렬 메뉴: 4방향 화살표 (누른 방향으로 친구들이 줄 섬)
        m = self._make("menu"); c = QWidget(); g = QGridLayout(c); g.setContentsMargins(0, 0, 0, 0); g.setSpacing(4)
        for md, r, co in (("u", 0, 1), ("l", 1, 0), ("r", 1, 2), ("d", 2, 1)):
            b = ArrowBtn(md); b.clicked.connect(lambda _=False, md=md: self.align(md)); g.addWidget(b, r, co)
        for k in range(3): g.setColumnMinimumWidth(k, 40); g.setRowMinimumHeight(k, 26)
        m.lay.addWidget(c); m.label("전체이동: shift+이동", 12, "#777777"); m.popup(*self._tip())
    def clear_friends(self):
        for f in self.friends.values(): f.close(); f.deleteLater()
        self.friends.clear(); self._miss.clear(); self._kill("fbubble")
    def toggle_server(self):                      # 메뉴: 서버 입장(키 입력) / 서버 나가기
        s = self.game.s
        if s.get("online"):
            s["online"] = False; self.game.dirty = True; self.game.save(); self.clear_friends(); uid = s["uid"]
            def run():
                try: board.bye(uid)
                except Exception: pass
            threading.Thread(target=run, daemon=True).start(); return
        d = QInputDialog(None); d.setWindowFlag(Qt.WindowStaysOnTopHint, True); d.setWindowTitle("서버 입장"); d.setLabelText("입장 키를 입력해주세요"); d.setTextEchoMode(QLineEdit.Password)
        d.setTextValue(s.get("room_key", "")); d.setOkButtonText("입장"); d.setCancelButtonText("취소")
        if not d.exec(): return
        key = d.textValue().strip()
        if not key: return
        def run():
            try: board.check(key); self.net.auth.emit((True, key))
            except Exception as ex: self.net.auth.emit((False, str(ex)))
        threading.Thread(target=run, daemon=True).start()
    def on_auth(self, r):
        s = self.game.s
        if r[0]:
            s["room_key"] = r[1]; s["online"] = True; board.ROOM = r[1]; self.game.dirty = True; self.game.save(); self.ping()
        else: QMessageBox.warning(None, "서버 입장", "입장하지 못했어요\n" + friendly(r[1]))
    def _go(self, fn): self._kill("menu"); fn()
    def claim(self):
        w = self.win
        if w.busy or w.isVisible() or not self.game.s["gift_ready"]: return
        self.close_popups(); colors = self.game.claim_gift(); self.game.save(); w.busy = True; w.sfx.play("pop")
        try: self.overlay.start(colors, self.gauge.mapTo(self, self.gauge.bar_center()), self.view.mapTo(self, self.view.rect().center())); self.fit_mask()
        except Exception as e: print("claim anim:", e); w.busy = False
