import datetime, math, os, sys, random, threading, time, webbrowser
from PySide6.QtCore import (Qt, QTimer, QRectF, QPointF, Signal, QObject, QPropertyAnimation,
                            QParallelAnimationGroup, QEasingCurve, QVariantAnimation, QPoint, QRect)
from PySide6.QtGui import QPainter, QColor, QPen, QImage, QPixmap, QIcon, QFontDatabase, QFont, QShortcut, QKeySequence, QGuiApplication, QPolygon, QPainterPath, QRegion, QCursor
from PySide6.QtWidgets import (QWidget, QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
                               QMessageBox, QComboBox, QCheckBox, QLineEdit, QSystemTrayIcon, QScrollArea,
                               QGraphicsOpacityEffect, QInputDialog, QListWidget, QSizePolicy)
from PySide6.QtWidgets import QProgressDialog
from . import config, board, fg
from .game import PALETTE, SIZE, EMPTY, fmt_distance
from .devices import DEVICE_DB, SCREEN, OTHER
from .lore import LORE
from .sfx import Sfx
from .sprites import EGG_IDLE, SPRITE_GRAYS, SHAPES, BASE_COLOR, sprite_image

W, H = 220, 320
MOD = "Cmd" if sys.platform == "darwin" else "Ctrl"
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
QPushButton#mi { text-align:center; padding:6px 14px; border:none; background:transparent; }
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

