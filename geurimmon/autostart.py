"""컴퓨터를 켜서 로그인하면 자동 실행. 맥: ~/Library/LaunchAgents 에 plist / 윈도우: HKCU Run 레지스트리. 패키징된 앱에서만 동작(개발 실행은 제외).
켜져 있는지는 저장 파일이 아니라 OS 에 실제로 등록돼 있는지로 판단 (가져오기·다른 컴퓨터와 섞이지 않음)."""
import os, sys
WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
FROZEN = bool(getattr(sys, "frozen", False))
LABEL = "com.grimmon.app"
PLIST = os.path.expanduser("~/Library/LaunchAgents/%s.plist" % LABEL)
RUNKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUNNAME = "Grimmon"

def _mac_app():
    t = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(sys.executable))))
    return t if t.endswith(".app") else None

def available():
    if not FROZEN: return False
    return _mac_app() is not None if MAC else WIN

def is_enabled():
    try:
        if MAC: return os.path.exists(PLIST)
        if WIN:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUNKEY) as k: winreg.QueryValueEx(k, RUNNAME)
            return True
    except Exception:
        pass
    return False

def set_enabled(on):                                  # 성공하면 True
    try:
        if not available(): return False
        if MAC:
            if on:
                import plistlib
                os.makedirs(os.path.dirname(PLIST), exist_ok=True)
                with open(PLIST, "wb") as f:
                    plistlib.dump({"Label": LABEL, "ProgramArguments": ["/usr/bin/open", "-a", _mac_app()], "RunAtLoad": True}, f)
            elif os.path.exists(PLIST): os.remove(PLIST)
            return True
        import winreg
        if on:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUNKEY) as k:
                winreg.SetValueEx(k, RUNNAME, 0, winreg.REG_SZ, '"%s"' % os.path.abspath(sys.executable))
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUNKEY, 0, winreg.KEY_SET_VALUE) as k: winreg.DeleteValue(k, RUNNAME)
            except FileNotFoundError: pass
        return True
    except Exception as ex:
        print("autostart:", ex); return False

def refresh():                                        # 앱을 옮겼을 때를 위해: 켜져 있으면 지금 경로로 다시 등록 (시작할 때마다 호출)
    try:
        if available() and is_enabled(): set_enabled(True)
    except Exception:
        pass
