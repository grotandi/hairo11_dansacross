"""
子機がいるべき範囲（推定マップに緑で重ねる。2026-12-07 髙橋）

ケーブル：ペネ → 子機（曲がるのはここ 1 か所）→ 狭隘部のすき間 → 親機
子機をどこに置くと、ケーブルが「ペネの出口の角」「狭隘部のブロックの角」に当たって曲がる角度の合計が
いちばん小さいかを、今の親機の位置について計算する。いちばん小さい値から CHILD_AREA_TOL_DEG 以内の所が「いるべき範囲」。

  - ペネの角：ケーブルは管の後ろの真ん中から入るとみなす（きびしめ）。出口の内側に向かう分は当たらない
  - ブロックの角：親機が通ったすき間（推定位置の軌跡から決める）を、子機 → 親機 のケーブルがまっすぐ抜けられなければ、
    すき間の角に巻き付く（その曲がる角度）
  - 子機はブロックの列より手前（ペネ側）の上段の上。子機の半径 CHILD_R、親機とはぶつからない距離
  - 座標は推定マップと同じ（スタートのペネの中、前 = +x、左 = +y）
検討の図：docs/img/子機のエリア_親機の位置ごと_1207.png（tools/child_follow.py）
"""

import math

import numpy as np

try:
    import field_geometry
except Exception:                 # フィールドのデータが無いときは使わない
    field_geometry = None

CHILD_R = 0.15            # 子機の半径 [m]（約 300 mm）
CABLE_M = 0.05            # ケーブルの余裕 [m]（角からこれだけ離れていれば当たらない）
PARENT_R = 0.30           # 親機とぶつからない距離（親機の中心から）[m]
CELL = 0.05               # 計算のマス [m]
CHILD_AREA_TOL_DEG = 3.0  # いちばん小さい角度から、これ [°] 以内を「いるべき範囲」として緑で描く


