"""Native macOS entry point. The private dashboard and monitoring service share one lifetime."""
import errno
import fcntl
import os
from pathlib import Path
import sys
import tempfile
import threading

import AppKit as Cocoa
import Foundation
import WebKit
import objc

import app
import helper
from observations import Observations


PRIVACY_URL = helper.ORIGIN + '/en-ca/niv/information/privacy_policy'
CHROME = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
DESKTOP_PORT = app.PORT + 2


def localized(zh, en):
    return zh if Foundation.NSLocale.preferredLanguages()[0].startswith('zh') else en


def alert(title, message, *buttons):
    box = Cocoa.NSAlert.alloc().init()
    box.setMessageText_(title)
    box.setInformativeText_(message)
    for button in buttons:
        box.addButtonWithTitle_(button)
    return box.runModal()


def menus(application):
    main = Cocoa.NSMenu.alloc().init()
    for title, actions in [
        ('Visy', [(localized('关于 Visy', 'About Visy'), 'orderFrontStandardAboutPanel:', ''),
                  (localized('隐藏 Visy', 'Hide Visy'), 'hide:', 'h'),
                  (localized('退出 Visy', 'Quit Visy'), 'terminate:', 'q')]),
        (localized('编辑', 'Edit'), [
            (localized('撤销', 'Undo'), 'undo:', 'z'),
            (localized('重做', 'Redo'), 'redo:', 'Z'),
            (localized('剪切', 'Cut'), 'cut:', 'x'),
            (localized('拷贝', 'Copy'), 'copy:', 'c'),
            (localized('粘贴', 'Paste'), 'paste:', 'v'),
            (localized('全选', 'Select All'), 'selectAll:', 'a')]),
        (localized('窗口', 'Window'), [
            (localized('最小化', 'Minimize'), 'performMiniaturize:', 'm'),
            (localized('关闭窗口', 'Close Window'), 'performClose:', 'w')])
    ]:
        item = Cocoa.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, '')
        submenu = Cocoa.NSMenu.alloc().initWithTitle_(title)
        for label, action, shortcut in actions:
            submenu.addItemWithTitle_action_keyEquivalent_(label, action, shortcut)
        item.setSubmenu_(submenu)
        main.addItem_(item)
    application.setMainMenu_(main)


# PyObjC's framework metadata provides the native delegate and WebKit block signatures.
class VisyDelegate(Foundation.NSObject):
    def applicationDidFinishLaunching_(self, notification):
        application = notification.object()
        menus(application)
        screen = Cocoa.NSScreen.mainScreen().visibleFrame().size
        rect = Foundation.NSMakeRect(0, 0, min(1280, screen.width - 40), min(860, screen.height - 70))
        style = (Cocoa.NSWindowStyleMaskTitled | Cocoa.NSWindowStyleMaskClosable |
                 Cocoa.NSWindowStyleMaskMiniaturizable | Cocoa.NSWindowStyleMaskResizable)
        self.window = Cocoa.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style, Cocoa.NSBackingStoreBuffered, False)
        self.window.setTitle_('Visy')
        self.window.setReleasedWhenClosed_(False)
        self.window.setDelegate_(self)
        self.window.setContentMinSize_(Foundation.NSMakeSize(690, 520))
        self.window.center()
        self.window.setFrameAutosaveName_('VisyDashboard')
        config = WebKit.WKWebViewConfiguration.alloc().init()
        self.view = WebKit.WKWebView.alloc().initWithFrame_configuration_(rect, config)
        self.view.setNavigationDelegate_(self)
        self.window.setContentView_(self.view)
        self.window.makeKeyAndOrderFront_(None)
        application.activateIgnoringOtherApps_(True)
        self.thread = threading.Thread(target=self.serve, daemon=True, name='visy-dashboard')
        self.thread.start()
        destination = Foundation.NSURL.URLWithString_(self.server.ctrl.origin + '/')
        self.view.loadRequest_(Foundation.NSURLRequest.requestWithURL_(destination))

    @objc.python_method
    def serve(self):
        done = threading.Event()
        try:
            threading.Thread(target=self.server.ctrl.watchdog, args=(done,), daemon=True).start()
            self.server.serve_forever(poll_interval=.15)
        finally:
            done.set()
            self.server.server_close()
            with objc.autorelease_pool():
                self.performSelectorOnMainThread_withObject_waitUntilDone_('serverStopped:', None, False)

    def serverStopped_(self, unused):
        self.finished = True
        application = Cocoa.NSApplication.sharedApplication()
        if self.quitting:
            application.replyToApplicationShouldTerminate_(True)
        else:
            # The in-app Quit confirmation already stopped the worker and HTTP server.
            application.terminate_(None)

    def windowShouldClose_(self, window):
        Cocoa.NSApplication.sharedApplication().terminate_(None)
        return False

    def applicationShouldTerminate_(self, sender):
        if self.finished:
            return Cocoa.NSTerminateNow
        if self.quitting:
            return Cocoa.NSTerminateLater
        ctrl = self.server.ctrl
        if ctrl.active() and not ctrl.closing:
            choice = alert(localized('退出 Visy？', 'Quit Visy?'),
                           localized('退出后将停止检查。已发出的请求会先核实结果。改签需要重新授权。',
                                     'Quitting stops checks. Visy will finish verifying any request already sent. Rescheduling needs fresh approval.'),
                           localized('继续运行', 'Keep Running'), localized('停止并退出', 'Stop & Quit'))
            if choice == Cocoa.NSAlertFirstButtonReturn:
                return Cocoa.NSTerminateCancel
        self.quitting = True
        if not ctrl.closing:
            ctrl.request_exit()
            def finish():
                ctrl.wait_for_exit()
                self.server.shutdown()
            threading.Thread(target=finish, daemon=True).start()
        return Cocoa.NSTerminateLater

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, view, action, decide):
        url = action.request().URL()
        address = url.absoluteString() if url else ''
        origin = self.server.ctrl.origin
        if address == origin + '/' and action.targetFrame() and action.targetFrame().isMainFrame():
            decide(WebKit.WKNavigationActionPolicyAllow)
            return
        clicked = action.navigationType() == WebKit.WKNavigationTypeLinkActivated
        decide(WebKit.WKNavigationActionPolicyCancel)
        # Keep third-party pages and appointment credentials out of the dashboard WebView.
        if clicked and address == PRIVACY_URL:
            Cocoa.NSWorkspace.sharedWorkspace().openURL_(url)
        elif clicked and address == origin + '/api/observations.csv':
            self.saveCSV()

    @objc.python_method
    def saveCSV(self):
        ctrl = self.server.ctrl
        account = ctrl.snapshot()['account_id']
        panel = Cocoa.NSSavePanel.savePanel()
        panel.setNameFieldStringValue_('visy.csv')
        if panel.runModal() != Cocoa.NSModalResponseOK:
            return
        try:
            with ctrl.lock:
                ctrl.check_account({'account_id': account})
                config = helper.read('config.json', {})
                if not config.get('earliest_date') or not config.get('schedule_id'):
                    raise ValueError
                csv = Observations(helper.PRIVATE).export_csv(config)
            data = csv.encode('utf-8')
            if not Foundation.NSData.dataWithBytes_length_(data, len(data)).writeToURL_atomically_(panel.URL(), True):
                raise OSError
        except Exception:
            alert('Visy', localized('未能保存记录。请核对当前账号及文件夹权限。',
                                    'Cannot save history. Check your account and folder permissions.'))


