"""
2 画面目（もう一方のモニター）：推定マップ ＋ 姿勢 ＋ IMU の各軸グラフ

  ┌──────────────┬──────────────┐
  │                │ ロール ｜ ピッチ（ゲージ）│
  │                ├──────────────┤
  │  推定マップ      │ 加速度   前・左・上 [g]  │
  │ （フィールド全体）├──────────────┤
  │                │ 角速度   前・左・上 [°/s]│
  │                ├──────────────┤
  │                │ 地磁気   前・左・上 [uT] │
  └──────────────┴──────────────┘
  ・グラフは直近 10 秒。ロボットが 50 回/秒で測った値を、状態（10 回/秒）と一緒にまとめて受け取る
  ・軸はロボットに合わせた左手系：X+ = 左、Y+ = 前（進む向き）、Z+ = 上（空）。色は X 赤・Y 緑・Z 青
    角速度は「その軸まわり」：X（左右の軸）＋ = 前が下がる、Y（前後の軸）＋ = 左が上がる、Z（上下の軸）＋ = 左回り
    （ロボット側・CSV の中は今まで通り 前・左・上 の順。ここで並べ替えて表示するだけ）
  ・モニターが 2 つ以上なら、もう一方に全画面で出す。1 つならウィンドウで出す（F11 で全画面切替）
  ・× で閉じても最小化するだけ。操縦アプリを閉じると一緒に閉じる
"""

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from attitude_app import AttitudeScreen
from widgets import ImuGraph, Panel


class SecondWindow(QWidget):
    def __init__(self, map_panel):
        super().__init__()
        self.setWindowTitle("廃炉 制御系アプリ（2 画面目：マップ・姿勢・IMU）")
        self.quit = False
        self.attitude = AttitudeScreen(embedded=True, show_graph=False)
        self.attitude.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        xyz = ("X 左", "Y 前", "Z 上")
        self.g_acc = ImuGraph("加速度", "g", names=xyz, min_span=0.2)
        self.g_gyro = ImuGraph("角速度（軸まわり）", "°/s", names=("X 前下がり", "Y 左上がり", "Z 左回り"),
                               min_span=10.0, fmt="{:+.1f}")
        self.g_mag = ImuGraph("地磁気", "uT", names=xyz, min_span=20.0, fmt="{:+.1f}")
        self.graphs = [self.g_acc, self.g_gyro, self.g_mag]

        right = QVBoxLayout()
        right.setSpacing(10)
        right.addWidget(Panel("ロール ／ ピッチ姿勢", self.attitude), 4)
        graphs = QWidget()
        g_lay = QVBoxLayout(graphs)
        g_lay.setContentsMargins(0, 0, 0, 0)
        g_lay.setSpacing(6)
        for g in self.graphs:
            g_lay.addWidget(g, 1)
        right.addWidget(Panel("IMU 各軸（直近 10 秒・左手系　赤 X 左 ／ 緑 Y 前 ／ 青 Z 上）", graphs), 7)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)
        lay.addWidget(map_panel, 1)
        lay.addLayout(right, 1)

        t = QTimer(self)
        t.timeout.connect(lambda: [g.update() for g in self.graphs])
        t.start(50)                     # 20 回/秒で描き直す（データが来ていなくても線が流れる）

    def on_status(self, st):
        """ロボットの状態を受け取ったとき：姿勢と、IMU の生の値（まとめて届く）をグラフに足す"""
        self.attitude.on_status(st)
        raw = st.get("raw")
        if not raw or not raw.get("s"):
            return
        now, dt, rows = time.monotonic(), raw.get("dt", 0.02), raw["s"]
        for i, r in enumerate(rows):                      # 届いた分を、受け取った時刻から逆算して並べる
            t = now - (len(rows) - 1 - i) * dt
            # 届く順は 前・左・上 → 表示は X（左）・Y（前）・Z（上）
            self.g_acc.add(t, (r[1], r[0], r[2]))
            self.g_gyro.add(t, (r[4], r[3], r[5]))
            self.g_mag.add(t, (r[7], r[6], r[8]))

    def show_on_other_screen(self, app, main_window):
        screens = app.screens()
        here = main_window.screen() or app.primaryScreen()
        others = [sc for sc in screens if sc is not here]
        if others:
            g = others[0].availableGeometry()
            self.setGeometry(g)
            self.showFullScreen()
            self.windowHandle().setScreen(others[0])
            self.setGeometry(g)
        else:
            self.resize(1200, 700)
            self.show()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_F11:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def closeEvent(self, ev):
        if self.quit:
            ev.accept()
        else:
            ev.ignore()          # 操縦中にうっかり閉じないよう、最小化するだけ
            self.showMinimized()
