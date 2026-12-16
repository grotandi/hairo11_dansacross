"""
フィールドの形（ROS 側の ros/hairo_description と同じデータを使う）

  model        … FieldModel（スタート位置・地面の高さ・上向きの面・配管）
  top_polys()  … 上から見た図用の多角形 [(高さ z, [(x, y), ...]), ...]（map 座標）
  blocks()     … 狭隘部のコンクリートブロック [[(x, y), ...], ...]（map 座標）
  gates()      … 狭隘部（ブロックの間のすき間）[{"x0", "x1", "y0", "y1", "width"}, ...]（map 座標）
  mesh_file()  … 3D表示用のメッシュ（field.stl, フィールド座標）
  start()      … スタート位置（フィールド座標）。map 座標 = フィールド座標 − start
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "ros", "hairo_description")
sys.path.insert(0, PKG)
from hairo_description.field_model import FieldModel  # noqa: E402

model = FieldModel(PKG)


def top_polys():
    out = []
    for t in sorted(model.tops, key=lambda t: t["z"]):
        if t["z"] < model.floor + 0.05 or t.get("block"):      # 床とブロック（blocks() で別に描く）は描かない
            continue
        out.append((t["z"], [tuple(p) for p in t["outer"]]))
    for p in model.pipes:                    # 配管は上から見た長方形
        out.append((0.0, [(p["x0"], p["y"] - p["r"]), (p["x1"], p["y"] - p["r"]),
                          (p["x1"], p["y"] + p["r"]), (p["x0"], p["y"] + p["r"])]))
    return out


def blocks():
    return [[tuple(p) for p in t["outer"]] for t in model.tops if t.get("block")]


def gates():
    return list(model.gates)


def mesh_file():
    return os.path.join(PKG, "meshes", "field.stl")


def start():
    return model.start
