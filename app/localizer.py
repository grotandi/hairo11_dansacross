"""
自己位置推定（パーティクルフィルタ）。操縦アプリの中で動かし、2D マップに出す

  使うもの（ロボットの status から）
    dist   … 車輪に出したデューティから計算した、進んだ距離の合計 [m]（前進＋）
    gyaw   … IMU のジャイロで計算した向きの合計 [rad]（位置補正でも変わらない）
    pitch  … IMU のピッチ [rad]（前が下がると＋）。坂・段で「上がった／下がった高さ」を計算する
  使う地図
    フィールドの高さ地図（field_geometry.model.height、1 cm 間隔：上段 0 m・階段 1 段 0.16 m・床 −1.42 m）

  考え方
    ・「ここにいるかも」という候補（パーティクル）を N 個持つ。それぞれ 位置・向きのずれ・速さの倍率 を持つ
    ・ロボットが進んだら、候補もそれぞれ少しずつ違う進み方で動かす（車輪の滑り・空転・向きのずれを表す）
    ・候補ごとに、その場所・向きでのロボットの前と後ろの地面の高さを地図から読み、
        - IMU のピッチと「前後の高さの差から予想されるピッチ」
        - IMU のピッチから計算した「上がった／下がった高さ」と、地図の高さの変わり方
      を比べて、合っている候補を残す（段を上った・下りた・段の手前で止まっている・上段から落ちていない、などが分かる）
    ・候補の重み付き平均を「今の位置」として地図に出す。候補の広がり＝どれくらい自信があるか
  位置補正（R4）をしたら、その場所に候補を集め直す
"""

import math

import numpy as np

FLAT_ONLY = True            # 整地だけ（2026-12-03）：ピッチ・地図の高さで候補を選ばない（ジャイロ＋出力の距離だけ）。
                            #   段・障害物の推定はカメラの映像と合わせて作り直す
N = 600                     # 候補の数
STEP_NOISE = 0.08           # 進んだ距離のばらつき（割合）
SCALE_SIGMA = 0.15          # 速さの倍率のばらつき（MPS_AT_FULL の推定の誤差）
STALL_P = 0.05              # 「進めと言っているのに実は止まっている（段に引っかかって空転）」候補の割合
YAW_NOISE = math.radians(0.3)   # 1 回あたりの向きのずれ [rad]
YAW_NOISE_TURN = 0.02           # 回った角度に対する向きのずれ（割合）
CHECK_EVERY = 3             # この回数（status 3 回 = 約 0.3 秒）ごとに高さを比べる
DZ_SIGMA = 0.04             # 高さの比べ方の甘さ [m]
DZ_SIGMA_K = 0.3            # 大きく上り下りしたときは甘くする（割合）
PITCH_SIGMA = math.radians(6.0)   # ピッチの比べ方の甘さ
BODY_HALF = 0.2             # 前後の車輪の間の半分 [m]（ロボットの前後の高さの差からピッチを予想する）
DROP = 0.25                 # これより深く下がっている所は「宙」（段ではなく崖・配管の穴。そこには車輪が乗らない）
JITTER_XY = 0.01            # 選び直したあと候補を散らす [m]
JITTER_YAW = math.radians(0.5)


def _wrap(a):
    return (a + np.pi) % (2 * np.pi) - np.pi


