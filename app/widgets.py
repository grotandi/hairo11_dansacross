"""
画面の部品
  ControllerView … コントローラー表示（大きく・スティックは傾けると光る）
  MapView        … 推定マップ（機体姿勢込み）
  CameraView     … カメラ映像
  TimerView      … 「開始／リセット」ボタンからの経過時間
  Terminal       … ログ表示
  Panel          … タイトル付きの枠
"""

import collections
import html
import math
import os
import time

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QBrush, QImage, QPolygonF
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

import config

# ---------------------------------------------------------------------
#  色
# ---------------------------------------------------------------------
BG = QColor("#14171c")
PANEL = QColor("#1d2128")
DARK = QColor("#0d0f12")
LINE = QColor("#333a45")
TEXT = QColor("#d8dde5")
MUTED = QColor("#7d8794")
ACCENT = QColor("#3fb6ff")
ACCENT_LIGHT = QColor("#bfe6ff")
OK = QColor("#4cd08a")
NG = QColor("#e0605a")
WARN = QColor("#f0b84a")

BTN_OFF = QColor("#3a424f")
BTN_EDGE = QColor("#5a6474")
BODY = QColor("#2a303a")
BODY_EDGE = QColor("#4a5361")


def with_alpha(c, a):
    c = QColor(c)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


# =====================================================================
#  タイトル付きの枠
# =====================================================================
class Panel(QFrame):
    def __init__(self, title, body, right=None):
        super().__init__()
        self.setObjectName("panel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(6)
        head = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("panelTitle")
        head.addWidget(t)
        head.addStretch(1)
        if right is not None:
            head.addWidget(right)
        lay.addLayout(head)
        lay.addWidget(body, 1)


# =====================================================================
#  コントローラー表示（HORI ワイヤレスホリパッド for Steam HPC-067）
#
#  400 x 250 の「設計用の座標」で描いて、枠いっぱいに引き伸ばす。
#  縦横比は崩れてよいが、極端に崩れないよう 1.5 倍までに制限。
# =====================================================================
BUTTON_KEYS = ["A", "B", "X", "Y", "LB", "RB", "VIEW", "MENU", "STEAM", "LS", "RS",
               "UP", "DOWN", "LEFT", "RIGHT", "L4", "R4", "M1", "M2", "QAM"]


class ControllerView(QWidget):
    """コントローラー表示（押しているボタン・スティックの傾きを光らせる）。
    コントローラーがつながっていないときは「未接続」と出す（マウスでの操作はなし）"""
    W0, H0 = 400.0, 250.0
    INFO_H = 44          # 下に出す数値表示の高さ [px]
    STICK_MOVE = 16.0    # スティック頭が動く量（設計座標）
    STICK_R = 30.0       # スティック土台の半径（設計座標）

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 200)
        self.state = None

    def set_state(self, state):
        self.state = state
        self.update()

    # --- 押されているか ---
    def _on(self, key):
        return bool(self.state and self.state.connected and self.state.buttons.get(key))

    def _axis(self, key):
        if not (self.state and self.state.connected):
            return 0.0
        return self.state.axes.get(key, 0.0)

    # --- 部品の描画 ---
    def _btn_style(self, p, on):
        p.setPen(QPen(ACCENT_LIGHT if on else BTN_EDGE, 1.6))
        p.setBrush(ACCENT if on else BTN_OFF)

    def _round_btn(self, p, key, cx, cy, r, text=None):
        on = self._on(key)
        self._btn_style(p, on)
        p.drawEllipse(QPointF(cx, cy), r, r)
        if text:
            self._text(p, cx, cy, text, 13, QColor("#0d0f12") if on else TEXT, bold=True)

    def _rect_btn(self, p, key, x, y, w, h, rx=4, text=None, back=False):
        on = self._on(key)
        self._btn_style(p, on)
        if back and not on:
            p.setBrush(QColor("#262b33"))
            p.setPen(QPen(BTN_EDGE, 1.4, Qt.PenStyle.DashLine))
        p.drawRoundedRect(QRectF(x, y, w, h), rx, rx)
        if text:
            self._text(p, x + w / 2, y + h / 2, text, 10, QColor("#0d0f12") if on else TEXT, bold=True)

    def _text(self, p, cx, cy, s, size, color, bold=False):
        f = QFont()
        f.setPointSizeF(size)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(color)
        p.drawText(QRectF(cx - 40, cy - 12, 80, 24), Qt.AlignmentFlag.AlignCenter, s)

    def _stick(self, p, key_x, key_y, key_press, cx, cy):
        """スティック：傾けると光る。押し込みは白っぽく光る"""
        x, y = self._axis(key_x), self._axis(key_y)
        mag = min(1.0, math.hypot(x, y))
        active = mag > config.STICK_DEADZONE
        pressed = self._on(key_press)

        # 土台（傾けると縁が光る）
        p.setPen(QPen(ACCENT if active else BODY_EDGE, 3.0 if active else 1.6))
        p.setBrush(with_alpha(ACCENT, 0.15 + 0.25 * mag) if active else QColor("#222730"))
        p.drawEllipse(QPointF(cx, cy), 30, 30)

        kx, ky = cx + x * self.STICK_MOVE, cy + y * self.STICK_MOVE
        # 中心から頭までの線（どっちに倒しているか分かりやすく）
        if active:
            p.setPen(QPen(ACCENT, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(cx, cy), QPointF(kx, ky))

        # 頭（傾き量に応じて明るく）
        if pressed:
            p.setPen(QPen(QColor("#ffffff"), 2.5))
            p.setBrush(ACCENT_LIGHT)
        elif active:
            p.setPen(QPen(ACCENT_LIGHT, 2.0))
            p.setBrush(with_alpha(ACCENT, 0.45 + 0.55 * mag))
        else:
            p.setPen(QPen(BTN_EDGE, 1.6))
            p.setBrush(BTN_OFF)
        p.drawEllipse(QPointF(kx, ky), 17, 17)

    def _trigger(self, p, key, x, y, w, h, label):
        v = max(0.0, self._axis(key))
        p.setPen(QPen(BTN_EDGE, 1.4))
        p.setBrush(BTN_OFF)
        p.drawRoundedRect(QRectF(x, y, w, h), 4, 4)
        if v > 0.02:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ACCENT)
            p.drawRoundedRect(QRectF(x, y, w * v, h), 4, 4)
        self._text(p, x + w / 2, y + h / 2, f"{label} {v:.2f}", 9, TEXT, bold=True)

    # --- 全体 ---
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height() - self.INFO_H

        # 縦横それぞれ伸ばす（比は 1.5 倍まで）
        sx, sy = w / self.W0, h / self.H0
        sx = min(sx, sy * 1.5)
        sy = min(sy, sx * 1.5)
        p.save()
        tx, ty = (w - self.W0 * sx) / 2, (h - self.H0 * sy) / 2
        p.translate(tx, ty)
        p.scale(sx, sy)

        # トリガー・ショルダー
        self._trigger(p, "LT", 50, 2, 100, 16, "LT")
        self._trigger(p, "RT", 250, 2, 100, 16, "RT")
        self._rect_btn(p, "LB", 50, 22, 100, 14, 7, "LB")
        self._rect_btn(p, "RB", 250, 22, 100, 14, 7, "RB")

        # 本体
        body = QPainterPath()
        body.moveTo(120, 40)
        body.quadTo(200, 30, 280, 40)
        body.quadTo(340, 45, 362, 92)
        body.quadTo(388, 160, 382, 212)
        body.quadTo(376, 248, 344, 244)
        body.quadTo(318, 238, 300, 196)
        body.quadTo(290, 176, 268, 176)
        body.lineTo(132, 176)
        body.quadTo(110, 176, 100, 196)
        body.quadTo(82, 238, 56, 244)
        body.quadTo(24, 248, 18, 212)
        body.quadTo(12, 160, 38, 92)
        body.quadTo(60, 45, 120, 40)
        p.setPen(QPen(BODY_EDGE, 2))
        p.setBrush(BODY)
        p.drawPath(body)

        # 背面ボタン（点線＝裏側）
        self._rect_btn(p, "L4", 30, 192, 46, 28, 9, "L4", back=True)
        self._rect_btn(p, "R4", 324, 192, 46, 28, 9, "R4", back=True)

        # 中央のボタン
        self._rect_btn(p, "VIEW", 156, 66, 22, 14, 5)
        self._text(p, 167, 90, "View", 8, MUTED)
        self._rect_btn(p, "MENU", 222, 66, 22, 14, 5)
        self._text(p, 233, 90, "Menu", 8, MUTED)
        self._round_btn(p, "STEAM", 200, 60, 13)
        self._text(p, 200, 60, "Steam", 6.5, QColor("#0d0f12") if self._on("STEAM") else TEXT, bold=True)
        self._rect_btn(p, "QAM", 188, 86, 24, 14, 5, "…")

        # 左スティック（上）・十字キー（下）
        self._stick(p, "LX", "LY", "LS", 98, 96)
        self._rect_btn(p, "UP", 140, 118, 18, 22, 3)
        self._rect_btn(p, "DOWN", 140, 156, 18, 22, 3)
        self._rect_btn(p, "LEFT", 116, 139, 22, 18, 3)
        self._rect_btn(p, "RIGHT", 160, 139, 22, 18, 3)

        # 右スティック（下）
        self._stick(p, "RX", "RY", "RS", 254, 146)

        # ABXY
        self._round_btn(p, "Y", 306, 70, 14, "Y")
        self._round_btn(p, "B", 334, 98, 14, "B")
        self._round_btn(p, "A", 306, 126, 14, "A")
        self._round_btn(p, "X", 278, 98, 14, "X")

        # 下部の拡張ボタン
        self._rect_btn(p, "M1", 166, 180, 30, 16, 5, "M1")
        self._rect_btn(p, "M2", 204, 180, 30, 16, 5, "M2")
        p.restore()

        # --- 下の数値表示（引き伸ばさない） ---
        f = QFont("Consolas")
        f.setPointSizeF(9.5)
        p.setFont(f)
        y0 = self.height() - self.INFO_H + 4
        if self.state and self.state.connected:
            a = self.state.axes
            line1 = (f"L x={a.get('LX', 0):+.2f} y={a.get('LY', 0):+.2f}   "
                     f"R x={a.get('RX', 0):+.2f} y={a.get('RY', 0):+.2f}")
            pressed = [k for k, v in self.state.buttons.items() if v]
            line2 = "押下中: " + (", ".join(pressed) if pressed else "-")
            line2 += f"   (SDL番号: {self.state.raw_pressed})" if self.state.raw_pressed else ""
            p.setPen(MUTED)
        else:
            line1 = "コントローラー未接続"
            line2 = "コントローラーをつないでください（つなぐまで操作は送りません）"
            p.setPen(NG)
        p.drawText(QRectF(4, y0, self.width() - 8, 18), Qt.AlignmentFlag.AlignLeft, line1)
        p.setPen(MUTED)
        p.drawText(QRectF(4, y0 + 18, self.width() - 8, 18), Qt.AlignmentFlag.AlignLeft, line2)
        p.end()


