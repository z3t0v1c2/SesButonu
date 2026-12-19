#!/usr/bin/env python3
"""SesButonu - ses dosyalarına tuş ata; tuşa basınca ses çalsın (Linux, X11 + Wayland)."""
import json
import os
import re
import select
import shutil
import subprocess
import sys
import threading
import urllib.request

try:
    import evdev
    from evdev import ecodes
except ImportError:
    sys.exit("evdev eksik. Kur:  pip install evdev")

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
                               QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox, QPushButton, QSlider,
                               QSystemTrayIcon, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

__version__ = "0.2.0"
REPO = "https://github.com/z3t0v1c2/SesButonu"  # güncellemeler buradan çekilir
BRANCH = "main"
SCRIPT_PATH = "sesbutonu/sesbutonu.py"  # bu dosyanın repodaki yolu

CONFIG = os.path.expanduser("~/.config/sesbutonu/ayarlar.json")
HERE = os.path.dirname(os.path.realpath(__file__))
# setup.sh'nin kurduğu yerler (kaldırırken silinecekler)
APP_DIR = os.path.expanduser("~/.local/share/sesbutonu")
LAUNCHER = os.path.expanduser("~/.local/bin/sesbutonu")
DESKTOP_FILE = os.path.expanduser("~/.local/share/applications/sesbutonu.desktop")
AUTOSTART_FILE = os.path.expanduser("~/.config/autostart/sesbutonu.desktop")

