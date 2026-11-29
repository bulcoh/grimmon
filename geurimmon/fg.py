"""앞에 있는 프로그램 감지 (그림 프로그램에서만 거리 측정 옵션용). 0.5초마다 메인 스레드에서 update() 호출."""
import os, re, sys
# 고정 목록 (이름 정규화: 소문자, 공백/기호 제거 후 '포함' 비교 → 연도·대소문자·띄어쓰기 차이에 강함)
#  CLIP STUDIO PAINT / CLIPStudioPaint.exe → 'clipstudiopaint'  (런처 'CLIP STUDIO' / CLIPStudio.exe 는 해당 안 됨)
#  Adobe Photoshop 2024/2025/2026 → 'photoshop' / krita / MediBangPaintPro → 'medibangpaint'
PRESETS = ("clipstudiopaint", "photoshop", "krita", "medibangpaint", "illustrator", "aseprite", "firealpaca", "gimp", "paintoolsai")
EXACT = ("sai", "sai2")                          # 너무 짧아서 이름 전체가 같을 때만 인정
allowed = True                                   # 입력 스레드가 읽음: 지금 거리를 쳐도 되는가
last_other = ""                                  # 그림몬이 아닌 마지막 앞 프로그램 이름 (목록에 넣기용)

def norm(s): return re.sub(r"[^a-z0-9가-힣]", "", (s or "").lower())

def _front_mac():
    from AppKit import NSWorkspace
    a = NSWorkspace.sharedWorkspace().frontmostApplication()
    if a is None: return None
    name = str(a.localizedName() or ""); bid = str(a.bundleIdentifier() or "")
    try: bn = str(a.bundleURL().lastPathComponent() or ""); ex = str(a.executableURL().lastPathComponent() or "")      # CLIP STUDIO PAINT.app / 내부 실행파일명
    except Exception: bn = ex = ""
    return name, " ".join((name, bid, bn, ex)), a.processIdentifier() == os.getpid()      # 맥은 표시 이름 + 번들 ID + 앱/실행파일 이름으로 판별

def _front_win():
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    u.GetForegroundWindow.restype = ctypes.c_void_p
    u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    k.OpenProcess.restype = ctypes.c_void_p; k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p, ctypes.POINTER(wintypes.DWORD)]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    hwnd = u.GetForegroundWindow()
    if not hwnd: return None
    pid = wintypes.DWORD(); u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = k.OpenProcess(0x1000, False, pid.value)
    if not h: return None
    try:
        buf = ctypes.create_unicode_buffer(520); n = wintypes.DWORD(520)
        if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)): return None
        base = os.path.splitext(os.path.basename(buf.value))[0]               # 윈도우는 실행파일 이름 (CLIPStudioPaint.exe → CLIPStudioPaint)
        return base, base, pid.value == os.getpid()
    finally: k.CloseHandle(h)

def hit(disp, ident):
    ni = norm(ident)
    return norm(disp) in EXACT or any(p in ni for p in PRESETS)

def update(s):
    global allowed, last_other
    try: cur = _front_mac() if sys.platform == "darwin" else _front_win() if sys.platform == "win32" else None
    except Exception: cur = None
    if cur is None: allowed = True; return           # 감지 실패 시에는 막지 않음
    disp, ident, me = cur
    if not me and disp: last_other = disp
    allowed = (not me and hit(disp, ident))
