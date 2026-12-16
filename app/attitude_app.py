"""
姿勢表示アプリ（IMU のロール・ピッチを全画面で大きく出す）

  ・ロボット（robot_drive.py）から状態を受け取って表示するだけ。操縦はしない
    → 操縦アプリ（main.py）と同時に起動して、別の画面に出しておける
  ・左：ロール（後ろから見た傾き）　右：ピッチ（右横から見た傾き）　下：直近 20 秒のグラフ
  ・Esc / Q … 終了　　F11 … 全画面 ⇔ ウィンドウ　　Space … グラフを一時停止

起動: start_hairo.bat が操縦アプリと一緒に起動する（単独なら app フォルダで  python attitude_app.py）
      いつもウィンドウで出る（モニターが 2 つ以上なら、もう一方のモニターに）。F11 で全画面にもできる
"""

import collections
import json
import math
import socket
import sys
import threading
import time

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

import config

HISTORY_SEC = 20.0       # グラフに出す長さ [秒]
GRAPH_RANGE_DEG = 30.0   # グラフの縦軸 ±[度]（超えたら自動で広げる）
ROLL_LIMIT_DEG = 5.0     # ロールがこれを超えたら赤

BG = QColor("#0d0f12")
PANEL = QColor("#161a20")
LINE = QColor("#333a45")
TEXT = QColor("#e6ebf2")
MUTED = QColor("#7d8794")
ROLL_C = QColor("#3fb6ff")
PITCH_C = QColor("#f0b84a")
OK = QColor("#4cd08a")
NG = QColor("#e0605a")


def alpha(c, a):
    c = QColor(c)
    c.setAlphaF(a)
    return c


class Receiver(QObject):
    """ロボットに「見るだけ」の合図（watch）を送り続け、届いた状態を渡す"""
    status = Signal(dict)

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        sock, addr, last_watch = None, None, 0.0
        while True:
            if sock is None:
                try:
                    infos = socket.getaddrinfo(config.ROBOT_HOST, config.UDP_PORT, 0, socket.SOCK_DGRAM)
                    infos.sort(key=lambda i: 0 if i[0] == socket.AF_INET else 1)
                    fam, addr = infos[0][0], infos[0][4]
                    sock = socket.socket(fam, socket.SOCK_DGRAM)
                    sock.settimeout(0.2)
                except OSError:
                    time.sleep(2)
                    continue
            now = time.monotonic()
            if now - last_watch > 0.5:
                last_watch = now
                try:
                    sock.sendto(b'{"watch": 1}', addr)
                except OSError:
                    sock = None
                    continue
            try:
                data, _ = sock.recvfrom(65536)
                self.status.emit(json.loads(data.decode()))
            except (socket.timeout, ValueError):
                pass
            except OSError:
                time.sleep(0.5)
                sock = None