class Localizer:
    def __init__(self, model, seed=None):
        self.m = model
        self.rng = np.random.default_rng(seed)
        self.last_dist = None
        self.last_yaw = None
        self.lost = False
        self.reset(0.0, 0.0, 0.0)

    # -----------------------------------------------------------------
    def reset(self, x, y, yaw, sxy=0.03, syaw=math.radians(2.0)):
        """その場所に候補を集め直す（起動時・位置補正）"""
        r = self.rng
        g = self.last_yaw if self.last_yaw is not None else 0.0
        self.x = x + r.normal(0, sxy, N)
        self.y = y + r.normal(0, sxy, N)
        self.off = yaw - g + r.normal(0, syaw, N)         # 候補の向き = ジャイロの向き + off
        self.k = np.clip(r.normal(1.0, SCALE_SIGMA, N), 0.5, 1.6)
        self.w = np.full(N, 1.0 / N)
        self.h_ref = self._body(self.x, self.y, g + self.off)[0]
        self.dz = np.zeros(N)
        self.n_since = 0
        self.lost = False
        self.pitch_now = 0.0
        self._estimate()

    def resync(self):
        """ロボットが再起動した（距離・ジャイロの向きが 0 に戻った）とき：候補はそのまま、基準だけ取り直す"""
        self.last_dist = None

    # -----------------------------------------------------------------
    def update(self, st):
        """ロボットの status を 1 つ受け取るたびに呼ぶ"""
        if "dist" not in st or "gyaw" not in st:
            return
        dist = float(st["dist"])
        gyaw = float(st["gyaw"])
        pitch = float(st.get("pitch", 0.0)) - float(st.get("tail_pitch", 0.0))   # しっぽで傾けた分は地形ではない
        if FLAT_ONLY:
            pitch = 0.0
        self.pitch_now = pitch
        if self.last_dist is None:                        # 最初・再起動後：今の向きを保ったまま基準を合わせる
            g = self.last_yaw if self.last_yaw is not None else 0.0
            self.off += g - gyaw
            self.last_dist, self.last_yaw = dist, gyaw
            self._estimate()
            return
        ds = dist - self.last_dist
        dyaw = gyaw - self.last_yaw
        self.last_dist, self.last_yaw = dist, gyaw
        if abs(ds) > 1.0 or abs(dyaw) > math.radians(90):   # 飛んだ（再起動の直後など）→ 動かさない
            return

        r = self.rng
        # 向き：ジャイロの向き＋候補ごとのずれ（ずれは少しずつ変わる）
        self.off += r.normal(0, YAW_NOISE + YAW_NOISE_TURN * abs(dyaw), N)
        yaw_mid = gyaw - dyaw / 2 + self.off
        # 進み方：候補ごとの速さの倍率・ばらつき・空転
        step = ds * self.k * (1 + r.normal(0, STEP_NOISE, N)) / (1 - (0.0 if FLAT_ONLY else STALL_P) * 0.85)   # 空転分を見込んで平均を合わせる
        if abs(ds) > 1e-4 and not FLAT_ONLY:
            stall = r.random(N) < STALL_P
            step[stall] *= r.random(stall.sum()) * 0.3
        horiz = step * math.cos(pitch)
        self.x += horiz * np.cos(yaw_mid)
        self.y += horiz * np.sin(yaw_mid)
        self.dz += step * math.sin(-pitch)                # ピッチから計算した高さの変化（前が上がる = 上り）

        self.n_since += 1
        if self.n_since >= CHECK_EVERY and not FLAT_ONLY:
            self._weigh()
        self._estimate()

    def _body(self, x, y, yaw):
        """候補の場所・向きでの、ロボットの真ん中の高さ（前後の平均）・予想されるピッチ・落ちているか
        前・真ん中・後ろの地面の高さを見て、一番高い所より DROP 以上低い所は「宙」とみなす
        （はみ出しているだけで、乗っている面の高さのまま）。真ん中が宙なら「落ちる」= ありえない"""
        c, s = np.cos(yaw), np.sin(yaw)
        hf = self.m.height(x + BODY_HALF * c, y + BODY_HALF * s)
        hc = self.m.height(x, y)
        hr = self.m.height(x - BODY_HALF * c, y - BODY_HALF * s)
        top = np.maximum(np.maximum(hf, hc), hr)
        hf = np.where(hf < top - DROP, top, hf)
        hr = np.where(hr < top - DROP, top, hr)
        falling = hc < top - DROP
        return (hf + hr) / 2, -np.arctan2(hf - hr, 2 * BODY_HALF), falling

    def _weigh(self):
        yaw = self.last_yaw + self.off
        h, pitch_pred, falling = self._body(self.x, self.y, yaw)
        dh = h - self.h_ref
        sigma = DZ_SIGMA + DZ_SIGMA_K * np.abs(self.dz)
        e_p = _wrap(pitch_pred - self.pitch_now)
        self.w *= np.exp(-0.5 * ((dh - self.dz) / sigma) ** 2 - 0.5 * (e_p / PITCH_SIGMA) ** 2) + 1e-12
        self.w[falling] *= 1e-6
        self.h_ref = h
        self.dz[:] = 0.0
        self.n_since = 0
        s = self.w.sum()
        if not np.isfinite(s) or s <= 1e-200:              # 全部外れた → 重みを戻す（地図と合わない動き）
            self.w[:] = 1.0 / N
            self.lost = True
            return
        self.w /= s
        self.lost = False
        if 1.0 / np.sum(self.w ** 2) < N / 2:             # 偏ってきたら選び直す
            self._resample()

    def _resample(self):
        r = self.rng
        pos = (r.random() + np.arange(N)) / N
        idx = np.minimum(np.searchsorted(np.cumsum(self.w), pos), N - 1)
        self.x = self.x[idx] + r.normal(0, JITTER_XY, N)
        self.y = self.y[idx] + r.normal(0, JITTER_XY, N)
        self.off = self.off[idx] + r.normal(0, JITTER_YAW, N)
        self.k = np.clip(self.k[idx] + r.normal(0, 0.01, N), 0.5, 1.6)
        self.h_ref = self._body(self.x, self.y, self.last_yaw + self.off)[0]
        self.dz = self.dz[idx]
        self.w = np.full(N, 1.0 / N)

    def _estimate(self):
        w = self.w
        self.est_x = float(np.sum(w * self.x))
        self.est_y = float(np.sum(w * self.y))
        yaw = (self.last_yaw if self.last_yaw is not None else 0.0) + self.off
        self.est_yaw = float(math.atan2(np.sum(w * np.sin(yaw)), np.sum(w * np.cos(yaw))))
        self.spread = float(math.sqrt(np.sum(w * ((self.x - self.est_x) ** 2 + (self.y - self.est_y) ** 2))))
        self.est_z = float(self.m.height(np.array([self.est_x]), np.array([self.est_y]))[0])

    def sample(self, n=150):
        """地図に描く候補（一部）"""
        i = np.linspace(0, N - 1, min(n, N)).astype(int)
        return list(zip(self.x[i].tolist(), self.y[i].tolist()))
