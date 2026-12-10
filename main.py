import os, sys
from PySide6.QtCore import Qt, QTimer, QLockFile
from PySide6.QtWidgets import QApplication
from geurimmon.store import Store, DIR
from geurimmon.game import Game
from geurimmon.tracker import Tracker
from geurimmon.updater import Updater
from geurimmon.ui import MainWindow, Bus, load_theme
from geurimmon.pet import PetWindow
from geurimmon import fg

def main():
    app = QApplication(sys.argv); app.setQuitOnLastWindowClosed(False); load_theme(app)
    os.makedirs(DIR, exist_ok=True); lock = QLockFile(os.path.join(DIR, "app.lock")); lock.setStaleLockTime(0)   # 0 = 시간이 아니라 프로세스 생존 여부로만 판단
    if not lock.tryLock(200): print("이미 그림몬이 실행 중이에요."); sys.exit(0)             # 중복 실행 방지 (트레이 아이콘/저장 파일 중복 원인)
    game = Game(Store()); bus = Bus(); updater = Updater()

    def on_move(cm):                       # 입력 스레드: 메모리 갱신만
        if bus.test_on: bus.moved.emit(cm)
        if not bus.app_active and not bus.hold and game.s["setup_done"] and fg.allowed:   # 그림몬 창 안의 드래그는 거리로 안 침
            game.add_distance(cm)
    from geurimmon import permfix; permfix.run()
    from geurimmon import autostart; autostart.refresh()          # 자동 실행이 켜져 있으면 지금 앱 경로로 다시 등록
    tracker = Tracker(on_move, lambda: game.s["device"]); tracker.start()
    app.applicationStateChanged.connect(lambda st: setattr(bus, "app_active", st == Qt.ApplicationActive))
    win = MainWindow(game, tracker, bus, updater, app); win.lock = lock; win.pet = PetWindow(game, win)
    fgt = QTimer(); fgt.timeout.connect(lambda: fg.update(game.s)); fgt.start(500)       # 앞 프로그램 감지
    app.aboutToQuit.connect(game.save); app.aboutToQuit.connect(win.pet.bye); app.aboutToQuit.connect(win.tray.hide)
    win.show_main()
    if sys.platform == "darwin":                         # 맥: 입력 모니터링 권한이 없으면 계속 안내 (다른 앱의 입력은 권한이 있어야 잡힘)
        def perm():
            try:
                import Quartz
                if not Quartz.CGPreflightListenEventAccess(): win.pet.notice("입력 모니터링 권한이", "필요해요", "설정 → 개인정보 보호", "→ 입력 모니터링", ms=12000)
            except Exception: pass
        QTimer.singleShot(2000, perm)
        permt = QTimer(); permt.timeout.connect(perm); permt.start(25000)               # 권한이 생길 때까지 25초마다 계속 안내 (12초 표시)
    if getattr(game.store, "tampered", False): QTimer.singleShot(3000, lambda: win.pet.notice("저장 파일이 바뀐 걸", "발견해서 이전", "기록으로 되돌렸어요", "", ms=8000))
    if not game.s["setup_done"]:
        win.start_setup()
    code = app.exec()
    try: lock.unlock()
    except Exception: pass
    os._exit(code)                      # 저장/서버 알림은 aboutToQuit 에서 끝남. 입력 훅 스레드 때문에 프로세스가 남는 문제(윈도우) 방지

if __name__ == "__main__":
    main()
