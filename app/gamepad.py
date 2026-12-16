"""
コントローラー読み取り（SDL3）

HORI ワイヤレスホリパッド for Steam (HPC-067) の背面ボタン L4/R4 や
下部の M1/M2 は、ブラウザや XInput では読めない。
SDL3 には HORI の Steam 用コントローラー専用のドライバ（HIDAPI）があるので、それを使う。

使い方:
    pad = Gamepad()
    pad.poll()            # 毎周期呼ぶ
    pad.state.buttons["A"], pad.state.axes["LX"] など
"""

import ctypes
import time
from dataclasses import dataclass, field

try:
    import sdl3
    SDL_OK = True
except Exception as e:  # PySDL3 が入っていない・SDL本体が読めない
    sdl3 = None
    SDL_OK = False
    SDL_IMPORT_ERROR = str(e)


def _b(s):
    """SDL に渡す文字列は bytes にする"""
    return s.encode() if isinstance(s, str) else s


# ---------------------------------------------------------------------
#  ボタン名 → SDL のボタン番号
#  L4/R4/M1/M2/QAM の対応は SDL の HORI ドライバの割り当てに合わせた「予想」。
#  実機で違っていたら、画面の「押下中」表示を見てここを入れ替える。
# ---------------------------------------------------------------------
def _button_table():
    S = sdl3
    return {
        "A": S.SDL_GAMEPAD_BUTTON_SOUTH,
        "B": S.SDL_GAMEPAD_BUTTON_EAST,
        "X": S.SDL_GAMEPAD_BUTTON_WEST,
        "Y": S.SDL_GAMEPAD_BUTTON_NORTH,
        "LB": S.SDL_GAMEPAD_BUTTON_LEFT_SHOULDER,
        "RB": S.SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER,
        "VIEW": S.SDL_GAMEPAD_BUTTON_BACK,
        "MENU": S.SDL_GAMEPAD_BUTTON_START,
        "STEAM": S.SDL_GAMEPAD_BUTTON_GUIDE,
        "LS": S.SDL_GAMEPAD_BUTTON_LEFT_STICK,
        "RS": S.SDL_GAMEPAD_BUTTON_RIGHT_STICK,
        "UP": S.SDL_GAMEPAD_BUTTON_DPAD_UP,
        "DOWN": S.SDL_GAMEPAD_BUTTON_DPAD_DOWN,
        "LEFT": S.SDL_GAMEPAD_BUTTON_DPAD_LEFT,
        "RIGHT": S.SDL_GAMEPAD_BUTTON_DPAD_RIGHT,
        "L4": S.SDL_GAMEPAD_BUTTON_LEFT_PADDLE1,
        "R4": S.SDL_GAMEPAD_BUTTON_RIGHT_PADDLE1,
        "M1": S.SDL_GAMEPAD_BUTTON_LEFT_PADDLE2,
        "M2": S.SDL_GAMEPAD_BUTTON_RIGHT_PADDLE2,
        "QAM": S.SDL_GAMEPAD_BUTTON_MISC1,
    }


@dataclass
class PadState:
    connected: bool = False
    active: bool = False        # つないでから一度でも入力が来たか（来ていなければ電源が入っていない可能性）
    name: str = ""
    buttons: dict = field(default_factory=dict)   # "A": True/False
    axes: dict = field(default_factory=dict)      # "LX": -1.0〜1.0（SDLの向き：右・下が +）
    raw_pressed: list = field(default_factory=list)  # 押されている SDL ボタン番号（調査用）