class ChildArea:
    def __init__(self):
        self.ok = False
        if field_geometry is None:
            return
        try:
            m = field_geometry.model
            pipe = [p for p in m.pipes if abs(p["y"]) < 1e-6]
            if not pipe:
                return
            pipe = pipe[0]
            self.x_in, self.x_out, self.r = float(pipe["x0"]), float(pipe["x1"]), float(pipe["r"])
            self.blocks = [np.array(b, float) for b in field_geometry.blocks()]
            self.gates = sorted(field_geometry.gates(), key=lambda g: g["y0"])
            if not self.blocks or not self.gates:
                return
            self.row0 = min(b[:, 0].min() for b in self.blocks)
            self.row1 = max(b[:, 0].max() for b in self.blocks)
            deck = np.array([poly for z, poly in field_geometry.top_polys() if abs(z) < 0.01 and len(poly) > 4][0], float)
        except Exception as e:
            print("子機の範囲：フィールドを読めません:", e)
            return
        xs = np.arange(self.x_out + CHILD_R, self.row0 - CHILD_R + 1e-9, CELL)
        ys = np.arange(-3.5, 3.5, CELL)
        X, Y = np.meshgrid(xs, ys)
        C = np.stack([X.ravel(), Y.ravel()], 1)
        keep = self._inside(C, deck)
        for b in self.blocks:
            keep &= self._rect_d(C, b) >= CHILD_R
        self.C = C[keep]
        self.pene = self._pene_wrap(self.C)
        self.gate = None          # 親機が通ったすき間（番号）
        self._prev = None
        self._cache = (None, None)
        self.ok = len(self.C) > 0

    # ---------- 幾何 ----------
    @staticmethod
    def _inside(P, poly):
        """点 P（N×2）が多角形 poly の中か（レイキャスト。matplotlib を使わない）"""
        x, y = P[:, 0], P[:, 1]
        inside = np.zeros(len(P), bool)
        n = len(poly)
        for i in range(n):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % n]
            cross = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / ((y2 - y1) if y2 != y1 else 1e-12) + x1)
            inside ^= cross
        return inside

    @staticmethod
    def _rect_d(P, b):
        x0, y0 = b.min(0)
        x1, y1 = b.max(0)
        dx = np.maximum(np.maximum(x0 - P[:, 0], 0), P[:, 0] - x1)
        dy = np.maximum(np.maximum(y0 - P[:, 1], 0), P[:, 1] - y1)
        return np.hypot(dx, dy)

    def _pene_wrap(self, C):
        """ペネの出口の角で曲がる角度 [°]（管の後ろの真ん中から入る。出口の内側へ向かう分は 0）"""
        a = self.r - CABLE_M
        allow = math.degrees(math.atan(a / (self.x_out - self.x_in)))
        y = np.abs(C[:, 1])
        ang = np.degrees(np.arctan2(y - a, C[:, 0] - self.x_out))
        return np.where(y <= a, 0.0, np.maximum(0.0, ang - allow))

    @staticmethod
    def _turn(u, v):
        """ベクトル u → v の向きの変わり方 [°]（どちら回りでも正）"""
        cr = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
        dt = (u * v).sum(1)
        return np.degrees(np.abs(np.arctan2(cr, dt)))

    def _gate_wrap(self, C, p):
        """子機 C（たくさん）→ 親機 p のケーブルが、親機の通ったすき間の角に巻き付いて曲がる角度 [°]"""
        n = len(C)
        if p[0] < self.row0:                     # 親機がまだブロックの手前：ブロックに当たらなければ 0
            ts = np.linspace(0, 1, 25)
            bad = np.zeros(n, bool)
            for t in ts:
                q = C + t * (p - C)
                for b in self.blocks:
                    bad |= self._rect_d(q, b) < CABLE_M
            return np.where(bad, 999.0, 0.0)
        g = self.gates[self.gate if self.gate is not None else self._nearest_gate(p[1])]
        lo, hi = g["y0"] + CABLE_M, g["y1"] - CABLE_M
        x0, x1 = self.row0, min(self.row1, p[0])
        dx = p[0] - C[:, 0]
        yA = C[:, 1] + (x0 - C[:, 0]) / dx * (p[1] - C[:, 1])
        yB = C[:, 1] + (x1 - C[:, 0]) / dx * (p[1] - C[:, 1])
        out = np.zeros(n)
        for side, edge in ((yA > hi) | (yB > hi), hi), ((yA < lo) | (yB < lo), lo):
            if not side.any():
                continue
            Cs = C[side]
            T1 = np.array([x0, edge])
            T2 = np.array([x1, edge])
            pp = np.asarray(p, float)
            best_L = np.full(len(Cs), np.inf)
            best_t = np.full(len(Cs), 999.0)
            above = edge == hi
            # 候補：C→T1→P、C→T2→P、C→T1→T2→P（すき間の中を通る（角の内側）ものだけ）
            for path in ((T1,), (T2,), (T1, T2)):
                pts = [Cs] + [np.broadcast_to(t, Cs.shape) for t in path] + [np.broadcast_to(pp, Cs.shape)]
                valid = np.ones(len(Cs), bool)
                for a, b in zip(pts[:-1], pts[1:]):
                    for xx in (x0 + 1e-6, x1 - 1e-6):
                        inside = (np.minimum(a[:, 0], b[:, 0]) <= xx) & (xx <= np.maximum(a[:, 0], b[:, 0])) & \
                                 (np.abs(b[:, 0] - a[:, 0]) > 1e-9)
                        yy = a[:, 1] + (xx - a[:, 0]) / np.where(np.abs(b[:, 0] - a[:, 0]) > 1e-9, b[:, 0] - a[:, 0], 1.0) * (b[:, 1] - a[:, 1])
                        wrong = (yy > edge + 1e-6) if above else (yy < edge - 1e-6)
                        valid &= ~(inside & wrong)
                L = sum(np.hypot(*(b - a).T) for a, b in zip(pts[:-1], pts[1:]))
                t = sum(self._turn(pts[i] - pts[i - 1], pts[i + 1] - pts[i]) for i in range(1, len(pts) - 1))
                better = valid & (L < best_L)
                best_L = np.where(better, L, best_L)
                best_t = np.where(better, t, best_t)
            out[side] = best_t
        return out

    def _nearest_gate(self, y):
        return min(range(len(self.gates)), key=lambda i: abs((self.gates[i]["y0"] + self.gates[i]["y1"]) / 2 - y))

    # ---------- 使う所 ----------
    def track(self, x, y):
        """親機の推定位置の軌跡から、通ったすき間を覚える（ブロックの列を通っているときのすき間）"""
        if not self.ok:
            return
        if self.row0 <= x <= self.row1:
            for i, g in enumerate(self.gates):
                if g["y0"] <= y <= g["y1"]:
                    self.gate = i
        elif x < self.row0 - 0.3:
            self.gate = None      # 手前に戻った：もう一度通ったすき間で決め直す

    def reset(self):
        self.gate = None
        self._cache = (None, None)

    def area(self, x, y):
        """親機 (x, y) のときの「いるべき範囲」のマスの中心（N×2）と、いちばん小さい角度 [°]。計算できなければ (None, None)"""
        if not self.ok:
            return None, None
        key = (round(x / CELL), round(y / CELL), self.gate)
        if self._cache[0] == key:
            return self._cache[1]
        p = np.array([x, y], float)
        C = self.C
        cost = self.pene + self._gate_wrap(C, p)
        cost[np.hypot(*(C - p).T) < CHILD_R + PARENT_R] = np.inf
        best = float(np.min(cost)) if np.isfinite(cost).any() else None
        res = (None, None) if best is None or best >= 900 else (C[cost <= best + CHILD_AREA_TOL_DEG], best)
        self._cache = (key, res)
        return res
