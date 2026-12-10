import datetime, hmac, json, math, os, sys, random, threading, time, webbrowser
from PySide6.QtCore import (Qt, QTimer, QRectF, QPointF, Signal, QObject, QPropertyAnimation,
                            QParallelAnimationGroup, QEasingCurve, QVariantAnimation, QPoint, QRect)
from PySide6.QtGui import QPainter, QColor, QPen, QImage, QPixmap, QIcon, QFontDatabase, QFont, QShortcut, QKeySequence, QGuiApplication, QPolygon, QPainterPath, QRegion, QCursor, QRadialGradient, QBrush
from PySide6.QtWidgets import (QWidget, QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
                               QMessageBox, QComboBox, QCheckBox, QLineEdit, QSystemTrayIcon, QScrollArea,
                               QGraphicsOpacityEffect, QInputDialog, QListWidget, QSizePolicy, QFileDialog)
from PySide6.QtWidgets import QProgressDialog
from . import config, board, fg, store, autostart
from .game import PALETTE, SIZE, EMPTY, FULL_COST, fmt_distance, COLORS, NPIX
from .devices import DEVICE_DB, SCREEN, OTHER
from .lore import LORE, LORE_COLOR
from .sfx import Sfx
from .sprites import EGG_IDLE, SPRITE_GRAYS, SHAPES, BASE_COLOR, sprite_image

W, H = 220, 320
MOD = "Cmd" if sys.platform == "darwin" else "Ctrl"
ALT = "Opt" if sys.platform == "darwin" else "Alt"
GH = 244        # 거리를 누르면 홈이 내려가는 높이 (그래프 영역)
TAIL, PET_ANCH, LW = 10, 50, 270   # 말풍선 꼬리 높이 / 캐릭터 창 맨 위에서 꼬리 끝까지의 거리
STYLE = """
QMenu { background:#1E1E1E; color:#e6e6e6; border:1px solid #555; padding:2px; }
QMenu::item { padding:6px 22px; background:transparent; }
QMenu::item:selected { background:#3a3a3a; color:#ffffff; }
QMenu::separator { height:1px; background:#444; margin:3px 6px; }
QWidget#page, QDialog { background:#1E1E1E; }
QWidget { color:#e6e6e6; }
QLabel { background:transparent; }
QPushButton { background:#2a2a2a; border:1px solid #555; padding:3px 8px; }
QPushButton:hover { background:#383838; }
QPushButton#mi { text-align:center; padding:3px 14px; border:none; background:transparent; }
QPushButton#mi:hover { background:#2c2c2c; }
QPushButton#back { border:none; background:transparent; font-size:22px; padding:0; }
QComboBox, QLineEdit { background:#2a2a2a; border:1px solid #555; padding:2px 4px; }
QComboBox QAbstractItemView { background:#2a2a2a; selection-background-color:#555; }
QCheckBox::indicator { width:14px; height:14px; border:1px solid #888; background:#1E1E1E; }
QCheckBox::indicator:checked { background:#e6e6e6; }
QScrollArea { border:none; background:transparent; }
QScrollBar:vertical { width:6px; background:#1E1E1E; } QScrollBar::handle:vertical { background:#555; }
"""

def tail_pts(w, h):                                # 말꼬리: 오른쪽 1/3 지점에서 살짝 오른쪽에서 시작 → 왼쪽 아래로 가파르게(약 68도)
    x0 = int(w * 0.66); return [(x0, h), (x0 + 11, h), (x0 - 4, h + TAIL)]

def top_flags():                                 # 테두리 없는 항상-위 창 (윈도우는 작업표시줄 아이콘 숨김)
    return Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint | (Qt.Tool if sys.platform == "win32" else Qt.Widget)

def msgbox(parent, icon, title, text, buttons=QMessageBox.Ok):       # 메인창이 항상 위라서 안내 창도 항상 위로 띄움 (안 그러면 설정창 뒤에 가려져 누를 수 없음)
    b = QMessageBox(icon, title, text, buttons, parent); b.setWindowFlag(Qt.WindowStaysOnTopHint, True); return b.exec()

def float_all_spaces(w):                         # 맥: 모든 데스크톱 + 전체화면 앱 위에도 표시
    if sys.platform != "darwin": return
    try:
        import objc
        nw = objc.objc_object(c_void_p=int(w.winId())).window(); nw.setCollectionBehavior_(1 | 256)
        nw.setHasShadow_(False); nw.invalidateShadow()        # 맥이 투명창 모양대로 그리는 회색 그림자/테두리 끄기
    except Exception as ex: print("spaces:", ex)

def load_theme(app):
    app.setStyle("Fusion"); app.setStyleSheet(STYLE)
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 패키징된 앱에서도 동작
    path = os.path.join(base, "assets", "DungGeunMo.ttf")
    fid = QFontDatabase.addApplicationFont(path)
    fam = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    if not fam: print("폰트 파일을 찾지 못했어요:", path)
    f = QFont(fam[0] if fam else app.font().family()); f.setPixelSize(16); f.setStyleStrategy(QFont.NoAntialias)
    app.setFont(f); app.setWindowIcon(egg_icon())

def gray(i):                                  # 픽셀 색 (0~15 흑백, 16~35 컬러)
    if i >= 16: return QColor(COLORS[i - 16])
    v = PALETTE[i]; return QColor(v, v, v)
def fg_for(i):
    c = gray(i); return "#000" if 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue() >= 128 else "#fff"
def clamp(x): return max(0.0, min(1.0, x))
def ease_out(x): return 1 - (1 - x) ** 3
def ease_in(x): return x ** 3
def page(w): w.setObjectName("page"); w.setAttribute(Qt.WA_StyledBackground, True)

def friendly(m):
    m = str(m)
    if "CERTIFICATE" in m: return "인증서 오류 (SSL)"
    if "403" in m: return "입장 키가 달라요"
    if "500" in m: return "서버 오류 (D1 테이블 확인)"
    if "nodename" in m or "resolve" in m.lower(): return "서버 주소를 찾을 수 없어요"
    return m[:40]

