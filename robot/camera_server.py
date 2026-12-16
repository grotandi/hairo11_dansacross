#!/usr/bin/env python3
"""
【ラズパイ側】カメラ 2 台の映像を MJPEG で配信する（ROS2 なし）

  http://<ラズパイ>:8080/main  … メインカメラ（ラズパイ用カメラ、CAM/DISP 0）
  http://<ラズパイ>:8080/sub   … サブカメラ（USB カメラ）
  操縦アプリのメイン・サブの枠がこれを表示する。ブラウザで開いても見られる

しくみ：カメラごとに映像コマンドを MJPEG で起動して、出てくる JPEG を 1 枚ずつ取り出し、
HTTP で流す。コマンドが落ちたら 3 秒後に起動し直す。
  ラズパイ用カメラ … rpicam-vid（rpicam-apps。robot/README.md の手順で入れる）
  USB カメラ       … ffmpeg（sudo apt install -y ffmpeg v4l-utils）
追加の Python ライブラリは不要

実行（ラズパイで）:  python3 camera_server.py      （start_robot.bat が robot_drive.py と一緒に起動する）
"""
import collections
import os
import signal
import socketserver
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler

# ===== 設定 =====
PORT = 8080
CAMERAS = {            # 名前: 数字 = ラズパイ用カメラ（rpicam-vid の --camera 番号）
    "main": 0,            #       "usb" = 最初に見つかった USB カメラ
    "sub": "usb",         #       "/dev/video0" などのパス = その USB カメラ
}
USB_FPS = 30           # USB カメラは 640x480 を 30 fps でしか出せない（v4l2-ctl --list-formats-ext で確認）
USB_MJPEG = True       # USB カメラが MJPEG を出せるならそのまま流す（軽い）。映らなければ False（ラズパイで JPEG に変換）
WIDTH, HEIGHT, FPS = 640, 480, 15      # 通信が重ければ 480x360 / 10 などに下げる（2026-12-02 に 20 → 15）
QUALITY = 60                           # JPEG の画質（1〜100）（Wi-Fi が混むときは 50 くらいに下げる）
# 送る大きさ（2026-12-02 夜：2.4 GHz が混んで映像も操縦も遅れるので小さく。有線 LAN にしたら OUT_SIZE = None に戻す）
#   main：ラズパイのカメラはこの大きさで撮る。sub：USB カメラは 640x480 で受けて、ラズパイで縮めて JPEG にし直す
OUT_SIZE = None                        # 2026-12-02 夜：有線 LAN にしたので元の大きさ（Wi-Fi で重いときは {"main": (480, 360), "sub": (320, 240)}）
ROTATE = {"main": 180, "sub": 0}         # 上下逆に映るなら 180
SEND_FPS = {"main": 15, "sub": 15}       # PC に送る枚数の上限 [枚/秒]（有線 LAN。Wi-Fi で混むときは main 10・sub 5 くらいに）
PID_FILE = os.path.expanduser("~/.camera_server.pid")
# ================


children = []          # 起動した映像コマンド（終了時に止める）


def find_usb_camera():
    """USB カメラのデバイスを探す（/dev/v4l/by-id は USB 機器だけが並ぶ）"""
    try:
        names = sorted(n for n in os.listdir("/dev/v4l/by-id") if n.endswith("video-index0"))
    except OSError:
        names = []
    return os.path.join("/dev/v4l/by-id", names[0]) if names else None


