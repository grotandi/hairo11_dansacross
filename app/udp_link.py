"""
ロボット（ラズパイ）との通信 ― UDP（ROS2 なし）

  PC → ロボット : コントローラーの状態（JSON）を 1 秒に JOY_RATE_HZ 回
                  {"axes": {"LX":..,"LY":..,...}, "buttons": {"A":0/1,...}}  ※ スティックは左・上が ＋
                  位置補正のときだけ "set_pose": [x, y, yaw] を付ける。終了時は {"stop": true}
                  起動直後は "zero_imu": 1 を付ける（IMU の今の角度を 0° にする）
  ロボット → PC : 状態（JSON）を 1 秒に 10 回
                  モード、各モーターの出力、車輪を回した分から計算した位置・関節、ログ

ロボット側は robot/robot_drive.py。RosLink（rosbridge）と同じ形で使えるようにしてある。
"""

import json
import math
import socket
import threading
import time

from PySide6.QtCore import QObject, Signal

import config

KEEPALIVE_SEC = 0.1         # 画面の処理が詰まって送信が遅れたら、この間隔で最後の入力を送り直す（裏のスレッドで）
KEEPALIVE_MAX = 1.0         # ただし最後の新しい入力からこの秒数まで（それ以上はロボット側の安全停止に任せる）
RECONNECT_SEC = 2.0    # 切れている間、この間隔でロボットのアドレスを調べ直す（信号自体は 1 秒に約 30 回送り続けている）


def resolve(host, port):
    """ホスト名をアドレスに変換する。IPv4 があれば IPv4 を優先（IPv6 の fe80:: は届かないことがある）"""
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_DGRAM)
    infos.sort(key=lambda i: 0 if i[0] == socket.AF_INET else 1)
    family, _, _, _, sockaddr = infos[0]
    return family, sockaddr


