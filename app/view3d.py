"""
アプリ内の 3D 表示（RViz と同じロボットモデル＋フィールド）

  ・ロボットの形 … ros/hairo_description/meshes/*.stl
  ・ロボットの位置 … /odom（RosLink.pose3d_received）
  ・関節の角度 … /joint_states（RosLink.joints_received）
  ・フィールド … ros/hairo_description/meshes/field.stl（フィールドの CAD から作成）

pyqtgraph（OpenGL）を使う。入っていなければ None を返し、2D表示だけになる。
"""

import math
import os
import struct

import numpy as np

import field_geometry

try:
    import pyqtgraph.opengl as gl
    from pyqtgraph import Transform3D
    GL_OK = True
except Exception as e:  # pyqtgraph / PyOpenGL が無い
    GL_OK = False
    GL_ERROR = str(e)

HERE = os.path.dirname(os.path.abspath(__file__))
MESH_DIR = os.path.join(HERE, "..", "ros", "hairo_description", "meshes")   # ROS 側と同じもの

# URDF（hairo.urdf）と同じ関節の位置と向き
WHEEL_R = 0.130
TAIL_AXIS = np.array([-0.5736, 0.0, -0.8192])
OMNI_ORIGIN = np.array([-0.1396, 0.0013, -0.0899])
BRUSH_ORIGIN = np.array([0.1049, 0.0, -0.0845])

COLORS = {
    "base": (0.55, 0.58, 0.63, 1), "wheel_l": (0.25, 0.71, 1.0, 1), "wheel_r": (0.25, 0.50, 1.0, 1),
    "tail": (0.94, 0.72, 0.29, 1), "omni": (0.88, 0.38, 0.35, 1),
    "collector": (0.30, 0.82, 0.54, 1), "brush": (0.75, 0.45, 1.0, 1),
}


def load_stl(path):
    """バイナリSTL → (頂点 N×3, 面 M×3)"""
    with open(path, "rb") as f:
        f.read(80)
        n = struct.unpack("<I", f.read(4))[0]
        data = np.frombuffer(f.read(n * 50), dtype=np.dtype([
            ("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=n)
    verts = data["v"].reshape(-1, 3).astype(np.float32)
    faces = np.arange(len(verts), dtype=np.uint32).reshape(-1, 3)
    return verts, faces


# --- 4x4 の同次変換 ---
def T(x=0.0, y=0.0, z=0.0):
    m = np.eye(4)
    m[:3, 3] = (x, y, z)
    return m


def Ry(a):
    c, s = math.cos(a), math.sin(a)
    m = np.eye(4)
    m[0, 0], m[0, 2], m[2, 0], m[2, 2] = c, s, -s, c
    return m


def from_quat(x, y, z, qx, qy, qz, qw):
    m = np.eye(4)
    m[:3, :3] = [
        [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
        [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
        [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)],
    ]
    m[:3, 3] = (x, y, z)
    return m


def box_mesh(x0, x1, y0, y1, z0, z1):
    v = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], dtype=np.float32)
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                  [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]], dtype=np.uint32)
    return v, f


def make_view():
    """3D表示の部品を作る。使えない環境では (None, 理由) を返す"""
    if not GL_OK:
        return None, f"3D表示を使えません（pyqtgraph / PyOpenGL）: {GL_ERROR}"
    if not os.path.isdir(MESH_DIR):
        return None, f"ロボットの形（{MESH_DIR}）が見つかりません"
    try:
        return Robot3DView(), None
    except Exception as e:
        return None, f"3D表示の初期化に失敗しました: {e}"


if GL_OK:
    class Robot3DView(gl.GLViewWidget):
        def __init__(self):
            super().__init__()
            self.setBackgroundColor((13, 15, 18))
            self.setCameraPosition(distance=1.6, elevation=20, azimuth=180)

            # フィールド（CAD から作った形。フィールド座標 → map 座標へずらす）
            fv, ff = load_stl(field_geometry.mesh_file())
            fv = fv - np.asarray(field_geometry.start(), dtype=np.float32)
            field = gl.GLMeshItem(vertexes=fv, faces=ff, color=(0.80, 0.70, 0.55, 1.0),
                                  smooth=False, shader="shaded")
            self.addItem(field)
            grid = gl.GLGridItem()
            grid.setSize(12, 12)
            grid.setSpacing(0.5, 0.5)
            self.addItem(grid)

            # ロボット（リンクごと）
            self.links = {}      # ※ self.items は GLViewWidget が使っている名前なので使わない
            for link, color in COLORS.items():
                v, f = load_stl(os.path.join(MESH_DIR, f"{link}.stl"))
                item = gl.GLMeshItem(vertexes=v, faces=f, color=color, smooth=False, shader="shaded")
                self.addItem(item)
                self.links[link] = item

            self.pose = np.eye(4) @ T(0, 0, WHEEL_R)   # base_link の位置（map 座標）
            self.joints = {}
            self.follow = True
            self.redraw()

        # --- 外から呼ぶ ---
        def set_pose(self, x, y, z, qx, qy, qz, qw):
            """odom の位置（base_footprint）"""
            self.pose = from_quat(x, y, z, qx, qy, qz, qw) @ T(0, 0, WHEEL_R)
            self.redraw()

        def set_joints(self, names, positions):
            self.joints.update(dict(zip(names, positions)))
            self.redraw()

        # --- 描き直し ---
        def _place(self, link, m):
            self.links[link].setTransform(Transform3D(*m.flatten().tolist()))

        def redraw(self):
            j = self.joints.get
            B = self.pose
            self._place("base", B)
            self._place("wheel_l", B @ T(0, 0.140, 0) @ Ry(j("wheel_left_joint", 0.0)))
            self._place("wheel_r", B @ T(0, -0.140, 0) @ Ry(j("wheel_right_joint", 0.0)))
            tail = B @ T(*(TAIL_AXIS * j("tail_joint", 0.0)))
            self._place("tail", tail)
            self._place("omni", tail @ T(*OMNI_ORIGIN) @ Ry(j("omni_joint", 0.0)))
            col = B @ T(0, 0, j("collector_joint", 0.0))
            self._place("collector", col)
            self._place("brush", col @ T(*BRUSH_ORIGIN) @ Ry(j("brush_joint", 0.0)))
            if self.follow:
                # 3人称視点：ロボットの真後ろ・少し上から追いかける
                from pyqtgraph import Vector
                self.opts["center"] = Vector(*B[:3, 3])
                yaw = math.degrees(math.atan2(B[1, 0], B[0, 0]))
                self.opts["azimuth"] = yaw + 180.0
            self.update()
else:
    Robot3DView = None
