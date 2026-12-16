"""
操縦アプリの音（PC から鳴らす）

  効果音（起動時に作って app/sounds/generated/ に置く。app/sounds/<名前>.wav を置けばそちらが優先）
    boot        … 動けるようになった（起動・復帰）            ピッピッピッピ
    lost        … 動けなくなった（非常停止・ロボット切断・コントローラー切断） ピー　ピー
    stair_up    … 階段（上）に入った                        ぶー　ぶー　ぶー
    stair_down  … 階段（下）に入った                        ブッブッブッブ
    robot_on.wav / pad_on.wav / start.wav / end.wav … 置けば、つながった時・タイマー開始／終了で鳴る

  BGM：動ける間 app/sounds/bgm.wav をくり返し流す（置いてなければ流さない。git には入れない）

・winsound は同時に 1 つしか鳴らせないので、効果音の間は BGM が止まり、そのあと最初から流れ直す
"""

import os
import queue
import threading
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
USER_DIR = os.path.join(HERE, "sounds")
GEN_DIR = os.path.join(USER_DIR, "generated")
VERSION = "b1"                 # 音を作り直したら上げる
RATE = 22050
VOLUME = 0.45

BGM_FILES = {"normal": "bgm.wav"}


# ---------------------------------------------------------------------
#  効果音を作る
# ---------------------------------------------------------------------
def _tone(freq, sec, kind="sine"):
    t = np.arange(int(RATE * sec)) / RATE
    w = np.sin(2 * np.pi * freq * t) if kind == "sine" else np.tanh(5 * np.sin(2 * np.pi * freq * t))
    env = np.ones_like(t)
    a, r = int(RATE * 0.004), int(RATE * min(0.02, sec / 4))
    env[:a] = np.linspace(0, 1, a)
    env[-r:] *= np.linspace(1, 0, r)
    return w * env


def _rest(sec):
    return np.zeros(int(RATE * sec))


def _repeat(sound, gap, n):
    parts = []
    for i in range(n):
        parts.append(sound)
        if i < n - 1:
            parts.append(_rest(gap))
    return np.concatenate(parts)


EFFECTS = {
    "boot":       lambda: _repeat(_tone(2000, 0.07), 0.08, 4),                  # ピッピッピッピ
    "lost":       lambda: _repeat(_tone(2000, 0.45), 0.25, 2),                  # ピー　ピー
    "stair_up":   lambda: _repeat(_tone(180, 0.35, "square") * 0.8, 0.2, 3),    # ぶー　ぶー　ぶー
    "stair_down": lambda: _repeat(_tone(180, 0.08, "square") * 0.8, 0.07, 4),   # ブッブッブッブ
}


def _write_wav(path, x):
    x = np.concatenate([_rest(0.02), x / max(np.abs(x).max(), 1e-9) * VOLUME, _rest(0.05)])
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


def _effect_path(name):
    """app/sounds/<name>.wav があればそれ、なければ作った音。どちらもなければ None"""
    user = os.path.join(USER_DIR, name + ".wav")
    if os.path.isfile(user):
        return user
    if name in EFFECTS:
        gen = os.path.join(GEN_DIR, f"{VERSION}_{name}.wav")
        if not os.path.isfile(gen):
            os.makedirs(GEN_DIR, exist_ok=True)
            _write_wav(gen, EFFECTS[name]())
        return gen
    return None


class Sounds:
    def __init__(self, log=None):
        self.log = log or (lambda *a: None)
        self.q = queue.Queue(maxsize=4)
        self.bgm = None                         # 流したい BGM（BGM_FILES のキー。None で止める。main.py が切り替える）
        self.bgm_playing = None                 # いま流している BGM のパス
        try:
            for n in EFFECTS:                   # 先に作っておく（鳴らすときに待たないように）
                _effect_path(n)
        except Exception as e:                  # 音が作れなくても操縦には関係ないので止めない
            self.log(f"音を用意できませんでした：{e}", "warn")
        threading.Thread(target=self._player, daemon=True).start()

    def play(self, name):
        try:
            self.q.put_nowait(name)
        except queue.Full:
            pass

    def set_bgm(self, key):
        if key != self.bgm:
            self.bgm = key
            try:
                self.q.put_nowait(None)         # 再生スレッドを起こすだけ
            except queue.Full:
                pass

    def _player(self):
        try:
            import winsound
        except ImportError:                     # Windows 以外では鳴らさない
            return
        F = winsound.SND_FILENAME | winsound.SND_NODEFAULT
        while True:
            try:
                name = self.q.get(timeout=0.2)
            except queue.Empty:
                name = None
            if name is not None:
                # winsound は同時に 1 つしか鳴らせないので、効果音の間は BGM が止まる
                try:
                    path = _effect_path(name)
                except Exception:
                    path = None
                if path:
                    try:
                        if self.bgm_playing:
                            winsound.PlaySound(None, 0)     # 先に BGM を止める
                        winsound.PlaySound(path, F)
                    except RuntimeError as e:
                        self.log(f"音を鳴らせませんでした（{name}.wav）：{e}", "warn")
                    self.bgm_playing = None     # 効果音で止まったので流し直す
            want = None
            if self.bgm:
                path = os.path.join(USER_DIR, BGM_FILES.get(self.bgm, ""))
                want = path if os.path.isfile(path) else None
            try:
                if want and want != self.bgm_playing:
                    winsound.PlaySound(want, F | winsound.SND_ASYNC | winsound.SND_LOOP)
                    self.bgm_playing = want
                elif not want and self.bgm_playing:
                    winsound.PlaySound(None, 0)
                    self.bgm_playing = None
            except RuntimeError:
                self.bgm_playing = None