# =====================================================================
#  推定マップ（機体姿勢込み）
# =====================================================================
def field_color(z):
    """上段（z = 0）は明るく、下の段ほど暗く"""
    t = max(0.0, min(1.0, (z + 1.417) / 1.417))
    return QColor(int(45 + 50 * t), int(52 + 50 * t), int(62 + 50 * t))


def draw_field(p, to_px, label=False):
    """config.FIELD_POLYS（上向きの面）を描く"""
    for z, pts in config.FIELD_POLYS:
        poly = QPolygonF([to_px(x, y) for x, y in pts])
        p.setPen(QPen(BTN_EDGE, 1))
        p.setBrush(field_color(z))
        p.drawPolygon(poly)
    # 狭隘部：ブロックの間のすき間（黄色の帯と幅）、ブロック（茶色）
    p.save()
    f = p.font()
    f.setPointSizeF(max(7.0, f.pointSizeF() * 0.8))
    p.setFont(f)
    for g in getattr(config, "FIELD_GATES", []):
        poly = QPolygonF([to_px(g["x0"], g["y0"]), to_px(g["x0"], g["y1"]),
                          to_px(g["x1"], g["y1"]), to_px(g["x1"], g["y0"])])
        p.setPen(QPen(QColor("#e0b84a"), 1, Qt.PenStyle.DashLine))
        p.setBrush(QColor(224, 184, 74, 70))
        p.drawPolygon(poly)
        c = to_px((g["x0"] + g["x1"]) / 2, (g["y0"] + g["y1"]) / 2)
        p.setPen(QColor("#e0b84a"))
        p.drawText(QRectF(c.x() - 40, c.y() - 8, 80, 16), Qt.AlignmentFlag.AlignCenter, "%.1fm" % g["width"])
    for pts in getattr(config, "FIELD_BLOCKS", []):
        p.setPen(QPen(QColor("#3a2e22"), 1))
        p.setBrush(QColor("#8a7560"))
        p.drawPolygon(QPolygonF([to_px(x, y) for x, y in pts]))
    p.restore()


def screen_angle(yaw):
    """地図の向き yaw（+x=0, 反時計回りが＋）を、画面上の回転角に変える。
    地図は「スタート時の前方 = 画面の上」で描くので、yaw = 0 で上向きになる"""
    return -90.0 - math.degrees(yaw)