def gray(i): v = PALETTE[i]; return QColor(v, v, v)
def fg_for(i): return "#000" if PALETTE[i] >= 128 else "#fff"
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
        super().__init__(parent); self.game = game; self._g = None; self._img = None; self._egg = sprite_image(EGG_IDLE); self.wig = self.cform = -10.0; self._ol = self._cg = self._cimg = self._col = None; self._hit = None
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
        super().__init__(parent); self.hide(); self.colors = []
        self.timer = QTimer(self); self.timer.timeout.connect(self.tick)
    def start(self, colors, src, dst):          # 게이지 위 한 줄로 좌르륵
        pw, ph = self.parent().width(), self.parent().height(); self.setGeometry(0, 0, pw, ph); self.colors = colors; self.src = QPointF(src); self.dst = QPointF(dst)
        n = len(colors); y = self.src.y() - 30
        self.tg = [QPointF(pw / 2 + (j - (n - 1) / 2) * self.GAP, y) for j in range(n)]
        self.t, self.phase = 0.0, 0; self.raise_(); self.show(); self.timer.start(16)
    def tick(self):
        self.t += 0.016; n = len(self.colors)
        if self.phase == 0 and self.t >= 0.05 * n + 0.3: self.phase, self.t = 1, 0.0
        if self.phase == 2 and self.t > 0.05 * n + 0.4: self.timer.stop(); self.hide(); self.done.emit(); return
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
            else: k = ease_in(clamp((self.t - 0.05 * i) / 0.4)); pos = tg + (self.dst - tg) * k; size = self.TOK * (1 - k)
            if size < 1: continue
            r = QRectF(pos.x() - size / 2, pos.y() - size / 2, size, size)
            p.setPen(QPen(QColor("#999"), 1)); p.setBrush(gray(c)); p.drawRect(r)
            if size >= 22: p.setPen(QColor(fg_for(c))); p.drawText(r, Qt.AlignCenter, str(c + 1))   # 몇 번 색인지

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
        for i, v in enumerate(ed.grid):
            if v >= 0: p.fillRect((i % SIZE) * c, (i // SIZE) * c, c, c, gray(v))
        p.setPen(QPen(QColor(255, 255, 255, 20)))                                          # 그리드
        for k in range(SIZE + 1): p.drawLine(k * c, 0, k * c, SIZE * c); p.drawLine(0, k * c, SIZE * c, k * c)
        f = p.font(); f.setPixelSize(14); p.setFont(f); p.setPen(QColor(255, 255, 255, 60))      # 정품 인증 안내문처럼 은은하게
        p.drawText(QRectF(10, 8, 320, 120), Qt.AlignLeft | Qt.AlignTop, f"{MOD}+Z  실행취소\n{MOD}+Y  다시실행\n{MOD}+Backspace  전체 비우기\n{MOD}+L  백라이팅\n{MOD}+C  전체 복사\n{MOD}+V  전체 붙여넣기")
        if self.note: p.setPen(QColor(255, 255, 255, 210)); p.drawText(QRectF(10, SIZE * c - 30, 320, 22), Qt.AlignLeft | Qt.AlignBottom, self.note)
    def _apply(self, e, erase):
        x, y = int(e.position().x()) // self.CELL, int(e.position().y()) // self.CELL
        if 0 <= x < SIZE and 0 <= y < SIZE and self.ed.set_cell(y * SIZE + x, erase): self.update()
    def mousePressEvent(self, e): self.ed.begin(); self._apply(e, e.button() == Qt.RightButton)
    def mouseMoveEvent(self, e):
        if e.buttons(): self._apply(e, bool(e.buttons() & Qt.RightButton))
    def mouseReleaseEvent(self, e): self.ed.end()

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

class TabButton(QPushButton):                         # 성형창 상단 탭 (클릭 탭 안에는 ON/OFF 스위치)
    def __init__(self, text, switch=False):
        super().__init__(text); self.sw = ToggleSwitch(self) if switch else None
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.sw: self.sw.move(self.width() - self.sw.width() - 8, (self.height() - self.sw.height()) // 2)

class PresetButton(QPushButton):                      # 성형창 프리셋 칸: 선택된 칸은 채워지고 나머지는 빈 둥근 네모 (모서리 곡률은 ON/OFF 스위치와 같은 계열)
    def __init__(self, i):
        super().__init__(); self.sel = False; self.setFixedSize(30, 30); self.setCursor(Qt.PointingHandCursor); self.setToolTip(f"프리셋 {i + 1}")
    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); r = QRectF(1.5, 1.5, self.width() - 3, self.height() - 3)
        if self.sel: p.setPen(QPen(QColor("#000000"), 1)); p.setBrush(QColor("#e6e6e6"))
        else: p.setPen(QPen(QColor("#8a8a8a"), 2)); p.setBrush(QColor("#2c2c2c") if self.underMouse() else Qt.NoBrush)
        p.drawRoundedRect(r, 6, 6)

class EditorDialog(QDialog):
    CLIP = None                                           # 전체 복사한 그림 (성형창을 닫았다 열어도 유지)
    def __init__(self, game, parent=None):
        super().__init__(parent); self.game = game; self.sfx = getattr(parent, "sfx", None); self.setWindowTitle("그림몬 성형")
        s = game.s; self.P = game.preset_list(); self.pi = s.get("preset", 0) % 3                              # 프리셋 3칸 (각각 기본/클릭 상태)
        self.g = self.P[self.pi]; self.tab = "base"; self.grid = self.g["base"]; self.owned = s["owned"]; self.used = [0] * 16; self._recount()
        self.color, self.erase, self._snap, self.back = 15, False, None, True; self._dt, self._anim = 0.0, {}
        self._init = [{"base": list(p["base"]), "click": list(p["click"]), "on": bool(p["on"])} for p in self.P]; self._pi0 = self.pi          # 취소 확인용 (처음 상태)
        self.S = [{"base": ([], []), "click": ([], [])} for _ in range(3)]; self.stacks = self.S[self.pi]; self.undo, self.redo = self.stacks["base"]
        self._nt = QTimer(self); self._nt.setSingleShot(True); self._nt.timeout.connect(lambda: self._set_note(""))
        root = QVBoxLayout(self); root.setSpacing(8)
        body = QHBoxLayout(); body.setSpacing(8); left = QVBoxLayout(); left.setSpacing(8)                  # 왼쪽: 프리셋 / 탭 / 그리드,  오른쪽: 팔레트 (팔레트가 전체를 아우름)
        pr = QHBoxLayout(); pr.setSpacing(10); pr.addStretch(); self.pbtns = []
        for i in range(3):
            pb = PresetButton(i); pb.clicked.connect(lambda _=False, i=i: self.switch_preset(i)); pr.addWidget(pb); self.pbtns.append(pb)
        pr.addStretch(); left.addLayout(pr)
        tr = QHBoxLayout(); tr.setSpacing(8); self.tabs = {}                              # 탭: 기본 상태 / 클릭 상태
        for key, text in (("base", "기본 상태"), ("click", "클릭 상태")):
            b = TabButton(text, key == "click"); b.setFixedHeight(30); b.clicked.connect(lambda _=False, k=key: self.switch(k)); tr.addWidget(b, 1); self.tabs[key] = b
        self.sw = self.tabs["click"].sw; self.sw.on = bool(self.g["on"]); self.sw.toggled.connect(lambda v: self.g.__setitem__("on", v)); left.addLayout(tr)
        self.canvas = GridCanvas(self); left.addWidget(self.canvas); body.addLayout(left)
        pal = QVBoxLayout(); pal.setSpacing(0); self.btns = []                # 오른쪽 세로 팔레트: 네모 17개 (마지막 = 지우개), 전체 높이에 맞춰 늘어남
        for i in range(17):
            b = QPushButton("X" if i == 16 else ""); b.setFixedWidth(36); b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
            b.clicked.connect(self.pick_erase if i == 16 else (lambda _=False, i=i: self.pick(i))); pal.addWidget(b); self.btns.append(b)
        body.addLayout(pal); root.addLayout(body)
        bot = QHBoxLayout(); bot.setSpacing(8)                                # [취소][저장] 2분할
        no = QPushButton("취소"); no.setFixedHeight(30); no.clicked.connect(self.reject)
        ok = QPushButton("저장"); ok.setFixedHeight(30); ok.clicked.connect(self.save); ok.setStyleSheet("background:#e6e6e6;color:#1E1E1E;border:none;")
        bot.addWidget(no, 1); bot.addWidget(ok, 1); root.addLayout(bot)
        for keys, fn in (("Ctrl+Z", self.do_undo), ("Ctrl+Y", self.do_redo), ("Ctrl+Backspace", self.clear),
                         ("Ctrl+L", self.toggle_back), ("Ctrl+C", self.copy), ("Ctrl+V", self.paste)):   # 맥에서는 Cmd 로 동작
            QShortcut(QKeySequence(keys), self).activated.connect(fn)
        self.refresh()
    def _recount(self):                                   # 픽셀 사용량은 기본형 + 클릭형 합계
        self.used = [0] * 16                              # 픽셀 사용량은 모든 프리셋의 기본/클릭 상태 합계
        for P in self.P:
            for k in ("base", "click"):
                for v in P[k]:
                    if v >= 0: self.used[v] += 1
    def refresh(self):
        for i, pb in enumerate(self.pbtns): pb.sel = (i == self.pi); pb.update()
        for k, b in self.tabs.items(): b.setStyleSheet("background:#e6e6e6;color:#1E1E1E;border:none;" if k == self.tab else "")
        for i, b in enumerate(self.btns[:16]):
            sel = (i == self.color and not self.erase); left = self.owned[i] - self.used[i]; b.setText(str(left) if left > 0 else "-")      # 0 은 8 과 헷갈려서 - 로 표시
            b.setStyleSheet(f"background:{gray(i).name()};color:{fg_for(i)};border:{3 if sel else 1}px solid {'#e33' if sel else '#444'};font-size:18px;padding:0;")
        self.btns[16].setStyleSheet(f"background:#2a2a2a;color:#ccc;border:{3 if self.erase else 1}px solid {'#e33' if self.erase else '#444'};padding:0;")
    def switch(self, tab):
        if tab == self.tab: return
        self.stacks[self.tab] = (self.undo, self.redo); self.g[self.tab] = self.grid
        self.tab = tab; self.grid = self.g[tab]; self.undo, self.redo = self.stacks[tab]; self._snap = None
        self.canvas.update(); self.refresh()
    def reject(self):                                     # 취소 / Esc: 수정한 게 있으면 한 번만 확인
        self.g[self.tab] = self.grid; self.g["on"] = self.sw.on
        if self.P != self._init or self.pi != self._pi0:
            b = QMessageBox(self); b.setWindowTitle("취소"); b.setText("수정한 내용이 저장되지 않아요.\n닫을까요?")
            yes = b.addButton("닫기", QMessageBox.AcceptRole); b.addButton("계속 편집", QMessageBox.RejectRole); b.exec()
            if b.clickedButton() is not yes: return
        super().reject()
    def switch_preset(self, i):
        if i == self.pi: return
        self.stacks[self.tab] = (self.undo, self.redo); self.g[self.tab] = self.grid; self.g["on"] = self.sw.on
        self.pi = i; self.g = self.P[i]; self.stacks = self.S[i]; self.tab = "base"; self.grid = self.g["base"]; self.undo, self.redo = self.stacks["base"]; self._snap = None
        self.sw.on = bool(self.g["on"]); self.sw.update(); self.refresh(); self._set_note(f"프리셋 {i + 1}", True)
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
        free = [self.owned[i] - self.used[i] for i in range(16)]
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
        self._dt = t; b = self.btns[i]; old = self._anim.get(i)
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
        self.g[self.tab] = self.grid; self.g["on"] = self.sw.on; self.game.set_presets(self.P, self.pi); self.game.save(); self.accept()      # 선택해 둔 프리셋이 지금 그림몬이 됨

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
        for i in range(16):
            l = HoverCell(self, i); l.setGeometry(8 + (i % 4) * 52, 50 + (i // 4) * 52, 46, 46); l.clicked.connect(self.open_color); self.cells.append(l)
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
            l.a = f"{owned[i] - placed[i]}/{owned[i]}"; l.b = f"{PALETTE[i]:02X}" * 3; l.setText(l.a)   # 남은 / 수집
            l.setStyleSheet(f"background:{gray(i).name()};color:{fg_for(i)};border:1px solid #555;font-size:12px;")
    def open_color(self, i):
        self.win.sfx.play("tap_up"); n, name, race, text = LORE[i]
        self.title.setText(f"제{n}대 마왕\n'{name}'"); self.sub.setText(f"#{PALETTE[i]:02X}" + f"{PALETTE[i]:02X}" * 2 + f" · {race}"); self.story.setText(text)
        self.sw.setStyleSheet(f"background:{gray(i).name()};border:1px solid #666;")
        for w in (self.title, self.sub, self.sa): w.hide()
        self.det.show(); self.det.raise_(); c = self.cells[i].geometry(); self.sw.setGeometry(c); self.sw.show()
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
        for c in (self.bob, self.tray, self.top): c.toggled.connect(lambda _=False: self.apply())          # 바꾸는 즉시 저장
        row = QHBoxLayout(); u = QPushButton("업데이트 확인"); u.clicked.connect(win.check_update_manual)
        q = QPushButton("종료"); q.clicked.connect(win.request_quit); row.addWidget(u); row.addWidget(q); lay.addLayout(row)
        if getattr(config, "DEBUG", True):                                   # 배포 전 config.py 에 DEBUG = False
            d = QPushButton("[디버그] 알부터 다시"); d.clicked.connect(self.reset_all); lay.addWidget(d)
        lay.addStretch()
        v = QLabel(f"그림몬 v{config.VERSION}"); v.setAlignment(Qt.AlignCenter); v.setStyleSheet("color:#777;"); lay.addWidget(v)
        f = QFont(self.font()); f.setPixelSize(18); self.setFont(f)                 # 설정창 글자 키움
        self._lock = False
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
        self.top.setChecked(self.g.s["always_on_top"]); self.tray.setChecked(self.g.s["close_to_tray"])
        self._lock = False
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
    def show_row(self, rank, d): self.win.sfx.play("tap_up"); self.setGeometry(0, 0, self.parent().width(), self.parent().height()); self.d, self.rank = d, rank; self._img = grid_image(board.dec(d["grid"])); self.show(); self.raise_(); self.tm.start(50)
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
            th.setPixmap(QPixmap.fromImage(grid_image(board.dec(d["grid"]))))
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
        for key, text, fn in (("edit", "그림몬 성형", self.edit), ("inv", "수집 픽셀", self.open_inv),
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
        self.graph = GraphPage(self)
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
        for q in (self.inv, self.setp, self.lb, self.graph): q.hide()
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
        for k in ("edit", "inv", "lb", "set"):
            b = self.mbtn[k]; show = hat or k == "set"; b.setVisible(show)
            if show: b.setGeometry(0, y, W, 34); y += 36
        n = s["unseen"]; self.badge.setVisible(hat and n > 0); self.badge.setText("9+" if n > 9 else str(n)); self.badge.move((W + self.mbtn["edit"].fontMetrics().horizontalAdvance("그림몬 성형")) // 2 + 8, 8)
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
    def open_lb(self): self.from_menu = True; self.lb.open(); self.open_page(self.lb, H, True, LW)
    def back_lb(self): self._back()
    def open_settings(self): self.from_menu = True; self.setp.load(); self.open_page(self.setp)
    def back_settings(self): self._back()
    def open_graph(self): self.from_menu = False; self.open_page(self.graph, GH)
    def toggle_graph(self): self.open_graph()
    def close_graph(self): self.close_panel()
    def start_setup(self): self.from_menu = False; self.setp.load(); self.open_page(self.setp, H, False)      # 최초 실행: 설정 화면부터
    # --- 동작 ---
    def hatch(self):
        self.busy = True; self.show_main(); self.pop(H); colors = self.game.hatch(); self.game.save()
        try: self.hatch_anim.start(colors)                   # 이 창 안에서 바로 재생. 연출 오류가 나도 지급은 이미 끝남
        except Exception as e: print("hatch anim:", e); self.after_hatch()
    def after_hatch(self):                                    # 연출 끝 → 이름 짓기 → 모양 고르기 → 성형
        self.ask_name(""); self.picker.start()
    def ask_name(self, initial=""):
        d = QInputDialog(self); d.setWindowTitle("그림몬"); d.setLabelText("이름을 입력해주세요"); d.setTextValue(initial)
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
        pd = self._pd = QProgressDialog("새 버전을 받는 중이에요...", None, 0, 100, self); pd.setWindowTitle("업데이트"); pd.setCancelButton(None)
        pd.setMinimumDuration(0); pd.setAutoClose(False); pd.setAutoReset(False); pd.setValue(0); pd.show(); self.updater.install(r)
    def _upd_prog(self, v):
        if self._pd: self._pd.setValue(v)
    def _upd_applied(self, res):
        if self._pd: self._pd.close(); self._pd = None
        if res["ok"]: self.quit_app()                    # 종료되면 도우미가 새 버전으로 교체하고 다시 켬
        elif QMessageBox.question(self, "업데이트 실패", f"{res['err']}\n\n릴리즈 페이지를 열까요?") == QMessageBox.Yes: webbrowser.open(self._rel["url"])
    def on_update(self, r):
        manual, self._manual = self._manual, False
        if not r["ok"]:
            if manual: QMessageBox.warning(self, "업데이트 확인", f"확인하지 못했어요.\n{r['err']}")
            return
        if r["newer"]:
            if r["tag"] in self._notified and not manual: return
            self._notified.add(r["tag"]); self.show_main()
            b = QMessageBox(self); b.setWindowTitle("새 버전이 나왔어요!"); b.setText(f"{r['tag']} 출시! (현재 {config.VERSION})\n\n{r['notes']}")
            go = b.addButton("지금 업데이트" if r.get("auto") else "다운로드 열기", QMessageBox.AcceptRole); b.addButton("나중에", QMessageBox.RejectRole); b.exec()
            if b.clickedButton() is go:
                if r.get("auto"): self.start_install(r)
                else: webbrowser.open(r["url"])
        elif manual: QMessageBox.information(self, "업데이트 확인", "최신 버전이에요")

def _menu(win):
    from PySide6.QtWidgets import QMenu
    m = QMenu(); m.setStyleSheet("QMenu { background:#1E1E1E; color:#e6e6e6; border:1px solid #555; padding:2px; } QMenu::item { padding:6px 22px; background:transparent; } QMenu::item:selected { background:#3a3a3a; color:#ffffff; } QMenu::separator { height:1px; background:#444; margin:3px 6px; }"); m.addAction("열기", win.show_main); m.addAction("메뉴 열기", lambda: win.pet and (win.pet.show(), win.pet.toggle_menu())); m.addAction("숨기기", lambda: win.pet and win.pet.hide()); m.addAction("종료", win.quit_app); return m
