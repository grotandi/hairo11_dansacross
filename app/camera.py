"""
カメラ映像の受信（web_video_server の MJPEG を OpenCV で読む）

映像の読み込みは止まる（ブロックする）ことがあるので、カメラごとに別スレッドで動かし、
1枚読めるたびに Qt のシグナルで画面へ渡す。
"""

import threading
import time

import cv2
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage


class CameraStream(QObject):
    frame_ready = Signal(QImage)
    status_changed = Signal(bool, str)   # 受信中か, メッセージ

    def __init__(self, name, url):
        super().__init__()
        self.name = name
        self.url = url
        self._stop = False
        self._receiving = False

    def start(self):
        if self.url:
            threading.Thread(target=self._run, daemon=True).start()

    def _set_receiving(self, on, msg):
        if on != self._receiving:
            self._receiving = on
            self.status_changed.emit(on, msg)

    def _run(self):
        while not self._stop:
            cap = cv2.VideoCapture(self.url)
            if not cap.isOpened():
                self._set_receiving(False, f"{self.name}: 接続できません（再試行します）")
                time.sleep(2.0)
                continue
            while not self._stop:
                ok, frame = cap.read()
                if not ok:
                    self._set_receiving(False, f"{self.name}: 映像が途切れました")
                    break
                self._set_receiving(True, f"{self.name}: 受信中")
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                h, w, _ = rgb.shape
                img = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
                self.frame_ready.emit(img)
            cap.release()
            time.sleep(1.0)

    def close(self):
        self._stop = True
