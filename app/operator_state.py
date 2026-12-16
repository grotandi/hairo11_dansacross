"""
操縦者の操作から「いまの状態」を決める（ボタンの割り当てはここに集約）

  Lスティック 上下 … 前後（左右の車輪＋後ろオムニ）
  Lスティック 左右 … 旋回（左右の車輪）
  Rスティック 上下 … しっぽの伸び縮み
  十字キー 上下    … 回収機構の上下
  十字キー 左・右  … メイン／サブカメラの切り替え（PC側の表示）
  Y               … 回収ブラシ ON/OFF
  RT              … 階段（上）ON/OFF（12/4 に B から移した）：Lスティックを前に倒すと上る。ロール角保持・しっぽ自動つき（ロボット側）
  LT              … 階段（下）ON/OFF（12/3 に A から移した）：ロール角保持つき（もう一方の階段モードを押すとそちらに切り替わる）
  A               … 自動で段を 1 段上る（ロボット側）
  B               … 自動で段を 1 段下る（ロボット側。後ろ向きに。毎段押す）
  X               … 非常停止 ON／OFF（押すたびに切り替え。ロボット側も同じ X で切り替える）
  LB              … 最初の向きに戻る（ロボット側）
  RB              … 初期位置取り直し（ロボット側）
  ※ ロール角保持は、階段モードのとき自動で働く（ロボット側）
  R4              … 位置補正（上からのマップを開く → スティックで選ぶ → もう一度 R4 で決定、View で取消）
  （2026-12-02 再設定。M1 / M2 = 四角の道順 右回り / 左回り（ロボット側）。LT・RT・LS・RS・L4・Menu・Steam・QAM は、これからの自動の動きのために空けてある）

  （マニュアルモードは 2026-12-02 に廃止）

ロボット側（ROS2）も同じ規則で /joy を解釈する予定。
ロボットとつながるまでは、PC側でこの状態を計算して表示する（プレビュー）。
"""

from dataclasses import dataclass, field


STAIR_PHASES = ["OFF", "ON"]   # 階段モード（stair_phase：0 = OFF、1 = どれかの階段モード）
STAIR_NAMES = {"": "OFF", "up": "階段（上）", "down": "階段（下）"}
STAIR_KEYS = {"RT": "up", "LT": "down"}   # 2026-12-04：手動の階段モードはトリガー（RT 上・LT 下）。A／B は自動で 1 段上る／下る
TRIGGER_ON = 0.5     # RT をこれ以上押したら「押している」とみなす


@dataclass
class OperatorState:
    estop: bool = True           # 制御用の非常停止（起動したときは ON。ロボットも同じ。X で解除。12/7）
    brush: bool = False          # 回収ブラシ
    stair_mode: str = ""         # "" = OFF / "up" = 上（RT） / "down" = 下（LT）
    camera_swapped: bool = False # メインとサブを入れ替え中か
    sub_attitude: bool = False   # サブ枠に「姿勢・状態」を出しているか
    pose_mode: bool = False      # 位置補正中（スティックはカーソル操作に使う）
    pose_confirmed: bool = False # 位置補正を決定した瞬間だけ True
    _prev: dict = field(default_factory=dict)

    def _pressed(self, buttons, key):
        """押した瞬間だけ True"""
        now = bool(buttons.get(key, False))
        was = self._prev.get(key, False)
        self._prev[key] = now
        return now and not was

    @property
    def stair_phase(self):
        """0 = 階段モード OFF、1 = どれかの階段モード ON（前からの名前）"""
        return 1 if self.stair_mode else 0

    def set_estop(self, on, events=None, why="X"):
        if on == self.estop:
            return
        self.estop = on
        if on:
            self.stair_mode = ""
            self.pose_mode = False
        if events is not None:
            events.append((f"非常停止（{why}）。もう一度 X で解除", "err") if on
                          else (f"非常停止を解除（{why}）", "warn"))

    def update(self, pad):
        """コントローラーの状態から各機能の状態を更新し、起きたことの説明（ログ用）を返す"""
        events = []
        if not pad.connected:
            return events
        b, a = pad.buttons, pad.axes

        # 押した瞬間の判定は毎回すべてのボタンで行う（_prev を最新に保つため）
        self.pose_confirmed = False
        b = dict(b, LT=a.get("LT", 0.0) >= TRIGGER_ON, RT=a.get("RT", 0.0) >= TRIGGER_ON)   # LT・RT（トリガー）もボタンとして見る
        p = {k: self._pressed(b, k) for k in ["X", "Y", "B", "LT", "RT", "A", "R4", "LEFT", "RIGHT", "VIEW"]}
        # 非常停止は X で ON／OFF（押すたびに切り替え）
        if p["X"]:
            self.set_estop(not self.estop, events)
        if self.estop:
            return events            # 非常停止中は他の操作を受け付けない

        # 位置補正モード：R4 で開く → R4 で決定 / View で取消。その間は他の操作を受け付けない
        if self.pose_mode:
            if p["R4"]:
                self.pose_mode = False
                self.pose_confirmed = True
                events.append(("位置補正を決定（R4）", "warn"))
            elif p["VIEW"]:
                self.pose_mode = False
                events.append(("位置補正を取り消し（View）", "info"))
            return events
        if p["R4"]:
            self.pose_mode = True
            self.stair_mode = ""
            events.append(("位置補正モード：Lスティックで場所、Rスティック左右で向き、R4で決定", "info"))
            return events

        if p["Y"]:
            self.brush = not self.brush
            events.append((f"回収ブラシ {'ON' if self.brush else 'OFF'}", "info"))
        if p["LEFT"] or p["RIGHT"]:
            self.camera_swapped = not self.camera_swapped
            events.append(("カメラ切り替え", "info"))
        for key, mode in STAIR_KEYS.items():
            if p[key]:
                self.stair_mode = "" if self.stair_mode == mode else mode
                events.append((f"階段モード：{STAIR_NAMES[self.stair_mode]}", "info"))
        return events