AUDIO = (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".opus", ".aac")
MODS = {
    "ctrl": {ecodes.KEY_LEFTCTRL, ecodes.KEY_RIGHTCTRL},
    "alt": {ecodes.KEY_LEFTALT, ecodes.KEY_RIGHTALT},
    "shift": {ecodes.KEY_LEFTSHIFT, ecodes.KEY_RIGHTSHIFT},
    "super": {ecodes.KEY_LEFTMETA, ecodes.KEY_RIGHTMETA},
}
MOD_CODES = set().union(*MODS.values())
VOL_MAX = 150  # slider üst sınırı (%); 100'ün üstü yalnızca mpv ve paplay'de işe yarar
# (oynatıcı adı, ses düzeyi (0-150) -> komut). aplay ses düzeyi ayarını desteklemez.
PLAYERS = [
    ("mpv", lambda v: ["mpv", "--no-video", "--really-quiet", f"--volume-max={VOL_MAX}", f"--volume={v}"]),
    ("ffplay", lambda v: ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-volume", str(min(v, 100))]),
    ("paplay", lambda v: ["paplay", f"--volume={v * 65536 // 100}"]),
    ("pw-play", lambda v: ["pw-play", f"--volume={min(v, 100) / 100:.2f}"]),
    ("aplay", lambda v: ["aplay", "-q"]),
]

LANG = "tr"
TXT = {
    "hint": ("Ses dosyalarını pencereye sürükleyip bırak veya «Ses Ekle»ye bas.\nListeden birini seç ve «Tuş Ata»ya bas (çift tıklamak da olur). Her sesin düzeyini satırdaki kaydırıcıyla ayarlayabilirsin. Pencereyi kapatırsan sistem tepsisine küçülür.",
             "Drag & drop sound files onto the window or press “Add Sound”.\nSelect one in the list and press “Assign Key” (double-click works too). Set each sound's level with the slider in its row. Closing the window minimizes it to the system tray."),
    "col_on": ("Açık", "On"), "col_sound": ("Ses dosyası", "Sound file"), "col_vol": ("Ses düzeyi", "Volume"),
    "col_key": ("Tuş", "Key"),
    "vol_tip": ("Bu sesin düzeyi (%100 = özgün düzey)", "This sound's level (100% = original)"),
    "b_add": ("＋ Ses Ekle", "＋ Add Sound"), "b_assign": ("⌨ Tuş Ata", "⌨ Assign Key"),
    "b_test": ("▶ Dene", "▶ Test"), "b_stop": ("■ Durdur", "■ Stop"), "b_del": ("🗑 Sil", "🗑 Delete"),
    "stop_key": ("Durdurma tuşu (tüm sesleri keser):", "Stop key (silences all sounds):"),
    "stop_name": ("Durdurma tuşu", "Stop key"),
    "b_stop_assign": ("⌨ Ata", "⌨ Assign"), "b_clear": ("✕ Temizle", "✕ Clear"),
    "b_update": ("⟳ Güncelle", "⟳ Update"), "b_uninstall": ("✖ Uygulamayı Kaldır", "✖ Uninstall App"),
    "tray_show": ("Göster", "Show"), "tray_listen": ("Dinleme açık", "Listening on"),
    "tray_stop": ("Tüm sesleri durdur", "Stop all sounds"), "tray_quit": ("Çık", "Quit"),
    "unassigned": ("— atanmadı —", "— not assigned —"),
    "file_title": ("Ses dosyası seç", "Choose sound file"),
    "file_filter": ("Ses dosyaları (*.mp3 *.wav *.ogg *.flac *.m4a *.opus *.aac)",
                    "Sound files (*.mp3 *.wav *.ogg *.flac *.m4a *.opus *.aac)"),
    "pick_first": ("Önce listeden bir ses seç.", "Select a sound in the list first."),
    "assign_title": ("Tuş ata", "Assign key"),
    "assign_text": ("«{}» için\ntuşa veya kombinasyona bas (örn. F9, Ctrl+Alt+S).\nBıraktığında kaydedilir. İptal: Esc",
                    "Press a key or key combination for\n“{}”\n(e.g. F9, Ctrl+Alt+S). It is saved when you release it. Cancel: Esc"),
    "cancel": ("İptal", "Cancel"),
    "on": ("● DİNLEME AÇIK (kapatmak için tıkla)", "● LISTENING ON (click to turn off)"),
    "off": ("○ DİNLEME KAPALI (açmak için tıkla)", "○ LISTENING OFF (click to turn on)"),
    "no_player": ("Ses oynatıcı (mpv) bulunamadı. Lütfen mpv kur.", "No audio player found. Please install mpv."),
    "no_kbd": ("Klavye cihazlarına erişilemiyor, bu yüzden tuş atanamaz ve tuşlar dinlenemez.\n\nÇözüm: bash setup.sh çalıştır (veya: sudo usermod -aG input $USER) ve oturumu kapatıp tekrar aç.\n\nKontrol: terminalde `groups` yazınca listede 'input' görünmeli.",
               "Cannot access keyboard devices, so keys can't be assigned or listened to.\n\nFix: run bash setup.sh (or: sudo usermod -aG input $USER) and log out and back in.\n\nCheck: `groups` in a terminal should list 'input'."),
    # --- güncelleme ---
    "upd_checking": ("Güncellemeler denetleniyor…", "Checking for updates…"),
    "upd_none": ("Güncelsin (sürüm {}).", "You're up to date (version {})."),
    "upd_ask": ("Yeni sürüm var: {new} (şu an {cur}).\n\nGitHub'dan indirilip kurulsun mu? Uygulama yeniden başlayacak.",
                "A new version is available: {new} (you have {cur}).\n\nDownload it from GitHub and install it? The app will restart."),
    "upd_installing": ("Güncelleme kuruluyor…", "Installing update…"),
    "upd_done": ("Güncellendi! Yeniden başlatılıyor…", "Updated! Restarting…"),
    "upd_fail": ("Güncelleme başarısız: {}", "Update failed: {}"),
    "upd_pacman": ("Uygulama paket yöneticisiyle (pacman) kurulmuş. Güncellemek için PKGBUILD klasöründe `makepkg -si` çalıştır.",
                   "The app was installed with the package manager (pacman). To update, run `makepkg -si` in the PKGBUILD folder."),
    "upd_unsupported": ("Bu kopya setup.sh ile kurulmamış ve bir git klasörü de değil, o yüzden kendini güncelleyemez.\n\nGüncellemek için son sürümü indirip `bash setup.sh` çalıştır.",
                        "This copy was not installed with setup.sh and is not a git checkout, so it can't update itself.\n\nTo update, download the latest version and run `bash setup.sh`."),
    "upd_norepo": ("sesbutonu.py içindeki REPO adresi geçersiz (https://github.com/kullanici/repo biçiminde olmalı).",
                   "The REPO address in sesbutonu.py is invalid (expected https://github.com/user/repo)."),
    # --- kaldırma ---
    "un_ask": ("SesButonu bu bilgisayardan kaldırılsın mı?", "Remove SesButonu from this computer?"),
    "un_pkexec": ("Paketle kurulmuş; kaldırmak için yönetici parolası istenecek.",
                  "It was installed as a package; an administrator password will be requested."),
    "un_cfg": ("Ayarlarımı ve ses listemi de sil", "Also delete my settings and sound list"),
    "un_other": ("Bu kopya setup.sh ile kurulmamış (kaynak klasöründen çalışıyor), kaldırılacak bir kurulum yok.\n\nsetup.sh ile kurduysan kurulu sürümden veya terminalden kaldır: bash setup.sh --uninstall",
                 "This copy was not installed with setup.sh (it runs from a source folder), so there is nothing to uninstall.\n\nIf you installed with setup.sh, uninstall from the installed copy or run: bash setup.sh --uninstall"),
    "un_manual": ("Terminalde şunu çalıştır: sudo pacman -Rn sesbutonu", "Run this in a terminal: sudo pacman -Rn sesbutonu"),
    "un_fail": ("Kaldırma başarısız: {}", "Uninstall failed: {}"),
}


def t(k):
    return TXT[k][0 if LANG == "tr" else 1]


def detect_lang():
    loc = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "").lower()
    return "tr" if loc.startswith("tr") else "en"


