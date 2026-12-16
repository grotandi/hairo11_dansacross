"""
ロボット（ROS2）との通信  ― rosbridge 経由

Windows には ROS2 を入れずに、ロボット側の rosbridge_server と
WebSocket でやり取りする（roslibpy を使用）。

  PC → ロボット :  /joy  (sensor_msgs/msg/Joy)
  ロボット → PC :  /odom (nav_msgs/msg/Odometry)  … 推定マップに表示
                   /rosout (rcl_interfaces/msg/Log) … ターミナルに表示

roslibpy のコールバックは別スレッドで呼ばれるので、
Qt のシグナルで画面側（メインスレッド）に渡す。
"""

import math
import threading
import time

from PySide6.QtCore import QObject, Signal

import config

try:
    import roslibpy
    ROSLIBPY_OK = True
except Exception as e:
    roslibpy = None
    ROSLIBPY_OK = False
    ROSLIBPY_ERROR = str(e)

# rcl_interfaces/msg/Log の level
LOG_LEVELS = {10: "DEBUG", 20: "INFO", 30: "WARN", 40: "ERROR", 50: "FATAL"}


class RosLink(QObject):
    connection_changed = Signal(bool)          # 接続 / 切断
    pose_received = Signal(float, float, float)  # x [m], y [m], yaw [rad]
    pose3d_received = Signal(float, float, float, float, float, float, float)  # x,y,z, qx,qy,qz,qw
    joints_received = Signal(list, list)       # 関節名, 角度・位置
    log_received = Signal(str, str)            # 文字列, レベル（"info"/"warn"/"err"）

    def __init__(self):
        super().__init__()
        self.connected = False
        self._ros = None
        self._joy = None
        self._stop = False

    # -----------------------------------------------------------------
    def start(self):
        if not ROSLIBPY_OK:
            self.log_received.emit(f"roslibpy を読み込めません: {ROSLIBPY_ERROR}", "err")
            return
        self._ros = roslibpy.Ros(host=config.ROBOT_HOST, port=config.ROSBRIDGE_PORT)

        # 購読・送信の設定（接続前に呼んでも、つながった時に有効になる）
        odom = roslibpy.Topic(self._ros, config.ODOM_TOPIC, "nav_msgs/msg/Odometry",
                              throttle_rate=50)   # 最大 20Hz で受け取る
        odom.subscribe(self._on_odom)
        joints = roslibpy.Topic(self._ros, "/joint_states", "sensor_msgs/msg/JointState",
                                throttle_rate=50)
        joints.subscribe(lambda m: self.joints_received.emit(list(m["name"]), list(m["position"])))
        rosout = roslibpy.Topic(self._ros, config.ROSOUT_TOPIC, "rcl_interfaces/msg/Log")
        rosout.subscribe(self._on_rosout)
        self._joy = roslibpy.Topic(self._ros, config.JOY_TOPIC, "sensor_msgs/msg/Joy")
        self._joy.advertise()

        # 接続処理は時間がかかるので別スレッドで
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        self.log_received.emit(
            f"rosbridge に接続中… ws://{config.ROBOT_HOST}:{config.ROSBRIDGE_PORT}", "info")
        try:
            self._ros.run(timeout=20)       # WSL 側の起動を待つ
        except Exception:
            self.log_received.emit("ロボットに接続できません（再接続を待ちます）", "warn")
        # 以後は接続状態の変化だけ見張る（roslibpy が自動で再接続を試みる）
        while not self._stop:
            now = bool(self._ros.is_connected)
            if now != self.connected:
                self.connected = now
                self.connection_changed.emit(now)
                self.log_received.emit("ロボットに接続しました" if now else "ロボットとの接続が切れました",
                                       "info" if now else "err")
            time.sleep(0.5)

    # -----------------------------------------------------------------
    def _on_odom(self, msg):
        p = msg["pose"]["pose"]
        q = p["orientation"]
        # クォータニオン → yaw（z軸まわりの回転）
        yaw = math.atan2(2.0 * (q["w"] * q["z"] + q["x"] * q["y"]),
                         1.0 - 2.0 * (q["y"] ** 2 + q["z"] ** 2))
        self.pose_received.emit(p["position"]["x"], p["position"]["y"], yaw)
        pos = p["position"]
        self.pose3d_received.emit(pos["x"], pos["y"], pos["z"], q["x"], q["y"], q["z"], q["w"])

    def _on_rosout(self, msg):
        level = LOG_LEVELS.get(msg.get("level", 20), "INFO")
        kind = {"WARN": "warn", "ERROR": "err", "FATAL": "err"}.get(level, "info")
        self.log_received.emit(f"[{level}] [{msg.get('name', '')}] {msg.get('msg', '')}", kind)

    # -----------------------------------------------------------------
    def publish_joy(self, state, stopped=False):
        """コントローラーの状態を sensor_msgs/Joy として送る
        stopped=True（非常停止中）のときは、スティック・トリガーを 0 にして送る。
        ボタンはそのまま送る（ロボット側も X を見て非常停止を切り替えるため）"""
        if not self.connected or self._joy is None:
            return
        a = {} if stopped else state.axes
        dz = lambda v: 0.0 if abs(v) < config.STICK_DEADZONE else v
        values = {
            # SDL は「右・下が +」、ROS の joy は「左・上が +」なので符号を反転
            "LX": -dz(a.get("LX", 0.0)), "LY": -dz(a.get("LY", 0.0)),
            "RX": -dz(a.get("RX", 0.0)), "RY": -dz(a.get("RY", 0.0)),
            "LT": max(0.0, a.get("LT", 0.0)), "RT": max(0.0, a.get("RT", 0.0)),
        }
        t = time.time()
        msg = {
            "header": {"stamp": {"sec": int(t), "nanosec": int((t % 1) * 1e9)}, "frame_id": "joy"},
            "axes": [float(values[k]) for k in config.JOY_AXES],
            "buttons": [int(state.buttons.get(k, False)) for k in config.JOY_BUTTONS],
        }
        self._joy.publish(roslibpy.Message(msg))

    def publish_menu_set(self, n):
        pass                                  # ROS のときは Menu の場面の選択は送らない（UDP だけ）

    def publish_set_pose(self, x, y, yaw, home=False):
        """位置補正：選んだ位置・向きをロボットの現在位置として送る"""
        if not self.connected or self._ros is None:
            self.log_received.emit("ロボット未接続のため、位置補正を送れませんでした", "err")
            return
        t = time.time()
        msg = {
            "header": {"stamp": {"sec": int(t), "nanosec": int((t % 1) * 1e9)},
                       "frame_id": config.POSE_FRAME},
            "pose": {
                "pose": {"position": {"x": x, "y": y, "z": 0.0},
                         # yaw だけのクォータニオン
                         "orientation": {"x": 0.0, "y": 0.0,
                                         "z": math.sin(yaw / 2), "w": math.cos(yaw / 2)}},
                # 位置 0.05m・向き 5° 程度の不確かさ（6x6 の対角）
                "covariance": [0.0025 if i in (0, 7) else (0.0076 if i == 35 else 0.0)
                               for i in range(36)],
            },
        }
        roslibpy.Topic(self._ros, config.POSE_RESET_TOPIC,
                       "geometry_msgs/msg/PoseWithCovarianceStamped").publish(roslibpy.Message(msg))
        self.log_received.emit(
            f"位置補正を送信: x={x:+.2f} m, y={y:+.2f} m, θ={math.degrees(yaw):+.0f}°", "info")

    def close(self):
        self._stop = True
        if self._ros is not None:
            try:
                self._ros.terminate()
            except Exception:
                pass
