"""
廃炉 制御系アプリ の設定

ここだけ書き換えれば、接続先やトピック名を変えられるようにしてある。
"""

# ---------------------------------------------------------------------
#  ロボットとのつなぎ方
#   "udp" … ラズパイの robot/robot_drive.py に直接つなぐ（ROS2 なし）。いまの実機はこれ
#           start_hairo.bat でロボット側のプログラムも送って起動する
#   "ros" … rosbridge（ROS2）でつなぐ。シミュレーション（下の SIM_MODE）や、ロボットに ROS2 を入れたら
# ---------------------------------------------------------------------
ROBOT_LINK = "udp"
UDP_PORT = 5005

# PC だけで動作確認するとき True：ロボットの代わりに PC で robot_drive.py --dry（モーターなし）を動かす
UDP_TEST_LOCAL = False

# ---------------------------------------------------------------------
#  シミュレーションモード（ROBOT_LINK = "ros" のときだけ）
#   True  … ロボットなし。WSL の仮想ロボット（sim.launch.py）につなぐ。
#           アプリを起動すると、仮想ロボット・rosbridge・RViz が自動で立ち上がる
#   False … 本物のロボット（RPi5）につなぐ
# ---------------------------------------------------------------------
SIM_MODE = True
if ROBOT_LINK == "udp":
    SIM_MODE = False

# シミュレーションの種類（SIM_MODE = True のとき）
#   "simple" … 手書きの仮想ロボット。軽い（sim.launch.py）。操縦とアプリの確認用
#   "gazebo" … Gazebo（物理エンジン）。重い。使うときだけ切り替える（gz_sim.launch.py）
SIM_ENGINE = "simple"
SIM_LAUNCH = {"gazebo": "gz_sim.launch.py", "simple": "sim.launch.py"}

# ---------------------------------------------------------------------
#  ロボット（RPi5）への接続
# ---------------------------------------------------------------------
# 有線LANでつないだロボットのIPアドレス（またはホスト名）
#   例) "192.168.1.2"   ※ "robot.local" でも届くことが多い
# 候補を前から順に ping して、最初に返事があったものを使う（どれも返事がなければ最後のもの）
#   有線：ラズパイ eth0 = 192.168.0.200、PC のイーサネット = 192.168.0.5（2026-12-02 夜）
#   2026-12-04：有線だけにした（起動の瞬間に有線の ping が遅れると、そのまま Wi-Fi でつながってしまうため。Wi-Fi は使わない）
#   Wi-Fi で動かしたいときだけ、環境変数 HAIRO_HOST を設定する（例：set HAIRO_HOST=192.168.1.200）
ROBOT_HOSTS = ["192.168.0.200"]
ROBOT_HOST_WIFI = "192.168.1.200"   # 参考（ラズパイ wlan0。使うときは HAIRO_HOST で）


def _pick_host(hosts):
    import os
    import subprocess
    import sys
    if os.environ.get("HAIRO_HOST"):
        return os.environ["HAIRO_HOST"]
    for h in hosts[:-1]:
        cmd = ["ping", "-n", "1", "-w", "300", h] if sys.platform == "win32" else ["ping", "-c", "1", "-W", "1", h]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=2,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode == 0 and b"TTL=" in r.stdout.upper().replace(b"TTL ", b"TTL="):
                return h
        except (OSError, subprocess.SubprocessError):
            pass
    return hosts[-1]


ROBOT_HOST = _pick_host(ROBOT_HOSTS)  # ラズパイの IP（hostname -I で確認。固定IP。"robot.local" でも可）
if SIM_MODE or (ROBOT_LINK == "udp" and UDP_TEST_LOCAL):
    ROBOT_HOST = "localhost"          # WSL の rosbridge / PC で動かす robot_drive.py --dry

# rosbridge_server のポート（ros2 launch rosbridge_server rosbridge_websocket_launch.xml）
ROSBRIDGE_PORT = 9090

# web_video_server のポート（ros2 run web_video_server web_video_server）
VIDEO_PORT = 8080

# ---------------------------------------------------------------------
#  カメラ（web_video_server の MJPEG ストリーム）
#  None にするとそのカメラは使わない
# ---------------------------------------------------------------------
MAIN_CAMERA_TOPIC = "/main_camera/image_raw"
SUB_CAMERA_TOPIC = "/sub_camera/image_raw"
if ROBOT_LINK == "udp":
    # UDP（ROS2 なし）：ラズパイの robot/camera_server.py が http://<ロボット>:8080/main と /sub で配信
    MAIN_CAMERA_TOPIC, SUB_CAMERA_TOPIC = "main", "sub"
    if UDP_TEST_LOCAL:
        MAIN_CAMERA_TOPIC = SUB_CAMERA_TOPIC = None