class MapView(QWidget):
    def __init__(self, whole=False):
        super().__init__()
        self.setMinimumSize(160, 120)
        self.whole = whole              # True：フィールド全体を収める（2 画面目用）。False：機体を中心に MAP_VIEW_M 四方
        self.flat = whole and config.MAP_FLAT   # 整地：スタートのまわりだけ（10 cm 格子、フィールドは描かない。2026-12-03）
        self.x = self.y = self.yaw = 0.0
        self.valid = False
        self.trail = []
        self.particles = []             # 自己位置推定の候補（点で薄く描く）
        self.spread = None              # 候補の広がり [m]
        self.z = None                   # 地図から読んだ今の高さ [m]
        self.lost = False
        self.pitch_deg = None           # ロボットのピッチ角 [°]（しっぽの伸び → 機体の形・旋回の円に使う）
        self.child = None               # 子機がいるべき範囲（app/child_area.py。フィールド全体のときだけ）
        if whole and not self.flat and getattr(config, "SHOW_CHILD_AREA", True):
            try:
                from child_area import ChildArea
                self.child = ChildArea()
                if not self.child.ok:
                    self.child = None
            except Exception as e:
                print("子機の範囲を出せません:", e)

    def set_pitch(self, st):
        """ロボットの状態からピッチ角を受け取る（無ければ None）"""
        self.pitch_deg = math.degrees(st["pitch"]) if st and st.get("imu") and "pitch" in st else None

    def footprint(self):
        """今の機体の形（四角形のリスト、[m]）と、回転の中心からいちばん遠い点までの距離＝旋回の円の半径 [m]"""
        a, b = config.TAIL_PITCH_RETRACTED_DEG, config.TAIL_PITCH_EXTENDED_DEG
        k = 0.0 if self.pitch_deg is None or a == b else max(0.0, min(1.0, (self.pitch_deg - a) / (b - a)))
        d = config.TAIL_SLIDE_MM * k
        rects = [r for r in config.FOOTPRINT_FIXED] + \
                [(x0 - d, x1 - d, y0, y1) for x0, x1, y0, y1 in config.FOOTPRINT_SLIDE]
        rects = [tuple(v / 1000.0 for v in r) for r in rects]
        radius = max(math.hypot(x, y) for x0, x1, y0, y1 in rects for x in (x0, x1) for y in (y0, y1))
        return rects, radius, k

    def set_particles(self, pts, spread, z, lost):
        self.particles, self.spread, self.z, self.lost = pts, spread, z, lost

    def set_pose(self, x, y, yaw):
        self.x, self.y, self.yaw, self.valid = x, y, yaw, True
        if self.child is not None:
            self.child.track(x, y)          # 親機が通ったすき間を覚える
        if not self.trail or math.hypot(self.trail[-1][0] - x, self.trail[-1][1] - y) > 0.02:
            self.trail.append((x, y))
            del self.trail[:-5000]       # 古い軌跡は捨てる
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), DARK)

        if self.flat:
            # 整地：原点・機体・軌跡が収まる範囲（最低 FLAT_VIEW_M 四方）
            xs, ys = [0.0, self.x], [0.0, self.y]
            for tx, ty in self.trail[::5]:
                xs.append(tx)
                ys.append(ty)
            half = config.FLAT_VIEW_M / 2               # ふだんはスタートを真ん中に 1.2 m 四方で固定
            mx = 0.3
            x0, x1 = min(min(xs) - mx, -half), max(max(xs) + mx, half)
            y0, y1 = min(min(ys) - mx, -half), max(max(ys) + mx, half)
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            scale = min(w / (y1 - y0), (h - 24) / (x1 - x0))
        elif self.whole:
            # フィールド全体（＋原点・機体・軌跡）が収まる範囲を、余白付きで画面いっぱいに
            xs, ys = [0.0, self.x], [0.0, self.y]
            for _z, pts in config.FIELD_POLYS:
                xs += [q[0] for q in pts]
                ys += [q[1] for q in pts]
            for tx, ty in self.trail[::20]:
                xs.append(tx)
                ys.append(ty)
            mx = 0.3
            x0, x1, y0, y1 = min(xs) - mx, max(xs) + mx, min(ys) - mx, max(ys) + mx
            scale = min(w / (y1 - y0), (h - 24) / (x1 - x0))   # 画面の横 = y、縦 = x
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        else:
            scale = min(w, h) / config.MAP_VIEW_M       # [px/m]
            cx, cy = self.x, self.y

        # 画面の中心 = (cx, cy)。スタート時の前方（+x）を画面の上、左（+y）を画面の左に描く
        def to_px(x, y):
            return QPointF(w / 2 - (y - cy) * scale, h / 2 - (x - cx) * scale)

        # グリッド
        g = config.FLAT_GRID_M if self.flat else config.MAP_GRID_M
        n = int(max(w, h) / 2 / scale / g) + 2
        bx, by = round(cx / g), round(cy / g)
        for i in range(bx - n, bx + n + 1):          # x 一定の線（横線）
            major = self.flat and i % 5 == 0
            p.setPen(QPen(QColor("#3a4350" if major else "#232933"), 1))
            p.drawLine(to_px(i * g, (by - n) * g), to_px(i * g, (by + n) * g))
        for j in range(by - n, by + n + 1):          # y 一定の線（縦線）
            major = self.flat and j % 5 == 0
            p.setPen(QPen(QColor("#3a4350" if major else "#232933"), 1))
            p.drawLine(to_px((bx - n) * g, j * g), to_px((bx + n) * g, j * g))
        # フィールド（高さで色分け：明るい = 上段、暗い = 下の段）。整地の表示では描かない
        if not self.flat:
            draw_field(p, to_px)
        else:                                        # 1 m × 1 m の平地（スタートが真ん中）
            a = config.FLAT_AREA_M / 2
            p.setPen(QPen(QColor("#c86fb4"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(QPolygonF([to_px(a, a), to_px(a, -a), to_px(-a, -a), to_px(-a, a)]))

        # 子機がいるべき範囲（今の親機の位置で、ケーブルがペネ・ブロックの角で曲がる角度が小さい所）を緑で
        child_txt = None
        if self.child is not None and self.valid and not self.flat:
            cells, best = self.child.area(self.x, self.y)
            if cells is not None:
                from child_area import CELL
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(80, 200, 110, 110))
                half = CELL / 2
                for cx_, cy_ in cells:
                    p.drawPolygon(QPolygonF([to_px(cx_ - half, cy_ - half), to_px(cx_ - half, cy_ + half),
                                             to_px(cx_ + half, cy_ + half), to_px(cx_ + half, cy_ - half)]))
                child_txt = "子機の範囲（緑）：ケーブルが角で曲がる %.0f°" % best

        # 原点の軸（x:赤 y:緑）
        p.setPen(QPen(QColor("#a04a46"), 2))
        p.drawLine(to_px(0, 0), to_px(0.5, 0))
        p.setPen(QPen(QColor("#3d8a5c"), 2))
        p.drawLine(to_px(0, 0), to_px(0, 0.5))

        # 軌跡
        if len(self.trail) > 1:
            path = QPainterPath(to_px(*self.trail[0]))
            for t in self.trail[1:]:
                path.lineTo(to_px(*t))
            p.setPen(QPen(with_alpha(ACCENT, 0.45), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)

        # 自己位置推定の候補（点）と広がり（円）
        if self.particles:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(with_alpha(WARN, 0.55))
            for px, py in self.particles:
                p.drawEllipse(to_px(px, py), 1.6, 1.6)
        if self.spread is not None:
            p.setPen(QPen(with_alpha(WARN, 0.8), 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            r = max(self.spread * scale, 3.0)
            p.drawEllipse(to_px(self.x, self.y), r, r)

        # 機体（写真から読んだ形。しっぽの伸びはピッチ角から）と、その場で回ったときに収まる円
        rects, radius, k = self.footprint()
        c = to_px(self.x, self.y)
        p.setPen(QPen(with_alpha(OK, 0.9), 1.2, Qt.PenStyle.DashLine))
        p.setBrush(with_alpha(OK, 0.06))
        p.drawEllipse(c, radius * scale, radius * scale)
        p.save()
        p.translate(c)
        p.rotate(screen_angle(self.yaw))             # ここから先：右 = 機体の前、下 = 機体の右（y は符号を反転して描く）
        p.setPen(QPen(ACCENT_LIGHT, 1.2))
        p.setBrush(with_alpha(ACCENT, 0.75) if self.valid else with_alpha(MUTED, 0.5))
        for x0, x1, y0, y1 in rects:
            p.drawRect(QRectF(QPointF(x0 * scale, -y1 * scale), QPointF(x1 * scale, -y0 * scale)))
        tip = 0.19 * scale                            # 前向きの矢印
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawLine(QPointF(0, 0), QPointF(tip, 0))
        p.drawLine(QPointF(tip, 0), QPointF(tip * 0.7, tip * 0.25))
        p.drawLine(QPointF(tip, 0), QPointF(tip * 0.7, -tip * 0.25))
        p.restore()
        self._turn = (radius, k)

        # 文字
        f = QFont("Consolas")
        f.setPointSizeF(9)
        p.setFont(f)
        p.setPen(MUTED)
        if self.valid:
            txt = f"x={self.x:+.2f} m  y={self.y:+.2f} m  θ={math.degrees(self.yaw):+.1f}°"
            if self.spread is not None and not self.flat:
                txt += f"  高さ{self.z:+.2f} m  ±{self.spread:.2f} m" + ("  地図と合わない" if self.lost else "")
            r, k = getattr(self, "_turn", (None, 0))
            if r is not None:
                txt += f"  旋回円 φ{r * 2000:.0f} mm（しっぽ {k * 100:.0f}%" + \
                       (f"・ピッチ {self.pitch_deg:+.1f}°）" if self.pitch_deg is not None else "・IMU なし）")
        else:
            txt = "自己位置 未受信"
        p.drawText(QRectF(6, h - 20, w - 12, 18), Qt.AlignmentFlag.AlignLeft, txt)
        p.drawText(QRectF(6, 4, w - 12, 18), Qt.AlignmentFlag.AlignRight, f"1マス = {g} m")
        if child_txt:
            p.setPen(QColor(110, 210, 130))
            p.drawText(QRectF(6, 4, w - 12, 18), Qt.AlignmentFlag.AlignLeft, child_txt)
        p.end()


# =====================================================================
#  位置補正：上から見たフィールドの上で、カーソル（場所と向き）を選ぶ
#    画面の上 = +x（スタート時の前方）、左 = +y（左）。スティックの向きと画面の向きが一致する
# =====================================================================
class PoseSelectView(QWidget):
    def __init__(self):
        super().__init__()
        self.cx = self.cy = self.cyaw = 0.0      # カーソル（選んでいる位置）
        self.rx = self.ry = self.ryaw = 0.0      # 今の推定位置
        self.robot_valid = False

    def begin(self, x, y, yaw, valid):
        """モードに入ったとき：カーソルを今の推定位置から始める"""
        self.rx, self.ry, self.ryaw, self.robot_valid = x, y, yaw, valid
        self.cx, self.cy, self.cyaw = x, y, yaw
        self.update()

    def move(self, lx, ly, rx, dt):
        """スティックでカーソルを動かす（SDLの向き：右・下が +）"""
        dz = lambda v: 0.0 if abs(v) < config.STICK_DEADZONE else v
        self.cx += -dz(ly) * config.POSE_CURSOR_SPEED * dt     # 上に倒す → 前（画面の上）
        self.cy += -dz(lx) * config.POSE_CURSOR_SPEED * dt     # 左に倒す → 左
        self.cyaw += -dz(rx) * math.radians(config.POSE_CURSOR_TURN) * dt
        self.cyaw = math.atan2(math.sin(self.cyaw), math.cos(self.cyaw))
        self.update()

    def _bounds(self):
        xs = [x for _, pts in config.FIELD_POLYS for x, _ in pts] + [self.cx, self.rx]
        ys = [y for _, pts in config.FIELD_POLYS for _, y in pts] + [self.cy, self.ry]
        return min(xs) - 0.3, max(xs) + 0.3, min(ys) - 0.3, max(ys) + 0.3

    def _arrow(self, p, to_px, x, y, yaw, scale, fill, edge):
        s = config.ROBOT_SIZE_M * scale / 2
        p.save()
        p.translate(to_px(x, y))
        p.rotate(screen_angle(yaw))
        shape = QPainterPath(QPointF(s * 1.3, 0))
        for pt in [(s * 0.5, s), (-s, s), (-s, -s), (s * 0.5, -s)]:
            shape.lineTo(QPointF(*pt))
        shape.closeSubpath()
        p.setPen(QPen(edge, 2))
        p.setBrush(fill)
        p.drawPath(shape)
        p.restore()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), DARK)
        x0, x1, y0, y1 = self._bounds()
        top = 34                                   # 上の帯（モードの表示）
        bottom = 40                                # 下の説明
        ah = h - top - bottom
        scale = min(w / (y1 - y0), ah / (x1 - x0))
        ox = w / 2 + (y0 + y1) / 2 * scale
        oy = top + ah / 2 + (x0 + x1) / 2 * scale

        def to_px(x, y):                           # 前（+x）が上、左（+y）が左
            return QPointF(ox - y * scale, oy - x * scale)

        # 0.5 m グリッド
        p.setPen(QPen(QColor("#232933"), 1))
        g = 0.5
        for i in range(int(x0 / g) - 1, int(x1 / g) + 2):
            p.drawLine(to_px(i * g, y0), to_px(i * g, y1))
        for j in range(int(y0 / g) - 1, int(y1 / g) + 2):
            p.drawLine(to_px(x0, j * g), to_px(x1, j * g))

        # フィールドの形（高さで色分け）
        f = QFont()
        f.setPointSizeF(10)
        p.setFont(f)
        draw_field(p, to_px)

        # 一番上：今は位置補正モードであることをはっきり出す
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(with_alpha(WARN, 0.9))
        p.drawRect(QRectF(0, 0, w, 28))
        f.setPointSizeF(11)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#1a1300"))
        p.drawText(QRectF(10, 0, w - 20, 28), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   "位置補正モード：ロボットは止まっています。スティックで動くのは黄色のカーソルです")

        # 原点（スタート位置）
        p.setPen(QPen(QColor("#a04a46"), 2))
        p.drawLine(to_px(0, 0), to_px(0.3, 0))
        p.setPen(QPen(QColor("#3d8a5c"), 2))
        p.drawLine(to_px(0, 0), to_px(0, 0.3))

        # 今の推定位置（灰）と、選んでいる位置（黄）
        if self.robot_valid:
            self._arrow(p, to_px, self.rx, self.ry, self.ryaw, scale, with_alpha(MUTED, 0.5), MUTED)
        self._arrow(p, to_px, self.cx, self.cy, self.cyaw, scale, with_alpha(WARN, 0.7), WARN)

        # 説明
        f.setPointSizeF(11)
        f.setBold(True)
        p.setFont(f)
        p.setPen(WARN)
        p.drawText(QRectF(10, h - 36, w - 20, 18), Qt.AlignmentFlag.AlignLeft,
                   f"位置補正  x={self.cx:+.2f} m  y={self.cy:+.2f} m  θ={math.degrees(self.cyaw):+.0f}°")
        f.setBold(False)
        f.setPointSizeF(9.5)
        p.setFont(f)
        p.setPen(MUTED)
        p.drawText(QRectF(10, h - 18, w - 20, 18), Qt.AlignmentFlag.AlignLeft,
                   "Lスティック：場所 ／ Rスティック左右：向き ／ R4：決定 ／ View：取消（灰色＝今の推定位置）")
        p.end()


# =====================================================================
#  姿勢・状態（サブ枠を十字キー右で切り替えたときに出る）
#    左：ロール（正面から見た傾き。±5°を超えたら赤）
#    中：ピッチ（横から見た傾き。＋で前下がり）
#    右：方位・位置・しっぽ・回収機構・車輪の速さ
# =====================================================================
ROLL_LIMIT_DEG = 5.0


class AttitudeView(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(200, 120)
        self.roll = self.pitch = self.yaw = 0.0
        self.x = self.y = self.z = 0.0
        self.joints = {}
        self.wheel_speed = {"wheel_left_joint": 0.0, "wheel_right_joint": 0.0}
        self._last_joints = None
        self.valid = False

    def set_pose(self, x, y, z, qx, qy, qz, qw):
        self.x, self.y, self.z = x, y, z
        self.roll = math.atan2(2 * (qw * qx + qy * qz), 1 - 2 * (qx * qx + qy * qy))
        self.pitch = math.asin(max(-1.0, min(1.0, 2 * (qw * qy - qz * qx))))
        self.yaw = math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
        self.valid = True
        self.update()

    def set_joints(self, names, positions):
        now = time.perf_counter()
        new = dict(zip(names, positions))
        if self._last_joints:
            t0, old = self._last_joints
            dt = now - t0
            if dt > 1e-3:
                for k in self.wheel_speed:
                    if k in new and k in old:
                        # 車輪の回転速度 → 地面に対する速さ [m/s]（車輪半径 0.13 m）
                        v = (new[k] - old[k]) / dt * 0.130
                        self.wheel_speed[k] = 0.7 * self.wheel_speed[k] + 0.3 * v
        self._last_joints = (now, new)
        self.joints.update(new)
        self.update()

    # --- 部品 ---
    def _gauge_frame(self, p, r, title, value_deg, warn):
        p.setPen(QPen(LINE, 1))
        p.setBrush(DARK)
        p.drawRoundedRect(r, 8, 8)
        f = QFont()
        f.setPointSizeF(9)
        p.setFont(f)
        p.setPen(MUTED)
        p.drawText(QRectF(r.x() + 6, r.y() + 2, r.width() - 12, 18), Qt.AlignmentFlag.AlignLeft, title)
        f.setPointSizeF(15)
        f.setBold(True)
        p.setFont(f)
        p.setPen(NG if warn else TEXT)
        p.drawText(QRectF(r.x(), r.bottom() - 30, r.width(), 26), Qt.AlignmentFlag.AlignCenter,
                   f"{value_deg:+.1f}°")

    def _roll_gauge(self, p, r):
        deg = math.degrees(self.roll)
        warn = abs(deg) > ROLL_LIMIT_DEG
        self._gauge_frame(p, r, "ロール（正面）", deg, warn)
        c = QPointF(r.center().x(), r.y() + (r.height() - 30) / 2 + 10)
        size = min(r.width(), r.height() - 40) * 0.42
        # ±5° の範囲（扇形）
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(with_alpha(OK, 0.15))
        rect = QRectF(c.x() - size * 1.1, c.y() - size * 1.1, size * 2.2, size * 2.2)
        p.drawPie(rect, int((90 - ROLL_LIMIT_DEG) * 16), int(2 * ROLL_LIMIT_DEG * 16))
        # 水平線
        p.setPen(QPen(BTN_EDGE, 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(c.x() - size * 1.1, c.y()), QPointF(c.x() + size * 1.1, c.y()))
        # 機体（正面）：胴体と左右の車輪
        p.save()
        p.translate(c)
        p.rotate(deg)        # ＋ロール = 右が下がる（画面では時計回り）
        col = NG if warn else ACCENT
        p.setPen(QPen(col, 2))
        p.setBrush(with_alpha(col, 0.25))
        p.drawRect(QRectF(-size * 0.55, -size * 0.25, size * 1.1, size * 0.5))
        p.setBrush(with_alpha(col, 0.5))
        for sx in (-1, 1):
            p.drawRoundedRect(QRectF(sx * size * 0.75 - size * 0.15, -size * 0.5, size * 0.3, size), 4, 4)
        p.drawLine(QPointF(0, -size * 0.6), QPointF(0, -size * 0.85))   # 上向きの目印
        p.restore()

    def _pitch_gauge(self, p, r):
        deg = math.degrees(self.pitch)
        self._gauge_frame(p, r, "ピッチ（横・＋で前下がり）", deg, False)
        c = QPointF(r.center().x(), r.y() + (r.height() - 30) / 2 + 10)
        size = min(r.width(), r.height() - 40) * 0.42
        p.setPen(QPen(BTN_EDGE, 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(c.x() - size * 1.1, c.y()), QPointF(c.x() + size * 1.1, c.y()))
        p.save()
        p.translate(c)
        p.rotate(deg)        # ＋ピッチ = 前（右）が下がる
        p.setPen(QPen(ACCENT, 2))
        p.setBrush(with_alpha(ACCENT, 0.2))
        p.drawEllipse(QPointF(0, 0), size * 0.55, size * 0.55)          # 車輪
        p.setBrush(with_alpha(ACCENT, 0.4))
        p.drawRect(QRectF(-size * 0.4, -size * 0.2, size * 0.8, size * 0.4))  # 胴体
        # しっぽ（後ろ下へ伸びる）
        tail = self.joints.get("tail_joint", 0.0)
        L = size * (0.6 + tail / 0.14 * 0.5)
        tx, tz = -0.5736, -0.8192
        end = QPointF(-size * 0.5 + tx * L, -tz * L * 0.6)
        p.setPen(QPen(WARN, 3))
        p.drawLine(QPointF(-size * 0.3, 0), end)
        p.setBrush(with_alpha(WARN, 0.5))
        p.drawEllipse(end, size * 0.15, size * 0.15)
        p.setPen(QPen(MUTED, 1))
        p.drawText(QRectF(size * 0.6, -size * 0.2, size * 0.6, 16), Qt.AlignmentFlag.AlignLeft, "前→")
        p.restore()

    def _bar(self, p, x, y, w, label, value, lo, hi, unit, color):
        f = QFont()
        f.setPointSizeF(9)
        p.setFont(f)
        p.setPen(MUTED)
        p.drawText(QRectF(x, y, w, 16), Qt.AlignmentFlag.AlignLeft, label)
        p.setPen(TEXT)
        p.drawText(QRectF(x, y, w, 16), Qt.AlignmentFlag.AlignRight, unit.format(value))
        bar = QRectF(x, y + 18, w, 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(BTN_OFF)
        p.drawRoundedRect(bar, 4, 4)
        t = (value - lo) / (hi - lo) if hi > lo else 0
        t = max(0.0, min(1.0, t))
        if lo < 0 < hi:          # 0 を中心に左右へ伸びるバー
            z = (0 - lo) / (hi - lo)
            a, b = sorted((z, t))
            p.setBrush(color)
            p.drawRoundedRect(QRectF(bar.x() + bar.width() * a, bar.y(), bar.width() * (b - a), bar.height()), 4, 4)
        else:
            p.setBrush(color)
            p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * t, bar.height()), 4, 4)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        gw = min(w * 0.3, h)
        self._roll_gauge(p, QRectF(0, 0, gw - 6, h))
        self._pitch_gauge(p, QRectF(gw, 0, gw - 6, h))

        # 右側：数値とバー
        x = gw * 2 + 4
        bw = w - x - 4
        y = 0
        f = QFont("Consolas")
        f.setPointSizeF(10)
        p.setFont(f)
        p.setPen(TEXT if self.valid else MUTED)
        p.drawText(QRectF(x, y, bw, 18), Qt.AlignmentFlag.AlignLeft,
                   f"方位 {math.degrees(self.yaw):+6.1f}°   高さ {self.z:+.2f} m")
        y += 18
        p.drawText(QRectF(x, y, bw, 18), Qt.AlignmentFlag.AlignLeft,
                   f"位置 x={self.x:+.2f}  y={self.y:+.2f} m")
        y += 24
        j = self.joints.get
        rows = [
            ("しっぽ", j("tail_joint", 0.0) * 1000, 0, 140, "{:+.0f} mm", WARN),
            ("回収機構", j("collector_joint", 0.0) * 1000, 0, 50, "{:.0f} mm", OK),
            ("左車輪", self.wheel_speed["wheel_left_joint"], -0.5, 0.5, "{:+.2f} m/s", ACCENT),
            ("右車輪", self.wheel_speed["wheel_right_joint"], -0.5, 0.5, "{:+.2f} m/s", ACCENT),
        ]
        step = max(30, (h - y) / len(rows))
        for label, v, lo, hi, unit, color in rows:
            self._bar(p, x, y, bw, label, v, lo, hi, unit, color)
            y += step
        if not self.valid:
            p.setPen(MUTED)
            p.drawText(QRectF(0, h - 16, w, 16), Qt.AlignmentFlag.AlignRight, "ロボット未接続")
        p.end()


# =====================================================================
#  カメラ映像
# =====================================================================
class CameraView(QWidget):
    def __init__(self, nosignal_text="NO SIGNAL"):
        super().__init__()
        self.setMinimumSize(160, 90)
        self.image = None
        self.nosignal_text = nosignal_text
        self.last_frame = 0.0

    def set_image(self, img: QImage):
        self.image = img
        self.last_frame = time.time()
        self.update()

    def clear(self):
        self.image = None
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), DARK)
        if self.image is not None and not self.image.isNull():
            img = self.image.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
            p.drawImage(QPointF((self.width() - img.width()) / 2,
                                (self.height() - img.height()) / 2), img)
        else:
            p.setPen(MUTED)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.nosignal_text)
        p.end()


# =====================================================================
#  機能の ON/OFF 表示（コントローラーとターミナルの間）
# =====================================================================
HEADING_STEP = 5.0     # 1 画面目の地磁気の向きの表示の刻み [°]


class StatusPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(170, 230)
        self.state = None
        self.robot_connected = False
        self.heading = None             # ロボットの status["heading"]（初期位置取り・地磁気の向き）
        self.robot_auto = None          # ロボットの status["auto"]（"doing"：今動いている自動の動き）

    def set_heading(self, status):
        self.heading = None if status is None else status.get("heading")
        self.robot_auto = None if status is None else status.get("auto")   # 今動いている自動の動き（"doing"）
        self.power = None if status is None else status.get("power")
        self.update()

    def _power_row(self):
        """ラズパイの 5V 入力の電圧（ロボットが 2 秒ごとに測る）。4.85 V 未満・電圧不足で赤"""
        pw = getattr(self, "power", None) if self.robot_connected else None
        if not pw or pw.get("v5") is None:
            if pw and pw.get("uv_now"):
                return ("ラズパイ電源", "電圧不足！", True, NG)
            return ("ラズパイ電源", "-", False, ACCENT)
        v = pw["v5"]
        low = pw.get("uv_now") or v < 4.85
        txt = f"{v:.2f} V" + ("  不足！" if pw.get("uv_now") else "  (下がったことあり)" if pw.get("uv_seen") else "")
        return ("ラズパイ電源", txt, True, NG if low else WARN if pw.get("uv_seen") or v < 5.0 else OK)

    def set_state(self, state, robot_connected):
        self.state, self.robot_connected = state, robot_connected
        self.update()

    def _heading_row(self):
        """地磁気の向き（初期位置取り。RB でやり直し、LB で最初の向きに戻る）
        地磁気の向きはセンサの細かさ・乱れで 1° 単位ではあてにならないので、1 画面目は 5° 単位で出す（2026-12-03）"""
        hd = self.heading if self.robot_connected else None
        if not hd:
            return ("向き・地磁気 (RB)", "-", False, ACCENT)
        s = hd.get("state")
        if s in ("left", "right"):
            return ("向き・地磁気 (RB)", f"測定中 {hd.get('turned', 0):+d}°", True, WARN)
        if s == "wait":
            return ("向き・地磁気 (RB)", "まもなく回ります", True, WARN)
        if s == "failed" and hd.get("yaw") is None:
            return ("向き・地磁気 (RB)", "失敗（RB）", True, NG)
        if hd.get("yaw") is not None:
            return ("向き・地磁気 (RB)", f"{HEADING_STEP * round(hd['yaw'] / HEADING_STEP):+.0f}°", True, ACCENT)
        if s == "done":
            return ("向き・地磁気 (RB)", "乱れている", True, WARN)
        return ("向き・地磁気 (RB)", "未測定", False, ACCENT)

    def paintEvent(self, ev):
        from operator_state import STAIR_PHASES
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        st = self.state
        if st is None:
            p.end()
            return

        y = 0
        # 非常停止は一番上に大きく
        h = 36
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(NG if st.estop else QColor("#23402f"))
        p.drawRoundedRect(QRectF(0, y, w, h), 8, 8)
        f = QFont()
        f.setPointSizeF(12)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff") if st.estop else OK)
        p.drawText(QRectF(0, y, w, h), Qt.AlignmentFlag.AlignCenter,
                   "非常停止中（Xで解除）" if st.estop else "運転可")
        y += h + 8

        doing = ((self.robot_auto or {}).get("doing") if self.robot_connected else None)
        rows = [
            ("操作", ("自動：" + doing) if doing else "手動", bool(doing), WARN),
            ("階段 (RT上/LT下)", {"up": "上", "down": "下"}.get(st.stair_mode, "OFF"),
             bool(st.stair_mode), WARN),
            ("ブラシ (Y)", "ON" if st.brush else "OFF", st.brush, ACCENT),
            ("カメラ (←→)", "入替" if st.camera_swapped else "通常", st.camera_swapped, ACCENT),
            ("位置補正 (R4)", "選択中" if st.pose_mode else "-", st.pose_mode, WARN),
            self._heading_row(),
            self._power_row(),
        ]
        row_h = max(22, min(32, (self.height() - y - 20) / len(rows)))
        label_w = w * 0.52
        for label, value, on, color in rows:
            f.setPointSizeF(8.5)
            f.setBold(False)
            p.setFont(f)
            p.setPen(TEXT if on else MUTED)
            p.drawText(QRectF(2, y, label_w - 4, row_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
            # 状態のピル（右側）
            f.setBold(True)
            p.setFont(f)
            pill = QRectF(label_w, y + 3, w - label_w - 2, row_h - 6)
            p.setPen(QPen(color if on else LINE, 1.2))
            p.setBrush(with_alpha(color, 0.25) if on else Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(pill, 6, 6)
            p.setPen(TEXT if on else MUTED)
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, value)
            y += row_h

        f.setPointSizeF(8.5)
        f.setBold(False)
        p.setFont(f)
        p.setPen(MUTED)
        p.drawText(QRectF(0, self.height() - 18, w, 18), Qt.AlignmentFlag.AlignLeft,
                   "ロボットの状態" if self.robot_connected else "プレビュー（ロボット未接続）")
        p.end()


# =====================================================================
#  階段モード：RT = 上、LT = 下。「上」のときはロボット側の自動制御
#  （ロール角保持・しっぽ自動）の様子も出す
# =====================================================================
class StairView(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(96)
        self.op_stair = ""            # PC 側の状態（ロボット未接続のときのプレビュー）
        self.robot = None             # ロボットから届いた状態

    def set_op(self, stair_mode):
        if stair_mode != self.op_stair:
            self.op_stair = stair_mode
            self.update()

    def set_robot(self, st):
        self.robot = st
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        st = self.robot or {}
        mode = st.get("stair_mode", self.op_stair) if self.robot is not None else self.op_stair
        on = bool(mode)
        names = {"up": "階段（上）", "down": "階段（下）"}
        auto = st.get("auto") or {}
        # 帯：ON はオレンジで大きく
        band = QRectF(0, 0, w, min(40, h * 0.42))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(WARN if on else QColor("#23272f"))
        p.drawRoundedRect(band, 8, 8)
        f = QFont()
        f.setPointSizeF(12)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#1a1200") if on else MUTED)
        p.drawText(band, Qt.AlignmentFlag.AlignCenter,
                   f"{names.get(mode, '階段')}  ON" if on else "階段 OFF（RT上／LT下）")
        # 自動制御の様子
        y = band.bottom() + 6
        line_h = max(18, (h - y) / 2)
        f.setPointSizeF(9)
        f.setBold(False)
        p.setFont(f)
        if not on:
            p.setPen(MUTED)
            p.drawText(QRectF(4, y, w - 8, h - y), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                       "上：ロール・ピッチ保持\n下：Lスティック後ろで足を縮めて後退")
            p.end()
            return

        if self.robot is None:
            rows = [("ロール角保持", "ロボット未接続", MUTED), ("ピッチ保持", "ロボット未接続", MUTED)]
        elif not auto.get("on"):
            why = "IMU なし" if not st.get("imu") else "停止中"
            rows = [("ロール角保持", why, NG), ("ピッチ保持", why, NG)]
        else:
            k, side = auto.get("roll_k"), auto.get("roll_side")
            if side:
                side_j = "左" if side == "left" else "右"
                roll_txt, roll_c = (f"{side_j}の車輪を停止" if k == 0 else f"{side_j}の車輪 ×{k:.2f}"), (NG if k == 0 else WARN)
            else:
                roll_txt, roll_c = "水平（補正なし）", OK
            d, ref = auto.get("tail", 0), auto.get("tail_ref")
            ref_txt = "" if ref is None else f"（基準 {ref:+.1f}°）"
            if mode != "up":
                tail_txt, tail_c = "なし（階段（下）では使わない）", MUTED
            elif not auto.get("pitch_hold", True):
                tail_txt, tail_c = "OFF", MUTED
            elif d > 0:
                tail_txt, tail_c = "伸ばしている" + ref_txt, WARN
            elif d < 0:
                tail_txt, tail_c = "縮めている" + ref_txt, WARN
            else:
                tail_txt, tail_c = ("待機" + ref_txt) if ref is not None else "基準を取っています", OK
            rows = [("ロール角保持", roll_txt, roll_c), ("ピッチ保持", tail_txt, tail_c)]
        for i, (label, text, col) in enumerate(rows):
            r = QRectF(4, y + i * line_h, w - 8, line_h)
            p.setPen(MUTED)
            p.drawText(r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
            p.setPen(col)
            f.setBold(True)
            p.setFont(f)
            p.drawText(r.adjusted(w * 0.42, 0, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            f.setBold(False)
            p.setFont(f)
        p.end()


# =====================================================================
#  タイマー：画面の「開始／リセット」ボタンが押されてからの時間
#    押すと開始 → もう一度押すとリセット（0 に戻って待機）
# =====================================================================
class TimerView(QWidget):
    def __init__(self):
        super().__init__()
        self.t0 = None
        lay = QHBoxLayout(self)                   # 小さく 1 行で：時間 ＋ 説明
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.label = QLabel("00:00.0")
        self.label.setObjectName("timer")
        self.state = QLabel("待機中：ボタンで開始")
        self.state.setObjectName("muted")
        lay.addWidget(self.label)
        lay.addWidget(self.state, 1)

    def press_x(self):
        """ボタンが押されたとき：待機中なら開始、計測中ならリセット。戻り値はログ用の文字列"""
        if self.t0 is None:
            self.start()
            return "タイマー開始"
        self.reset()
        return "タイマーをリセット"

    def start(self):
        if self.t0 is not None:
            return False
        self.t0 = time.perf_counter()
        self.label.setProperty("running", True)
        self.label.setStyleSheet("color: #4cd08a;")
        self.state.setText("計測中：もう一度押すとリセット")
        return True

    def reset(self):
        self.t0 = None
        self.label.setStyleSheet("")
        self.label.setText("00:00.0")
        self.state.setText("待機中：ボタンで開始")

    def tick(self):
        if self.t0 is None:
            return
        sec = time.perf_counter() - self.t0
        m = int(sec // 60)
        self.label.setText(f"{m:02d}:{sec - m * 60:04.1f}")


# =====================================================================
#  ターミナル（ログ）
# =====================================================================
class Terminal(QPlainTextEdit):
    COLORS = {"info": "#d8dde5", "warn": "#f0b84a", "err": "#e0605a"}

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setMaximumBlockCount(1000)
        self.setObjectName("terminal")

    def _file(self, t, level, msg):
        """logs/app_日時.txt にも書く（2026-12-03：あとから何を押したか・何が出たかを確かめるため）"""
        if getattr(self, "_fp", False) is None:
            return
        try:
            if not getattr(self, "_fp", None):
                d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
                os.makedirs(d, exist_ok=True)
                self._fp = open(os.path.join(d, time.strftime("app_%Y%m%d_%H%M%S.txt")), "a",
                                encoding="utf-8", buffering=1)
            self._fp.write(f"{t} [{level}] {msg}\n")
        except OSError:
            self._fp = None                               # 書けないときはあきらめる（画面には出る）

    def file_only(self, msg, level="info"):
        """画面には出さず、ファイルにだけ書く（ボタンの押した・離したなど）"""
        self._file(time.strftime("%H:%M:%S.") + "%03d" % (time.time() % 1 * 1000), level, msg)

    def log(self, msg, level="info"):
        t = time.strftime("%H:%M:%S")
        self._file(time.strftime("%H:%M:%S.") + "%03d" % (time.time() % 1 * 1000), level, msg)
        color = self.COLORS.get(level, self.COLORS["info"])
        bar = self.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        self.appendHtml(f'<span style="color:#7d8794">{t}</span> '
                        f'<span style="color:{color}">{html.escape(msg)}</span>')
        if at_bottom:
            bar.setValue(bar.maximum())


def small_button(text):
    b = QPushButton(text)
    b.setObjectName("small")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


# =====================================================================
#  各操縦ボタンの早見表（右上）。いまの割り当てを 1 枚で見る
#    ボタンの割り当てを変えたら、ここ（CHEAT_ROWS）も直す
# =====================================================================
CHEAT_ROWS = [
    ("走行", None),
    ("Lスティック", "前後・旋回"),
    ("Rスティック↕", "しっぽ（足）"),
    ("十字 ↑↓", "回収アーム（↓は床まで自動）"),
    ("十字 ←→", "カメラ入替"),
    ("Y", "回収ブラシ"),
    ("RS / L4", "ピッチ保持 ON／OFF"),
    ("階段（手動）", None),
    ("RT", "階段（上り）ON／OFF"),
    ("LT", "階段（下り）ON／OFF"),
    ("自動", None),
    ("A", "段を1段上る（毎段押す）"),
    ("B", "段を1段下る（毎段押す）"),
    ("RB", "初期位置取り"),
    ("LB", "最初の向きへ"),
    ("M1", "30cm四角（右回り）"),
    ("M2", "M1 の逆再生（戻る）"),
    ("止める", None),
    ("X", "非常停止 ON／OFF"),
    ("その他", None),
    ("R4", "位置補正（View取消）"),
    ("予定", None),
    ("Menu", "次の場面へ（PtoP）"),
    ("空き", None),
    ("LS", "自動の動き用"),
]


class MenuSelect(QWidget):
    """Menu の場面のプルダウン：次に Menu を押したときに動く場面を選ぶ（ロボットの今の場面も表示する。12/7）
    on_select(n)：選んだ場面番号（1 から）を受け取る関数"""

    def __init__(self, on_select):
        super().__init__()
        self.on_select = on_select
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.label = QLabel("Menu 次の場面")
        self.label.setStyleSheet("color: #9aa4b2;")
        self.combo = QComboBox()
        for i, name in enumerate(getattr(config, "MENU_SCENES", []), 1):
            self.combo.addItem(f"{i}：{name}")
        self.combo.setStyleSheet("QComboBox { background: #1b2028; color: #e6e9ee; border: 1px solid #3a4350; padding: 2px 6px; }"
                                 "QComboBox QAbstractItemView { background: #1b2028; color: #e6e9ee; selection-background-color: #2f6fb0; }")
        self.combo.activated.connect(self._picked)
        self.state = QLabel("")
        self.state.setStyleSheet("color: #7fd18b;")
        lay.addWidget(self.label, 0)
        lay.addWidget(self.combo, 1)
        lay.addWidget(self.state, 0)
        self._t_pick = 0.0

    def _picked(self, idx):
        self._t_pick = time.monotonic()
        self.on_select(idx + 1)

    def set_robot(self, st):
        """ロボットの status の menu_next（次の場面）・menu_active（動いている）を表示に反映"""
        if not st or "menu_next" not in st:
            return
        n = int(st["menu_next"])
        self.state.setText("実行中" if st.get("menu_active") else "")
        if self.combo.view().isVisible() or time.monotonic() - self._t_pick < 1.5:
            return                                 # 選んでいる途中・選んだ直後は上書きしない
        if 1 <= n <= self.combo.count() and self.combo.currentIndex() != n - 1:
            self.combo.setCurrentIndex(n - 1)


class CheatSheet(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(180, 300)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        n_head = sum(1 for _, v in CHEAT_ROWS if v is None)
        n_row = len(CHEAT_ROWS) - n_head
        row_h = max(14.0, min(30.0, h / (n_row + n_head * 1.15)))
        fs = max(7.0, min(10.5, row_h * 0.40, w / 24))
        f = QFont()
        key_w = w * 0.36
        y = 0.0
        for key, what in CHEAT_ROWS:
            if what is None:                       # 見出し
                f.setPointSizeF(fs * 0.85)
                f.setBold(True)
                p.setFont(f)
                p.setPen(ACCENT)
                p.drawText(QRectF(0, y, w, row_h * 1.15), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, key)
                y += row_h * 1.15
                continue
            # キー（角丸の枠）
            r = QRectF(2, y + row_h * 0.12, key_w - 8, row_h * 0.76)
            p.setPen(QPen(BTN_EDGE, 1))
            p.setBrush(PANEL)
            p.drawRoundedRect(r, 5, 5)
            f.setPointSizeF(fs)
            f.setBold(True)
            p.setFont(f)
            p.setPen(TEXT)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, key)
            f.setBold(False)
            p.setFont(f)
            p.drawText(QRectF(key_w, y, w - key_w, row_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, what)
            y += row_h
        p.end()


# =====================================================================
#  ラズパイ電圧（上段の小さな箱）。status["power"] を渡す
# =====================================================================
class PowerView(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName("timer")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_power(None)

    def set_power(self, pw):
        if not pw or (pw.get("v5") is None and not pw.get("uv_now")):
            txt, col = "-.-- V", MUTED
        elif pw.get("v5") is None:
            txt, col = "電圧不足！", NG
        else:
            v = pw["v5"]
            txt = f"{v:.2f} V" + ("  不足！" if pw.get("uv_now") else "")
            col = NG if pw.get("uv_now") or v < 4.85 else WARN if pw.get("uv_seen") or v < 5.0 else OK
        key = (txt, col.name())
        if getattr(self, "_last", None) == key:
            return
        self._last = key
        self.setText(txt)
        self.setStyleSheet(f"color: {col.name()};")


# =====================================================================
#  IMU の各軸グラフ（2 画面目）。3 本の線（前・左・上）を直近 HIST 秒ぶん描く
#    縦軸は表示中の値に合わせて自動で広げ縮め（min_span より狭くはしない）
# =====================================================================
AXIS_COLORS = [QColor("#e0605a"), QColor("#4cd08a"), QColor("#3fb6ff")]   # X・Y・Z（2 画面目では X 左・Y 前・Z 上）


class ImuGraph(QWidget):
    HIST = 10.0

    def __init__(self, title, unit, names=("前", "左", "上"), min_span=1.0, fmt="{:+.2f}"):
        super().__init__()
        self.setMinimumSize(200, 90)
        self.title, self.unit, self.names, self.min_span, self.fmt = title, unit, names, min_span, fmt
        self.hist = collections.deque()          # (時刻, v0, v1, v2)。値が無いところは None

    def add(self, t, vals):
        self.hist.append((t, *vals))
        while self.hist and t - self.hist[0][0] > self.HIST:
            self.hist.popleft()

    def clear(self):
        self.hist.clear()
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), DARK)
        f = QFont()
        f.setPointSizeF(9)
        f.setBold(True)
        p.setFont(f)
        # 見出しと、今の値（色つき）
        p.setPen(TEXT)
        p.drawText(QRectF(6, 2, w * 0.4, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{self.title} [{self.unit}]")
        last = self.hist[-1][1:] if self.hist else (None, None, None)
        x = w - 6
        for i in (2, 1, 0):
            v = last[i]
            txt = f"{self.names[i]} " + (self.fmt.format(v) if v is not None else "-")
            tw = p.fontMetrics().horizontalAdvance(txt)
            p.setPen(AXIS_COLORS[i])
            p.drawText(QRectF(x - tw, 2, tw, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, txt)
            x -= tw + 14
        area = QRectF(44, 22, w - 50, h - 28)
        vals = [v for row in self.hist for v in row[1:] if v is not None]
        if vals:
            lo, hi = min(vals), max(vals)
        else:
            lo, hi = -self.min_span / 2, self.min_span / 2
        if hi - lo < self.min_span:
            c = (hi + lo) / 2
            lo, hi = c - self.min_span / 2, c + self.min_span / 2
        pad = (hi - lo) * 0.08
        lo, hi = lo - pad, hi + pad
        ty = lambda v: area.bottom() - (v - lo) / (hi - lo) * area.height()
        # 枠・目盛り（上・真ん中・下）と 0 の線
        f.setBold(False)
        f.setPointSizeF(8)
        p.setFont(f)
        p.setPen(QPen(LINE, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(area)
        p.setPen(MUTED)
        for v in (hi, (hi + lo) / 2, lo):
            p.drawText(QRectF(0, ty(v) - 8, 40, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{v:.3g}")
        if lo < 0 < hi:
            p.setPen(QPen(QColor("#4a5260"), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(area.left(), ty(0)), QPointF(area.right(), ty(0)))
        # 線
        if len(self.hist) > 1:
            t_end = time.monotonic()
            tx = lambda t: area.right() - (t_end - t) / self.HIST * area.width()
            for i in range(3):
                path, pen_down = QPainterPath(), False
                for row in self.hist:
                    v = row[i + 1]
                    if v is None:
                        pen_down = False
                        continue
                    pt = QPointF(max(area.left(), tx(row[0])), ty(v))
                    if pen_down:
                        path.lineTo(pt)
                    else:
                        path.moveTo(pt)
                        pen_down = True
                p.setPen(QPen(AXIS_COLORS[i], 1.4))
                p.drawPath(path)
        p.end()


# =====================================================================
#  姿勢の数字（1 画面目の上段）：ロール・ピッチ・ヨー [°]
#    ロール ±5° 超えで赤（attitude_app と同じ）。ヨーは地図の向き（スタート時 0°、左回り＋、−180〜180）
# =====================================================================
class AttitudeNumbers(QLabel):
    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.set_status(None)

    def set_status(self, st):
        def cell(name, v, warn=False):
            col = "#e0605a" if warn else "#d8dde5" if v is not None else "#7d8794"
            num = f"{v:+6.1f}°" if v is not None else "  -.-°"
            return (f'<span style="color:#7d8794;font-size:9pt">{name}</span> '
                    f'<span style="color:{col};font-family:Consolas;font-size:15pt">{num}</span>')
        if st and st.get("imu"):
            r, p = math.degrees(st.get("roll", 0.0)), math.degrees(st.get("pitch", 0.0))
            y = (math.degrees(st.get("pose", [0, 0, 0])[2]) + 180.0) % 360.0 - 180.0
            txt = "　".join([cell("ロール", r, abs(r) > 5.0), cell("ピッチ", p), cell("ヨー", y)])
        else:
            txt = "　".join([cell("ロール", None), cell("ピッチ", None), cell("ヨー", None)])
        if txt != getattr(self, "_last", None):
            self._last = txt
            self.setText(txt)