def desktop_server():
    ctrl = app.Controller()
    try:
        return app.Server(('127.0.0.1', DESKTOP_PORT), ctrl)
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        return app.Server(('127.0.0.1', 0), ctrl)


def smoke_test():
    """Check packaged resources and the bundled browser driver, without opening a user profile."""
    from playwright.sync_api import sync_playwright
    import keyring.backends.macOS
    from urllib.request import urlopen
    assert keyring.backends.macOS.Keyring
    with tempfile.TemporaryDirectory() as directory:
        helper.PRIVATE = Path(directory)
        with desktop_server() as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with urlopen(server.ctrl.origin + '/', timeout=5) as response:
                    dashboard = response.read()
                    if (b'id="get-started"' not in dashboard or b'id="cities"' not in dashboard or
                            any(f'value="{city}"'.encode() not in dashboard for city in app.CITIES)):
                        raise RuntimeError('Missing dashboard or interview locations')
                for name in ('style.css', 'app.js', 'controls.js', 'effects.js', 'history.js', 'icons/visy.png'):
                    with urlopen(server.ctrl.origin + '/' + name, timeout=5) as response:
                        if not response.read():
                            raise RuntimeError('Missing asset')
                if not (app.ROOT / 'config.example.json').is_file():
                    raise RuntimeError('Missing settings template')
                with sync_playwright() as driver:
                    browser = driver.chromium.launch(channel='chrome', headless=True, chromium_sandbox=True)
                    browser.close()
            finally:
                server.shutdown()
                worker.join()


def main():
    os.umask(0o077)
    if '--smoke-test' in sys.argv:
        smoke_test()
        return
    if not getattr(sys, 'frozen', False):
        Foundation.NSProcessInfo.processInfo().setProcessName_('Visy')
    application = Cocoa.NSApplication.sharedApplication()
    # Finder and the installed app use Visy.icns. Use the same brand image in source runs.
    if not getattr(sys, 'frozen', False):
        icon = Cocoa.NSImage.alloc().initWithContentsOfFile_(str(app.ROOT / 'web' / 'visy.png'))
        if icon:
            application.setApplicationIconImage_(icon)
    application.setActivationPolicy_(Cocoa.NSApplicationActivationPolicyRegular)
    if not CHROME.is_file():
        alert('Visy', localized('请先将 Google Chrome 安装到「应用程序」，再打开 Visy。登录和验证需要 Chrome。',
                                'Install Google Chrome in Applications, then reopen Visy. Chrome is needed for sign-in and verification.'))
        return
    support = Foundation.NSSearchPathForDirectoriesInDomains(
        Foundation.NSApplicationSupportDirectory, Foundation.NSUserDomainMask, True)[0]
    helper.PRIVATE = Path(support) / 'Visy'
    helper.SERVICE = 'com.icedtinat.visy'
    try:
        helper.PRIVATE.mkdir(mode=0o700, exist_ok=True)
        helper.PRIVATE.chmod(0o700)
        lock = (helper.PRIVATE / 'app.lock').open('a')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        server = desktop_server()
        server.ctrl.restore()
    except BlockingIOError:
        alert('Visy', localized('Visy 已在运行，请切回已打开的窗口。', 'Visy is already running. Switch to its open window.'))
        return
    except Exception:
        alert('Visy', localized('无法打开本机数据或启动服务。请检查应用支持目录的读写权限。',
                                'Cannot open local data or start the service. Check access to the Application Support folder.'))
        return
    delegate = VisyDelegate.alloc().init()
    delegate.server = server
    delegate.quitting = delegate.finished = False
    application.setDelegate_(delegate)
    application.run()
    lock.close()


if __name__ == '__main__':
    main()