elif SIM_MODE:                         # シミュレーションにはカメラが無い
    MAIN_CAMERA_TOPIC = SUB_CAMERA_TOPIC = None


def camera_url(topic):
    if topic is None:
        return None
    if ROBOT_LINK == "udp":
        return f"http://{ROBOT_HOST}:{VIDEO_PORT}/{topic}"
    return f"http://{ROBOT_HOST}:{VIDEO_PORT}/stream?topic={topic}&type=mjpeg&quality=60"


# ---------------------------------------------------------------------
#  ROS2 トピック
# ---------------------------------------------------------------------
JOY_TOPIC = "/joy"          # PC → ロボット : sensor_msgs/msg/Joy
ODOM_TOPIC = "/odom"        # ロボット → PC : nav_msgs/msg/Odometry（推定した自己位置）
ROSOUT_TOPIC = "/rosout"    # ロボット → PC : rcl_interfaces/msg/Log（ターミナルに表示）

JOY_RATE_HZ = 30            # /joy を送る周期 [Hz]

# 音（PC から鳴らす。app/sounds.py）
SOUND_ENABLED = True        # False で音を全部止める
MATCH_SEC = None            # 競技時間 [秒]。数字にすると、タイマー開始からこの秒数で「終了です」を鳴らす
                            #   None なら、L4 でタイマーをリセットしたときに鳴らす

# /joy の axes[] の並び（ROSの joy_node と同じく「左・上・押し込み」が +）
#   LX: 左 +1 / 右 -1     LY: 上 +1 / 下 -1
#   LT, RT: 0.0（離す）〜 1.0（押し切り）
JOY_AXES = ["LX", "LY", "RX", "RY", "LT", "RT"]

# /joy の buttons[] の並び（ロボット側のノードもこの順番で読む）
JOY_BUTTONS = [
    "A", "B", "X", "Y",          # 0-3
    "LB", "RB",                  # 4-5
    "VIEW", "MENU", "STEAM",     # 6-8
    "LS", "RS",                  # 9-10  スティック押し込み
    "UP", "DOWN", "LEFT", "RIGHT",   # 11-14
    "L4", "R4", "M1", "M2",      # 15-18 背面・下部の拡張ボタン
    "QAM",                       # 19    クイックアクセス
]

# ---------------------------------------------------------------------
#  コントローラー
# ---------------------------------------------------------------------
STICK_DEADZONE = 0.08       # これより小さい傾きは 0 とみなす（光らせる判定にも使う）

# ---------------------------------------------------------------------
#  位置補正（A ボタン）
#   選んだ位置を geometry_msgs/PoseWithCovarianceStamped で送る。
#   robot_localization（EKF）は /set_pose で現在位置を上書きできる
# ---------------------------------------------------------------------
POSE_RESET_TOPIC = "/set_pose"
POSE_FRAME = "odom"           # 原点 = 制御電源を入れた位置（スタート位置）
POSE_CURSOR_SPEED = 0.8       # スティックを倒し切ったときのカーソル速度 [m/s]
POSE_CURSOR_TURN = 90.0       # 向きを変える速さ [deg/s]

# フィールドの形（上から見た図）は、ROS 側と同じフィールドの CAD データから作る
try:
    import field_geometry
    FIELD_POLYS = field_geometry.top_polys()      # [(高さ z, [(x, y), ...]), ...]
    FIELD_BLOCKS = field_geometry.blocks()        # 狭隘部のコンクリートブロック [[(x, y), ...], ...]
    FIELD_GATES = field_geometry.gates()          # 狭隘部（ブロックの間）[{"x0", "x1", "y0", "y1", "width"}, ...]
except Exception as _e:        # PyYAML が無い・データが無いときは描かない
    print("フィールドを読めません:", _e)
    FIELD_POLYS, FIELD_BLOCKS, FIELD_GATES = [], [], []

# アプリの中に 3D 表示（RViz と同じモデル）を出すか。重いので標準は False（2D マップだけ）
#   3D の姿勢・関節の動きは RViz で見る
USE_3D_VIEW = False