def clamp_vol(v):
    try:
        return max(0, min(VOL_MAX, int(v)))
    except (TypeError, ValueError):
        return 100


def load():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            d = json.load(f)
        items = d.get("items", [])
        for it in items:  # eski ayar dosyalarında "volume" yok -> %100
            it["volume"] = clamp_vol(it.get("volume", 100))
        return {"enabled": d.get("enabled", True), "items": items, "lang": d.get("lang"),
                "stop_key": d.get("stop_key") or ""}
    except (OSError, ValueError, AttributeError, TypeError):
        return {"enabled": True, "items": [], "lang": None, "stop_key": ""}


def save(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def code_name(c):
    n = ecodes.KEY.get(c) or f"KEY_{c}"
    return (n[0] if isinstance(n, list) else n)[4:].lower()


def combo_from(codes):
    mods = [m for m, cs in MODS.items() if cs & codes]
    return "+".join(mods + sorted(code_name(c) for c in codes - MOD_CODES))


def parse(combo):
    parts = combo.split("+")
    mods = [MODS[p] for p in parts if p in MODS]
    keys = {ecodes.ecodes.get("KEY_" + p.upper()) for p in parts if p not in MODS}
    return (mods, keys) if keys and None not in keys else None


def hit(binding, code, pressed):
    """Basılan tuş (code) ve o an basılı tuşlar (pressed), kısayolla (binding) eşleşiyor mu?"""
    mods, keys = binding
    return code in keys and keys <= pressed and all(m & pressed for m in mods)


def pretty(key):
    return key.upper().replace("+", " + ") if key else t("unassigned")


def keyboards():
    devs = []
    for p in evdev.list_devices():
        try:
            d = evdev.InputDevice(p)
        except OSError:
            continue
        caps = d.capabilities().get(ecodes.EV_KEY, [])
        if ecodes.KEY_A in caps and ecodes.KEY_ENTER in caps:
            devs.append(d)
    return devs


# --- kurulum türü / güncelleme / kaldırma yardımcıları ---
def install_kind():
    """local = setup.sh ile ~/.local/share/sesbutonu'ya kurulmuş; pacman = paketle kurulmuş; other = diğer."""
    if HERE == os.path.realpath(APP_DIR):
        return "local"
    if HERE.startswith("/usr/") and shutil.which("pacman") and \
            subprocess.run(["pacman", "-Qq", "sesbutonu"], capture_output=True).returncode == 0:
        return "pacman"
    return "other"


def in_git_repo():
    """Bu dosya bir git çalışma klasörünün içinde mi? (.git repo kökünde, bu klasörde olmayabilir)"""
    try:
        r = subprocess.run(["git", "-C", HERE, "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True)
    except OSError:  # git kurulu değil
        return False
    return r.stdout.strip() == "true"


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


def raw_url():
    m = re.match(r"https?://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$", REPO)
    if not m:
        raise RuntimeError(t("upd_norepo"))
    return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{BRANCH}/{SCRIPT_PATH}"


def fetch_remote():
    """GitHub'daki sesbutonu.py'yi indirir -> (sürüm, kaynak kod)."""
    req = urllib.request.Request(raw_url(), headers={"User-Agent": "sesbutonu"})
    with urllib.request.urlopen(req, timeout=15) as r:
        src = r.read(2_000_000).decode("utf-8")
    m = re.search(r"""^__version__\s*=\s*["']([^"']+)["']""", src, re.M)
    if not m or "def main(" not in src:
        raise ValueError("sesbutonu.py not found in repo")
    return m.group(1), src


def install_update(kind, src):
    """Güncellemeyi kurar. local: dosyayı değiştirir (eskisi .bak kalır); git klasörü: git pull."""
    if kind == "local":
        compile(src, "sesbutonu.py", "exec")  # bozuk dosya kurulumu bozmasın
        target = os.path.join(APP_DIR, "sesbutonu.py")
        shutil.copy2(target, target + ".bak")
        tmp = target + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(src)
        os.replace(tmp, target)
    else:
        r = subprocess.run(["git", "-C", HERE, "pull", "--ff-only"], capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError((r.stderr or r.stdout).strip() or f"git exit {r.returncode}")


def wipe_later(paths):
    """Uygulama kapandıktan sonra paths'i siler (çalışan dosyayı kendi içinden silmemek için)."""
    subprocess.Popen(["sh", "-c", 'sleep 4; rm -rf -- "$@"', "sh"] + paths, start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def pacman_remove():
    r = subprocess.run(["pkexec", "pacman", "-Rn", "--noconfirm", "sesbutonu"], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"exit {r.returncode}")
    return True


class Job(QThread):
    """Ağ/komut işlerini arayüzü dondurmadan arka planda çalıştırır."""
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:  # noqa: BLE001 - hatayı kullanıcıya göstereceğiz
            self.failed.emit(str(e))


class VolSlider(QSlider):
    def wheelEvent(self, e):  # tabloyu kaydırırken yanlışlıkla ses düzeyi değişmesin
        e.ignore()


class Listener(QThread):
    """Arka planda klavyeyi dinler; kısayol eşleşince sesi çalar."""
    captured = Signal(str)
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self.bindings, self.procs = [], []
        self.stop_binding = None
        self.lock = threading.Lock()
        self.enabled, self.capturing, self.alive = True, False, True
        self.err = ""

    def set_items(self, items):
        b = []
        for it in items:
            p = parse(it["key"]) if it.get("key") and it.get("enabled") else None
            if p:
                b.append((p, it["path"], clamp_vol(it.get("volume", 100))))
        self.bindings = b

    def set_stop_key(self, combo):
        self.stop_binding = parse(combo) if combo else None

    def play(self, path, vol=100):
        if not os.path.isfile(path):
            return
        vol = clamp_vol(vol)
        for name, build in PLAYERS:
            if shutil.which(name):
                with self.lock:
                    self.procs = [p for p in self.procs if p.poll() is None]
                    self.procs.append(subprocess.Popen(build(vol) + [path], stdout=subprocess.DEVNULL,
                                                       stderr=subprocess.DEVNULL))
                return
        self.error.emit(t("no_player"))

    def stop_all(self):
        with self.lock:
            for p in self.procs:
                if p.poll() is None:
                    p.terminate()
            self.procs = []

    def run(self):
        devs = keyboards()
        if not devs:
            self.err = t("no_kbd")
            self.error.emit(self.err)
            return
        fds = {d.fd: d for d in devs}
        pressed, peak = set(), set()
        while self.alive:
            ready, _, _ = select.select(list(fds), [], [], 0.5)
            for fd in ready:
                try:
                    events = list(fds[fd].read())
                except BlockingIOError:
                    continue
                except OSError:
                    del fds[fd]
                    continue
                for ev in events:
                    if ev.type != ecodes.EV_KEY or ev.value == 2:
                        continue
                    if ev.value == 1:
                        pressed.add(ev.code)
                        if self.capturing:
                            peak |= pressed
                        elif self.enabled:
                            if self.stop_binding and hit(self.stop_binding, ev.code, pressed):
                                self.stop_all()
                                continue
                            for b, path, vol in self.bindings:
                                if hit(b, ev.code, pressed):
                                    self.play(path, vol)
                    else:
                        pressed.discard(ev.code)
                        if not pressed:
                            if self.capturing and peak - MOD_CODES:
                                self.capturing = False
                                self.captured.emit(combo_from(peak))
                            peak = set()


class Win(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SesButonu")
        self.resize(760, 560)
        self.setAcceptDrops(True)
        self.cfg = load()
        self.items = self.cfg["items"]
        self.dlg = None
        self.cap_target = None  # satır numarası veya "stop"
        self.quitting = False
        self.job = None

        self.save_timer = QTimer(self)  # kaydırıcıyı sürüklerken her adımda diske yazmamak için
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(400)
        self.save_timer.timeout.connect(lambda: save(self.cfg))

        self.ls = Listener()
        self.ls.captured.connect(self.on_captured)
        self.ls.error.connect(self.on_error)

        hint = QLabel(t("hint"))
        hint.setWordWrap(True)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([t("col_on"), t("col_sound"), t("col_vol"), t("col_key")])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.Fixed)
        h.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(2, 190)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemChanged.connect(self.on_check)
        self.table.cellDoubleClicked.connect(lambda r, c: self.assign())

        row = QHBoxLayout()
        for text, fn in [(t("b_add"), self.add_dialog), (t("b_assign"), self.assign),
                         (t("b_test"), self.test), (t("b_stop"), self.ls.stop_all),
                         (t("b_del"), self.remove)]:
            row.addWidget(self.button(text, fn))

        stop_row = QHBoxLayout()
        stop_row.addWidget(QLabel(t("stop_key")))
        self.stop_lbl = QLabel()
        self.stop_lbl.setStyleSheet("font-weight:bold;")
        stop_row.addWidget(self.stop_lbl)
        stop_row.addStretch(1)
        stop_row.addWidget(self.button(t("b_stop_assign"), self.assign_stop))
        stop_row.addWidget(self.button(t("b_clear"), self.clear_stop))

        self.toggle = QPushButton()
        self.toggle.setCheckable(True)
        self.toggle.setMinimumHeight(40)
        self.toggle.toggled.connect(self.on_toggle)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)

        foot = QHBoxLayout()
        ver = QLabel(f"SesButonu v{__version__}")
        ver.setStyleSheet("color:#888;")
        foot.addWidget(ver)
        foot.addStretch(1)
        self.b_upd = self.button(t("b_update"), self.check_update)
        self.b_uninst = self.button(t("b_uninstall"), self.uninstall)
        foot.addWidget(self.b_upd)
        foot.addWidget(self.b_uninst)

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(hint, 1)
        self.lang = QComboBox()
        self.lang.addItem("Türkçe", "tr")
        self.lang.addItem("English", "en")
        self.lang.setCurrentIndex(0 if LANG == "tr" else 1)
        self.lang.currentIndexChanged.connect(self.change_lang)
        top.addWidget(self.lang, 0, Qt.AlignTop)
        lay.addLayout(top)
        lay.addWidget(self.table)
        lay.addLayout(row)
        lay.addLayout(stop_row)
        lay.addWidget(self.toggle)
        lay.addWidget(self.msg)
        lay.addLayout(foot)

        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(QIcon.fromTheme("audio-x-generic"), self)
            menu = QMenu(self)
            menu.addAction(t("tray_show"), self.show_win)
            self.act = menu.addAction(t("tray_listen"))
            self.act.setCheckable(True)
            self.act.toggled.connect(self.toggle.setChecked)
            menu.addAction(t("tray_stop"), self.ls.stop_all)
            menu.addAction(t("tray_quit"), self.quit_app)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(
                lambda r: self.show_win() if r == QSystemTrayIcon.Trigger else None)
            self.tray.show()

        self.toggle.setChecked(self.cfg["enabled"])
        self.on_toggle(self.cfg["enabled"])
        self.commit()
        self.ls.start()

    @staticmethod
    def button(text, fn):
        b = QPushButton(text)
        b.clicked.connect(lambda _=False, f=fn: f())
        return b

    # --- veri ---
    def commit(self):
        save(self.cfg)
        self.ls.set_items(self.items)
        self.ls.set_stop_key(self.cfg["stop_key"])
        self.stop_lbl.setText(pretty(self.cfg["stop_key"]))
        cur = self.table.currentRow()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.items))
        for i, it in enumerate(self.items):
            c0 = QTableWidgetItem()
            c0.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            c0.setCheckState(Qt.Checked if it["enabled"] else Qt.Unchecked)
            c1 = QTableWidgetItem(os.path.basename(it["path"]))
            c1.setToolTip(it["path"])
            self.table.setItem(i, 0, c0)
            self.table.setItem(i, 1, c1)
            self.table.setCellWidget(i, 2, self.vol_widget(i, it))
            self.table.setItem(i, 3, QTableWidgetItem(pretty(it["key"])))
        self.table.blockSignals(False)
        if 0 <= cur < len(self.items):
            self.table.selectRow(cur)

    def vol_widget(self, row, it):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(6, 0, 6, 0)
        s = VolSlider(Qt.Horizontal)
        s.setRange(0, VOL_MAX)
        s.setSingleStep(5)
        s.setPageStep(10)
        s.setValue(clamp_vol(it.get("volume", 100)))
        s.setToolTip(t("vol_tip"))
        lab = QLabel(f"{s.value()}%")
        lab.setMinimumWidth(42)
        lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        s.sliderPressed.connect(lambda r=row: self.table.selectRow(r))
        s.valueChanged.connect(lambda v, it=it, lab=lab: self.set_volume(it, lab, v))
        lay.addWidget(s, 1)
        lay.addWidget(lab)
        return w

    def set_volume(self, it, lab, v):
        it["volume"] = v
        lab.setText(f"{v}%")
        self.ls.set_items(self.items)
        self.save_timer.start()

    def add_files(self, paths):
        known = {it["path"] for it in self.items}
        for p in paths:
            if p.lower().endswith(AUDIO) and p not in known:
                self.items.append({"path": p, "key": "", "enabled": True, "volume": 100})
        self.commit()
        self.table.selectRow(len(self.items) - 1)

    # --- olaylar ---
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_files([u.toLocalFile() for u in e.mimeData().urls()])

    def add_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, t("file_title"), os.path.expanduser("~"), t("file_filter"))
        self.add_files(files)

    def selected(self):
        r = self.table.currentRow()
        if r < 0:
            self.msg.setText(t("pick_first"))
        else:
            self.msg.setText("")
        return r

    def on_error(self, m):
        self.msg.setText("⚠ " + m.split("\n")[0])
        self.box = QMessageBox(QMessageBox.Warning, "SesButonu", m, parent=self)
        self.box.open()

    def assign(self):
        r = self.selected()
        if r >= 0:
            self.capture(r, os.path.basename(self.items[r]["path"]))

    def assign_stop(self):
        self.capture("stop", t("stop_name"))

    def clear_stop(self):
        self.cfg["stop_key"] = ""
        self.commit()

    def capture(self, target, name):
        if self.ls.err:
            self.on_error(self.ls.err)
            return
        self.cap_target = target
        dlg = self.dlg = QDialog(self)
        dlg.setWindowTitle(t("assign_title"))
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel(t("assign_text").format(name)))
        cancel = QPushButton(t("cancel"))
        cancel.setAutoDefault(False)
        cancel.setFocusPolicy(Qt.NoFocus)
        cancel.clicked.connect(dlg.reject)
        v.addWidget(cancel)
        self.ls.capturing = True
        dlg.exec()
        self.ls.capturing = False
        self.dlg = None

    def on_captured(self, key):
        if self.dlg:
            if self.cap_target == "stop":
                self.cfg["stop_key"] = key
            else:
                self.items[self.cap_target]["key"] = key
            self.commit()
            self.dlg.accept()

    def on_check(self, item):
        if item.column() == 0:
            self.items[item.row()]["enabled"] = item.checkState() == Qt.Checked
            self.commit()

    def test(self):
        r = self.selected()
        if r >= 0:
            self.ls.play(self.items[r]["path"], self.items[r].get("volume", 100))

    def remove(self):
        r = self.selected()
        if r >= 0:
            del self.items[r]
            self.commit()

    def on_toggle(self, on):
        self.cfg["enabled"] = on
        self.ls.enabled = on
        if self.tray:
            self.act.setChecked(on)
        self.toggle.setText(t("on") if on
                            else t("off"))
        self.toggle.setStyleSheet("background:#2e7d32;color:white;font-weight:bold;" if on
                                  else "background:#777;color:white;font-weight:bold;")
        save(self.cfg)

    def show_win(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def change_lang(self, i):
        self.cfg["lang"] = self.lang.itemData(i)
        self.restart()

    def restart(self):
        save(self.cfg)
        self.ls.alive = False
        self.ls.stop_all()
        self.ls.wait(1500)
        os.execv(sys.executable, [sys.executable] + [a for a in sys.argv if a != "--gizli"])

    # --- güncelleme ---
    def info(self, text):
        QMessageBox.information(self, "SesButonu", text)

    def busy(self, on, text=""):
        self.b_upd.setEnabled(not on)
        self.b_uninst.setEnabled(not on)
        self.msg.setText(text)

    def run_job(self, fn, on_done, on_fail):
        self.job = Job(fn, self)
        self.job.done.connect(on_done)
        self.job.failed.connect(on_fail)
        self.job.start()

    def check_update(self):
        kind = install_kind()
        if kind == "pacman":
            self.info(t("upd_pacman"))
            return
        if kind == "other" and not in_git_repo():
            self.info(t("upd_unsupported"))
            return
        self.busy(True, t("upd_checking"))
        self.run_job(fetch_remote, lambda res: self.on_remote(kind, res), self.on_upd_fail)

    def on_remote(self, kind, res):
        ver, src = res
        self.busy(False)
        if vtuple(ver) <= vtuple(__version__):
            self.msg.setText(t("upd_none").format(__version__))
            return
        ask = QMessageBox.question(self, "SesButonu", t("upd_ask").format(new=ver, cur=__version__),
                                   QMessageBox.Yes | QMessageBox.No)
        if ask != QMessageBox.Yes:
            return
        self.busy(True, t("upd_installing"))
        self.run_job(lambda: install_update(kind, src), self.on_updated, self.on_upd_fail)

    def on_updated(self, _):
        self.msg.setText(t("upd_done"))
        QTimer.singleShot(800, self.restart)

    def on_upd_fail(self, err):
        self.busy(False)
        self.msg.setText("⚠ " + t("upd_fail").format(err).split("\n")[0])
        self.info(t("upd_fail").format(err))

    # --- kaldırma ---
    def uninstall(self):
        kind = install_kind()
        if kind == "other":
            self.info(t("un_other"))
            return
        pkexec = kind == "pacman" and shutil.which("pkexec")
        if kind == "pacman" and not pkexec:
            self.info(t("un_manual"))
            return
        text = t("un_ask") + ("\n\n" + t("un_pkexec") if kind == "pacman" else "")
        box = QMessageBox(QMessageBox.Question, "SesButonu", text, QMessageBox.Yes | QMessageBox.No, self)
        box.setDefaultButton(QMessageBox.No)
        cb = QCheckBox(t("un_cfg"))
        box.setCheckBox(cb)
        box.exec()
        if box.clickedButton() != box.button(QMessageBox.Yes):
            return
        leftovers = [AUTOSTART_FILE] + ([os.path.dirname(CONFIG)] if cb.isChecked() else [])
        self.ls.stop_all()
        if kind == "local":
            self.finish_uninstall([APP_DIR, LAUNCHER, DESKTOP_FILE] + leftovers)
        else:
            self.busy(True, "…")
            self.run_job(pacman_remove, lambda _: self.finish_uninstall(leftovers), self.on_un_fail)

    def finish_uninstall(self, paths):
        wipe_later(paths)
        self.quit_app()

    def on_un_fail(self, err):
        self.busy(False)
        self.msg.setText("⚠ " + t("un_fail").format(err).split("\n")[0])
        self.info(t("un_fail").format(err))

    def quit_app(self):
        self.quitting = True
        self.close()

    def closeEvent(self, e):
        if self.tray and not self.quitting:
            e.ignore()
            self.hide()
            return
        if self.save_timer.isActive():
            save(self.cfg)
        self.ls.alive = False
        self.ls.stop_all()
        self.ls.wait(1500)
        e.accept()
        QApplication.quit()


def main():
    global LANG
    LANG = load().get("lang") or detect_lang()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    w = Win()
    if not (w.tray and "--gizli" in sys.argv):
        w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