class Gamepad:
    AXIS_MAX = 32767.0
    STICKS = ("LX", "LY", "RX", "RY")
    CALIB_SAMPLES = 20          # 接続直後、この回数ぶん平均して 0点にする（約0.2秒）
    CALIB_MAX = 0.15            # 0点のずれがこれより大きければ「倒していた」とみなして合わせない（ふつうのずれは 0.05 くらいまで）


    def __init__(self):
        self.state = PadState()
        self.error = None
        self._pad = None
        self._pad_id = None
        # スティックの 0点ずれ補正（接続直後のスティックの値を「中立」とみなす）
        self.offset = {k: 0.0 for k in self.STICKS}
        self._calib = []        # 0点合わせ中に集めた値
        self._open = {}         # 開いているコントローラー：SDL の ID → (ハンドル, 名前)
        self._active = {}       # ID → 最後に入力が変わった時刻
        self._sig = {}          # ID → 前回の入力（変化を見るため）
        self.notes = []         # 操縦アプリのターミナルに出すメッセージ（調査用）
        if not SDL_OK:
            self.error = f"SDL3 を読み込めません: {SDL_IMPORT_ERROR}"
            return

        S = sdl3
        # --- 初期化の前にヒントを設定 ---
        # HORI の Steam 用コントローラー専用ドライバを使う（背面ボタンを読むため）
        S.SDL_SetHint(_b("SDL_JOYSTICK_HIDAPI_STEAM_HORI"), _b("1"))
        # SDLのウィンドウを作らないので「バックグラウンドでも入力を受け取る」
        S.SDL_SetHint(_b("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"), _b("1"))

        if not S.SDL_Init(S.SDL_INIT_GAMEPAD):
            self.error = f"SDL_Init 失敗: {S.SDL_GetError()}"
            return

        self._buttons = _button_table()
        self._axes = {
            "LX": S.SDL_GAMEPAD_AXIS_LEFTX,
            "LY": S.SDL_GAMEPAD_AXIS_LEFTY,
            "RX": S.SDL_GAMEPAD_AXIS_RIGHTX,
            "RY": S.SDL_GAMEPAD_AXIS_RIGHTY,
            "LT": S.SDL_GAMEPAD_AXIS_LEFT_TRIGGER,
            "RT": S.SDL_GAMEPAD_AXIS_RIGHT_TRIGGER,
        }
        self._event = S.SDL_Event()

    # -----------------------------------------------------------------
    # 本物のコントローラーではないもの（Steam が作る仮想コントローラーなど）。名前にこれが入っていたら使わない
    IGNORE_NAMES = ("virtual", "vjoy", "vigem")

    def list_pads(self):
        """SDL から見えているコントローラーの一覧 [(id, 名前)]（調査用・ログ用）"""
        S = sdl3
        count = ctypes.c_int(0)
        ids = S.SDL_GetGamepads(ctypes.byref(count))
        out = []
        if ids:
            for i in range(count.value):
                name = S.SDL_GetGamepadNameForID(ids[i])
                name = name.decode(errors="replace") if isinstance(name, bytes) else str(name or "")
                out.append((ids[i], name))
            S.SDL_free(ids)
        return out

    def _wireless(self, i):
        """SDL が無線（Bluetooth・受信機）とみなしている機器か"""
        h = self._open.get(i, (None,))[0]
        try:
            return bool(h) and sdl3.SDL_GetGamepadConnectionState(h) == sdl3.SDL_JOYSTICK_CONNECTION_WIRELESS
        except AttributeError:
            return "wireless" in self._open[i][1].lower()

    def _find_pad(self):
        """見えているコントローラーを全部開いておき、実際に入力が来ているものを使う
        （同じコントローラーが「HORI 専用ドライバ」と「Windows 標準（XInput）」の 2 つに見えることがあり、
          片方は入力が来ないことがある。2026-12-03：接続中なのにボタンに反応しない）"""
        S = sdl3
        pads = [(i, n) for i, n in self.list_pads() if not any(w in n.lower() for w in self.IGNORE_NAMES)]
        alive = {i for i, _n in pads}
        for i in list(self._open):                      # 抜けたものは閉じる
            if i not in alive or not S.SDL_GamepadConnected(self._open[i][0]):
                S.SDL_CloseGamepad(self._open.pop(i)[0])
                self._active.pop(i, None)
        for i, n in pads:                               # 新しく見えたものを開く
            if i not in self._open:
                h = S.SDL_OpenGamepad(i)
                if h:
                    self._open[i] = (h, n)
        if [i for i in self._open] != getattr(self, "_listed", None):
            self._listed = [i for i in self._open]
            self.notes.append("見えているコントローラー: " + "、".join(f"#{i} {n}" for i, (_h, n) in self._open.items()))
        if not self._open:
            if self._pad_id is not None:
                self._pad, self._pad_id = None, None
            return
        # 入力の変化を見張る（どれが本当に動いているか）
        now = time.monotonic()
        for i, (h, _n) in self._open.items():
            sig = tuple(int(S.SDL_GetGamepadButton(h, b)) for b in range(S.SDL_GAMEPAD_BUTTON_COUNT)) + \
                  tuple(round(S.SDL_GetGamepadAxis(h, a) / 2048) for a in self._axes.values())
            if self._sig.get(i) is not None and sig != self._sig[i]:
                if not self._active.get(i):
                    self.notes.append(f"コントローラー #{i}（{self._open[i][1]}）から入力が来ました")
                self._active[i] = now
            self._sig[i] = sig
        # 選び方（2026-12-03）：直近 1 秒に入力が来ているものの中で 無線 → 有線 の順。
        #   無線が混信で止まったら、入力が来ている有線に自動で切り替わる。どれもまだ入力がなければ 無線・HORI を優先
        def key(i):
            t = self._active.get(i, 0.0)
            return (now - t < 1.0, self._wireless(i), t, "hori" in self._open[i][1].lower(), -i)
        best = max(self._open, key=key)
        if best != self._pad_id:
            first = self._pad_id is None
            self._pad, self._pad_id = self._open[best][0], best
            if first or not self._active.get(best):
                self.calibrate()                        # つないだ直後：スティックの 0 点を合わせる
            else:                                       # 触っている最中に切り替わった：0 点合わせはしない（ずれた 0 点になるので）
                self.offset = {k: 0.0 for k in self.STICKS}
                self._calib = [[0.0] * len(self.STICKS)] * self.CALIB_SAMPLES
            self.state.name = f"{'無線' if self._wireless(best) else '有線'} {self._open[best][1]} [#{best}]"

    def calibrate(self):
        """スティックの 0点合わせを始める（スティックに触らない状態で呼ぶ）"""
        self._calib = []
        self.offset = {k: 0.0 for k in self.STICKS}

    @property
    def calibrating(self):
        return self._pad is not None and len(self._calib) < self.CALIB_SAMPLES

    @staticmethod
    def _apply_offset(v, o):
        """0点を o だけずらし、端（±1）はそのままになるよう伸ばす"""
        if v >= o:
            return (v - o) / (1.0 - o) if o < 1.0 else 0.0
        return (v - o) / (1.0 + o) if o > -1.0 else 0.0

    def _close_pad(self):
        for h, _n in self._open.values():
            sdl3.SDL_CloseGamepad(h)
        self._open.clear()
        self._pad = None
        self._pad_id = None

    # -----------------------------------------------------------------
    def poll(self):
        """コントローラーの状態を読み直す。戻り値: 接続状態が変わったら True"""
        if self.error:
            return False
        S = sdl3
        was_connected = self.state.connected
        was_name = self.state.name

        # SDL のイベントを空にする（接続・切断の検出もここで行われる）
        while S.SDL_PollEvent(ctypes.byref(self._event)):
            pass
        S.SDL_UpdateGamepads()

        self._find_pad()                                # 毎回：開き直し・入力が来ているものを選ぶ

        st = self.state
        st.connected = self._pad is not None
        st.active = bool(self._pad_id is not None and self._active.get(self._pad_id))
        if not st.connected:
            st.name = ""
            st.buttons = {k: False for k in self._buttons}
            st.axes = {k: 0.0 for k in self._axes}
            st.raw_pressed = []
            return was_connected != st.connected

        st.buttons = {k: bool(S.SDL_GetGamepadButton(self._pad, b)) for k, b in self._buttons.items()}
        raw = {k: max(-1.0, S.SDL_GetGamepadAxis(self._pad, a) / self.AXIS_MAX)
               for k, a in self._axes.items()}
        # 0点合わせ：最初の数十回ぶんの値を平均して、それを中立（0）とする
        if self.calibrating:
            self._calib.append([raw[k] for k in self.STICKS])
            if len(self._calib) == self.CALIB_SAMPLES:
                n = len(self._calib)
                self.offset = {k: sum(c[i] for c in self._calib) / n for i, k in enumerate(self.STICKS)}
                big = {k: o for k, o in self.offset.items() if abs(o) > self.CALIB_MAX}
                if big:                                 # 合わせている間にスティックが倒れていた（2026-12-03：倒したまま
                    #   つないで 0 点がずれ、離しても LX 0.44・LY 0.29 が出続けた）→ その軸は合わせない
                    for k in big:
                        self.offset[k] = 0.0
                    self.notes.append("スティックの0点合わせ中に倒れていた軸がありました（"
                                      + "、".join(f"{k} {o:+.2f}" for k, o in big.items())
                                      + "）。その軸は0点を合わせません")
                self.notes.append("スティックの0点：" + "、".join(f"{k} {o:+.3f}" for k, o in self.offset.items()))
        st.axes = dict(raw)
        for k in self.STICKS:
            if self.calibrating:
                st.axes[k] = 0.0          # 合わせている間は 0 を出す
            else:
                st.axes[k] = max(-1.0, min(1.0, self._apply_offset(raw[k], self.offset[k])))
        # 調査用：SDL が持っている全ボタンのうち押されているもの
        st.raw_pressed = [i for i in range(S.SDL_GAMEPAD_BUTTON_COUNT)
                          if S.SDL_GetGamepadButton(self._pad, i)]
        # 別のコントローラーに切り替わったときも「変わった」とする（抜いたのに別の機器でつながったままに見えるのを防ぐ）
        return was_connected != st.connected or was_name != st.name

    def close(self):
        if SDL_OK and not self.error:
            self._close_pad()
            sdl3.SDL_Quit()