class Camera:
    """rpicam-vid を動かして、最新の 1 枚を持っておく"""

    def __init__(self, name, index):
        self.name, self.index = name, index
        self.frame = None
        self.cond = threading.Condition()
        threading.Thread(target=self._run, daemon=True).start()

    def _command(self):
        """起動するコマンドと、表示用の説明を返す（USB カメラが見つからなければ None）"""
        rot = ROTATE.get(self.name, 0)
        if isinstance(self.index, int):
            cmd = ["rpicam-vid", "-n", "-t", "0", "--camera", str(self.index),
                   "--codec", "mjpeg", "--quality", str(QUALITY),
                   "--width", str((OUT_SIZE or {}).get(self.name, (WIDTH, HEIGHT))[0]),
                   "--height", str((OUT_SIZE or {}).get(self.name, (WIDTH, HEIGHT))[1]),
                   "--framerate", str(min(FPS, SEND_FPS.get(self.name, FPS))),
                   "-o", "-"]
            if rot:
                cmd += ["--rotation", str(rot)]
            return cmd, f"camera {self.index}"
        dev = find_usb_camera() if self.index == "usb" else self.index
        if not dev or not os.path.exists(dev):
            return None, "USB カメラ"
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "v4l2"]
        if USB_MJPEG:
            cmd += ["-input_format", "mjpeg"]
        cmd += ["-video_size", f"{WIDTH}x{HEIGHT}", "-framerate", str(USB_FPS), "-i", dev]
        size = (OUT_SIZE or {}).get(self.name)
        if USB_MJPEG and not rot and not size:
            cmd += ["-c:v", "copy"]                  # カメラの JPEG をそのまま使う
        else:
            q = max(2, min(31, round(31 - QUALITY * 0.29)))   # 画質 1〜100 → ffmpeg の 31〜2
            vf = (["hflip,vflip"] if rot else []) + ([f"scale={size[0]}:{size[1]}"] if size else [])
            if vf:
                cmd += ["-vf", ",".join(vf)]
            cmd += ["-r", str(SEND_FPS.get(self.name, USB_FPS))]   # 送る枚数だけ作る（縮める手間を減らす）
            cmd += ["-c:v", "mjpeg", "-q:v", str(q)]
        cmd += ["-f", "mjpeg", "-"]
        return cmd, f"USB {os.path.basename(dev)}"

    def _run(self):
        warned = False
        while True:
            cmd, label = self._command()
            if cmd is None:
                if not warned:
                    print(f"{self.name}カメラ：USB カメラが見つかりません。つなぐと自動で始まります")
                    warned = True
                time.sleep(3)
                continue
            warned = False
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except FileNotFoundError:
                print(f"{cmd[0]} が見つかりません（robot/README.md の手順で入れてください）")
                time.sleep(10)
                continue
            children.append(p)
            print(f"{self.name}カメラ（{label}）起動")
            errs = collections.deque(maxlen=4)       # rpicam-vid のエラー表示の最後の数行
            threading.Thread(target=lambda: [errs.append(l.decode(errors="replace").rstrip())
                                             for l in p.stderr], daemon=True).start()
            buf = b""
            while True:
                chunk = p.stdout.read1(65536)   # 届いた分だけすぐ読む（遅延を減らす）
                if not chunk:
                    break
                buf += chunk
                while True:                    # JPEG は FFD8 で始まり FFD9 で終わる
                    s = buf.find(b"\xff\xd8")
                    e = buf.find(b"\xff\xd9", s + 2) if s >= 0 else -1
                    if s < 0 or e < 0:
                        break
                    with self.cond:
                        self.frame = buf[s:e + 2]
                        self.cond.notify_all()
                    buf = buf[e + 2:]
                if len(buf) > 4_000_000:
                    buf = b""
            p.kill()
            p.wait()
            children.remove(p)
            time.sleep(0.2)
            print(f"{self.name}カメラ（{label}）が止まりました。3 秒後に起動し直します")
            for l in errs:
                print(f"    [{self.name}] {l}")
            time.sleep(3)


cams = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        cam = cams.get(self.path.strip("/").split("?")[0])
        if cam is None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            links = "".join(f'<p><a href="/{n}">{n}</a><br><img src="/{n}" width="480"></p>' for n in cams)
            self.wfile.write(f"<html><body>{links}</body></html>".encode())
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        last = None
        name = self.path.strip("/").split("?")[0]
        gap = 1.0 / SEND_FPS.get(name, 30)
        t_sent = 0.0
        try:
            while True:
                with cam.cond:
                    cam.cond.wait_for(lambda: cam.frame is not None and cam.frame is not last, timeout=2.0)
                    frame = cam.frame
                if frame is None or frame is last:
                    continue
                last = frame
                now = time.monotonic()
                if now - t_sent < gap * 0.9:              # 送る枚数を SEND_FPS までに間引く
                    continue
                t_sent = now
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                 + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n")
        except (BrokenPipeError, ConnectionResetError):
            pass


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def stop_old_instance():
    """前に起動した camera_server.py が動いたままなら止める（ポートとカメラを空けるため）"""
    try:
        old = int(open(PID_FILE).read().strip())
        if old != os.getpid() and "camera_server" in open(f"/proc/{old}/cmdline", "rb").read().decode(errors="ignore"):
            os.kill(old, signal.SIGTERM)
            for _ in range(30):
                if not os.path.exists(f"/proc/{old}"):
                    break
                time.sleep(0.1)
    except (OSError, ValueError):
        pass
    subprocess.run(["pkill", "-x", "rpicam-vid"], stderr=subprocess.DEVNULL)
    subprocess.run(["pkill", "-f", "^ffmpeg -hide_banner -loglevel error -f v4l2"], stderr=subprocess.DEVNULL)
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))


def quit_now():
    for p in list(children):              # 映像コマンドも止めて、カメラを空ける
        try:
            p.kill()
        except OSError:
            pass
    os._exit(0)


def main():
    stop_old_instance()
    signal.signal(signal.SIGHUP, signal.SIG_IGN)          # ssh が切れても動き続ける
    signal.signal(signal.SIGTERM, lambda *_: quit_now())
    for name, index in CAMERAS.items():
        cams[name] = Camera(name, index)
    print(f"カメラ配信：http://<このラズパイ>:{PORT}/main と /sub")
    try:
        with Server(("", PORT), Handler) as srv:
            srv.serve_forever()
    except KeyboardInterrupt:
        quit_now()


if __name__ == "__main__":
    main()
