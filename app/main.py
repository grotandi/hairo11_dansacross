"""
廃炉 制御系アプリ（Windows 用）

  画面・コントローラー : この PC（Python + PySide6 + SDL3）
  推定・制御           : ロボット側の ROS2（rosbridge 経由でやり取り）

起動:  python main.py
"""

import math
import os
import subprocess
import sys
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QGridLayout, QHBoxLayout, QLabel, QMainWindow, QVBoxLayout,
                               QStackedWidget, QWidget)

import config
from camera import CameraStream
from gamepad import Gamepad
from ros_link import RosLink
from udp_link import UdpLink
from rviz_launcher import RvizLauncher
from operator_state import OperatorState
from sounds import Sounds
from second_window import SecondWindow
from widgets import (AttitudeNumbers, CameraView, CheatSheet, ControllerView, MapView, MenuSelect, Panel, PoseSelectView, PowerView, StairView, StatusPanel,
                     Terminal, TimerView, small_button)

STYLE = """
QMainWindow, QWidget { background: #14171c; color: #d8dde5;
    font-family: "Yu Gothic UI", "Meiryo", "Segoe UI"; font-size: 10pt; }
#topbar { background: #1d2128; border-bottom: 1px solid #333a45; }
#appTitle { font-size: 13pt; font-weight: 600; }
#chip { border: 1px solid #333a45; border-radius: 10px; padding: 2px 10px; color: #7d8794; }
#chip[ok="true"] { color: #d8dde5; border-color: #4cd08a; }
#panel { background: #1d2128; border: 1px solid #333a45; border-radius: 10px; }
#panel QWidget { background: transparent; }
#panelTitle { font-weight: 600; }
#muted { color: #7d8794; }
#timer { font-family: Consolas; font-size: 18pt; }
#panel #terminal { background: #0d0f12; border: none; border-radius: 6px;
    font-family: Consolas; font-size: 9pt; padding: 4px; }
QPushButton#small { background: transparent; color: #7d8794; border: 1px solid #333a45;
    border-radius: 6px; padding: 2px 10px; }
QPushButton#small:hover { color: #d8dde5; }
"""


class Chip(QLabel):
    """上部バーの状態表示（● コントローラー：接続中 など）"""

    def __init__(self, name):
        super().__init__()
        self.name = name
        self.setObjectName("chip")
        self.set(False, "未接続")

    def set(self, ok, text):
        if getattr(self, "_last", None) == (ok, text):
            return                       # 変わっていなければ何もしない（毎回描き直さない）
        self._last = (ok, text)
        color = "#4cd08a" if ok else "#e0605a"
        self.setText(f'<span style="color:{color}">●</span> {self.name}：{text}')
        self.setProperty("ok", ok)
        self.style().unpolish(self)
        self.style().polish(self)


class AspectLock(QObject):
    """パネルの中の映像の枠を 4:3 に保つ（映像の横・上下に黒い余白を作らない）
    by="height"：高さに合わせて幅の上限を決める（メインカメラ）
    by="width" ：幅に合わせて高さの上限を決める（サブカメラ）"""

    def __init__(self, panel, body, by, aspect=4 / 3):
        super().__init__(panel)
        self.panel, self.body, self.by, self.aspect = panel, body, by, aspect
        panel.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self._apply)                 # 中身の配置が済んでから測る
        return False

    def _apply(self):
        ow = self.panel.width() - self.body.width()           # 枠・見出しの分
        oh = self.panel.height() - self.body.height()
        if self.body.width() <= 0 or self.body.height() <= 0:
            return
        if self.by == "height":
            m = max(200, int((self.panel.height() - oh) * self.aspect) + ow)
            if m != self.panel.maximumWidth():
                self.panel.setMaximumWidth(m)
        else:
            m = max(120, int((self.panel.width() - ow) / self.aspect) + oh)
            if m != self.panel.maximumHeight():
                self.panel.setMaximumHeight(m)