# ---------------------------------------------------------------------
#  推定マップ
# ---------------------------------------------------------------------
MAP_GRID_M = 0.5            # グリッド1マス [m]
MAP_VIEW_M = 4.0            # 画面の短い辺に映す範囲 [m]
# 練習／本番は start_hairo.bat の最初に 1／2 で選ぶ（環境変数 HAIRO_MODE = practice / match）
HAIRO_MODE = "match" if __import__("os").environ.get("HAIRO_MODE") == "match" else "practice"
MAP_FLAT = HAIRO_MODE != "match"   # 推定マップを「整地」で始める（スタートのまわりだけ・10 cm 格子・フィールドは描かない）。本番はフィールド全体
# 本番：最初の初期位置取り（RB）が終わったときの、地図の上のロボットの位置と向き（12/7 髙橋）
#   ペネの先端（出口）に、後ろ向き（向き 180°、しっぽがフィールド側）でいる。機体の後ろの端（しっぽを縮めたとき約 0.26 m）を出口にそろえる
#   練習（整地）は今までどおり (0, 0, 0)
START_REAR_M = 0.26          # 回転の中心から機体の後ろの端まで [m]（FOOTPRINT_SLIDE のしっぽの板、縮めきり）
START_YAW_DEG = 180.0
# Menu の場面（12/7。早見表の上のプルダウンで「次に Menu を押したときの場面」を選べる。作ってあるのは 1・2）
MENU_SCENES = [
    "ペネを出る（X → 1.0 m 後退 → RB）",
    "90° 回る → 3 m 後退（左のペネは右回り・右のペネは左回り）",
    "狭窄部の中心合わせ（未実装）",
    "階段くだり（未実装）",
    "デブリ回収（未実装）",
    "ケーブル復帰（未実装）",
    "階段上り（未実装）",
    "狭窄部を通過（未実装）",
    "ペネに戻る（未実装）",
]
SHOW_CHILD_AREA = True     # 推定マップ（フィールド全体）に、子機がいるべき範囲を緑で重ねる（app/child_area.py。2026-12-07）
FLAT_AREA_M = 1.0          # 整地の表示：スタート（初期位置取りが終わった所）を真ん中にした 1 m × 1 m の平地（ピンクの L 字の四角）
FLAT_VIEW_M = 1.2          # 整地の表示で映す範囲 [m]（平地＋まわり 10 cm。軌跡がはみ出したら広げる）
FLAT_GRID_M = 0.1          # 整地の表示の 1 マス [m]（0.5 m ごとに少し明るい線）
ROBOT_SIZE_M = 0.48         # 位置補正画面で描く機体の幅 [m]（実機の幅 480 mm）

# 推定マップに描く機体の形（上から見た写真 2 枚から読んだ。2026-12-02）
#   座標は回転の中心（左右の車輪の真ん中）から、x = 前、y = 左 [mm]。四角形 (x0, x1, y0, y1) の集まり
#   動かない部分（車輪・半球・胴体）と、レールごと前後に動く部分（しっぽ＝後ろ車輪の板・レール・前のフォーク）に分ける
#   動く部分は「しっぽを縮めきった」ときの位置。しっぽを伸ばすと TAIL_SLIDE_MM だけ後ろへずれる
FOOTPRINT_FIXED = [
    (-135, 135, 110, 205), (-135, 135, -205, -110),     # 左右の車輪
    (-75, 85, 205, 240), (-75, 85, -240, -205),          # 車輪の外の半球
    (-160, 190, -105, 105),                              # 胴体
]
FOOTPRINT_SLIDE = [
    (-260, -80, -57, 57),                                # しっぽ（後ろのオムニ車輪の白い板）
    (-80, 230, -35, 35),                                 # レール
    (230, 255, -53, 53), (255, 332, -10, 10),            # 前のフォーク
]
TAIL_SLIDE_MM = 228         # しっぽを縮めきり → 伸ばしきりで、動く部分が後ろへずれる量 [mm]
# 整地でのピッチ角としっぽの関係：0° = 縮めきり、22.7° = 伸ばしきり（間はまっすぐ比例とみなす）
#   ※ 逆（0° が伸ばしきり）だったら、TAIL_PITCH_EXTENDED_DEG を 0.0、TAIL_PITCH_RETRACTED_DEG を 22.7 にする
TAIL_PITCH_RETRACTED_DEG = 0.0
TAIL_PITCH_EXTENDED_DEG = 22.7
LOCALIZER = True            # 自己位置推定（app/localizer.py：IMU とフィールドの高さ地図を照らし合わせる）を 2D マップに出す
                            #   False なら、ロボットが車輪とジャイロだけで計算した位置を出す

# ---------------------------------------------------------------------
#  RViz の自動起動（アプリを起動すると WSL の RViz も起動、閉じると止める）
# ---------------------------------------------------------------------
RVIZ_AUTOSTART = ROBOT_LINK == "ros"   # UDP のときは ROS2 を使わないので RViz も起動しない
WSL_DISTRO = ""                    # 空 = いつもの（既定の）WSL。別のを使うときは wsl -l で出る名前を書く
RVIZ_COMMAND = (
    # アプリから裏で起動しても RViz の画面が出るよう、WSLg の表示先を渡す
    "export DISPLAY=${DISPLAY:-:0} WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-0} "
    "XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/mnt/wslg/runtime-dir} && "
    "source /opt/ros/jazzy/setup.bash && "
    "source ~/hairo_ws/install/setup.bash && "
    + ("ros2 launch hairo_description " + SIM_LAUNCH[SIM_ENGINE] if SIM_MODE
       else "ros2 launch hairo_description view.launch.py")
)