class UdpLink(QObject):
    connection_changed = Signal(bool)
    pose_received = Signal(float, float, float)
    pose3d_received = Signal(float, float, float, float, float, float, float)
    joints_received = Signal(list, list)
    log_received = Signal(str, str)
    status_received = Signal(dict)

    def __init__(self):
        super().__init__()
        self.connected = False
        self._sock = None
        self._addr = None
        self._stop = False
        self._last_status = 0.0
        self._set_pose = None
        self._zero_imu = True         # 起動して最初につながったとき、IMU の角度を 0° にしてもらう（返事が来るまで付け続ける）
        self._last_msg = None         # 最後に送った入力（送り直し用。set_pose などは含めない）
        self._last_fresh = 0.0
        self._last_send = 0.0
        self.stall_max = 0.0          # 送信の間が空いた最大の秒数（画面の処理が詰まった目安）

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        threading.Thread(target=self._keepalive, daemon=True).start()

    def _keepalive(self):
        """画面の処理が詰まって publish_joy が呼ばれない間も、最後の入力を送り続ける（ロボットが「信号が途切れた」で止まらないように）"""
        while not self._stop:
            time.sleep(0.02)
            now = time.monotonic()
            msg = self._last_msg
            if msg is None or self._sock is None:
                continue
            if now - self._last_send >= KEEPALIVE_SEC and now - self._last_fresh <= KEEPALIVE_MAX:
                try:
                    self._sock.sendto(msg, self._addr)
                    self._last_send = now
                except OSError:
                    pass

    def _open(self, quiet=False):
        try:
            family, addr = resolve(config.ROBOT_HOST, config.UDP_PORT)
        except OSError:
            return False
        sock = socket.socket(family, socket.SOCK_DGRAM)
        sock.settimeout(0.2)
        self._sock, self._addr = sock, addr
        if not quiet:
            self.log_received.emit(f"ロボットに送信します：{config.ROBOT_HOST}（{addr[0]}） ポート{config.UDP_PORT}", "info")
        return True

    def _run(self):
        warned = False
        while not self._stop and self._sock is None:
            if not self._open():
                if not warned:
                    self.log_received.emit(f"{config.ROBOT_HOST} が見つかりません（Wi-Fi・電源を確認。見つかるまで待ちます）", "warn")
                    warned = True
                time.sleep(2.0)
        last_retry = time.monotonic()
        while not self._stop:
            now = time.monotonic()
            if not self.connected and now - last_retry >= RECONNECT_SEC:
                # 切れている間はずっと信号を送り続け、2 秒ごとにアドレスを調べ直して新しいソケットでつなぎ直す
                # （Wi-Fi のつなぎ直し・ロボットの IP が変わった・ソケットが壊れた、に対応）
                last_retry = now
                old = self._sock
                if self._open(quiet=True):
                    try:
                        old.close()
                    except OSError:
                        pass
            try:
                data, _ = self._sock.recvfrom(65536)
                st = json.loads(data.decode())
            except (socket.timeout, ValueError):
                st = None
            except OSError:
                time.sleep(0.2)
                st = None
            now = time.monotonic()
            if st is not None:
                if self._zero_imu and st.get("imu"):
                    self._zero_imu = False
                    self.log_received.emit("IMU の角度を 0° にしました（アプリ起動時の姿勢が基準）", "info")
                self._last_status = now
                self._on_status(st)
            ok = now - self._last_status < 1.0
            if ok != self.connected:
                self.connected = ok
                self.connection_changed.emit(ok)
                self.log_received.emit("ロボットとつながりました" if ok else
                                       "ロボットから返事がありません。再接続を試みています…",
                                       "info" if ok else "err")

    def _on_status(self, st):
        for msg, level in st.get("log", []):
            self.log_received.emit(f"[ロボット] {msg}", level)
        x, y, yaw = st.get("pose", [0.0, 0.0, 0.0])
        self.pose_received.emit(x, y, yaw)
        roll, pitch = st.get("roll", 0.0), st.get("pitch", 0.0)
        # ヨー → ピッチ → ロール のクォータニオン
        cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
        cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
        cr, sr = math.cos(roll / 2), math.sin(roll / 2)
        self.pose3d_received.emit(x, y, 0.0,
                                  cy * cp * sr - sy * sp * cr, cy * sp * cr + sy * cp * sr,
                                  sy * cp * cr - cy * sp * sr, cy * cp * cr + sy * sp * sr)
        j = st.get("joints", {})
        self.joints_received.emit(list(j.keys()), list(j.values()))
        self.status_received.emit(st)

    # -----------------------------------------------------------------
    def publish_joy(self, state, stopped=False):
        if self._sock is None:
            return
        # 止めているとき（非常停止中・位置補正中）は、スティックを 0 にして、ボタンは X（非常停止の ON／OFF）と Menu だけ送る
        a = {} if stopped else state.axes
        dz = lambda v: 0.0 if abs(v) < config.STICK_DEADZONE else v
        axes = {
            # SDL は「右・下が ＋」、ロボット側は ROS と同じ「左・上が ＋」
            "LX": -dz(a.get("LX", 0.0)), "LY": -dz(a.get("LY", 0.0)),
            "RX": -dz(a.get("RX", 0.0)), "RY": -dz(a.get("RY", 0.0)),
            "LT": max(0.0, state.axes.get("LT", 0.0)), "RT": max(0.0, a.get("RT", 0.0)),
        }
        keys = ["X", "MENU"] if stopped else config.JOY_BUTTONS   # Menu は非常停止中でも送る（場面 1 は非常停止の解除から始まる。12/7）
        msg = {"axes": axes,
               "buttons": {k: int(bool(state.buttons.get(k, False))) for k in keys},
               "pad": int(bool(state.connected))}   # コントローラーがつながっているか（初期位置取りを始める判断に使う）
        msg["start_pipe"] = "right" if __import__("os").environ.get("HAIRO_START_PIPE") == "right" else "left"   # スタートのペネ（Menu 場面 2 の回る向き。12/10）
        now = time.monotonic()
        if self._last_fresh:
            gap = now - self._last_fresh
            if gap > 0.25:                                # 画面の処理が詰まっていた
                self.stall_max = max(self.stall_max, gap)
                self.log_received.emit(f"操縦アプリの処理が {gap:.2f} 秒止まっていました（その間は最後の入力を送り直し）", "warn")
        self._last_fresh = now
        self._last_msg = json.dumps(msg).encode()
        if self._set_pose is not None:
            msg["set_pose"], self._set_pose = self._set_pose, None
            if getattr(self, "_set_home", False):
                msg["set_home"], self._set_home = True, False
        if getattr(self, "_menu_set", None):
            msg["menu_set"], self._menu_set = self._menu_set, None
        if self._zero_imu:
            msg["zero_imu"] = 1
        try:
            self._sock.sendto(json.dumps(msg).encode(), self._addr)
            self._last_send = now
        except OSError:
            pass

    def publish_menu_set(self, n):
        """Menu：次に Menu を押したときの場面を n にする（プルダウンで選んだとき）"""
        self._menu_set = int(n)

    def publish_set_pose(self, x, y, yaw, home=False):
        self._set_pose = [x, y, yaw]          # 次の送信に付けて送る
        self._set_home = home                 # True：この向きを「最初の向き」（LB で戻る向き）にもする

    def close(self):
        self._stop = True
        if self._sock is not None:
            for _ in range(3):
                try:
                    self._sock.sendto(json.dumps({"stop": True}).encode(), self._addr)
                except OSError:
                    pass