class MainWindow(QMainWindow):
    _log_from_thread = Signal(str, str)       # 裏のスレッドからログを出す（記録のコピーなど）

    def __init__(self):
        super().__init__()
        self.setWindowTitle("廃炉 制御系アプリ")
        self.resize(1536, 816)       # ノートPC（1920×1080・拡大 125% → 1536×864）。起動時は最大化して画面いっぱいに出す

        # ---------- 各パネル ----------
        self.chip_pad = Chip("コントローラー")
        self.chip_robot = Chip("仮想ロボット" if config.SIM_MODE else "ロボット")
        self.main_cam = CameraView("NO SIGNAL\n（ロボット接続後に表示）")
        self.sub_cam = CameraView()
        self.timer_view = TimerView()
        self.power_view = PowerView()
        self.att_nums = AttitudeNumbers()
        self.stair_view = StairView()
        self.map_view = MapView(whole=True)          # 2 画面目：フィールド全体
        self.terminal = Terminal()
        self.pad_view = ControllerView()
        self.status_view = StatusPanel()
        self.pose_view = PoseSelectView()
        self.cheat = CheatSheet()
        self.menu_select = MenuSelect(self._menu_pick)    # Menu の次の場面を選ぶプルダウン（早見表の上。12/7）
        # メインカメラの枠は、位置補正中だけ上からのマップに切り替える
        self.main_stack = QStackedWidget()
        self.main_stack.addWidget(self.main_cam)
        self.main_stack.addWidget(self.pose_view)
        self.op = OperatorState()

        timer_reset = small_button("開始 ／ リセット")      # タイマーは画面のボタンで（L4 は自動の動き用に空けた）
        timer_reset.clicked.connect(self._timer_button)
        # 推定マップ：2D（上から見た図）。config.py の USE_3D_VIEW = True にすると 3D も出せる（重い）
        self.view3d, view3d_error = None, ""
        if config.USE_3D_VIEW:
            import view3d
            self.view3d, view3d_error = view3d.make_view()
        self.map_stack = QStackedWidget()
        if self.view3d is not None:
            self.map_stack.addWidget(self.view3d)
        self.map_stack.addWidget(self.map_view)
        self.map_stack.setCurrentWidget(self.map_view)   # 2D から（整地の確かめは 2D の方が見やすい）
        map_btns = QWidget()
        mb = QHBoxLayout(map_btns)
        mb.setContentsMargins(0, 0, 0, 0)
        mb.setSpacing(6)
        flat_btn = small_button("整地 ⇄ 全体")

        def _toggle_flat():
            self.map_view.flat = not self.map_view.flat
            self.map_stack.setCurrentWidget(self.map_view)
            self.map_view.update()
        flat_btn.clicked.connect(_toggle_flat)
        trail_btn = small_button("軌跡を消す")
        trail_btn.clicked.connect(lambda: (self.map_view.trail.clear(), self.map_view.update()))
        mb.addWidget(flat_btn)
        mb.addWidget(trail_btn)
        if self.view3d is not None:
            map_toggle = small_button("2D / 3D")
            map_toggle.clicked.connect(lambda: self.map_stack.setCurrentIndex(
                (self.map_stack.currentIndex() + 1) % self.map_stack.count()))
            mb.addWidget(map_toggle)
        map_toggle = map_btns

        log_clear = small_button("クリア")
        log_clear.clicked.connect(self.terminal.clear)
        stick_zero = small_button("スティック0点合わせ")
        stick_zero.clicked.connect(self._zero_sticks)

        # ---------- 1 画面目（操縦） ----------
        #   ┌──────────┬────────┬────┬──────┐
        #   │ 早見表 ｜ │コントローラー状態│タイマー│ラズパイ電圧│
        #   │ 階段・状態 ├───────────┴────┬─┴─────┤
        #   │           │                    │ サブカメラ │
        #   ├──────────┤  メインカメラ（4:3）  ├───────┤
        #   │コントローラー│                    │ターミナル│
        #   └──────────┴──────────────┴───────┘
        chips = QWidget()
        chips.setObjectName("topbar")
        ch_lay = QVBoxLayout(chips)
        ch_lay.setContentsMargins(12, 6, 12, 6)
        ch_lay.setSpacing(4)
        ch_lay.addWidget(self.chip_pad)
        ch_lay.addWidget(self.chip_robot)
        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        top_row.addWidget(chips, 3)
        top_row.addWidget(Panel("タイマー", self.timer_view, timer_reset), 4)
        top_row.addWidget(Panel("姿勢（＋：左上がり／前下がり／左回り）", self.att_nums), 5)
        top_row.addWidget(Panel("ラズパイ電圧", self.power_view), 2)

        # メインカメラは映像と同じ 4:3 の幅にして（横の黒い余白をなくす）、余った横幅にサブカメラとターミナルを縦に並べる
        main_panel = Panel("メインカメラ", self.main_stack)
        sub_panel = Panel("サブカメラ", self.sub_cam)
        self._locks = [AspectLock(main_panel, self.main_stack, by="height"),
                       AspectLock(sub_panel, self.sub_cam, by="width")]
        side = QVBoxLayout()
        side.setSpacing(10)
        # サブカメラは横幅いっぱい（4:3 の高さの上限まで）を先に取り、残りをターミナルに
        side.addWidget(sub_panel, 100)
        term_panel = Panel("ターミナル", self.terminal, log_clear)
        term_panel.setMinimumHeight(120)
        side.addWidget(term_panel, 1)
        middle = QHBoxLayout()
        middle.setSpacing(10)
        middle.addWidget(main_panel, 3)
        middle.addLayout(side, 1)

        left = QVBoxLayout()
        left.setSpacing(10)
        left.addLayout(top_row, 0)
        left.addLayout(middle, 1)

        right = QVBoxLayout()
        right.setSpacing(10)
        # 早見表の枠に、階段モードの様子と機能の状態もまとめる（左：早見表 ｜ 右：階段モード → 機能の状態）
        info = QWidget()
        info_lay = QHBoxLayout(info)
        info_lay.setContentsMargins(0, 0, 0, 0)
        info_lay.setSpacing(10)
        cheat_col = QVBoxLayout()
        cheat_col.setSpacing(6)
        cheat_col.addWidget(self.menu_select, 0)
        cheat_col.addWidget(self.cheat, 1)
        info_lay.addLayout(cheat_col, 1)
        state_col = QVBoxLayout()
        state_col.setSpacing(8)
        state_col.addWidget(self.stair_view, 0)
        state_col.addWidget(self.status_view, 1)
        info_lay.addLayout(state_col, 1)
        right.addWidget(Panel("各操縦ボタン 早見表 ／ 階段モード ／ 機能の状態", info), 16)
        right.addWidget(Panel("コントローラー", self.pad_view, stick_zero), 7)

        body = QHBoxLayout()
        body.setContentsMargins(10, 10, 10, 10)
        body.setSpacing(10)
        body.addLayout(right, 2)          # 早見表・コントローラーは左端に。メインカメラが真ん中に来る
        body.addLayout(left, 5)
        root = QWidget()
        root.setLayout(body)
        self.setCentralWidget(root)

        # ---------- 2 画面目：推定マップ（フィールド全体） ＋ ロール・ピッチ姿勢 ----------
        self.second = SecondWindow(Panel("推定マップ", self.map_stack, map_toggle))

        self.terminal.log("アプリ起動")
        try:
            import field_geometry
            side = field_geometry.model.start_pipe
            if config.HAIRO_MODE == "match":
                self.terminal.log("本番：スタートの配管（ペネ）は" + ("左" if side == "left" else "右")
                                  + "（start_hairo.bat で L／R）。ペネを出て平らな所で RB（初期位置取り）")
            else:
                self.terminal.log("練習：平らな所で RB を押すと初期位置取り（推定マップは 1 m 四方の平地）")
        except Exception:
            pass
        if view3d_error:
            self.terminal.log(view3d_error + "（2D表示を使います）", "warn")

        # ---------- 音（app/sounds.py） ----------
        self.sound = Sounds(self.terminal.log) if config.SOUND_ENABLED else None
        self._match_end_played = False

        # ---------- コントローラー ----------
        self.pad = Gamepad()
        if self.pad.error:
            self.terminal.log(self.pad.error, "err")
        self._prev_x = False

        # ---------- WSL 側（RViz、シミュレーションなら仮想ロボットも）を一緒に起動 ----------
        self.rviz = RvizLauncher(self.terminal.log)
        self.rviz.start()
        if config.ROBOT_LINK == "udp":
            self.terminal.log("ロボットに直接つなぎます（UDP。ロボット側は robot_drive.py）"
                              + ("  ※ PC だけで確認中（UDP_TEST_LOCAL）" if config.UDP_TEST_LOCAL else ""), "info")
        elif config.SIM_MODE:
            self.terminal.log("シミュレーションモード：仮想ロボットにつなぎます（config.py の SIM_MODE）", "warn")

        # ---------- ロボット（ROS2 / rosbridge） ----------
        self.ros = UdpLink() if config.ROBOT_LINK == "udp" else RosLink()
        self.ros.log_received.connect(self.terminal.log)
        self._log_from_thread.connect(self.terminal.log)
        self._robot_csv = None
        # ロボットの記録（CSV）を 30 秒ごとに PC の logs にコピー（非常停止を押さなくても手元に最新がある）
        self._log_timer = QTimer(self)
        self._log_timer.timeout.connect(lambda: self._fetch_log(quiet=True) if self.ros.connected else None)
        self._log_timer.start(30000)
        if hasattr(self.ros, "status_received"):
            self.ros.status_received.connect(lambda st: setattr(self, "_robot_csv", st.get("csv") or self._robot_csv))
            self.ros.status_received.connect(self._check_power)
            self.ros.status_received.connect(self._sync_estop)
            self.ros.status_received.connect(self.menu_select.set_robot)
            self.ros.status_received.connect(self.second.on_status)
            self.ros.status_received.connect(self.map_view.set_pitch)
            self.ros.status_received.connect(lambda st: self.power_view.set_power(st.get("power")))
            self.ros.status_received.connect(self.att_nums.set_status)
        self.ros.connection_changed.connect(lambda ok: None if ok else self.power_view.set_power(None))
        self.ros.connection_changed.connect(lambda ok: None if ok else self.att_nums.set_status(None))
        self.ros.connection_changed.connect(
            lambda ok: self.chip_robot.set(ok, "接続中" if ok else "未接続"))
        self.loc = None
        if config.LOCALIZER and hasattr(self.ros, "status_received"):
            try:
                from localizer import Localizer
                import field_geometry
                self.loc = Localizer(field_geometry.model)
            except Exception as e:                  # 地図が読めなくても操縦はできるように
                self.terminal.log(f"自己位置推定を使えません（{e}）。車輪とジャイロの位置を出します", "warn")
        if self.loc is not None:
            self.ros.status_received.connect(self._on_status_loc)
            self.ros.connection_changed.connect(lambda ok: self.loc.resync() if ok else None)
        else:
            self.ros.pose_received.connect(self.map_view.set_pose)
        if self.view3d is not None:
            self.ros.pose3d_received.connect(self.view3d.set_pose)
            self.ros.joints_received.connect(self.view3d.set_joints)
        if hasattr(self.ros, "status_received"):
            self.ros.status_received.connect(self.stair_view.set_robot)
        self.ros.connection_changed.connect(lambda ok: None if ok else self.stair_view.set_robot(None))
        if hasattr(self.ros, "status_received"):
            self.ros.status_received.connect(self.status_view.set_heading)
        self.ros.connection_changed.connect(lambda ok: None if ok else self.status_view.set_heading(None))
        self.ros.connection_changed.connect(lambda ok: self._play("robot_on" if ok else "robot_off"))
        self._robot_ok = False
        self.ros.connection_changed.connect(self._on_robot_link)
        self.ros.start()

        # ---------- カメラ ----------
        self.cams = []
        for name, which, topic in [("メインカメラ", "main", config.MAIN_CAMERA_TOPIC),
                                   ("サブカメラ", "sub", config.SUB_CAMERA_TOPIC)]:
            url = config.camera_url(topic)
            if not url:
                continue
            cam = CameraStream(name, url)
            cam.frame_ready.connect(lambda img, w=which: self._view_for(w).set_image(img))
            cam.status_changed.connect(
                lambda ok, msg, w=which: self._on_camera_status(w, ok, msg))
            cam.start()
            self.cams.append(cam)

        # ---------- 周期処理 ----------
        self.fast = QTimer(self)                  # コントローラー読み取り・画面更新 (約120Hz)
        self.fast.timeout.connect(self._update_fast)
        self.fast.start(8)
        self.joy_timer = QTimer(self)             # /joy 送信
        self.active_pad = self.pad.state
        self.joy_timer.timeout.connect(
            lambda: self.ros.publish_joy(self.active_pad,
                                         stopped=self.op.estop or self.op.pose_mode))
        self.joy_timer.start(int(1000 / config.JOY_RATE_HZ))

    # -----------------------------------------------------------------
    def _update_fast(self):
        now = time.perf_counter()
        dt = min(0.1, now - getattr(self, "_last_tick", now))
        self._last_tick = now
        changed = self.pad.poll()
        while getattr(self.pad, "notes", None):
            self.terminal.log(self.pad.notes.pop(0))
        st = self.pad.state
        # ボタンを押した・離したをファイルにだけ残す（画面は流さない。2026-12-03）
        pressed = {k for k, v in st.buttons.items() if v} if st.connected else set()
        prev = getattr(self, "_prev_pressed", set())
        if pressed != prev:
            on, off = sorted(pressed - prev), sorted(prev - pressed)
            self.terminal.file_only("ボタン " + " ".join(["+" + k for k in on] + ["-" + k for k in off]))
            self._prev_pressed = pressed
        if changed:
            self._play("pad_on" if st.connected else "pad_off")
            self._update_bgm()
            if self._steam_running():
                self.terminal.log("Steam が起動しています。Steam がコントローラーの入力を横取りすることがあるので、"
                                  "動かないときは Steam を終了してください（タスクトレイの Steam → 終了）", "warn")
            if st.connected:
                others = [n for _i, n in self.pad.list_pads() if n != st.name]
                self.terminal.log(f"コントローラー接続: {st.name}（スティックの0点を合わせました）"
                                  + (f"　ほかに見えている機器: {', '.join(others)}" if others else ""))
            else:
                self.terminal.log("コントローラー切断：つなぎ直すまで、ロボットには「何も押していない」を送ります", "warn")
        # コントローラーが無いときは未接続（スティック 0・ボタンなしの状態がそのまま送られる → ロボットは止まる）
        if not st.connected:
            self.chip_pad.set(False, "未接続")
        elif not st.active:
            self.chip_pad.set(False, "接続中（入力なし：電源を確認）")   # ケーブルや受信機だけ見えていて、本体の電源が切れているとき
        else:
            self.chip_pad.set(True, f"接続中（{st.name[:18]}）")
        self.active_pad = st

        t0 = self.timer_view.t0
        if (config.MATCH_SEC and t0 is not None and not self._match_end_played
                and time.perf_counter() - t0 >= config.MATCH_SEC):
            self._match_end_played = True
            self._play("end")
            self.terminal.log(f"競技時間（{config.MATCH_SEC} 秒）が終わりました", "warn")

        # 各機能の ON/OFF（ボタンの割り当ては operator_state.py）
        swapped_before = self.op.camera_swapped
        pose_before = self.op.pose_mode
        estop_before = self.op.estop
        for msg, level in self.op.update(st):
            self.terminal.log(msg, level)
        if self.op.estop and not estop_before:
            self._fetch_log()                           # 非常停止を押したら、ロボットの記録（CSV）を PC にコピー
        self._update_bgm()                               # 階段（上）に入った・出たで曲を切り替える
        if self.op.camera_swapped != swapped_before:
            self.main_cam.clear()
            self.sub_cam.clear()

        # 位置補正：R4 で開く → スティックで選ぶ → R4 で決定
        if self.op.pose_mode and not pose_before:
            mv = self.map_view
            self.pose_view.begin(mv.x, mv.y, mv.yaw, mv.valid)
            self.main_stack.setCurrentWidget(self.pose_view)
        if self.op.pose_mode:
            a = st.axes
            self.pose_view.move(a.get("LX", 0.0), a.get("LY", 0.0), a.get("RX", 0.0), dt)
        elif pose_before:
            self.main_stack.setCurrentWidget(self.main_cam)
        if self.op.pose_confirmed:
            pv = self.pose_view
            self.ros.publish_set_pose(pv.cx, pv.cy, pv.cyaw)
            if self.loc is not None:
                self.loc.reset(pv.cx, pv.cy, pv.cyaw)
                self._show_loc()

        self.pad_view.set_state(st)
        self.status_view.set_state(self.op, self.ros.connected)
        self.stair_view.set_op(self.op.stair_mode)
        self.timer_view.tick()

    @staticmethod
    def _steam_running():
        """Windows で Steam（steam.exe）が動いているか"""
        if sys.platform != "win32":
            return False
        try:
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq steam.exe", "/NH"], capture_output=True, timeout=2,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return b"steam.exe" in r.stdout.lower()
        except (OSError, subprocess.SubprocessError):
            return False

    def _sync_estop(self, st):
        """非常停止（X で ON／OFF）はアプリとロボットで別々に切り替わるので、食い違いが 0.5 秒続いたらロボットに合わせる
        （X を押した瞬間にロボットへ届かなかった、などのずれ直し。ロボットの状態が正）"""
        if "estop" not in st:
            return
        robot = bool(st["estop"])
        now = time.monotonic()
        if robot == self.op.estop:
            self._estop_diff = None
            return
        if getattr(self, "_estop_diff", None) is None:
            self._estop_diff = now
        elif now - self._estop_diff > 0.5:
            events = []
            self.op.set_estop(robot, events, why="ロボットに合わせた")
            for msg, level in events:
                self.terminal.log(msg, level)
            self._estop_diff = None

    def _check_power(self, st):
        """ラズパイの電圧が下がったら（4.85 V 未満・電圧不足）、音で知らせる（下がった瞬間に 1 回）"""
        pw = st.get("power") or {}
        v = pw.get("v5")
        low = bool(pw.get("uv_now")) or (v is not None and v < 4.85)
        if low and not getattr(self, "_power_low", False):
            self._play("lost")
        self._power_low = low

    def _fetch_log(self, quiet=False, wait=False):
        """ロボットの今の記録（CSV）を ../logs にコピーする（裏で。終わったらログに出す）
        quiet：うまくいったときは何も出さない（30 秒ごとの自動コピー）。wait：終わるまで待つ（アプリを閉じるとき）"""
        name = getattr(self, "_robot_csv", None)
        if config.ROBOT_LINK != "udp" or not name:
            return
        import subprocess
        import threading
        dest = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
        os.makedirs(dest, exist_ok=True)
        src = f"robot@{config.ROBOT_HOST}:~/hairo26_logs/{name}"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        def run():
            try:
                r = subprocess.run(["scp", "-q", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
                                    "-o", "ConnectTimeout=3", src, dest],
                                   capture_output=True, timeout=30, creationflags=flags)
                ok = r.returncode == 0
            except Exception:
                ok = False
            if ok and quiet:
                self._fetch_warned = False
                return
            if not ok and quiet and getattr(self, "_fetch_warned", False):
                return                                  # 自動コピーの失敗は 1 回だけ知らせる
            self._fetch_warned = not ok
            self._log_from_thread.emit(f"記録をコピーしました：logs\\{name}" if ok
                                       else f"記録をコピーできませんでした（{name}）", "info" if ok else "warn")
        if wait:
            run()
            return
        threading.Thread(target=run, daemon=True).start()

    def _menu_pick(self, n):
        """プルダウンで Menu の次の場面を選んだ"""
        if hasattr(self.ros, "publish_menu_set"):
            self.ros.publish_menu_set(n)
        names = getattr(config, "MENU_SCENES", [])
        self.terminal.log("Menu：次に押したときの場面を %d（%s）にしました" % (n, names[n - 1] if 0 < n <= len(names) else "?"))

    def _start_pose(self):
        """最初の初期位置取りが終わったときの、地図の上の位置と向き。本番：ペネの先端（出口）に後ろ向き。練習：原点"""
        if config.HAIRO_MODE != "match":
            return (0.0, 0.0, 0.0)
        try:
            import field_geometry
            pipe = [p for p in field_geometry.model.pipes if abs(p["y"]) < 1e-6][0]
            x = float(pipe["x1"]) - config.START_REAR_M
        except Exception:
            x = 1.31 - config.START_REAR_M
        # Menu の場面 1（ペネから後退してから RB）なら、その分だけフィールド側へ（後ろ向きなので +x）
        x += float(getattr(self, "_start_back", 0.0) or 0.0)
        return (x, 0.0, math.radians(config.START_YAW_DEG))

    def _on_status_loc(self, st):
        """ロボットの status → 自己位置推定 → 2D マップ（と、記録 logs/map_*.csv）"""
        origin = st.get("origin")
        self._start_back = st.get("start_back", 0.0)
        if origin is not None and origin != getattr(self, "_origin", None):
            if origin > 0 and getattr(self, "_origin", None) is not None:
                pose = self._start_pose()                # 最初の初期位置取りが終わった：本番はペネの先端・後ろ向き
                self.loc.reset(*pose)
                if pose != (0.0, 0.0, 0.0):
                    self.ros.publish_set_pose(*pose, home=True)   # ロボットの位置・向きも合わせる（LB の「最初の向き」もこれに）
                    self.terminal.log("推定マップ：ロボットをペネの先端・後ろ向き（x=%.2f m、向き %.0f°）に置きました"
                                      % (pose[0], math.degrees(pose[2])))
                self.map_view.trail = []
            self._origin = origin
        self.loc.update(st)
        self._show_loc()
        self._log_map(st)

    def _log_map(self, st):
        """2D マップに出している位置推定を CSV に残す
        初期位置取り（その場で 1 回転ずつ）が終わったところから、新しいファイルに書く（RB でやり直すと次のファイル）"""
        hstate = (st.get("heading") or {}).get("state")
        prev, self._map_hstate = getattr(self, "_map_hstate", None), hstate
        if hstate == "done" and prev in ("left", "right"):
            if getattr(self, "_map_fp", None):
                self._map_fp.close()
            try:
                dest = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
                os.makedirs(dest, exist_ok=True)
                path = os.path.join(dest, time.strftime("map_%Y%m%d_%H%M%S.csv"))
                self._map_fp = open(path, "w", encoding="utf-8", buffering=1)
                self._map_fp.write("time,t,x,y,yaw_deg,spread,z,lost,odom_x,odom_y,roll,pitch,mode,stair,blocked,robot_csv\n")
                self._map_t0 = time.time()
                self.terminal.log(f"位置推定を記録します：logs\\{os.path.basename(path)}")
            except OSError as e:
                self._map_fp = None
                self.terminal.log(f"位置推定を記録できません：{e}", "warn")
        fp = getattr(self, "_map_fp", None)
        if fp is None:
            return
        L = self.loc
        ox, oy, _ = st.get("pose", [0.0, 0.0, 0.0])
        mode = "estop" if st.get("estop") else "normal"
        fp.write("%s,%.2f,%.3f,%.3f,%.1f,%.3f,%.3f,%d,%.3f,%.3f,%.1f,%.1f,%s,%s,%d,%s\n" % (
            time.strftime("%H:%M:%S"), time.time() - self._map_t0, L.est_x, L.est_y, math.degrees(L.est_yaw),
            L.spread, L.est_z, int(L.lost), ox, oy, math.degrees(st.get("roll", 0.0)),
            math.degrees(st.get("pitch", 0.0)), mode, st.get("stair_mode") or "-",
            int(bool((st.get("motion") or {}).get("blocked"))), st.get("csv") or ""))

    def _show_loc(self):
        L = self.loc
        self.map_view.set_pose(L.est_x, L.est_y, L.est_yaw)
        self.map_view.set_particles(L.sample(), L.spread, L.est_z, L.lost)

    def _play(self, name):
        if self.sound is not None:
            self.sound.play(name)

    def _on_robot_link(self, ok):
        self._robot_ok = ok
        self._update_bgm()

    def _update_bgm(self):
        """音（sounds.py）
          動けるようになった（起動・復帰）→ boot（ピッピッピッピ）
          動けなくなった（非常停止・ロボット切断・コントローラー切断）→ lost（ピー　ピー）。BGM は止める
          階段（上）に入った → stair_up（ぶー　ぶー　ぶー）／ 階段（下）に入った → stair_down（ブッブッブッブ）
          動ける間は bgm.wav をくり返し流す（置いてあれば）"""
        if self.sound is None:
            return
        can_move = self._robot_ok and self.pad.state.connected and not self.op.estop
        was = getattr(self, "_can_move", False)
        self._can_move = can_move
        stair = self.op.stair_mode if can_move else ""
        stair_was = getattr(self, "_stair_was", "")
        self._stair_was = stair
        if not can_move:
            if was:
                self._play("lost")
            self.sound.set_bgm(None)
            return
        if not was:
            self._play("boot")
        if stair != stair_was and stair in ("up", "down"):
            self._play("stair_" + stair)
        self.sound.set_bgm("normal")

    def _zero_sticks(self):
        self.pad.calibrate()
        self.terminal.log("スティックの0点合わせ（スティックに触らないでください）")

    def _view_for(self, which):
        """カメラ切り替え（十字キー左）を考えて、映像を出す枠を選ぶ"""
        if self.op.camera_swapped:
            which = "sub" if which == "main" else "main"
        return self.main_cam if which == "main" else self.sub_cam

    def _on_camera_status(self, which, ok, msg):
        self.terminal.log(msg, "info" if ok else "warn")
        if not ok:
            self._view_for(which).clear()

    def _timer_button(self):
        """タイマー：待機中なら開始、計測中ならリセット"""
        starting = self.timer_view.t0 is None
        if not starting and not self._match_end_played:
            self._play("end")                         # 競技時間を決めていないときは、リセットで「終了です」
        self.terminal.log(self.timer_view.press_x())
        if starting:
            self._play("start")
        self._match_end_played = False

    def _reset_timer(self):
        self.timer_view.reset()
        self.terminal.log("タイマーをリセット")

    def closeEvent(self, ev):
        for c in self.cams:
            c.close()
        self.ros.close()
        self.pad.close()
        self.rviz.stop()
        self._fetch_log(quiet=True, wait=True)          # 閉じる前に、ロボットの記録（CSV）の最新を PC にコピー
        self.second.quit = True
        self.second.close()
        super().closeEvent(ev)


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    w = MainWindow()
    w.showMaximized()                # 画面（タスクバーを除いた広さ）いっぱいに出す
    w.second.show_on_other_screen(app, w)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