class AttitudeScreen(QWidget):
    def __init__(self, embedded=False, show_graph=True):
        super().__init__()
        self.show_graph = show_graph     # False：下のグラフを出さず、ゲージだけ（2 画面目は IMU の各軸グラフを別に出す）
        self.embedded = embedded         # True：操縦アプリの 2 画面目に埋め込む（Esc・F11 は効かない）
        self.setWindowTitle("hairo26 姿勢表示")
        self.roll = self.pitch = self.yaw = 0.0
        self.imu = False
        self.last_rx = 0.0
        self.paused = False
        self.hist = collections.deque()          # (時刻, ロール度, ピッチ度)
        self.t0 = time.monotonic()
        t = QTimer(self)
        t.timeout.connect(self.update)
        t.start(33)

    # --- 受信 ---
    def on_status(self, st):
        now = time.monotonic()
        self.last_rx = now
        self.imu = bool(st.get("imu", False))
        self.roll = st.get("roll", 0.0)
        self.pitch = st.get("pitch", 0.0)
        self.yaw = st.get("pose", [0, 0, 0])[2]
        if not self.paused:
            self.hist.append((now, math.degrees(self.roll), math.degrees(self.pitch)))
            while self.hist and now - self.hist[0][0] > HISTORY_SEC:
                self.hist.popleft()

    def keyPressEvent(self, e):
        k = e.key()
        if self.embedded:
            if k == Qt.Key.Key_Space:
                self.paused = not self.paused
            return
        if k in (Qt.Key.Key_Escape, Qt.Key.Key_Q):
            self.close()
        elif k == Qt.Key.Key_F11:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()
        elif k == Qt.Key.Key_Space:
            self.paused = not self.paused

    # --- 描画 ---
    def _font(self, size, bold=False):
        f = QFont()
        f.setPixelSize(max(8, int(size)))
        f.setBold(bold)
        return f

    def _gauge(self, p, r, title, deg, color, warn, draw_body, turn):
        p.setPen(QPen(LINE, 2))
        p.setBrush(PANEL)
        p.drawRoundedRect(r, 16, 16)
        u = min(r.width(), r.height())
        p.setPen(MUTED)
        p.setFont(self._font(u * 0.05))
        p.drawText(QRectF(r.x() + u * 0.04, r.y() + u * 0.02, r.width(), u * 0.08),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        # 大きな数字
        p.setPen(NG if warn else TEXT)
        p.setFont(self._font(u * 0.17, True))
        p.drawText(QRectF(r.x(), r.bottom() - u * 0.24, r.width(), u * 0.22),
                   Qt.AlignmentFlag.AlignCenter, f"{deg:+.1f}°")
        # 目盛り（-90〜+90 を 15° ごと）と水平線
        c = QPointF(r.center().x(), r.y() + (r.height() - u * 0.24) * 0.55)
        R = min(r.width() * 0.42, (r.height() - u * 0.24) * 0.45)
        p.setPen(QPen(LINE, 2, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(c.x() - R * 1.15, c.y()), QPointF(c.x() + R * 1.15, c.y()))
        p.setFont(self._font(u * 0.035))
        for a in range(-90, 91, 15):
            th = math.radians(a)
            for sgn in (-1, 1):
                d = QPointF(sgn * math.cos(th), math.sin(th))
                p1 = QPointF(c.x() + d.x() * R * 1.05, c.y() + d.y() * R * 1.05)
                p2 = QPointF(c.x() + d.x() * R * (1.12 if a % 45 == 0 else 1.09),
                             c.y() + d.y() * R * (1.12 if a % 45 == 0 else 1.09))
                p.setPen(QPen(MUTED, 2))
                p.drawLine(p1, p2)
        p.save()
        p.translate(c)
        p.rotate(turn * deg)          # 画面の回転は時計回りが＋
        col = NG if warn else color
        draw_body(p, R, col)
        p.restore()

    @staticmethod
    def _front(p, R, col):            # 後ろから見た姿：胴体と左右の車輪
        p.setPen(QPen(col, 4))
        p.setBrush(alpha(col, 0.25))
        p.drawRect(QRectF(-R * 0.6, -R * 0.28, R * 1.2, R * 0.56))
        p.setBrush(alpha(col, 0.55))
        for sx in (-1, 1):
            p.drawRoundedRect(QRectF(sx * R * 0.8 - R * 0.17, -R * 0.55, R * 0.34, R * 1.1), 8, 8)
        p.drawLine(QPointF(0, -R * 0.3), QPointF(0, -R * 0.75))
        p.setPen(QPen(col, 2))
        p.setFont(QFont())
        p.drawText(QRectF(-R, R * 0.6, R * 0.5, R * 0.2), Qt.AlignmentFlag.AlignLeft, "左")
        p.drawText(QRectF(R * 0.5, R * 0.6, R * 0.5, R * 0.2), Qt.AlignmentFlag.AlignRight, "右")

    @staticmethod
    def _side(p, R, col):             # 横：胴体・車輪・しっぽ。右が前
        p.setPen(QPen(col, 4))
        p.setBrush(alpha(col, 0.2))
        p.drawEllipse(QPointF(R * 0.2, 0), R * 0.55, R * 0.55)
        p.setBrush(alpha(col, 0.45))
        p.drawRect(QRectF(-R * 0.6, -R * 0.22, R * 1.3, R * 0.44))
        p.drawLine(QPointF(-R * 0.55, 0), QPointF(-R * 1.0, R * 0.55))
        p.drawLine(QPointF(R * 0.75, 0), QPointF(R * 1.05, 0))
        p.drawLine(QPointF(R * 1.05, 0), QPointF(R * 0.95, -R * 0.08))
        p.drawLine(QPointF(R * 1.05, 0), QPointF(R * 0.95, R * 0.08))

    def _graph(self, p, r):
        p.setPen(QPen(LINE, 2))
        p.setBrush(PANEL)
        p.drawRoundedRect(r, 16, 16)
        u = r.height()
        inner = r.adjusted(u * 0.12, u * 0.12, -u * 0.06, -u * 0.12)
        rng = GRAPH_RANGE_DEG
        if self.hist:
            rng = max(rng, max(max(abs(h[1]), abs(h[2])) for h in self.hist) * 1.1)
        y_of = lambda v: inner.center().y() - v / rng * inner.height() / 2
        now = self.hist[-1][0] if (self.paused and self.hist) else time.monotonic()
        x_of = lambda t: inner.right() - (now - t) / HISTORY_SEC * inner.width()
        p.setFont(self._font(u * 0.07))
        for v in (-rng, -rng / 2, 0, rng / 2, rng):
            y = y_of(v)
            p.setPen(QPen(LINE, 1, Qt.PenStyle.SolidLine if v == 0 else Qt.PenStyle.DotLine))
            p.drawLine(QPointF(inner.left(), y), QPointF(inner.right(), y))
            p.setPen(MUTED)
            p.drawText(QRectF(r.x(), y - u * 0.05, u * 0.11, u * 0.1),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{v:+.0f}")
        for i, col in ((1, ROLL_C), (2, PITCH_C)):
            path = QPainterPath()
            for k, h in enumerate(self.hist):
                pt = QPointF(x_of(h[0]), y_of(h[i]))
                path.moveTo(pt) if k == 0 else path.lineTo(pt)
            p.setPen(QPen(col, 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.setFont(self._font(u * 0.08, True))
        p.setPen(ROLL_C)
        p.drawText(QRectF(inner.left() + 8, r.y() + u * 0.01, 300, u * 0.11), Qt.AlignmentFlag.AlignLeft, "― ロール")
        p.setPen(PITCH_C)
        p.drawText(QRectF(inner.left() + 160, r.y() + u * 0.01, 300, u * 0.11), Qt.AlignmentFlag.AlignLeft, "― ピッチ")
        p.setPen(MUTED)
        p.setFont(self._font(u * 0.07))
        p.drawText(QRectF(inner.left(), r.bottom() - u * 0.11, inner.width(), u * 0.1),
                   Qt.AlignmentFlag.AlignRight,
                   f"直近 {HISTORY_SEC:.0f} 秒" + ("（一時停止中・Space で再開）" if self.paused else ""))

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), BG)
        m = min(w, h) * 0.02
        # 上の帯：接続・IMU の状態
        bar_h = h * 0.06
        alive = time.monotonic() - self.last_rx < 1.0
        if not alive:
            msg, col = f"ロボット（{config.ROBOT_HOST}）からの信号を待っています…", NG
        elif not self.imu:
            msg, col = "IMU のデータがありません（USB・起動時の調整中か確認）", NG
        else:
            msg, col = "IMU 受信中", OK
        p.setPen(col)
        p.setFont(self._font(bar_h * 0.45, True))
        p.drawText(QRectF(m, 0, w * 0.7, bar_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "● " + msg)
        p.setPen(MUTED)
        p.setFont(self._font(bar_h * 0.38))
        p.drawText(QRectF(0, 0, w - m, bar_h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"方位 {math.degrees(self.yaw):+.0f}°" + ("" if self.embedded else "　　Esc：終了　F11：全画面切替"))
        # ゲージ 2 つ
        gh = (h - bar_h) * (0.62 if self.show_graph else 1.0) - (0 if self.show_graph else m)
        gw = (w - m * 3) / 2
        rd, pd = math.degrees(self.roll), math.degrees(self.pitch)
        dim = 1.0 if alive and self.imu else 0.4
        p.setOpacity(dim)
        self._gauge(p, QRectF(m, bar_h, gw, gh), "ロール（後ろから見た傾き・左が上がると ＋）", rd, ROLL_C,
                    abs(rd) > ROLL_LIMIT_DEG, self._front, -1)
        self._gauge(p, QRectF(m * 2 + gw, bar_h, gw, gh), "ピッチ（右横から見た傾き・前が下がると ＋）", pd, PITCH_C,
                    False, self._side, 1)
        p.setOpacity(1.0)
        if self.show_graph:
            self._graph(p, QRectF(m, bar_h + gh + m, w - m * 2, h - bar_h - gh - m * 2))
        p.end()


def main():
    app = QApplication(sys.argv)
    win = AttitudeScreen()
    rx = Receiver()
    rx.status.connect(win.on_status)
    rx.start()
    # いつもウィンドウで出す（全画面にしたいときは F11）。モニターが 2 つ以上なら、もう一方のモニターに出す
    screens = app.screens()
    others = [sc for sc in screens if sc is not app.primaryScreen()]
    win.resize(960, 600)
    if others:
        g = others[0].availableGeometry()
        win.move(g.x() + (g.width() - 960) // 2, g.y() + (g.height() - 600) // 2)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