def grid_image(grid):
    img = QImage(SIZE, SIZE, QImage.Format_ARGB32); img.fill(0)
    for i, v in enumerate(grid):
        if v >= 0: img.setPixelColor(i % SIZE, i // SIZE, gray(v))
    return img

CHAR_OUTLINE = 1                                 # 캐릭터 외곽선 두께 (그림 한 칸의 절반 단위: 1 = 반 칸, 2 = 한 칸)
def outline_image(grid, r=CHAR_OUTLINE):          # 2배 해상도(64x64)로 만들어 반 칸 두께까지 조절
    N = SIZE * 2; M = N + 2 * r; img = QImage(M, M, QImage.Format_ARGB32); img.fill(0); blk = QColor(0, 0, 0)       # 가장자리 칸의 바깥 외곽선도 그려지도록 사방 r칸 여유
    full = lambda X, Y: 0 <= X < N and 0 <= Y < N and grid[(Y // 2) * SIZE + X // 2] >= 0
    for Y in range(-r, N + r):
        for X in range(-r, N + r):
            if full(X, Y): continue
            if any(full(X + dx, Y + dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1)): img.setPixelColor(X + r, Y + r, blk)
    return img

def draw_outline(p, rc, ol):                       # 외곽선 이미지는 캐릭터 영역(rc)보다 사방으로 조금 더 큼
    r = (ol.width() - SIZE * 2) // 2; ex, ey = rc.width() / (SIZE * 2) * r, rc.height() / (SIZE * 2) * r
    p.drawImage(QRectF(rc.x() - ex, rc.y() - ey, rc.width() + 2 * ex, rc.height() + 2 * ey), ol)

def sprite_hit(rc, grid, ol, x, y):                # (x, y) 가 그려진 캐릭터 픽셀(또는 외곽선) 위인가
    if rc.width() <= 0 or rc.height() <= 0: return False
    N = SIZE * 2; r = (ol.width() - N) // 2 if ol is not None else 0; ex, ey = rc.width() / N * r, rc.height() / N * r
    if not rc.adjusted(-ex, -ey, ex, ey).contains(x, y): return False
    fx, fy = (x - rc.x()) / rc.width(), (y - rc.y()) / rc.height()
    if 0 <= fx < 1 and 0 <= fy < 1 and grid[min(SIZE - 1, int(fy * SIZE)) * SIZE + min(SIZE - 1, int(fx * SIZE))] >= 0: return True
    if ol is None: return False
    X, Y = math.floor(fx * N) + r, math.floor(fy * N) + r
    return 0 <= X < N + 2 * r and 0 <= Y < N + 2 * r and ol.pixelColor(X, Y).alpha() > 0

def sprite_region(grid, ol, n, ox, oy, mx=6, my=5, pad=6):   # 캐릭터 모양 그대로의 클릭 영역 (창 좌표). 꿈틀/둥둥 움직임 여유(mx, my)만큼 살짝 넓힘
    N = SIZE * 2; c = max(1, n // N); reg = QRegion(); r = (ol.width() - N) // 2 if ol is not None else 0
    def full(X, Y):
        if 0 <= X < N and 0 <= Y < N and grid[(Y // 2) * SIZE + X // 2] >= 0: return True
        return ol is not None and ol.pixelColor(X + r, Y + r).alpha() > 0
    for Y in range(-r, N + r):
        X = -r
        while X < N + r:
            if full(X, Y):
                x0 = X
                while X < N + r and full(X, Y): X += 1
                reg = reg.united(QRect(ox + x0 * c, oy + Y * c, (X - x0) * c, c).adjusted(-mx - pad, -my - pad, mx + pad, pad))   # 가장자리가 잘리지 않게 사방 여유 + 움직임 여유
            else: X += 1
    return reg

def hm_set(w, key, fn):                          # 클릭 영역(mask)이 바뀔 때만 다시 계산해서 적용. 영역 밖은 OS가 클릭을 뒤 창으로 보냄
    if getattr(w, "_hm_key", None) == key: return
    w._hm_key = key; w._hm_reg = fn(); w.setMask(w._hm_reg)

def hm_poll(w, busy=False):                      # 맥: 마스크가 안 먹는 경우 대비. 커서가 캐릭터 위가 아니면 창이 마우스를 무시하게 함
    if sys.platform != "darwin" or not w.isVisible(): return
    reg = getattr(w, "_hm_reg", None)
    if reg is None: return
    want = (not busy) and not reg.contains(w.mapFromGlobal(QCursor.pos()))
    if getattr(w, "_hm_ign", None) == want: return
    try:
        import objc
        objc.objc_object(c_void_p=int(w.winId())).window().setIgnoresMouseEvents_(want); w._hm_ign = want
    except Exception as ex: print("click-through:", ex)

def asset(name):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "assets", name)

def egg_icon():                                 # assets/icon.png 가 있으면 그것, 없으면 알 스프라이트
    p = asset("icon.png")
    return QIcon(p) if os.path.exists(p) else QIcon(QPixmap.fromImage(sprite_image(EGG_IDLE)).scaled(64, 64))

class Bus(QObject):
    moved = Signal(float)
    def __init__(self): super().__init__(); self.test_on = False; self.app_active = False; self.hold = False

# ---------------- 캐릭터 / 알 표시 ----------------
class CharView(QWidget):
    clicked = Signal()
    def __init__(self, game, parent):
        super().__init__(parent); self.game = game; self._g = None; self._img = None; self._egg = sprite_image(EGG_IDLE); self.wig = self.cform = -10.0; self._ol = self._cg = self._cimg = self._col = None; self._fg = self._fimg = self._fol = None; self._hit = None
    def mousePressEvent(self, e): self.clicked.emit()
    def hit(self, x, y):                                  # 캐릭터 픽셀 위인가 (그림자·빈 곳은 False)
        h = self._hit
        if h is None: return False
        rc, g, ol = h
        if g == "empty": return rc.contains(x, y)
        if g == "egg":
            if not rc.contains(x, y): return False
            return self._egg.pixelColor(min(SIZE - 1, int((x - rc.x()) / rc.width() * SIZE)), min(SIZE - 1, int((y - rc.y()) / rc.height() * SIZE))).alpha() > 0
        return sprite_hit(rc, g, ol, x, y)
    def _marks(self, p, w, h, wt):                       # 꿈틀 효과선
        p.setPen(QPen(QColor(220, 220, 220, int(255 * (1 - wt / 0.7))), 2)); d = 74 + (int(wt * 20) % 2) * 5; y0 = h - 100
        for sg in (-1, 1):
            x = int(w / 2 + sg * d); p.drawLine(x, y0, x, y0 + 30)
            x = int(w / 2 + sg * (d + 9)); p.drawLine(x, y0 + 7, x, y0 + 23)
    def paintEvent(self, _):
        p = QPainter(self); s = self.game.s; w, h = self.width(), self.height(); t = time.time()
        sc = max(1, int(min(w, h - 12) // SIZE))
        wt = t - self.wig; wg = 0 <= wt < 0.7; k = 1 - wt / 0.7 if wg else 0.0
        wx = round(math.sin(wt * 38) * 5 * k) if wg else 0; sq = 1 - 0.1 * abs(math.sin(wt * 19)) * k
        if not s["hatched"]:
            prog = min(1.0, s["total_cm"] / config.HATCH_CM)
            jig = round(math.sin(t * 9) * prog * 1.3)          # 부화가 가까울수록 더 흔들
            ih = 32 * sc * sq
            rc = QRectF((w - 32 * sc) // 2 + jig * sc + wx, (h + 32 * sc) // 2 - ih, 32 * sc, ih); self._hit = (rc, "egg", None); p.drawImage(rc, self._egg)
            return
        if all(v < 0 for v in s["grid"]):
            self._hit = (QRectF(w / 2 - 60, h / 2 - 24, 120, 48), "empty", None); p.setPen(QColor("#888")); p.drawText(self.rect(), Qt.AlignCenter, "그림몬을\n성형해주세요"); return      # 그림이 없어도 이 글자 부분은 눌러서 메뉴를 열 수 있음
        if s["grid"] is not self._g: self._g, self._img, self._ol = s["grid"], grid_image(s["grid"]), outline_image(s["grid"])
        bob = s.get("bob")                                                   # 둥둥 모션은 설정에서 켰을 때만
        bx, by = (int(math.sin(t * 2) * 2) if bob else 0) + wx, (int(-abs(math.sin(t * 3)) * 4) if bob else 0)
        ih = 32 * sc * sq
        img, ol, gcl, hg = self._img, self._ol, s.get("grid_click") or (), s["grid"]
        if s.get("click_on") and t - self.cform < 1.0 and any(v >= 0 for v in gcl):          # 클릭형: 클릭하고 1초 동안만
            if gcl is not self._cg: self._cg, self._cimg, self._col = gcl, grid_image(gcl), outline_image(gcl)
            img, ol, hg = self._cimg, self._col, gcl
        elif s.get("full_on") and s.get("gift_ready") and any(v >= 0 for v in (s.get("grid_full") or ())):                 # 게이지가 꽉 찬 동안의 모습
            gf = s["grid_full"]
            if gf is not self._fg: self._fg, self._fimg, self._fol = gf, grid_image(gf), outline_image(gf)
            img, ol, hg = self._fimg, self._fol, gf
        rc = QRectF((w - 32 * sc) // 2 + bx, h - 8 + by - ih, 32 * sc, ih); draw_outline(p, rc, ol); p.drawImage(rc, img); self._hit = (rc, hg, ol)

# ---------------- 픽셀 게이지 ----------------
def draw_gauge(p, cx, cy, frac, ready, k, gw, ght, gb):   # 게이지 그리기 (내 것 / 친구 것 공용)
    p.save(); p.translate(cx, cy); p.scale(k, k)
    outer = QRectF(-gw / 2, -ght / 2, gw, ght); inner = outer.adjusted(gb, gb, -gb, -gb)
    p.setPen(Qt.NoPen); p.setBrush(QColor("#000000")); p.drawRoundedRect(outer, 4, 4)
    r = 2; p.setBrush(QColor("#4a4a4a")); p.drawRoundedRect(inner, r, r)
    if frac > 0:
        clip = QPainterPath(); clip.addRoundedRect(inner, r, r); p.setClipPath(clip)
        p.setBrush(QColor("#ffffff" if ready else "#e6e6e6")); p.drawRect(QRectF(inner.left(), inner.top(), inner.width() * frac, inner.height()))
        p.fillRect(QRectF(inner.left(), inner.bottom() - 2, inner.width(), 2), QColor(0, 0, 0, 50))   # 하단 그림자
        p.fillRect(QRectF(inner.right() - 2, inner.top(), 2, inner.height()), QColor(0, 0, 0, 50))    # 우측 그림자
    p.restore()

class PixelGauge(QWidget):
    clicked = Signal()
    AW, AH, PX, B = 32, 1, 5, 2.5            # 32칸 × 두께 AH칸, 1칸=5px, 테두리 2.5px(두께의 절반). 두껍게: AH=2,3
    def __init__(self, game, parent):
        super().__init__(parent); self.game = game; self._c = {}; self.hover = False; self.hs = 0.0
    def enterEvent(self, e): self.hover = True
    def leaveEvent(self, e): self.hover = False
    def bar_center(self): return QPoint(self.width() // 2, 10)
    @staticmethod
    def _inside(px, py, x0, y0, x1, y1, r):                 # 둥근 사각형(알약) 내부 판정
        cx = min(max(px, x0 + r), x1 - r); cy = min(max(py, y0 + r), y1 - r)
        return (px - cx) ** 2 + (py - cy) ** 2 <= r * r
    def _img(self, filled, ready):
        k = (filled, ready)
        if k not in self._c:
            B = self.B; Wt = int(self.AW * self.PX + 2 * B); Ht = int(self.AH * self.PX + 2 * B)
            img = QImage(Wt, Ht, QImage.Format_ARGB32); img.fill(0)
            edge, track, fill = QColor("#8a8a8a"), QColor("#4a4a4a"), QColor("#ffffff" if ready else "#e6e6e6")
            fx = B + filled * self.PX
            for y in range(Ht):
                for x in range(Wt):
                    px, py = x + 0.5, y + 0.5
                    if not self._inside(px, py, 0, 0, Wt, Ht, 0): continue
                    inner = self._inside(px, py, B, B, Wt - B, Ht - B, 0)
                    img.setPixelColor(x, y, (fill if px < fx else track) if inner else edge)
            self._c[k] = img
        return self._c[k]
    GW, GHT, GB = 85, 12, 2                     # 게이지 전체 크기 / 검정 외곽선 두께
    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); s = self.game.s; ready = s["gift_ready"]
        frac = 1.0 if ready else clamp(s["gauge_cm"] / config.GIFT_CM); self.hs = 1.0 if self.hover else 0.0   # 호버 즉시 반응
        k = 1 + 0.12 * self.hs
        if ready: k *= 1 + 0.06 * (0.5 + 0.5 * math.sin(time.time() * 5))        # 가득 차면 은은하게
        draw_gauge(p, self.width() / 2, 10, frac, ready, k, self.GW, self.GHT, self.GB)
        if self.hover:
            cur = config.GIFT_CM if ready else s["gauge_cm"]; f = p.font(); f.setPixelSize(14); p.setFont(f); p.setPen(QColor(200, 200, 200))
            txt = f"{cur / 100:.2f}m/{config.GIFT_CM / 100:.2f}m"; rc = QRectF(0, 16, self.width(), 17)
            p.setPen(QColor(0, 0, 0))                                         # 시인성용 얇은 검정 외곽선
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)): p.drawText(rc.translated(dx, dy), Qt.AlignCenter, txt)
            p.setPen(QColor(240, 240, 240)); p.drawText(rc, Qt.AlignCenter, txt)
    def mousePressEvent(self, e):
        if self.game.s["gift_ready"]: self.clicked.emit()

# ---------------- 보상 오버레이 (게이지 → 3배 픽셀 → 그림몬) ----------------
class ClaimOverlay(QWidget):
    done = Signal(); absorbing = Signal()
    TOK, GAP = 26, 30
    def __init__(self, parent):
        super().__init__(parent); self.hide(); self.colors = []; self.lin = False; self.T2 = 0.4
        self.timer = QTimer(self); self.timer.timeout.connect(self.tick)
    def start(self, colors, src, dst):          # 게이지 위 한 줄로 좌르륵
        pw, ph = self.parent().width(), self.parent().height(); self.setGeometry(0, 0, pw, ph); self.colors = colors; self.src = QPointF(src); self.dst = QPointF(dst); self.lin = False
        n = len(colors); y = self.src.y() - 30
        self.tg = [QPointF(pw / 2 + (j - (n - 1) / 2) * self.GAP, y) for j in range(n)]
        self.t, self.phase = 0.0, 0; self.raise_(); self.show(); self.timer.start(16)
    def absorb_from(self, colors, src, dst):    # 이미 지급된 픽셀을 src 에서 바로 캐릭터로 좌르륵 (마계제단 소환 뒤)
        pw, ph = self.parent().width(), self.parent().height(); self.setGeometry(0, 0, pw, ph); self.colors = list(colors); self.src = QPointF(src); self.dst = QPointF(dst)
        self.tg = [QPointF(src) for _ in colors]; self.lin = True; d = self.dst - self.src; self.T2 = max(0.15, math.hypot(d.x(), d.y()) / 1000.0)      # 일정한 속도의 직선 (멈췄다 가는 느낌 없이)
        self.t, self.phase = 0.0, 2; self.raise_(); self.show(); self.timer.start(16); self.absorbing.emit()
    def absorb_now(self):                       # 떠 있는 픽셀을 바로 흡수 (다른 친구 게이지를 누를 때)
        if self.timer.isActive() and self.phase < 2: self.phase, self.t = 2, 0.0; self.absorbing.emit()
    def tick(self):
        self.t += 0.016; n = len(self.colors)
        if self.phase == 1 and self.t >= 8.0: self.phase, self.t = 2, 0.0; self.absorbing.emit()      # 안 눌러도 8초 뒤 자동 흡수 (자리 비움으로 busy 가 계속 남아 눌러준 게이지가 안 터지던 문제)
        if self.phase == 0 and self.t >= 0.05 * n + 0.3: self.phase, self.t = 1, 0.0
        if self.phase == 2 and self.t > (self.T2 + 0.02 if self.lin else 0.05 * n + 0.4): self.timer.stop(); self.hide(); self.done.emit(); return
        self.update()
    def mousePressEvent(self, e):
        if self.phase == 1: self.phase, self.t = 2, 0.0; self.absorbing.emit()   # 누르면 캐릭터에게 좌르륵
    def paintEvent(self, _):
        p = QPainter(self); p.fillRect(self.rect(), QColor(0, 0, 0, 4))      # 거의 투명하지만 클릭은 받음
        for i, c in enumerate(self.colors):
            tg = self.tg[i]
            if self.phase == 0:
                if self.t < 0.05 * i: continue
                k = ease_out(clamp((self.t - 0.05 * i) / 0.3)); pos = self.src + (tg - self.src) * k; size = 4 + (self.TOK - 4) * k
            elif self.phase == 1: pos, size = tg, self.TOK
            elif self.lin: k = clamp(self.t / self.T2); pos = self.src + (self.dst - self.src) * k; size = self.TOK * (1 - max(0.0, (k - 0.6) / 0.4))
            else: k = ease_in(clamp((self.t - 0.05 * i) / 0.4)); pos = tg + (self.dst - tg) * k; size = self.TOK * (1 - k)
            if size < 1: continue
            r = QRectF(pos.x() - size / 2, pos.y() - size / 2, size, size)
            p.setPen(QPen(QColor("#999"), 1)); p.setBrush(gray(c)); p.drawRect(r)

class ShapePicker(QWidget):                    # 부화 직후 단 한 번, 처음 모양 고르기
    picked = Signal(str)
    def __init__(self, parent):
        super().__init__(parent); page(self); self.hide(); self.rects = {}; self.imgs = {}
        for n, idx in SHAPES.items():
            img = QImage(SIZE, SIZE, QImage.Format_ARGB32); img.fill(0)
            for i in idx: img.setPixelColor(i % SIZE, i // SIZE, gray(BASE_COLOR))
            self.imgs[n] = img
    def start(self): self.setGeometry(0, 0, W, H); self.raise_(); self.show()
    def paintEvent(self, _):
        p = QPainter(self); p.setPen(QColor("#aaa")); p.drawText(QRectF(0, 50, W, 24), Qt.AlignCenter, "처음 모양을 골라주세요")
        for j, (n, img) in enumerate(self.imgs.items()):
            r = QRectF(8 + j * 70, 120, 64, 64); self.rects[n] = r; p.drawImage(r, img)
    def mousePressEvent(self, e):
        for n, r in self.rects.items():
            if r.contains(e.position()): self.hide(); self.picked.emit(n); return

# ---------------- 부화 연출 (64x64 격자, 칸 5px) ----------------
class HatchAnim(QWidget):                        # 메인 창 안에서 바로 재생 (화면의 글자는 모두 가려짐)
    done = Signal()
    S, OX, OY = 4, 46, 85                        # 아트 픽셀 4px, 메인 화면의 알 위치와 동일
    CRACK = [(16,6),(15,7),(15,8),(16,9),(17,10),(17,11),(16,12),(15,13),(15,14),(16,15),(17,16),(18,17),(18,18),(17,19),(16,20),(15,21),(15,22),(16,23),(17,24)]
    def __init__(self, parent):
        super().__init__(parent); page(self); self.hide(); self.img = sprite_image(EGG_IDLE); self.t = 0.0; self.pieces = []; self.parts = []
        self.timer = QTimer(self); self.timer.timeout.connect(self.tick)
    def start(self, colors):
        groups = {}
        for y, row in enumerate(EGG_IDLE):
            for x, ch in enumerate(row):
                if ch != "0":
                    k = (int((math.atan2(y - 16, x - 16) + math.pi) / 6.2832 * 8) % 8, math.hypot(x - 16, y - 16) > 7)
                    groups.setdefault(k, []).append((x, y, int(ch, 16)))
        self.pieces = []
        for px in groups.values():
            cx, cy = sum(a[0] for a in px) / len(px), sum(a[1] for a in px) / len(px)
            ang, sp = math.atan2(cy - 16, cx - 16), random.uniform(16, 30)
            self.pieces.append((px, math.cos(ang) * sp, math.sin(ang) * sp - 10))
        self.parts = [(random.uniform(0, 6.2832), random.uniform(8, 34), random.uniform(6, 20), c) for c in colors]
        self.t = 0.0; self.setGeometry(0, 0, W, H); self.raise_(); self.show(); self.timer.start(16)
    def tick(self):
        self.t += 0.016; self.update()
        if self.t > 4.2: self.timer.stop(); self.hide(); self.done.emit()
    def paintEvent(self, _):
        p = QPainter(self); S, t, ox, oy = self.S, self.t, self.OX, self.OY; p.setPen(Qt.NoPen)
        if t < 1.8:                                              # 흔들림 + 금
            jig = round(math.sin(t * 30) * min(1, t) * 1.5)
            p.drawImage(QRectF(ox + jig * S, oy, 32 * S, 32 * S), self.img)
            n = int(max(0, (t - 0.4) / 1.2) * len(self.CRACK)); p.setBrush(QColor(30, 30, 30))
            for x, y in self.CRACK[:n]: p.drawRect(ox + (jig + x) * S, oy + y * S, S, S)
            return
        tt = t - 1.8                                             # 파편 + 픽셀 파티클
        for px, vx, vy in self.pieces:
            dx, dy = round(vx * tt), round(vy * tt + 25 * tt * tt)
            for x, y, c in px: v = SPRITE_GRAYS[c - 1]; p.setBrush(QColor(v, v, v)); p.drawRect(ox + (x + dx) * S, oy + (y + dy) * S, S, S)
        p.setPen(QPen(QColor("#777"), 1))
        for a, v, up, c in self.parts:
            x = 16 + math.cos(a) * v * tt; y = 14 + math.sin(a) * v * tt - up * tt + 22 * tt * tt
            p.setBrush(gray(c)); p.drawRect(ox + int(x) * S, oy + int(y) * S, 2 * S, 2 * S)

# ---------------- 캐릭터 편집 (별도 창) ----------------
class GridCanvas(QWidget):
    CELL = 16
    def __init__(self, ed): super().__init__(); self.ed = ed; self.note = ""; self.setFixedSize(SIZE * self.CELL, SIZE * self.CELL)
    def paintEvent(self, _):
        p = QPainter(self); c = self.CELL; ed = self.ed; p.fillRect(self.rect(), QColor("#1E1E1E"))      # 앱 배경과 동일
        if ed.back:                                                                          # 백라이팅: 반대 상태(기본↔클릭)의 그림이 옅게 비침
            for i, v in enumerate(ed.g["click" if ed.tab == "base" else "base"]):
                if v >= 0: col = gray(v); col.setAlpha(28); p.fillRect((i % SIZE) * c, (i // SIZE) * c, c, c, col)
        if ed.outline:                                                                       # 칠한 칸의 바깥 테두리: 경계선 위에 굵게 그린 뒤 칠한 칸을 위에 덮어서, 선이 안쪽은 침범하지 않고 밖으로만 2px 나옴 (붙어 있는 칸끼리는 한 덩어리)
            g = ed.grid; pen = QPen(QColor("#3E5EB5"), 10); pen.setCapStyle(Qt.SquareCap); p.setPen(pen)
            full = lambda x, y: 0 <= x < SIZE and 0 <= y < SIZE and g[y * SIZE + x] >= 0
            for i, v in enumerate(g):
                if v < 0: continue
                x, y = i % SIZE, i // SIZE; x0, y0, x1, y1 = x * c, y * c, (x + 1) * c, (y + 1) * c
                if not full(x, y - 1): p.drawLine(x0, y0, x1, y0)
                if not full(x, y + 1): p.drawLine(x0, y1, x1, y1)
                if not full(x - 1, y): p.drawLine(x0, y0, x0, y1)
                if not full(x + 1, y): p.drawLine(x1, y0, x1, y1)
        for i, v in enumerate(ed.grid):
            if v >= 0: p.fillRect((i % SIZE) * c, (i // SIZE) * c, c, c, gray(v))
        p.setPen(QPen(QColor(255, 255, 255, 20)))                                          # 그리드
        for k in range(SIZE + 1): p.drawLine(k * c, 0, k * c, SIZE * c); p.drawLine(0, k * c, SIZE * c, k * c)
        f = p.font(); f.setPixelSize(14); p.setFont(f); p.setPen(QColor(255, 255, 255, 60))      # 정품 인증 안내문처럼 은은하게
        p.drawText(QRectF(10, 8, 320, 170), Qt.AlignLeft | Qt.AlignTop, f"{MOD}+Z  실행취소\n{MOD}+Y  다시실행\n{MOD}+Backspace  전체 비우기\n{MOD}+L  백라이팅\n{MOD}+C  전체 복사\n{MOD}+V  전체 붙여넣기\nTab  아웃라인\n{ALT}  스포이드\nShift  전체 이동")
        if self.note: p.setPen(QColor(255, 255, 255, 210)); p.drawText(QRectF(10, SIZE * c - 30, 320, 22), Qt.AlignLeft | Qt.AlignBottom, self.note)
    def _apply(self, e, erase):
        x, y = int(e.position().x()) // self.CELL, int(e.position().y()) // self.CELL
        if 0 <= x < SIZE and 0 <= y < SIZE and self.ed.set_cell(y * SIZE + x, erase): self.update()
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and (e.modifiers() & Qt.ShiftModifier) and not (e.modifiers() & Qt.AltModifier):      # Shift+드래그: 그림 전체를 한 번에 이동 (그림이 캔버스 밖으로 나가지 않는 범위까지만)
            ed = self.ed; cells = [i for i, v in enumerate(ed.grid) if v >= 0]
            if not cells: return
            xs, ys = [i % SIZE for i in cells], [i // SIZE for i in cells]
            self._mv = {"x0": int(e.position().x()) // self.CELL, "y0": int(e.position().y()) // self.CELL, "base": list(ed.grid), "dx": 0, "dy": 0, "lim": (-min(xs), SIZE - 1 - max(xs), -min(ys), SIZE - 1 - max(ys))}
            ed.begin(); self.setCursor(Qt.SizeAllCursor); return
        if e.button() == Qt.LeftButton and (e.modifiers() & Qt.AltModifier):            # 스포이드: Alt(맥 Option)+클릭 = 그 칸의 색을 팔레트에서 누른 것과 같음
            x, y = int(e.position().x()) // self.CELL, int(e.position().y()) // self.CELL; self._eye = True
            if 0 <= x < SIZE and 0 <= y < SIZE and self.ed.grid[y * SIZE + x] >= 0: self.ed.pick(self.ed.grid[y * SIZE + x])
            return
        self._eye = False; self.ed.begin(); self._apply(e, e.button() == Qt.RightButton)
    def _move_all(self, e):
        m = self._mv; l, r, u, d = m["lim"]
        dx = max(l, min(r, int(e.position().x()) // self.CELL - m["x0"])); dy = max(u, min(d, int(e.position().y()) // self.CELL - m["y0"]))
        if (dx, dy) == (m["dx"], m["dy"]): return
        m["dx"], m["dy"] = dx, dy; new = [EMPTY] * (SIZE * SIZE)
        for i, v in enumerate(m["base"]):
            if v >= 0: new[(i // SIZE + dy) * SIZE + (i % SIZE + dx)] = v
        self.ed.grid[:] = new; self.update()                          # 같은 리스트를 제자리에서 바꿔서 저장/실행취소와 그대로 이어짐
    def mouseMoveEvent(self, e):
        if getattr(self, "_mv", None): self._move_all(e); return
        if e.buttons() and not getattr(self, "_eye", False): self._apply(e, bool(e.buttons() & Qt.RightButton))      # 스포이드로 누른 채 움직일 땐 칠하지 않음
    def mouseReleaseEvent(self, e):
        if getattr(self, "_mv", None): self._mv = None; self.ed.end(); self.ed.cursor_refresh(); return      # 전체 이동도 실행취소 한 번으로 되돌려짐
        if getattr(self, "_eye", False): self._eye = False; return
        self.ed.end()
    def enterEvent(self, e): self.ed.cursor_refresh()

class ToggleSwitch(QWidget):                         # ON / OFF 스위치
    toggled = Signal(bool)
    def __init__(self, parent=None, on=False): super().__init__(parent); self.on = on; self.setFixedSize(52, 22); self.setCursor(Qt.PointingHandCursor)
    def mousePressEvent(self, e): self.on = not self.on; self.update(); self.toggled.emit(self.on)
    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); w, h, kw = self.width(), self.height(), 24
        p.setPen(QPen(QColor("#000000"), 1)); p.setBrush(QColor("#e6e6e6" if self.on else "#3a3a3a")); p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 4, 4)
        p.setPen(Qt.NoPen); p.setBrush(QColor("#1E1E1E" if self.on else "#8a8a8a")); p.drawRoundedRect(QRectF(w - kw - 2 if self.on else 2, 2, kw, h - 4), 3, 3)
        f = p.font(); f.setPixelSize(13); p.setFont(f); p.setPen(QColor("#1E1E1E" if self.on else "#9a9a9a"))
        p.drawText(QRectF(2, 0, w - kw - 4, h) if self.on else QRectF(kw + 2, 0, w - kw - 4, h), Qt.AlignCenter, "ON" if self.on else "OFF")

def draw_lock(p, x, y, col):                          # 자물쇠 아이콘 (14x16 영역의 좌상단 x, y)
    p.save(); p.setRenderHint(QPainter.Antialiasing); p.setPen(QPen(col, 2)); p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(x + 2.5, y, 9, 10), 0, 180 * 16); p.drawLine(QPointF(x + 2.5, y + 5), QPointF(x + 2.5, y + 8)); p.drawLine(QPointF(x + 11.5, y + 5), QPointF(x + 11.5, y + 8))
    p.setPen(Qt.NoPen); p.setBrush(col); p.drawRoundedRect(QRectF(x, y + 7, 14, 9), 2, 2); p.restore()

class TabButton(QPushButton):                         # 성형창 상단 탭 (클릭/게이지 탭 안에는 ON/OFF 스위치). 글씨는 스위치 자리를 뺀 나머지 칸의 가운데에 직접 그려서 서로 안 겹침
    def __init__(self, text, switch=False):
        super().__init__(); self.label = text; self.sel = False; self.locked = False; self.sw = ToggleSwitch(self) if switch else None
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.sw: self.sw.move(self.width() - self.sw.width() - 8, (self.height() - self.sw.height()) // 2)
    def paintEvent(self, e):
        super().paintEvent(e); p = QPainter(self); p.setFont(self.font())
        right = (self.sw.width() + 12) if (self.sw and self.sw.isVisible()) else 0
        r = QRectF(0, 0, self.width() - right, self.height()); col = QColor("#6a6a6a" if self.locked else "#1E1E1E" if self.sel else "#e6e6e6"); p.setPen(col)
        if self.locked:                                   # 잠긴 탭: 회색 글씨 + 자물쇠
            tw = p.fontMetrics().horizontalAdvance(self.label); x0 = r.center().x() - (14 + 6 + tw) / 2
            draw_lock(p, x0, (self.height() - 16) / 2, col); p.drawText(QRectF(x0 + 20, 0, tw + 4, self.height()), Qt.AlignLeft | Qt.AlignVCenter, self.label)
        else: p.drawText(r, Qt.AlignCenter, self.label)

class PresetButton(QPushButton):                      # 성형창 프리셋 칸: 선택된 칸은 채워지고 나머지는 빈 둥근 네모 (모서리 곡률은 ON/OFF 스위치와 같은 계열)
    def __init__(self, i):
        super().__init__(); self.sel = False; self.setFixedSize(30, 30); self.setCursor(Qt.PointingHandCursor); self.setToolTip(f"프리셋 {i + 1}")
    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); r = QRectF(1.5, 1.5, self.width() - 3, self.height() - 3)
        if self.sel: p.setPen(QPen(QColor("#000000"), 1)); p.setBrush(QColor("#e6e6e6"))
        else: p.setPen(QPen(QColor("#8a8a8a"), 2)); p.setBrush(QColor("#2c2c2c") if self.underMouse() else Qt.NoBrush)
        p.drawRoundedRect(r, 6, 6)

class _PickBtn(QPushButton):                          # 정사각형 픽셀 버튼: 왼쪽 클릭 +1 / 오른쪽 클릭 -1 (누르고 있으면 계속 반복)
    step = Signal(int)
    def __init__(self):
        super().__init__(); self._t = QTimer(self); self._t.timeout.connect(self._rep); self._d = 0; self.setFixedSize(56, 56)
    def mousePressEvent(self, e):
        if e.button() not in (Qt.LeftButton, Qt.RightButton): return
        self._d = 1 if e.button() == Qt.LeftButton else -1; self.step.emit(self._d); self._t.start(350)
    def _rep(self): self._t.setInterval(45); self.step.emit(self._d)
    def mouseReleaseEvent(self, e): self._t.stop()

class PickStack(QWidget):                             # 고른 픽셀을 작은 네모로 왼쪽→오른쪽으로 쌓아 보여줌
    S, GAP = 8, 1
    def __init__(self, cost):
        super().__init__(); self.order = []; self.setFixedSize(cost * (self.S + self.GAP) + 3, self.S + 4)
    def paintEvent(self, _):
        p = QPainter(self); p.setPen(QPen(QColor("#444"), 1)); p.setBrush(Qt.NoBrush); p.drawRect(0, 0, self.width() - 1, self.height() - 1)
        for k, c in enumerate(self.order): p.setPen(QPen(QColor("#000000"), 1)); p.setBrush(gray(c)); p.drawRect(2 + k * (self.S + self.GAP), 2, self.S - 1, self.S - 1)

class BuyFullDialog(QDialog):                         # 게이지 상태 구매: 쓸 픽셀(색)을 직접 고름
    def __init__(self, avail, cost, parent=None):
        super().__init__(parent); self.setWindowFlag(Qt.WindowStaysOnTopHint, True); self.setWindowTitle("게이지 상태 구매")
        self.avail, self.cost, self.pick = list(avail), cost, [0] * 16
        lay = QVBoxLayout(self); lay.setSpacing(10)
        t = QLabel(f"{cost} 픽셀이 필요해요."); t.setAlignment(Qt.AlignCenter); lay.addWidget(t)
        g = QGridLayout(); g.setSpacing(6); self.btns = []
        for i in range(16):
            b = _PickBtn(); b.step.connect(lambda d, i=i: self.bump(i, d)); g.addWidget(b, i // 8, i % 8); self.btns.append(b)
        lay.addLayout(g)
        row = QHBoxLayout(); row.setSpacing(8); row.addStretch(); self.stack = PickStack(cost); self.cnt = QLabel(); self.cnt.setMinimumWidth(52)
        row.addWidget(self.stack); row.addWidget(self.cnt); row.addStretch(); lay.addLayout(row)
        bt = QHBoxLayout(); no = QPushButton("취소"); no.setFixedHeight(30); no.clicked.connect(self.reject)
        self.ok = QPushButton("구매"); self.ok.setFixedHeight(30); self.ok.clicked.connect(self.accept); bt.addWidget(no, 1); bt.addWidget(self.ok, 1); lay.addLayout(bt); self.refresh()
    def bump(self, i, d):
        o = self.stack.order
        if d > 0:
            if self.pick[i] >= self.avail[i] or len(o) >= self.cost: return
            self.pick[i] += 1; o.append(i)
        else:
            if self.pick[i] <= 0: return
            self.pick[i] -= 1; o.pop(len(o) - 1 - o[::-1].index(i))
        self.refresh()
    def refresh(self):
        for i, b in enumerate(self.btns):
            rem = self.avail[i] - self.pick[i]; b.setText(str(rem) if rem > 0 else "-"); b.setEnabled(self.avail[i] > 0)
            b.setStyleSheet(f"background:{gray(i).name()};color:{fg_for(i)};border:{3 if self.pick[i] else 1}px solid {'#e33' if self.pick[i] else '#444'};font-size:18px;padding:0;")
        n = len(self.stack.order); self.stack.update(); self.cnt.setText(f"{n}/{self.cost}"); self.ok.setEnabled(n == self.cost)
        self.ok.setStyleSheet("background:#e6e6e6;color:#1E1E1E;border:none;" if n == self.cost else "background:#2a2a2a;color:#666666;border:1px solid #3a3a3a;")

class EditorDialog(QDialog):
    CLIP = None                                           # 전체 복사한 그림 (성형창을 닫았다 열어도 유지)
    def __init__(self, game, parent=None):
        super().__init__(parent); self.game = game; self.sfx = getattr(parent, "sfx", None); self.setWindowTitle("그림몬 성형")
        s = game.s; self.P = game.preset_list(); self.pi = s.get("preset", 0) % 3                              # 프리셋 3칸 (각각 기본/클릭 상태)
        self.g = self.P[self.pi]; self.tab = "base"; self.grid = self.g["base"]; self.owned = s["owned"]; self.used = [0] * NPIX; self._recount()
        self.color, self.erase, self._snap, self.back, self.outline = 15, False, None, True, True; self._dt, self._anim = 0.0, {}
        self._init = [{"base": list(p["base"]), "click": list(p["click"]), "on": bool(p["on"]), "full": list(p["full"]), "fon": bool(p["fon"])} for p in self.P]; self._pi0 = self.pi          # 취소 확인용 (처음 상태)
        self.S = [{"base": ([], []), "click": ([], []), "full": ([], [])} for _ in range(3)]; self.stacks = self.S[self.pi]; self.undo, self.redo = self.stacks["base"]
        self._nt = QTimer(self); self._nt.setSingleShot(True); self._nt.timeout.connect(lambda: self._set_note(""))
        root = QVBoxLayout(self); root.setSpacing(8)
        body = QHBoxLayout(); body.setSpacing(8); left = QVBoxLayout(); left.setSpacing(8)                  # 왼쪽: 프리셋 / 탭 / 그리드,  오른쪽: 팔레트 (팔레트가 전체를 아우름)
        pr = QHBoxLayout(); pr.setSpacing(10); pr.addStretch(); self.pbtns = []
        for i in range(3):
            pb = PresetButton(i); pb.clicked.connect(lambda _=False, i=i: self.switch_preset(i)); pr.addWidget(pb); self.pbtns.append(pb)
        pr.addStretch(); left.addLayout(pr)
        tr = QHBoxLayout(); tr.setSpacing(8); self.tabs = {}                              # 탭: 기본 상태 / 클릭 상태
        for key, text in (("base", "기본 상태"), ("click", "클릭 상태"), ("full", "게이지 상태")):
            b = TabButton(text, key in ("click", "full")); b.setFixedHeight(30); b.clicked.connect(lambda _=False, k=key: self.switch(k)); tr.addWidget(b, 1); self.tabs[key] = b
        self.sw = self.tabs["click"].sw; self.sw.on = bool(self.g["on"]); self.sw.toggled.connect(lambda v: self.g.__setitem__("on", v))
        self.swf = self.tabs["full"].sw; self.swf.on = bool(self.g["fon"]); self.swf.toggled.connect(lambda v: self.g.__setitem__("fon", v)); self._lock_ui(); left.addLayout(tr)
        self.canvas = GridCanvas(self); left.addWidget(self.canvas); body.addLayout(left)
        pal = QHBoxLayout(); pal.setSpacing(6); gcol = QVBoxLayout(); gcol.setSpacing(0); self.btns = []; self.cmap = {}; PS = 34   # 오른쪽 팔레트: 모든 칸은 같은 크기의 정사각형(1:1)
        for i in range(17):                                                       # 흑백 16칸 + 지우개 = 17칸 세로 한 줄을 먼저 채움
            b = QPushButton("X" if i == 16 else ""); b.setFixedSize(PS, PS)
            b.clicked.connect(self.pick_erase if i == 16 else (lambda _=False, i=i: self.pick(i))); gcol.addWidget(b); self.btns.append(b)
        pal.addLayout(gcol)
        have = [16 + k for k in range(20) if self.owned[16 + k] > 0]               # 가진 컬러만 나타남. 17칸을 넘으면(18종류 이상) 세로 줄이 하나 더 생김
        for j in range(0, len(have), 17):
            col = QVBoxLayout(); col.setSpacing(0)
            for i in have[j:j + 17]:
                b = QPushButton(""); b.setFixedSize(PS, PS); b.clicked.connect(lambda _=False, i=i: self.pick(i)); col.addWidget(b); self.cmap[i] = b
            col.addStretch(); pal.addLayout(col)
        body.addLayout(pal); body.setAlignment(pal, Qt.AlignTop); root.addLayout(body)
        bot = QHBoxLayout(); bot.setSpacing(8)                                # [취소][저장] 2분할
        no = QPushButton("취소"); no.setFixedHeight(30); no.clicked.connect(self.reject)
        ok = QPushButton("저장"); ok.setFixedHeight(30); ok.clicked.connect(self.save); ok.setStyleSheet("background:#e6e6e6;color:#1E1E1E;border:none;")
        bot.addWidget(no, 1); bot.addWidget(ok, 1); root.addLayout(bot)
        for keys, fn in (("Ctrl+Z", self.do_undo), ("Ctrl+Y", self.do_redo), ("Ctrl+Backspace", self.clear),
                         ("Ctrl+L", self.toggle_back), ("Ctrl+C", self.copy), ("Ctrl+V", self.paste), ("Tab", self.toggle_outline)):   # 맥에서는 Cmd 로 동작
            QShortcut(QKeySequence(keys), self).activated.connect(fn)
        self.refresh()
    def cursor_refresh(self, e=None, rel=False):          # Alt(맥 Option) 누르는 동안 십자(스포이드), Shift 누르는 동안 이동 모양(전체 이동)
        m = QGuiApplication.keyboardModifiers(); alt, sh = bool(m & Qt.AltModifier), bool(m & Qt.ShiftModifier)
        if e is not None:
            if e.key() == Qt.Key_Alt: alt = not rel
            if e.key() == Qt.Key_Shift: sh = not rel
        if alt: self.canvas.setCursor(Qt.CrossCursor)
        elif sh: self.canvas.setCursor(Qt.SizeAllCursor)
        else: self.canvas.unsetCursor()
    def keyPressEvent(self, e): self.cursor_refresh(e); super().keyPressEvent(e)
    def keyReleaseEvent(self, e): self.cursor_refresh(e, True); super().keyReleaseEvent(e)
    def _recount(self):                                   # 픽셀 사용량은 기본형 + 클릭형 합계
        self.used = [0] * NPIX                            # 픽셀 사용량은 모든 프리셋의 기본/클릭 상태 합계
        for P in self.P:
            for k in ("base", "click", "full"):
                for v in P[k]:
                    if v >= 0: self.used[v] += 1
    def refresh(self):
        for i, pb in enumerate(self.pbtns): pb.sel = (i == self.pi); pb.update()
        for k, b in self.tabs.items(): b.sel = (k == self.tab); b.setStyleSheet("background:#e6e6e6;color:#1E1E1E;border:none;" if k == self.tab else ""); b.update()
        for i, b in [(i, self.btns[i]) for i in range(16)] + sorted(self.cmap.items()):
            sel = (i == self.color and not self.erase); left = self.owned[i] - self.used[i]; b.setText(str(left) if left > 0 else "-")      # 0 은 8 과 헷갈려서 - 로 표시
            b.setStyleSheet(f"background:{gray(i).name()};color:{fg_for(i)};border:{3 if sel else 1}px solid {'#e33' if sel else '#444'};font-size:18px;padding:0;")
        self.btns[16].setStyleSheet(f"background:#2a2a2a;color:#ccc;border:{3 if self.erase else 1}px solid {'#e33' if self.erase else '#444'};padding:0;")
    def _lock_ui(self):                                   # 게이지 상태 탭: 구매 전에는 회색 글씨 + 자물쇠, 스위치 숨김
        un = bool(self.game.s.get("full_unlocked")); self.swf.setVisible(un); t = self.tabs["full"]; t.locked = not un; t.update()
    def ask_buy(self):                                    # 게이지 상태 구매 (성형창에서 쓰고 있는 픽셀은 제외)
        pl = self.game.placed(); avail = [max(0, self.owned[i] - max(self.used[i], pl[i])) for i in range(16)]
        if sum(avail) < FULL_COST:
            msgbox(self, QMessageBox.Information, "게이지 상태", f"픽셀이 모자라요.\n필요 {FULL_COST}개 / 쓸 수 있는 픽셀 {sum(avail)}개\n(성형창에서 쓰고 있는 픽셀은 제외돼요)"); return False
        d = BuyFullDialog(avail, FULL_COST, self)
        if not d.exec(): return False
        if not self.game.buy_full(d.pick): msgbox(self, QMessageBox.Warning, "게이지 상태", "구매하지 못했어요."); return False
        self.game.save(); self._lock_ui(); self.refresh()
        if self.sfx: self.sfx.play("pop")
        return True
    def switch(self, tab):
        if tab == self.tab: return
        if tab == "full" and not self.game.s.get("full_unlocked") and not self.ask_buy(): return
        self.stacks[self.tab] = (self.undo, self.redo); self.g[self.tab] = self.grid
        self.tab = tab; self.grid = self.g[tab]; self.undo, self.redo = self.stacks[tab]; self._snap = None
        self.canvas.update(); self.refresh()
    def reject(self):                                     # 취소 / Esc: 수정한 게 있으면 한 번만 확인
        self.g[self.tab] = self.grid; self.g["on"] = self.sw.on; self.g["fon"] = self.swf.on
        if self.P != self._init or self.pi != self._pi0:
            b = QMessageBox(self); b.setWindowTitle("취소"); b.setText("수정한 내용이 저장되지 않아요.\n닫을까요?")
            yes = b.addButton("닫기", QMessageBox.AcceptRole); b.addButton("계속 편집", QMessageBox.RejectRole); b.exec()
            if b.clickedButton() is not yes: return
        super().reject()
    def switch_preset(self, i):
        if i == self.pi: return
        self.stacks[self.tab] = (self.undo, self.redo); self.g[self.tab] = self.grid; self.g["on"] = self.sw.on; self.g["fon"] = self.swf.on
        self.pi = i; self.g = self.P[i]; self.stacks = self.S[i]; self.tab = "base"; self.grid = self.g["base"]; self.undo, self.redo = self.stacks["base"]; self._snap = None
        self.sw.on = bool(self.g["on"]); self.sw.update(); self.swf.on = bool(self.g["fon"]); self.swf.update(); self.refresh(); self._set_note(f"프리셋 {i + 1}", True)
    def toggle_outline(self): self.outline = not self.outline; self.canvas.update(); self._set_note("아웃라인 " + ("켜짐" if self.outline else "꺼짐"), True)
    def toggle_back(self): self.back = not self.back; self.canvas.update(); self._set_note("백라이팅 " + ("켜짐" if self.back else "꺼짐"), True)
    def _set_note(self, t, timer=False):
        self.canvas.note = t; self.canvas.update()
        if timer: self._nt.start(1800)
    def copy(self):
        if all(v < 0 for v in self.grid): self._set_note("복사할 그림이 없어요", True); return
        EditorDialog.CLIP = list(self.grid); self._set_note("전체 복사했어요", True)
    def paste(self):                                      # 전체 붙여넣기: 지금 탭의 그림을 대체. 픽셀이 모자라면 모자란 만큼만
        cl = EditorDialog.CLIP
        if cl is None: self._set_note("복사한 그림이 없어요", True); return
        free = [self.owned[i] - self.used[i] for i in range(NPIX)]
        for v in self.grid:
            if v >= 0: free[v] += 1
        new, miss = [EMPTY] * (SIZE * SIZE), 0
        for i, v in enumerate(cl):
            if v < 0: continue
            if free[v] > 0: new[i] = v; free[v] -= 1
            else: miss += 1
        self.undo.append(list(self.grid)); self.redo.clear(); self._restore(new)
        self._set_note("붙여넣었어요" if not miss else f"픽셀이 모자라 {miss}칸은 못 붙였어요", True)
    def pick(self, i):
        if self.owned[i] - self.used[i] <= 0: self.deny(i); return           # 남은 픽셀이 없는 색은 선택 안 됨
        self.color, self.erase = i, False; self.refresh()
        if self.sfx: self.sfx.play("beep")
    def deny(self, i):                                    # 남은 픽셀이 없는 색: 칸이 살짝 흔들리고 낮은 소리
        t = time.monotonic()
        if t - self._dt < 0.3: return
        self._dt = t; b = self.btns[i] if i < 16 else self.cmap.get(i); old = self._anim.get(i)
        if b is None: return
        if old: old.stop()
        home = b.property("home") or b.pos(); b.setProperty("home", home); b.move(home)
        a = QPropertyAnimation(b, b"pos", self); a.setDuration(260)
        for k, dx in ((0, 0), (0.15, -5), (0.3, 5), (0.45, -4), (0.6, 4), (0.8, -2), (1, 0)): a.setKeyValueAt(k, QPoint(home.x() + dx, home.y()))
        a.start(); self._anim[i] = a
        try:
            if self.sfx: self.sfx.play("deny")
        except Exception: pass
    def pick_erase(self):
        self.erase = True; self.refresh()
        if self.sfx: self.sfx.play("beep")
    def begin(self): self._snap = list(self.grid)
    def end(self):
        if self._snap is not None and self._snap != self.grid: self.undo.append(self._snap); self.redo.clear()
        self._snap = None
    def set_cell(self, idx, erase):
        old = self.grid[idx]
        if erase or self.erase:
            if old < 0: return False
            self.used[old] -= 1; self.grid[idx] = EMPTY
        else:
            if old == self.color: return False
            if self.owned[self.color] - self.used[self.color] <= 0: self.deny(self.color); return False      # 칠하던 색이 다 떨어짐
            if old >= 0: self.used[old] -= 1
            self.grid[idx] = self.color; self.used[self.color] += 1
        if self.sfx: self.sfx.play("beep")
        self.refresh(); return True
    def _restore(self, g):
        self.grid = g; self.g[self.tab] = g; self._recount(); self.canvas.update(); self.refresh()
    def do_undo(self):
        if self.undo: self.redo.append(list(self.grid)); self._restore(self.undo.pop())
    def do_redo(self):
        if self.redo: self.undo.append(list(self.grid)); self._restore(self.redo.pop())
    def clear(self): self.undo.append(list(self.grid)); self.redo.clear(); self._restore([EMPTY] * (SIZE * SIZE))
    def save(self):
        self.g[self.tab] = self.grid; self.g["on"] = self.sw.on; self.g["fon"] = self.swf.on; self.game.set_presets(self.P, self.pi); self.game.save(); self.accept()      # 선택해 둔 프리셋이 지금 그림몬이 됨

# ---------------- 페이지들 ----------------
class HoverCell(QLabel):
    clicked = Signal(int)
    def __init__(self, parent, i): super().__init__(parent); self.i = i; self.a = self.b = ""; self.setAlignment(Qt.AlignCenter)
    def enterEvent(self, e): self.setText(self.b)             # 호버: 색 코드
    def leaveEvent(self, e): self.setText(self.a)             # 평소: 남은/수집
    def mousePressEvent(self, e): self.clicked.emit(self.i)

class InventoryPage(QWidget):
    def __init__(self, win):
        super().__init__(win); page(self); self.win = win; self.t = 0.0
        b = QPushButton("<", self); b.setObjectName("back"); b.setGeometry(6, 6, 32, 32); b.clicked.connect(win.back_inv)
        self.cells = []
        self.sa0 = QScrollArea(self); self.sa0.setGeometry(0, 44, W, H - 44); self.sa0.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sa0.setStyleSheet("QScrollArea{border:none;background:#1E1E1E;}"); self.sa0.viewport().setStyleSheet("background:#1E1E1E;")
        box = QWidget(); box.setFixedSize(W - 16, 8 + 4 * 50 + 5 * 50 + 8)
        for i in range(36):                                                       # 흑백 16칸 → 컬러 20칸을 죽 이어서 스크롤 (모든 칸은 정사각형)
            k = i if i < 16 else i - 16; y = 8 + (k // 4) * 50 if i < 16 else 8 + 4 * 50 + (k // 4) * 50
            l = HoverCell(box, i); l.setGeometry(4 + (k % 4) * 50, y, 44, 44); l.clicked.connect(self.open_color); self.cells.append(l)
        self.sa0.setWidget(box)
        d = self.det = QWidget(self); page(d); d.setGeometry(0, 0, W, H); d.hide()            # 마왕 상세
        db = QPushButton("<", d); db.setObjectName("back"); db.setGeometry(6, 6, 32, 32); db.clicked.connect(self.back_color)
        self.sw = QLabel(d)
        self.title = QLabel(d); self.title.setAlignment(Qt.AlignCenter); self.title.setGeometry(8, 94, 204, 40)
        self.sub = QLabel(d); self.sub.setAlignment(Qt.AlignCenter); self.sub.setGeometry(8, 134, 204, 18); self.sub.setStyleSheet("color:#888;font-size:12px;")
        self.story = QLabel(); self.story.setWordWrap(True); self.story.setAlignment(Qt.AlignTop | Qt.AlignLeft); self.story.setStyleSheet("color:#cfcfcf;font-size:14px;")
        self.sa = QScrollArea(d); self.sa.setGeometry(8, 158, 204, 156); self.sa.setWidgetResizable(True); self.sa.viewport().setStyleSheet("background:#1E1E1E;"); self.sa.setWidget(self.story)
        self.tm = QTimer(self); self.tm.timeout.connect(self.float_); self.anim = None
    def refresh(self):
        owned, placed = self.win.game.s["owned"], self.win.game.placed()
        for i, l in enumerate(self.cells):
            l.a = f"{owned[i] - placed[i]}/{owned[i]}"; l.b = (f"{PALETTE[i]:02X}" * 3) if i < 16 else COLORS[i - 16][1:]; l.setText(l.a)   # 남은 / 수집 (호버: 색 코드)
            l.setStyleSheet(f"background:{gray(i).name()};color:{fg_for(i)};border:1px solid #555;font-size:12px;")
    def open_color(self, i):
        self.win.sfx.play("tap_up")
        if i < 16: n, name, race, text = LORE[i]; head = f"제{n}대 마왕"; hx = f"#{PALETTE[i]:02X}" * 1 + f"{PALETTE[i]:02X}" * 2
        else: n, name, race, text = LORE_COLOR[i - 16]; head = f"제{n}대 마왕"; hx = COLORS[i - 16]
        self.title.setText(f"{head}\n'{name}'"); self.sub.setText(f"{hx} · {race}"); self.story.setText(text)
        self.sw.setStyleSheet(f"background:{gray(i).name()};border:1px solid #666;")
        for w in (self.title, self.sub, self.sa): w.hide()
        self.det.show(); self.det.raise_(); l = self.cells[i]; c = QRect(l.mapTo(self, QPoint(0, 0)), l.size()); self.sw.setGeometry(c); self.sw.show()
        a = QPropertyAnimation(self.sw, b"geometry", self); a.setDuration(260); a.setStartValue(c); a.setEndValue(QRect(74, 18, 72, 72))
        a.setEasingCurve(QEasingCurve.OutBack); a.finished.connect(self._shown); self.anim = a; a.start()   # 픽셀이 커지며
    def _shown(self):
        for w in (self.title, self.sub, self.sa): w.show()
        self.t = 0.0; self.tm.start(50)
    def float_(self):                                                                                       # 살짝씩 움직임
        self.t += 0.05; self.sw.move(74 + int(math.sin(self.t * 1.7) * 3), 18 + int(math.sin(self.t * 2.3) * 4))
    def back_color(self): self.win.sfx.play("tap_down"); self.close_color()
    def close_color(self): self.tm.stop(); self.det.hide()

class InputTestDialog(QDialog):
    def __init__(self, win):
        super().__init__(win); self.win, self.sum = win, 0.0; self.setWindowTitle("입력 테스트"); self.setFixedSize(300, 190)
        lay = QVBoxLayout(self); self.status = QLabel(); self.box = QLabel("이 안에서 펜/마우스로\n선을 그어보세요"); self.box.setAlignment(Qt.AlignCenter)
        self.box.setMinimumHeight(90); self.box.setStyleSheet("border:2px dashed #666;")
        c = QPushButton("닫기"); c.clicked.connect(self.accept)
        for w in (self.status, self.box, c): lay.addWidget(w)
        win.bus.moved.connect(self.on_moved); win.bus.test_on = True
        self.tm = QTimer(self); self.tm.timeout.connect(self.upd); self.tm.start(500); self.upd()
    def on_moved(self, cm): self.sum += cm; self.box.setText(f"입력 감지됨\n{self.sum:.1f} cm")
    def upd(self):
        self.status.setText({"ok": "입력 감지: 정상", "starting": "입력 감지: 시작 중…", "permission": "입력 모니터링 권한이 필요해요\n(시스템 설정 → 개인정보 보호 및 보안)",
                             "error": "입력 감지 모듈 오류"}.get(self.win.tracker.status, ""))
    def done(self, r):
        self.win.bus.test_on = False
        try: self.win.bus.moved.disconnect(self.on_moved)
        except Exception: pass
        super().done(r)

class SettingsPage(QWidget):
    def __init__(self, win):
        super().__init__(win); page(self); self.win = win; self.g = win.game
        b = QPushButton("<", self); b.setObjectName("back"); b.setGeometry(6, 6, 32, 32); b.clicked.connect(self.save)   # < = 저장 후 닫기
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 40, 12, 6); lay.setSpacing(2)
        lay.addWidget(QLabel("기기"))
        self.maker, self.model = QComboBox(), QComboBox()
        for c in (self.maker, self.model):
            c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); c.setMinimumContentsLength(12); c.view().setMinimumWidth(300); lay.addWidget(c)
        self._lock = True                                          # 생성 중에는 자동 저장 안 함
        self.maker.addItems(list(DEVICE_DB) + [OTHER]); self.maker.currentTextChanged.connect(self.fill); self.model.currentTextChanged.connect(lambda _: self.apply())
        r0 = QHBoxLayout(); t = QPushButton("입력 테스트"); t.clicked.connect(lambda: InputTestDialog(win).exec())
        self.nb = QPushButton("이름 변경"); self.nb.clicked.connect(lambda: win.ask_name(self.g.s["name"])); r0.addWidget(t); r0.addWidget(self.nb); lay.addLayout(r0)
        self.top, self.tray = QCheckBox("항상 위"), QCheckBox("종료하면 트레이로"); self.bob = QCheckBox("캐릭터 둥둥"); lay.addWidget(self.bob); lay.addWidget(self.tray)
        self.auto = QCheckBox("부팅 시 자동 실행"); lay.addWidget(self.auto); self.auto.setEnabled(autostart.available())      # 켜져 있는지는 OS 등록 여부로 판단(저장 파일 아님)
        if not autostart.available(): self.auto.setToolTip("설치(빌드)한 앱에서만 쓸 수 있어요")
        self.auto.toggled.connect(self.set_auto)
        for c in (self.bob, self.tray, self.top): c.toggled.connect(lambda _=False: self.apply())          # 바꾸는 즉시 저장
        row2 = QHBoxLayout(); ex = QPushButton("내보내기"); ex.clicked.connect(self.export_save); im = QPushButton("가져오기"); im.clicked.connect(self.import_save); row2.addWidget(ex); row2.addWidget(im); lay.addLayout(row2)
        row = QHBoxLayout(); u = QPushButton("업데이트 확인"); u.clicked.connect(win.check_update_manual)
        q = QPushButton("종료"); q.clicked.connect(win.request_quit); row.addWidget(u); row.addWidget(q); lay.addLayout(row)
        if getattr(config, "DEBUG", True):                                   # 배포 전 config.py 에 DEBUG = False
            d = QPushButton("[디버그] 알부터 다시"); d.clicked.connect(self.reset_all); lay.addWidget(d)
        v = QLabel(f"그림몬 v{config.VERSION}"); v.setAlignment(Qt.AlignCenter); v.setStyleSheet("color:#777;"); lay.addWidget(v)
        f = QFont(self.font()); f.setPixelSize(18); self.setFont(f)                 # 설정창 글자 키움
        self._lock = False
    def want_h(self): return max(200, self.layout().sizeHint().height() + 4)       # 내용에 딱 맞는 높이 (아래 빈 공간 없음)
    def fill(self, maker):
        was, self._lock = self._lock, True
        self.model.clear()
        if maker in DEVICE_DB: self.model.addItems([m[0] for m in DEVICE_DB[maker]])
        self.model.addItem(SCREEN)
        self._lock = was
        self.apply()
    def load(self):
        self._lock = True                                          # 불러오는 중에는 저장하지 않음
        d = self.g.s["device"] or {}
        if d.get("maker"): self.maker.setCurrentText(d["maker"])
        self.fill(self.maker.currentText())
        if d.get("model"): self.model.setCurrentText(d["model"])
        self.nb.setEnabled(self.g.s["hatched"]); self.bob.setChecked(bool(self.g.s.get("bob")))
        self.top.setChecked(self.g.s["always_on_top"]); self.tray.setChecked(self.g.s["close_to_tray"]); self.auto.setChecked(autostart.is_enabled())
        self._lock = False
    def set_auto(self, on):                                            # 부팅 시 자동 실행: OS 에 등록/해제 (실패하면 체크를 되돌림)
        if self._lock: return
        if autostart.set_enabled(on): return
        msgbox(self.win, QMessageBox.Warning, "자동 실행", "설정하지 못했어요.")
        self._lock = True; self.auto.setChecked(not on); self._lock = False
    def export_save(self):                                            # 저장 내용을 파일로 (다른 컴퓨터로 옮기기용)
        self.g.save()
        with self.g.lock: out = store.seal(json.loads(json.dumps(self.g.s)))             # 저장 내용 전체에 서명
        path, _ = QFileDialog.getSaveFileName(self.win, "내보내기", os.path.join(os.path.expanduser("~"), "grimmon-save.json"), "그림몬 저장 파일 (*.json)")
        if not path: return
        try:
            with open(path, "w", encoding="utf-8") as fh: json.dump(out, fh, ensure_ascii=False)
            msgbox(self.win, QMessageBox.Information, "내보내기", "저장했어요.\n이 파일을 새 컴퓨터로 옮긴 뒤 [가져오기]로 불러오세요.")
        except Exception as e: msgbox(self.win, QMessageBox.Warning, "내보내기", f"저장하지 못했어요.\n{e}")
    def import_save(self):                                            # 내보낸 파일 불러오기 (이 컴퓨터의 기기·창 위치·프로그램 설정은 유지)
        path, _ = QFileDialog.getOpenFileName(self.win, "가져오기", os.path.expanduser("~"), "그림몬 저장 파일 (*.json)")
        if not path: return
        d = store._read(path)
        if not d or "total_cm" not in d or not store.verify2(d):                          # 전체 서명이 맞는 파일만 (고친 파일·옛 형식은 거부)
            msgbox(self.win, QMessageBox.Warning, "가져오기", "올바른 그림몬 저장 파일이 아니에요."); return
        if msgbox(self.win, QMessageBox.Question, "가져오기", "이 컴퓨터의 현재 진행 상황이 파일 내용으로 바뀌어요.\n(기기·창 위치·프로그램 설정은 유지)\n\n불러온 뒤 앱이 종료돼요. 다시 켜주세요.\n두 컴퓨터에서 동시에 켜두면 서버 기록이 서로 덮어써져요.\n\n계속할까요?", QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes: return
        try:
            from .game import defaults, fix_state
            d.pop("_sig", None); d.pop("_v", None); old = self.g.s; new = defaults(); new.update(d); fix_state(new)
            for k in ("device", "always_on_top", "close_to_tray", "tray_hint_shown", "setup_done", "pet_pos", "friend_free"):
                new.pop(k, None)
                if k in old: new[k] = old[k]
            if not (isinstance(new.get("presets"), list) and len(new["presets"]) == 3): new["presets"] = [None, None, None]
            new["preset"] = int(new.get("preset") or 0) % 3
            with self.g.lock: self.g.s = new; self.g.dirty = True
            self.g.save()
        except Exception as e: msgbox(self.win, QMessageBox.Warning, "가져오기", f"불러오지 못했어요.\n{e}"); return
        self.win.quit_app()
    def reset_all(self):
        if QMessageBox.question(self, "리셋", "알부터 완전히 다시 시작할까요?\n(기기·프로그램 설정은 유지)") != QMessageBox.Yes: return
        self.g.reset_progress(); self.g.save(); self.win.after_reset()
    def save(self): self.apply(True); self.win.back_settings()        # '<' : 저장 확인 후 닫기
    def apply(self, force=False):                                      # 값이 바뀔 때마다 자동 저장 (창은 닫지 않음)
        if self._lock and not force: return
        maker, model = self.maker.currentText(), self.model.currentText()
        spec = next((m for m in DEVICE_DB.get(maker, []) if m[0] == model), None)
        s = self.g.s; s["device"] = {"maker": maker, "model": model, "w_mm": spec[1] if spec else 0, "h_mm": spec[2] if spec else 0}
        s["bob"] = self.bob.isChecked(); s["setup_done"] = True; s["always_on_top"] = self.top.isChecked(); s["close_to_tray"] = self.tray.isChecked(); self.g.dirty = True
        self.g.save(); self.win.apply_flags()

class RankRow(QWidget):
    clicked = Signal()
    def mousePressEvent(self, e): self.clicked.emit()

class RankDetail(QWidget):                       # 던전 랭크: 선택한 사람의 캐릭터 크게 보기
    def __init__(self, parent):
        super().__init__(parent); self.win = parent.win; page(self); self.setGeometry(0, 0, W, H); self.hide(); self.d = None; self.rank = 0; self._img = None
        b = QPushButton("<", self); b.setObjectName("back"); b.setGeometry(6, 6, 32, 32); b.clicked.connect(self._back)
        self.tm = QTimer(self); self.tm.timeout.connect(self.update)
    def show_row(self, rank, d): self.win.sfx.play("tap_up"); self.setGeometry(0, 0, self.parent().width(), self.parent().height()); self.d, self.rank = d, rank; self._img = grid_image(board.grid_of(d)); self.show(); self.raise_(); self.tm.start(50)
    def hideEvent(self, e):
        if hasattr(self, "tm"): self.tm.stop()          # 생성 중 hide() 호출 시 타이머가 아직 없음
    def _back(self): self.win.sfx.play("tap_down"); self.hide()
    def paintEvent(self, _):
        if not self.d: return
        W = self.width(); p = QPainter(self); t = time.time(); d = self.d; sc = 5
        p.setPen(QColor("#9a9a9a")); p.drawText(QRectF(44, 6, 170, 32), Qt.AlignVCenter | Qt.AlignLeft, f"{self.rank}위")
        bx, by = int(math.sin(t * 2) * 2), int(-abs(math.sin(t * 3)) * 4)
        p.setPen(Qt.NoPen); p.setBrush(QColor(0, 0, 0)); p.drawEllipse(QPointF(W / 2, 214), 48, 5)
        p.drawImage(QRectF((W - 32 * sc) // 2 + bx, 52 + by, 32 * sc, 32 * sc), self._img)
        f = p.font(); f.setPixelSize(24); p.setFont(f); p.setPen(QColor("#ffffff")); p.drawText(QRectF(0, 228, W, 30), Qt.AlignCenter, d["name"])
        f.setPixelSize(16); p.setFont(f); p.setPen(QColor("#9a9a9a")); p.drawText(QRectF(0, 262, W, 22), Qt.AlignCenter, f'전체 {d["cm"] / 100:.2f}m')
        if d.get("day") == datetime.date.today().isoformat(): p.drawText(QRectF(0, 284, W, 22), Qt.AlignCenter, f'오늘 {(d.get("today") or 0) / 100:.2f}m')

class LeaderboardPage(QWidget):
    res = Signal(object)
    def __init__(self, win):
        super().__init__(win); page(self); self.win = win; self.tab = "all"
        b = QPushButton("<", self); b.setObjectName("back"); b.setGeometry(6, 6, 32, 32); b.clicked.connect(win.back_lb)
        t = QLabel("던전 랭크", self); t.setGeometry(44, 6, 170, 32); t.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.tabs = {}
        for j, (k, txt) in enumerate((("all", "전체"), ("today", "오늘"))):
            tb = QPushButton(txt, self); tb.setGeometry(12 + j * 125, 40, 120, 26); tb.clicked.connect(lambda _=False, k=k: self.set_tab(k)); self.tabs[k] = tb
        self.msg = QLabel(self); self.msg.setGeometry(12, 68, LW - 24, 30); self.msg.setWordWrap(True); self.msg.setStyleSheet("color:#888;font-size:12px;")
        self.area = QScrollArea(self); self.area.setGeometry(6, 100, LW - 12, 214); self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.area.setWidgetResizable(True); self.area.viewport().setStyleSheet("background:#1E1E1E;")
        self.detail = RankDetail(self); self.res.connect(self.show_res); self._reset(); self._style()
    def _style(self):
        for k, tb in self.tabs.items(): tb.setStyleSheet("background:#e6e6e6;color:#1E1E1E;border:none;" if k == self.tab else "")
    def _reset(self):
        self.inner = QWidget(); page(self.inner); self.vl = QVBoxLayout(self.inner); self.vl.setContentsMargins(0, 0, 0, 0); self.vl.setSpacing(2); self.vl.setAlignment(Qt.AlignTop)
        self.area.setWidget(self.inner)
    def open(self): self.detail.hide(); self.tab = "all"; self._style(); self.load(True)      # 열 때 내 기록 업로드
    def set_tab(self, k): self.tab = k; self._style(); self.load(False)
    def load(self, submit):
        g = self.win.game; s = g.s; tab = self.tab
        snap = dict(uid=s["uid"], name=s["name"] or "그림몬", total_cm=s["total_cm"], grid=list(s["grid"]), day=datetime.date.today().isoformat(), today=g.today_cm())
        self.msg.setText("불러오는 중…"); self._reset()
        def run():
            try: self.res.emit(("ok", tab, board.sync(snap, tab, submit)))
            except Exception as e: self.res.emit(("err", str(e)))
        threading.Thread(target=run, daemon=True).start()
    def show_res(self, r):
        if r[0] == "err": print("rank error:", r[1]); self.msg.setText("서버에 연결하지 못했어요\n" + friendly(r[1])); return
        if r[1] != self.tab: return                         # 탭을 바꾼 뒤 늦게 온 응답은 무시
        self.msg.setText("" if r[2] else "아직 기록이 없어요"); self._reset(); me = self.win.game.s["uid"]
        for i, d in enumerate(r[2][:30]):
            w = RankRow(); h = QHBoxLayout(w); h.setContentsMargins(2, 2, 2, 2); h.setSpacing(6)
            col = "#ffffff" if d["uid"] == me else "#9a9a9a"
            rk = QLabel(str(i + 1)); rk.setFixedWidth(20); th = QLabel(); th.setFixedSize(32, 32)
            th.setPixmap(QPixmap.fromImage(grid_image(board.grid_of(d))))
            val = d.get("today") if self.tab == "today" else d["cm"]
            nm, ds = QLabel(d["name"]), QLabel(f'{(val or 0) / 100:.2f}m')
            for x in (rk, nm, ds): x.setStyleSheet(f"color:{col};")
            h.addWidget(rk); h.addWidget(th); h.addWidget(nm, 1); h.addWidget(ds); w.setFixedHeight(38)
            w.clicked.connect(lambda i=i, d=d: self.detail.show_row(i + 1, d)); self.vl.addWidget(w)

class ClickLabel(QLabel):
    clicked = Signal()
    def mousePressEvent(self, e): self.clicked.emit()

class GraphPage(QWidget):                       # 최근 7일 일별 거리 (픽셀아트 막대)
    P = 4                                       # 아트 픽셀 1칸 = 4px
    CUR = ("#ffffff", "#f0f0f0", "#d8d8d8", "#b8b8b8", "#8f8f8f")      # 오늘: 밝은 음영 (왼쪽 빛 → 오른쪽 그늘)
    OLD = ("#a8a8a8", "#8c8c8c", "#767676", "#606060", "#4a4a4a")
    def __init__(self, win):
        super().__init__(win); page(self); self.win = win; self.setGeometry(0, -GH, W, GH); self.hide()
    def mousePressEvent(self, e): self.win.close_graph()
    def paintEvent(self, _):
        p = QPainter(self); P = self.P; daily = self.win.game.s["daily"]; today = datetime.date.today()
        days = [today - datetime.timedelta(days=i) for i in range(6, -1, -1)]
        vals = [daily.get(d.isoformat(), 0.0) / 100 for d in days]; top = max(max(vals), 0.01)
        base, hmax = GH - 44, GH - 120
        p.setPen(QPen(QColor(255, 255, 255, 16), 1))                      # 맨 아래 레이어: 옅은 그리드
        for y in range(base, 44, -20): p.drawLine(12, y, W - 12, y)
        for i in range(8): x = 14 + i * 28; p.drawLine(x, 44, x, base)
        p.setPen(QPen(QColor("#4a4a4a"), 1)); p.drawLine(12, base, W - 12, base)
        f = p.font(); f.setPixelSize(16); p.setFont(f); p.setPen(QColor("#9a9a9a")); p.drawText(QRectF(0, 12, W, 22), Qt.AlignCenter, "최근 7일")
        rows_max = hmax // P
        for i, (d, v) in enumerate(zip(days, vals)):
            x0 = 16 + i * 28
            if v > 0:                                                       # 기록 없는 날은 아무것도 그리지 않음
                n = max(2, round(rows_max * v / top)); pal = [QColor(c) for c in (self.CUR if i == 6 else self.OLD)]
                for r in range(n):                                          # r=0 이 맨 위줄
                    y = base - (n - r) * P
                    for c in (range(1, 4) if r == 0 else range(5)):         # 윗부분 둥글게
                        p.fillRect(x0 + c * P, y, P, P, pal[c])
                f.setPixelSize(12); p.setFont(f); p.setPen(QColor("#bdbdbd"))
                p.drawText(QRectF(x0 - 4, base - n * P - 18, 28, 16), Qt.AlignCenter, f"{v:.1f}m" if v < 10 else f"{v:.0f}m")
            f.setPixelSize(14); p.setFont(f); p.setPen(QColor("#8a8a8a")); p.drawText(QRectF(x0 - 4, base + 6, 28, 18), Qt.AlignCenter, str(d.day))

# ---------------- 마계 제단 ----------------
# ===== ALTAR-DATA-BEGIN (아래 구간은 altar_design/altar_tool.py 가 자동으로 바꿔 씁니다. 직접 고치려면 altar_design/README.txt 참고) =====
ALTAR_ROWS = [                                   # 제단 그림: 가로 56칸 고정, 세로는 자유. 1칸 = 화면 4px. . = 비어 있음, 나머지 글자는 ALTAR_PAL 의 색
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    "........................................................",
    ".............2............................2.............",
    "............22............................22............",
    "...........22..............................22...........",
    "...........22..............................22...........",
    "...........222............................222...........",
    "............222..........................222............",
    "............2222........................2222............",
    ".............222........................222.............",
    ".............222....2222222222222222....222.............",
    ".............222....2222222222222222....222.............",
    "............11111.....222222222222.....11111............",
    "............11111.......22222222.......11111............",
    "........................................................",
    ".........1111111111.22............22.1111111111.........",
    ".........1111111111.2222222222222222.1111111111.........",
    "....................2222222222222222....................",
    "............11111...2222222222222222...11111............",
    "............11111...2222222222222222...11111............",
    "............11111...2222222222222222...11111............",
    "............11111...2222222222222222...11111............",
    "............11111...2222222222222222...11111............",
    "............11111...2222222222222222...11111............",
    ".....................22..........22.....................",
    "..........111111111...22........22...111111111..........",
    "..........111111111....2222222222....111111111..........",
    ".......11111.......111111111111111111.......11111.......",
    ".......11111.......111111111111111111.......11111.......",
    "........................................................",
    "........................................................",
]
ALTAR_PAL = {"1": "#58585a", "2": "#a2a2a4"}
ALTAR_SLOTS = (20, 0, 35, 26)                    # 제물 칸 영역 (칸 단위, 끝 칸 포함): 왼쪽, 위, 오른쪽, 아래
ALTAR_BTN = (22, 35, 33, 40)                     # [소환] 버튼 영역 (칸 단위, 끝 칸 포함)
# ===== ALTAR-DATA-END =====

def altar_slots(n, x0, y0, x1, y1, smax=26, gx=10, gy=5):
    """제물 칸 n개의 (중심x, 중심y, 한 변) 목록. 영역 안에 들어가는 가장 큰 정사각형으로, 줄마다 가운데 정렬."""
    if n <= 0: return []
    for s in range(smax, 2, -1):
        gx_, gy_ = (gx, gy) if s >= 14 else (3, 2)                  # 아주 많이 바칠 때(칸이 작아질 때)만 간격도 좁힘
        sx_, sy_ = s + gx_, s + gy_; cmax, rmax = max(1, int((x1 - x0 + gx_) // sx_)), max(1, int((y1 - y0 + gy_) // sy_))
        if cmax * rmax >= n: break
    lim = min(cmax, max(1, math.ceil(1.6 * math.sqrt(n)))); lo = math.ceil(math.sqrt(n))
    cand = [c for c in range(lo, lim + 1) if n % c == 0]; cols = max(cand) if cand else lim
    if math.ceil(n / cols) > rmax: cols = cmax
    rows = math.ceil(n / cols); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; out = []
    for r in range(rows):
        cnt = min(cols, n - r * cols)
        for j in range(cnt): out.append((cx + (j - (cnt - 1) / 2) * sx_, cy + (r - (rows - 1) / 2) * sy_, s))
    return out

def ease_back(x): c1 = 1.70158; c3 = c1 + 1; return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2      # 살짝 튀어나왔다 자리 잡는 곡선

# 컬러 픽셀 20개를 명도순으로 늘어놓은 원형 배열: 어두운 것부터 [0,2,4,...,18,19,17,...,3,1] 번째로 놓아 이웃끼리 항상 비슷한 밝기 (돌리면 서서히 밝아졌다 서서히 어두워짐)
def _lum(h): return 0.299 * int(h[1:3], 16) + 0.587 * int(h[3:5], 16) + 0.114 * int(h[5:7], 16)
_BYLUM = sorted(range(20), key=lambda i: _lum(COLORS[i]))
RING = _BYLUM[0::2] + _BYLUM[1::2][::-1]               # RING[슬롯 번호] = 컬러 번호(0~19)
_GAL = {}
def galmuri(px=11):                                              # 마계제단의 한글/#색상번호용 도트 폰트 (assets/Galmuri11.ttf, 없으면 기본 폰트). 글자 크기 기본 11px
    if "fam" not in _GAL:
        fam = []
        try:
            fid = QFontDatabase.addApplicationFont(asset("Galmuri11.ttf")); fam = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        except Exception: pass
        if not fam: print("Galmuri11.ttf 를 찾지 못했어요:", asset("Galmuri11.ttf"))
        _GAL["fam"] = fam[0] if fam else None
    f = QFont(_GAL["fam"]) if _GAL["fam"] else QFont(); f.setPixelSize(px); f.setStyleStrategy(QFont.NoAntialias); return f
def wrap180(a): return (a + 180.0) % 360.0 - 180.0

class AltarPage(QWidget):
    """흑백 픽셀을 제물로 바쳐 컬러 픽셀을 소환하는 곳. 모든 것을 이 위젯 하나에 직접 그림 (픽셀은 전부 1:1 정사각형).
    레이아웃(위→아래): 제목 / 컬러 픽셀 호(제단 위, 반지름 RR, 중심 = [소환] 버튼 영역 중심) / 제단 그림 / 안내 글씨 / 흑백 8x2 (가로 224 = 제단 가로)"""
    NR = len(ALTAR_ROWS)                            # 제단 그림의 세로 칸 수 (그림 속에 제물 칸 영역도 포함)
    CS, AX, AY = 4, 14, 92                          # 도트 1칸 = 4px (가로 56칸 = 224px), 그림의 왼쪽 위. 위쪽 92px 은 제목 + 컬러 호 자리
    WA = 252                                        # 가로 = 224 + 좌우 여백 14
    GS, GY, KX = 26, 2, 14                          # 아래쪽 흑백 목록: 8칸 x 2줄, 한 변 26px, 왼쪽 14 (8칸의 가로 폭 = 224 = 제단 폭)
    HINT_Y = AY + NR * CS + 4                       # 안내 글씨 (제단 그림 바로 아래)
    SY = HINT_Y + 14 + 10                           # 흑백 목록 맨 위
    HA = SY + 2 * GS + GY + 22                      # 페이지 세로
    SL = (AX + ALTAR_SLOTS[0] * CS, AY + ALTAR_SLOTS[1] * CS, AX + (ALTAR_SLOTS[2] + 1) * CS, AY + (ALTAR_SLOTS[3] + 1) * CS)      # 제물 칸 영역 (x0, y0, x1, y1)
    BTN = (AX + ALTAR_BTN[0] * CS, AY + ALTAR_BTN[1] * CS, (ALTAR_BTN[2] - ALTAR_BTN[0] + 1) * CS, (ALTAR_BTN[3] - ALTAR_BTN[1] + 1) * CS)   # [소환] 버튼 (x, y, 폭, 높이)
    C = ((SL[0] + SL[2]) / 2, (SL[1] + SL[3]) / 2)  # 소환할 때 제물이 모이는 곳 = 태어난 픽셀이 떠 있는 곳
    RC = (BTN[0] + BTN[2] / 2, BTN[1] + BTN[3] / 2) # 컬러 호의 중심 = [소환] 버튼 영역(자홍색) 중심
    RS, RR, RSEL, RSTEP, AUTO_DPS = 30, 172, 1.5, 18.0, 4.0   # 컬러 한 변 30px / 호 반지름 172px / 12시 픽셀 확대 1.4배 / 이웃 간 각도 18도(=360/20) / 처음에 도는 속도(초당 4도)
    ARC = 100.0                                     # 12시 기준 좌우 이 각도(도)까지의 위쪽 호만 보임 (아래쪽 호는 그리지도 누르지도 않음)
    HEX_PX = 9                                      # ★ 컬러 픽셀 아래 #색상코드 글자 크기(px). 여기만 고치면 됨 (이전 11 → 거의 절반)
    SLOT_S = 22                                     # ★ 제물 빈 네모 한 변(px). 이전 26 → 약 1/6 줄임
    ANIM = 1.75                                     # 소환 연출 길이(초)
    SHAKE = ((0, 0), (0.15, -5), (0.3, 5), (0.45, -4), (0.6, 4), (0.8, -2), (1, 0))      # 성형창 deny 와 같은 흔들림
    def __init__(self, win):
        super().__init__(win); page(self); self.win = win; self.setGeometry(W, 0, self.WA, self.HA); self.setMouseTracking(True)
        self.tm = QTimer(self); self.tm.timeout.connect(self._tick); self.st = "idle"      # hide() 가 hideEvent 를 먼저 부르므로 이 둘은 hide() 보다 먼저 만들어야 함
        b = QPushButton("<", self); b.setObjectName("back"); b.setGeometry(6, 6, 32, 32); b.clicked.connect(win.back_altar)
        self.px = None; self.sel = None; self.offer = []; self.st = "idle"; self.t0 = 0.0; self.shake = {}; self.hov = None
        self.note = ("", 0.0); self.pl = [0] * NPIX; self._born = False; self.anim_offer = []; self.anim_ci = 0; self.fly_from = self.C; self.fly_t = 0.3
        self.off = 0.0; self.auto = True; self.tgt = None; self.drag = None; self.dim = 0.0; self.hs = {}; self.focus = None; self.lt = time.monotonic()      # 컬러 호: 회전각(도) / 처음 자동 회전 / 목표각 / 드래그 상태 / 소환 연출 때 어둡게(0~1)
        self.hide()
    # --- 열기/닫기 ---
    def open(self):
        self.sel = None; self.offer = []; self.st = "idle"; self.hov = None; self.note = ("", 0.0); self.pl = self.win.game.placed()
        self.off = random.uniform(0, 360); self.auto = True; self.tgt = None; self.drag = None; self.dim = 0.0; self.hs = {}; self.focus = None; self.lt = time.monotonic()      # 처음엔 아무것도 고르지 않고 랜덤 위치에서 천천히 돎
    def showEvent(self, e): self.lt = time.monotonic(); self.tm.start(16)
    def hideEvent(self, e):
        if not hasattr(self, "tm"): return
        self.tm.stop()
        if self.st != "idle": self._land()                    # 소환한 픽셀이 아직 떠 있으면(이미 지급됨) 바로 캐릭터에게 보냄
    # --- 계산 ---
    def need(self): return self.win.game.summon_cost(self.sel) if self.sel is not None else 0
    def avail(self, i): return self.win.game.s["owned"][i] - self.pl[i] - self.offer.count(i)      # 남은 흑백 픽셀 = 가진 것 - 그림에 쓰는 것 - 이미 제단에 올린 것
    def rest(self): return not self.auto and self.tgt is None and not (self.drag and self.drag["moved"])      # 컬러 호가 멈춰 있는가
    def slots(self): return altar_slots(self.need(), *self.SL, smax=self.SLOT_S)
    def tip_x(self): return int(self.WA * 0.66) - 4                # 말풍선 꼬리 끝 (캐릭터 쪽)
    def grect(self, i):                                         # 흑백 i번 칸의 왼쪽 위 (8칸 x 2줄)
        return (self.KX + round((i % 8) * (224 - self.GS) / 7), self.SY + (i // 8) * (self.GS + self.GY))
    def gray_at(self, x, y):
        for i in range(16):
            gx, gy = self.grect(i)
            if gx <= x < gx + self.GS and gy <= y < gy + self.GS: return i
        return None
    def ring_pos(self, i):                                      # 호의 i번째 슬롯: (x, y, 각도 -180~180, 시계방향, 12시=0)
        th = wrap180(self.off + i * self.RSTEP); r = math.radians(th)
        return self.RC[0] + self.RR * math.sin(r), self.RC[1] - self.RR * math.cos(r), th
    def top_item(self): return min(range(20), key=lambda i: abs(wrap180(self.off + i * self.RSTEP)))
    def ring_at(self, x, y):                                    # 누른 자리의 호 슬롯 번호 (없으면 None). 여러 개면 가까운 것
        best = None
        for i in range(20):
            px, py, th = self.ring_pos(i); d = max(abs(x - px), abs(y - py))
            if abs(th) <= self.ARC and d <= self.RS / 2 + 3 and (best is None or d < best[0]): best = (d, i)
        return best[1] if best else None
    def slot_at(self, x, y):
        for k, (sx, sy, s) in enumerate(self.slots()):
            if k < len(self.offer) and abs(x - sx) <= s / 2 + 2 and abs(y - sy) <= s / 2 + 2: return k
        return None
    def on_btn(self, x, y):
        bx, by, bw, bh = self.BTN; n = self.need()
        return bool(n) and len(self.offer) == n and self.st == "idle" and bx <= x < bx + bw and by <= y < by + bh
    def say(self, text): self.note = (text, time.monotonic() + 2.2)
    def deny(self, i):
        self.shake[i] = time.monotonic()
        try: self.win.sfx.play("deny")
        except Exception: pass
    # --- 동작 ---
    def select(self, i):                                        # i번 슬롯을 바로 선택 (효과·제물 칸이 지연 없이 뜸). 다른 색이면 올려 둔 제물은 초기화. 소리 없음
        self.focus = i; ci = RING[i]
        if self.sel != ci: self.sel = ci; self.offer = []
    def _settled(self): self.off %= 360.0; self.select(self.top_item())
    def turn_to(self, i): self.auto = False; self.tgt = self.off - wrap180(self.off + i * self.RSTEP)      # i번 슬롯이 12시에 오도록 가장 가까운 쪽으로 회전
    def add_offer(self, i):
        if self.sel is None: self.say("위쪽 컬러 픽셀 원을 돌려 골라 주세요"); return
        if self.avail(i) <= 0: self.deny(i); return
        n = self.need()
        if len(self.offer) >= n: return
        self.offer.append(i); self.win.sfx.play("beep")
        if len(self.offer) == n: self.win.sfx.play("ready")
    def summon(self):
        w = self.win; ci, offer = self.sel, list(self.offer)
        if self.st != "idle" or ci is None or len(offer) != self.need(): return
        if not w.game.summon(ci, offer):                        # 가진 픽셀이 달라졌을 때(드물게)
            self.offer = []; self.pl = w.game.placed(); self.say("흑백 픽셀이 모자라요"); return
        w.game.save(); w.busy = True; w.sfx.play("tap_up")        # 지급·저장은 연출과 무관하게 먼저 끝냄
        self.anim_offer, self.anim_ci = offer, ci; self.offer = []; self.st = "anim"; self.t0 = time.monotonic(); self._born = False
    def collect(self):                                          # 태어난 픽셀을 누름 → 멈추지 않고 일정한 속도로 캐릭터를 향해 감
        if self.st == "result":
            by = math.sin(time.monotonic() * 2.2) * 3; self.fly_from = (self.C[0], self.C[1] + by); tx, ty = self.tip_x(), self.HA + 6
            self.fly_t = max(0.18, math.hypot(tx - self.fly_from[0], ty - self.fly_from[1]) / 1000.0); self.st = "fly"; self.t0 = time.monotonic()
    def _land(self):                                            # 말풍선 꼬리 끝에서 캐릭터로 좌르륵 (게이지 보상 픽셀과 같은 연출)
        ci = self.anim_ci; self.st = "idle"; w = self.win; pet = w.pet
        try:
            src = pet.mapFromGlobal(w.mapToGlobal(QPoint(self.tip_x(), self.HA + TAIL)))
            dst = pet.view.mapTo(pet, pet.view.rect().center())
            pet.overlay.absorb_from([16 + ci], QPointF(max(10, min(pet.width() - 10, src.x())), max(4, src.y())), QPointF(dst)); pet.fit_mask()
        except Exception as ex: print("altar absorb:", ex); w.busy = False
    def _tick(self):
        now = time.monotonic(); e = now - self.t0; dt = min(0.05, max(0.0, now - self.lt)); self.lt = now
        if self.st == "anim":
            if not self._born and e >= 1.1: self._born = True; self.win.sfx.play("pop")
            if e >= self.ANIM: self.st = "result"; self.t0 = now
        elif self.st == "result" and e >= 8.0: self.collect()       # 안 눌러도 8초 뒤 자동으로 흘러감
        elif self.st == "fly" and e >= self.fly_t: self._land()
        if self.auto: self.off += self.AUTO_DPS * dt                 # 처음: 행성처럼 천천히 돎
        elif self.drag is None and self.tgt is not None:             # 클릭/놓은 뒤: 목표각으로 부드럽게 (놓은 직후 느려지며 멈춤)
            d = self.tgt - self.off
            if abs(d) < 0.08: self.off = self.tgt; self.tgt = None; self._settled()
            else: self.off += d * (1 - math.exp(-dt * 9))
        tgt = 1.0 if self.st in ("anim", "result") else 0.0           # 제물 바치는 연출 동안 뒤의 컬러 원을 어둡게, 캐릭터에게 갈 때 원상복구
        for i in range(20):                                          # 12시(선택) 픽셀은 바로 커지고, 아닌 것은 바로 작아짐
            h = self.hs.get(i, 1.0); w = self.RSEL if i == self.focus else 1.0
            if abs(h - w) < 0.01: h = w
            else: h += (w - h) * 0.4
            if h == 1.0: self.hs.pop(i, None)
            else: self.hs[i] = h
        self.dim += (tgt - self.dim) * 0.12
        if abs(self.dim - tgt) < 0.01: self.dim = tgt
        self.update()
    # --- 마우스 ---
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton: return
        x, y = e.position().x(), e.position().y()
        if self.st == "result":
            if (x - self.C[0]) ** 2 + (y - self.C[1]) ** 2 <= 26 ** 2: self.collect()
            return
        if self.st != "idle": return
        if self.on_btn(x, y): self.summon(); return
        i = self.gray_at(x, y)
        if i is not None: self.add_offer(i); return
        k = self.slot_at(x, y)
        if k is not None: self.offer.pop(k); self.win.sfx.play("beep"); return
        if y < self.AY + 70 or self.ring_at(x, y) is not None:       # 호 영역: 클릭(그 픽셀을 12시로) 또는 좌우 드래그
            self.drag = {"x0": x, "last": x, "moved": False, "i": self.ring_at(x, y)}
    def mouseMoveEvent(self, e):
        x, y = e.position().x(), e.position().y(); hov = None; hand = False
        if self.drag is not None:
            d = self.drag
            if not d["moved"] and abs(x - d["x0"]) >= 4: d["moved"] = True; self.auto = False; self.tgt = None
            if d["moved"]: self.off += math.degrees((x - d["last"]) / self.RR); d["last"] = x; self.select(self.top_item())      # 돌리는 동안 12시에 온 픽셀이 바로 선택됨
            self.setCursor(Qt.ClosedHandCursor); return
        if self.st == "idle":
            if self.on_btn(x, y): hov = "btn"; hand = True
            else: hand = self.ring_at(x, y) is not None or self.gray_at(x, y) is not None or self.slot_at(x, y) is not None
        elif self.st == "result": hand = (x - self.C[0]) ** 2 + (y - self.C[1]) ** 2 <= 26 ** 2
        self.hov = hov; self.setCursor(Qt.PointingHandCursor if hand else Qt.ArrowCursor)
    def mouseReleaseEvent(self, e):
        d, self.drag = self.drag, None
        if d is None: return
        if d["moved"]: self.turn_to(self.top_item())                 # 놓으면 가장 가까운 픽셀이 12시로 자리 잡음
        elif d["i"] is not None: self.select(d["i"]); self.turn_to(d["i"])                # 클릭: 그 픽셀이 12시로 돌아옴
    def leaveEvent(self, e): self.hov = None
    # --- 그리기 ---
    def _altar_pix(self):
        if self.px is None:
            cs = self.CS; pm = QPixmap(56 * cs, self.NR * cs); pm.fill(Qt.transparent); q = QPainter(pm); bt, sl = ALTAR_BTN, ALTAR_SLOTS
            inside = lambda c, r, z: z[0] <= c <= z[2] and z[1] <= r <= z[3]
            for r, row in enumerate(ALTAR_ROWS):
                for c, ch in enumerate(row):
                    if ch != "." and not inside(c, r, bt) and not inside(c, r, sl): q.fillRect(c * cs, r * cs, cs, cs, QColor(ALTAR_PAL[ch]))      # [소환] 버튼 자리(자홍색)와 제물 칸 자리(하늘색)는 배경색 그대로
            q.end(); self.px = pm
        return self.px
    def _sq(self, p, cx, cy, s, idx, border="#999"):            # 가운데 좌표 기준 정사각형 픽셀
        p.setPen(QPen(QColor(border), 1)); p.setBrush(gray(idx)); p.drawRect(QRectF(cx - s / 2, cy - s / 2, s, s))
    def _glow(self, p, cx, cy, s, idx, now):                   # 윤곽선을 빛나게 하는 게 아니라, 그 픽셀 때문에 주변 넓은 범위가 살짝 밝아지는 느낌 (가운데가 가장 밝고 멀수록 부드럽게 사라짐)
        c = gray(idx); lum = (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) / 255
        R = s * 2.4; a = (62 + 48 * lum) * (0.93 + 0.07 * math.sin(now * 1.6 + cx * 0.05))
        base = QColor(int(c.red() + (255 - c.red()) * 0.55), int(c.green() + (255 - c.green()) * 0.55), int(c.blue() + (255 - c.blue()) * 0.55))
        g = QRadialGradient(QPointF(cx, cy), R)
        for pos, k in ((0.0, 1.0), (0.25, 0.62), (0.55, 0.22), (0.8, 0.06), (1.0, 0.0)):
            col = QColor(base); col.setAlpha(int(a * k)); g.setColorAt(pos, col)
        p.setPen(Qt.NoPen); p.setBrush(QBrush(g)); p.drawEllipse(QPointF(cx, cy), R, R)
    def _shake_dx(self, i, now):
        t0 = self.shake.get(i)
        if t0 is None: return 0
        k = (now - t0) / 0.26
        if k >= 1: del self.shake[i]; return 0
        for (a, da), (b, db) in zip(self.SHAKE, self.SHAKE[1:]):
            if a <= k <= b: return da + (db - da) * (k - a) / (b - a)
        return 0
    def paintEvent(self, _):
        p = QPainter(self); now = time.monotonic(); g = self.win.game; cx0, cy0 = self.C
        p.fillRect(self.rect(), QColor("#1E1E1E")); f11 = QFont(self.font()); f11.setPixelSize(11); f12 = QFont(self.font()); f12.setPixelSize(12)
        p.setPen(QColor("#cfcfcf")); p.drawText(QRectF(0, 8, self.WA, 28), Qt.AlignCenter, "마계 제단")
        f13 = QFont(self.font()); f13.setPixelSize(13)
        for i in range(16):                                      # 아래: 내가 가진 흑백 픽셀 8칸 x 2줄 (남은 개수, 없으면 -)
            gx, gy = self.grect(i); r = QRectF(gx + self._shake_dx(i, now), gy, self.GS, self.GS)
            p.setPen(QPen(QColor("#555"), 1)); p.setBrush(gray(i)); p.drawRect(r)
            n = self.avail(i); p.setFont(f13); p.setPen(QColor(fg_for(i))); p.drawText(r, Qt.AlignCenter, str(min(n, 99)) if n > 0 else "-")
        p.drawPixmap(self.AX, self.AY, self._altar_pix())
        self._ring(p, now, f11, f12, g)
        n = self.need(); idle = self.st == "idle"
        if self.sel is not None and idle:              # 제물 칸: 빈칸은 회색 테두리, 채워진 칸은 두둥실 떠다님
            sl = self.slots(); bob = [(math.sin(now * 1.3 + k * 1.7) * 1.6, math.sin(now * 2.0 + k * 0.9) * 2.6) for k in range(len(sl))]      # 채워진 칸도 빈 칸도 두둥실
            for k, (sx, sy, s) in enumerate(sl):                  # 1) 빛: 채워진 제물 주변을 넓게 은은히 밝힘 (사각형보다 아래에 그려서 번짐만 보이게)
                if k < len(self.offer): self._glow(p, sx + bob[k][0], sy + bob[k][1], s, self.offer[k], now)
            for k, (sx, sy, s) in enumerate(sl):                  # 2) 사각형
                bx, by = bob[k]
                if k < len(self.offer): self._sq(p, sx + bx, sy + by, s, self.offer[k])
                else: p.setPen(QPen(QColor("#9a9a9a"), 1)); p.setBrush(Qt.NoBrush); p.drawRect(QRectF(sx + bx - s / 2, sy + by - s / 2, s, s))
        if idle and n and len(self.offer) == n:         # [소환] 도트 버튼 (제단 도트 1칸씩 모서리를 깎음)
            bx, by, bw, bh = self.BTN; p.setPen(QPen(QColor("#e6e6e6"), 2)); p.setBrush(QColor("#7a7a7c" if self.hov == "btn" else "#58585a")); p.drawRect(QRectF(bx + 1, by + 1, bw - 2, bh - 2))
            p.setFont(galmuri()); p.setPen(QColor("#ffffff")); p.drawText(QRectF(bx, by, bw, bh), Qt.AlignCenter, "소환")
        if self.st in ("anim", "result", "fly"): self._draw_summon(p, now)
        p.setFont(galmuri()); p.setPen(QColor("#8a8a8a"))          # 안내 글씨
        if self.note[1] > now: p.setPen(QColor("#e6e6e6")); msg = self.note[0]
        elif idle and self.sel is not None and len(self.offer) < n: msg = f"흑백 픽셀을 바치시오. ({len(self.offer)}/{n})"
        else: msg = ""
        p.drawText(QRectF(0, self.HINT_Y - 2, self.WA, 18), Qt.AlignCenter, msg)
    def _ring(self, p, now, f11, f12, g):                       # 컬러 픽셀 20개: 중심(RC) 둘레의 큰 원 위, 호를 따라 기울어짐. 12시 쪽 픽셀은 호버처럼 커지고 이름/#hex 표시 (페이지 밖은 잘림)
        p.setOpacity(1.0 - 0.72 * self.dim); items = []
        for i in range(20):
            x, y, th = self.ring_pos(i)
            if abs(th) <= self.ARC and -self.RS < x < self.WA + self.RS: items.append((abs(th), i, x, y, th))
        items.sort(reverse=True)                                 # 12시에 가까운 것이 맨 위에 그려짐
        for ad, i, x, y, th in items:
            ci = 16 + RING[i]; hs = self.hs.get(i, 1.0); k = (hs - 1.0) / (self.RSEL - 1.0); s = self.RS * hs      # k: 0(보통)~1(12시 선택). 커지는 만큼 기울기가 펴짐
            at12 = i == self.focus                               # 선택(호버) 상태: 확대 + 두둥실 + 이름 + #hex + 하얀 외곽선
            if at12: x += math.sin(now * 7 / 6) * 1.4 * k; y += math.cos(now * 6.3 / 6) * 1.4 * k
            p.save(); p.translate(x, y); p.rotate(th * (1 - k))
            p.setPen(QPen(QColor("#ffffff" if at12 else "#555"), 2 if at12 else 1)); p.setBrush(gray(ci)); p.drawRect(QRectF(-s / 2, -s / 2, s, s)); p.restore()
            if at12:
                made = g.s["color_made"][RING[i]] > 0; nm = LORE_COLOR[RING[i]][1] if made else "???"       # 아직 소환한 적 없는 색은 이름을 숨김
                p.setFont(galmuri()); p.setPen(QColor(fg_for(ci))); p.drawText(QRectF(x - s / 2 - 8, y - s / 2, s + 16, s), Qt.AlignCenter, "\n".join(nm.split(" ")))
                lh = self.HEX_PX + 5; p.fillRect(QRectF(x - 30, y + s / 2 + 1, 60, lh), QColor(30, 30, 30, 235)); p.setFont(galmuri(self.HEX_PX)); p.setPen(QColor("#e6e6e6")); p.drawText(QRectF(x - 40, y + s / 2 + 1, 80, lh), Qt.AlignCenter, COLORS[RING[i]])      # 픽셀 아래에 #hex
        p.setOpacity(1.0)
    def _draw_summon(self, p, now):
        e = now - self.t0; cx0, cy0 = self.C; ci = 16 + self.anim_ci
        if self.st == "anim":
            n = len(self.anim_offer); sl = altar_slots(n, *self.SL)
            if e < 0.9:                                          # 제물이 가운데로 소용돌이치며 모임
                q = ease_in(clamp(e / 0.9)); a = q * math.pi * 1.5; ca, sa = math.cos(a), math.sin(a)
                for k, (sx, sy, s) in enumerate(sl):
                    vx, vy = (sx - cx0) * (1 - q), (sy - cy0) * (1 - q); self._sq(p, cx0 + vx * ca - vy * sa, cy0 + vx * sa + vy * ca, s * (1 - 0.45 * q), self.anim_offer[k])
            if 0.9 <= e < 1.3:                                   # 번쩍 + 사방으로 튀는 작은 픽셀
                q = (e - 0.9) / 0.4; S = 8 + 64 * q; p.fillRect(QRectF(cx0 - S / 2, cy0 - S / 2, S, S), QColor(255, 255, 255, int(255 * (1 - q))))
                for j in range(10):
                    a = j * math.pi / 5; d = 8 + 46 * q; p.fillRect(QRectF(cx0 + math.cos(a) * d - 2, cy0 + math.sin(a) * d - 2, 4, 4), gray(ci))
            if e >= 1.1: self._sq(p, cx0, cy0, 36 * max(0.0, ease_back(clamp((e - 1.1) / 0.5))), ci)           # 컬러 픽셀 탄생
        elif self.st == "result":                                # 태어난 픽셀이 둥실 떠서 눌러주길 기다림
            by = math.sin(now * 2.2) * 3; self._sq(p, cx0, cy0 + by, 36, ci)
            p.setFont(QFont(self.font())); f = QFont(self.font()); f.setPixelSize(11); p.setFont(f); p.setPen(QColor("#8a8a8a")); p.drawText(QRectF(cx0 - 50, cy0 + 24, 100, 14), Qt.AlignCenter, "눌러서 받기")
        else:                                                    # 아래(말풍선 꼬리 쪽)로 떨어짐
            q = clamp(e / self.fly_t); tx, ty = self.tip_x(), self.HA + 6; fx, fy = self.fly_from
            self._sq(p, fx + (tx - fx) * q, fy + (ty - fy) * q, 36 - 10 * q, ci)

# ---------------- 메인 창 ----------------
class MainWindow(QWidget):
    def __init__(self, game, tracker, bus, updater, app):
        super().__init__(None, top_flags()); self.pet = None; self.from_menu = False; self.tail_x = W // 2; self.game, self.tracker, self.bus, self.updater, self.app = game, tracker, bus, updater, app
        self.busy = self.sliding = self.menu_open = False; self._manual = False; self._notified = set(); self._gift_note = False; self.mt = 0.0; self.sfx = Sfx(); self._pick_checked = False; self._was_ready = game.s["gift_ready"]; self.graph_open = False
        self.setAttribute(Qt.WA_TranslucentBackground); self.setWindowTitle("그림몬"); self.setFixedSize(W, H + TAIL); self.setWindowIcon(egg_icon())
        h = self.home = QWidget(self); page(h); h.setGeometry(0, 0, W, H); self.cur = h; h.hide()
        self.dist = ClickLabel(h); self.dist.setAlignment(Qt.AlignHCenter | Qt.AlignTop); self.dist.setStyleSheet("font-size:38px;padding-top:5px;"); self.dist.setCursor(Qt.PointingHandCursor); self.dist.clicked.connect(self.toggle_graph)
        self.view = CharView(game, h); self.view.clicked.connect(self.toggle_menu)
        self.today = ClickLabel(h); self.today.setAlignment(Qt.AlignCenter); self.today.setStyleSheet("color:#8a8a8a;font-size:14px;"); self.today.setCursor(Qt.PointingHandCursor); self.today.clicked.connect(self.toggle_graph)
        self.name = QLabel(h); self.name.setAlignment(Qt.AlignCenter); self.name.setStyleSheet("font-size:19px;")
        self.gauge = PixelGauge(game, h)
        self.mbox = QWidget(h); self.mbtn = {}
        for key, text, fn in (("edit", "그림몬 성형", self.edit), ("altar", "마계 제단", self.open_altar), ("inv", "수집 픽셀", self.open_inv),
                              ("lb", "던전 랭크", self.open_lb), ("set", "설정", self.open_settings)):
            b = QPushButton(text, self.mbox); b.setObjectName("mi"); b.clicked.connect(fn); self.mbtn[key] = b
        self.badge = QLabel(self.mbox); self.badge.setAlignment(Qt.AlignCenter); self.badge.setFixedSize(22, 18)
        self.badge.setStyleSheet("background:#eeeeee;color:#1E1E1E;"); self.badge.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.fx = {}
        for w in (self.dist, self.today, self.name, self.gauge, self.mbox):
            e = QGraphicsOpacityEffect(w); w.setGraphicsEffect(e); self.fx[w] = e
        self.mt_anim = QVariantAnimation(self); self.mt_anim.setDuration(240); self.mt_anim.setEasingCurve(QEasingCurve.OutCubic)
        self.mt_anim.valueChanged.connect(self.layout_home); self.layout_home(0.0)
        self.inv, self.setp, self.lb = InventoryPage(self), SettingsPage(self), LeaderboardPage(self)
        self.graph = GraphPage(self); self.altar = AltarPage(self)
        for p in (self.inv, self.setp, self.lb): p.setGeometry(W, 0, W, H); p.hide()
        app.applicationStateChanged.connect(self._app_state)
        self.picker = ShapePicker(self); self.picker.picked.connect(self.on_shape); self.hatch_anim = HatchAnim(self); self.hatch_anim.done.connect(self.after_hatch)
        self.tray = QSystemTrayIcon(egg_icon(), self); tm = _menu(self)
        self.tray.setContextMenu(tm); self.tray.activated.connect(lambda r: self.show_main() if r == QSystemTrayIcon.Trigger else None); self.tray.show()
        self.poll = QTimer(self); self.poll.timeout.connect(self.refresh); self.poll.start(250)
        self.tick = QTimer(self); self.tick.timeout.connect(self._repaint)
        self.saver = QTimer(self); self.saver.timeout.connect(game.save); self.saver.start(config.SAVE_INTERVAL_MS)
        self._pd = None; self.updater.done.connect(self.on_update); self.updater.progress.connect(self._upd_prog); self.updater.applied.connect(self._upd_applied); QTimer.singleShot(5000, self.updater.check)
        self.upt = QTimer(self); self.upt.timeout.connect(self.updater.check); self.upt.start(config.UPDATE_CHECK_HOURS * 3600 * 1000)
        self.apply_flags()
    def showEvent(self, e): self.tick.start(50); float_all_spaces(self)
    def hideEvent(self, e): self.tick.stop()
    def _repaint(self):
        if self.cur is self.home: self.view.update(); self.gauge.update()
    def apply_flags(self): pass                          # 캐릭터 창은 항상 위
    def show_main(self):
        if self.pet: self.pet.show(); self.pet.raise_()
    # --- 말풍선 패널 (캐릭터 위에 뜸) ---
    def place(self):
        p = self.pet
        if not p: return
        cx = p.x() + p.width() // 2; ty = p.y() + p.anchor
        g = (QGuiApplication.screenAt(QPoint(cx, p.y() + 40)) or QGuiApplication.primaryScreen()).availableGeometry()
        x = max(g.left(), min(cx - self.width() // 2, g.right() - self.width() + 1)); y = max(g.top(), ty - self.height())
        self.tail_x = cx - x; self.move(x, y)
    def pop(self, h=H, w=W):
        self.setFixedSize(w, h + TAIL); self.place(); self.show(); self.raise_(); self.update()
    def open_page(self, pg, h=H, snd=True, w=W):
        if self.pet: self.pet.close_popups()
        for q in (self.inv, self.setp, self.lb, self.graph, self.altar): q.hide()
        pg.setGeometry(0, 0, w, h); pg.show(); pg.raise_(); self.cur = pg
        if snd: self.sfx.play("tap_up")
        self.pop(h, w)
    def close_panel(self, snd=True):
        if snd and self.isVisible(): self.sfx.play("tap_down")
        self.hide(); self.cur = self.home
    def _app_state(self, st):
        if st == Qt.ApplicationActive: return
        if self.isVisible() and not self.busy and self.game.s["setup_done"]: self.close_panel(False)
        if self.pet: self.pet.close_popups()
    def paintEvent(self, _):
        p = QPainter(self); h = self.height() - TAIL
        p.setPen(Qt.NoPen); p.setBrush(QColor("#1E1E1E")); p.drawPolygon(QPolygon([QPoint(x, y) for x, y in tail_pts(self.width(), h)]))
    # --- 홈 레이아웃 (t: 0=홈, 1=메뉴) ---
    def layout_home(self, t):
        t = float(t); self.mt = t; L = lambda a, b: int(a + (b - a) * t)
        self.dist.setGeometry(0, L(0, -70), W, 68); self.today.setGeometry(0, L(42, -60), W, 20); self.view.setGeometry(0, L(68, 6), W, L(162, 150))
        self.gauge.setGeometry(10, L(246, -60), 200, 38); self.name.setGeometry(0, L(280, -60), W, 28)
        self.mbox.setGeometry(0, 164, W, 150)
        for w in (self.dist, self.today, self.name, self.gauge): self.fx[w].setOpacity(1 - t)
        self.fx[self.mbox].setOpacity(t); self.mbox.setVisible(t > 0.02)
    def toggle_menu(self):
        if self.sliding or self.busy: return
        self.menu_open = not self.menu_open; self.refresh(); self.sfx.play("tap_up" if self.menu_open else "tap_down")
        self.mt_anim.stop(); self.mt_anim.setStartValue(self.mt); self.mt_anim.setEndValue(1.0 if self.menu_open else 0.0); self.mt_anim.start()
    def refresh(self):
        s = self.game.s; hat = s["hatched"]
        if self.graph.isVisible(): self.graph.update()
        self.dist.setText(fmt_distance(s["total_cm"], hat)); self.name.setText((s["name"] or "그림몬") if hat else "알")
        self.today.setText(f"오늘 {self.game.today_cm() / 100:.2f}m" if hat else "")
        self.gauge.setVisible(hat); self.gauge.setCursor(Qt.PointingHandCursor if s["gift_ready"] else Qt.ArrowCursor)
        y = 0
        for k in ("edit", "inv", "altar", "lb", "set"):
            b = self.mbtn[k]; show = hat or k == "set"; b.setVisible(show)
            if show: b.setGeometry(0, y, W, 28); y += 30
        n = s["unseen"]; self.badge.setVisible(hat and n > 0); self.badge.setText("9+" if n > 9 else str(n)); self.badge.move((W + self.mbtn["edit"].fontMetrics().horizontalAdvance("그림몬 성형")) // 2 + 8, 5)
        if s["gift_ready"] and not self._was_ready: self.sfx.play("ready")
        self._was_ready = s["gift_ready"]
        if s["gift_ready"] and not (self.pet and self.pet.isVisible()) and not self._gift_note: self._gift_note = True; self.tray.showMessage("그림몬", "선물이 도착했어요!")
        if not s["gift_ready"]: self._gift_note = False
        if not hat and s["total_cm"] >= config.HATCH_CM and not self.busy: self.hatch()
        if hat and not s["shape_done"] and not self._pick_checked and not self.busy:
            self._pick_checked = True
            if all(v < 0 for v in s["grid"]): self.busy = True; self.picker.start()
    # --- 페이지 열기/닫기 ---
    def _back(self):                                     # '<' : 패널을 닫고 메뉴 말풍선으로 복귀
        self.close_panel()
        if self.from_menu and self.pet: self.pet.reopen_menu()
        self.from_menu = False
    def open_inv(self): self.from_menu = True; self.inv.refresh(); self.inv.close_color(); self.open_page(self.inv)
    def back_inv(self): self._back()
    def open_altar(self): self.from_menu = True; self.altar.open(); self.open_page(self.altar, self.altar.HA, True, self.altar.WA)
    def back_altar(self): self._back()                    # 소환한 픽셀이 떠 있으면 창이 닫힐 때 자동으로 캐릭터에게 흘러감 (AltarPage.hideEvent)
    def open_lb(self): self.from_menu = True; self.lb.open(); self.open_page(self.lb, H, True, LW)
    def back_lb(self): self._back()
    def open_settings(self): self.from_menu = True; self.setp.load(); self.open_page(self.setp, self.setp.want_h())
    def back_settings(self): self._back()
    def open_graph(self): self.from_menu = False; self.open_page(self.graph, GH)
    def toggle_graph(self): self.open_graph()
    def close_graph(self): self.close_panel()
    def start_setup(self):                               # 최초 실행: 기기 선택(설정 화면)부터. 알 창이 다 뜬 뒤에 맨 앞으로
        self.from_menu = False; self.setp.load()
        def go(): self.open_page(self.setp, self.setp.want_h(), False); self.raise_(); self.activateWindow()
        QTimer.singleShot(400, go)
    # --- 동작 ---
    def hatch(self):
        self.busy = True; self.show_main(); self.pop(H); colors = self.game.hatch(); self.game.save()
        try: self.hatch_anim.start(colors)                   # 이 창 안에서 바로 재생. 연출 오류가 나도 지급은 이미 끝남
        except Exception as e: print("hatch anim:", e); self.after_hatch()
    def after_hatch(self):                                    # 연출 끝 → 이름 짓기 → 모양 고르기 → 성형
        self.ask_name(""); self.picker.start()
    def ask_name(self, initial=""):
        d = QInputDialog(self); d.setWindowFlag(Qt.WindowStaysOnTopHint, True); d.setWindowTitle("그림몬"); d.setLabelText("이름을 입력해주세요"); d.setTextValue(initial)
        d.setOkButtonText("확인"); d.setCancelButtonText("취소")
        if d.exec():
            n = d.textValue().strip()[:12]
            if n: self.game.s["name"] = n; self.game.dirty = True; self.game.save(); self.refresh()
    def on_shape(self, name):
        self.game.apply_shape(name); self.game.save(); self.busy = False; self.hide(); self.edit()
    def after_reset(self):
        self.menu_open = False; self.layout_home(0.0); self.refresh(); self.back_settings()
    def edit(self):
        self.game.s["unseen"] = 0; self.game.dirty = True; self.refresh(); EditorDialog(self.game, self).exec()
    def closeEvent(self, e): e.ignore(); self.close_panel(False)       # 말풍선 패널은 닫아도 앱은 유지
    def request_quit(self):                              # 설정의 [종료]: 옵션이 켜져 있으면 트레이로, 꺼져 있으면 완전 종료
        if not self.game.s["close_to_tray"]: self.quit_app(); return
        self.close_panel(False)
        if self.pet: self.pet.close_popups(); self.pet.hide()
        self.tray.showMessage("그림몬", "트레이에 남아 있어요. 거리 측정은 계속됩니다.\n다시 보려면 트레이 아이콘 → 열기, 완전히 끄려면 → 종료")      # 매번 알림
    def quit_app(self):                                  # 확실한 종료: 저장 → 트레이 숨김 → 서버에 종료 알림(2.5초 한도) → 프로세스 종료
        try: self.game.save(); self.tray.hide()
        except Exception: pass
        try:
            if self.pet: th = threading.Thread(target=self.pet.bye, daemon=True); th.start(); th.join(2.5)
        except Exception: pass
        try: self.lock.unlock()
        except Exception: pass
        os._exit(0)
    def check_update_manual(self): self._manual = True; self.updater.check()
    def start_install(self, r):                          # 자동 업데이트: 내려받기 → 검증 → 종료 후 교체 → 자동 재실행
        self._rel = r
        pd = self._pd = QProgressDialog("새 버전을 받는 중이에요...", None, 0, 100, self); pd.setWindowTitle("업데이트"); pd.setCancelButton(None); pd.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        pd.setMinimumDuration(0); pd.setAutoClose(False); pd.setAutoReset(False); pd.setValue(0); pd.show(); self.updater.install(r)
    def _upd_prog(self, v):
        if self._pd: self._pd.setValue(v)
    def _upd_applied(self, res):
        if self._pd: self._pd.close(); self._pd = None
        if res["ok"]: self.quit_app()                    # 종료되면 도우미가 새 버전으로 교체하고 다시 켬
        elif msgbox(self, QMessageBox.Question, "업데이트 실패", f"{res['err']}\n\n릴리즈 페이지를 열까요?", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes: webbrowser.open(self._rel["url"])
    def on_update(self, r):
        manual, self._manual = self._manual, False
        if not r["ok"]:
            if manual: msgbox(self, QMessageBox.Warning, "업데이트 확인", f"확인하지 못했어요.\n{r['err']}")
            return
        if r["newer"]:
            if r["tag"] in self._notified and not manual: return
            self._notified.add(r["tag"]); self.show_main()
            b = QMessageBox(self); b.setWindowFlag(Qt.WindowStaysOnTopHint, True); b.setWindowTitle("새 버전이 나왔어요!"); b.setText(f"{r['tag']} 출시! (현재 {config.VERSION})\n\n{r['notes']}")
            go = b.addButton("지금 업데이트" if r.get("auto") else "다운로드 열기", QMessageBox.AcceptRole); b.addButton("나중에", QMessageBox.RejectRole); b.exec()
            if b.clickedButton() is go:
                if r.get("auto"): self.start_install(r)
                else: webbrowser.open(r["url"])
        elif manual: msgbox(self, QMessageBox.Information, "업데이트 확인", "최신 버전이에요")

def _menu(win):
    from PySide6.QtWidgets import QMenu
    m = QMenu(); m.setStyleSheet("QMenu { background:#1E1E1E; color:#e6e6e6; border:1px solid #555; padding:2px; } QMenu::item { padding:6px 22px; background:transparent; } QMenu::item:selected { background:#3a3a3a; color:#ffffff; } QMenu::separator { height:1px; background:#444; margin:3px 6px; }"); m.addAction("열기", win.show_main); m.addAction("메뉴 열기", lambda: win.pet and (win.pet.show(), win.pet.toggle_menu())); m.addAction("숨기기", lambda: win.pet and win.pet.hide()); m.addAction("종료", win.quit_app); return m
