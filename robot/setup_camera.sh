#!/bin/bash
# ============================================================
#  ラズパイ5 + Ubuntu 24.04 でカメラモジュールを使えるようにする（1 回だけ実行）
#
#  Ubuntu 24.04 の標準の libcamera はラズパイのカメラに対応していないので、
#  Raspberry Pi 版の libcamera と rpicam-apps をソースからビルドして入れる。
#  ラズパイ5 で 30〜60 分ほどかかる。終わったら再起動する。
#
#  使い方（ラズパイで）:   bash setup_camera.sh [センサー名]
#     センサー名の例： imx708（Camera Module 3）/ imx219（Camera Module 2）/ ov5647（Camera Module 1）
#                     imx477（HQ Camera）/ imx296（Global Shutter）
#     センサー名を書くと、/boot/firmware/config.txt に 2 台分（cam0・cam1）の設定を足す
# ============================================================
set -e
SENSOR="$1"
sudo -v

echo "=== 1/5 必要なパッケージ ==="
sudo apt update
sudo apt remove -y --purge rpicam-apps libcamera-dev libcamera0 2>/dev/null || true
sudo apt install -y git python3-pip python3-jinja2 meson cmake ninja-build \
    libboost-dev libgnutls28-dev openssl libtiff5-dev pybind11-dev \
    python3-yaml python3-ply libglib2.0-dev libgstreamer-plugins-base1.0-dev \
    libboost-program-options-dev libdrm-dev libexif-dev \
    libepoxy-dev libjpeg-dev libpng-dev v4l-utils

mkdir -p ~/src && cd ~/src

echo "=== 2/5 libcamera（Raspberry Pi 版）をビルド ==="
[ -d libcamera ] || git clone --depth 1 https://github.com/raspberrypi/libcamera.git
cd libcamera
[ -d build ] || meson setup build --buildtype=release \
    -Dpipelines=rpi/vc4,rpi/pisp -Dipas=rpi/vc4,rpi/pisp \
    -Dv4l2=true -Dgstreamer=disabled -Dtest=false -Dlc-compliance=disabled \
    -Dcam=disabled -Dqcam=disabled -Ddocumentation=disabled -Dpycamera=disabled
ninja -C build -j 3
sudo ninja -C build install
cd ~/src

echo "=== 3/5 rpicam-apps をビルド ==="
[ -d rpicam-apps ] || git clone --depth 1 https://github.com/raspberrypi/rpicam-apps.git
cd rpicam-apps
[ -d build ] || meson setup build -Denable_libav=disabled -Denable_drm=disabled \
    -Denable_egl=disabled -Denable_qt=disabled -Denable_opencv=disabled \
    -Denable_tflite=disabled -Denable_hailo=disabled
meson compile -C build -j 3
sudo meson install -C build
sudo ldconfig

echo "=== 4/5 カメラを使う権限 ==="
sudo usermod -aG video "$USER"

echo "=== 5/5 config.txt ==="
CFG=/boot/firmware/config.txt
if [ -n "$SENSOR" ]; then
    if ! grep -q "dtoverlay=${SENSOR},cam0" "$CFG"; then
        printf '\n# hairo26: camera modules (setup_camera.sh)\ncamera_auto_detect=0\ndtoverlay=%s,cam0\ndtoverlay=%s,cam1\n' "$SENSOR" "$SENSOR" | sudo tee -a "$CFG" >/dev/null
    fi
    echo "config.txt に ${SENSOR} を 2 台分（cam0, cam1）足しました"
else
    echo "センサー名なし：config.txt は変えません（自動検出に任せる）"
fi

echo
echo "完了しました。  sudo reboot  で再起動して、  rpicam-hello --list-cameras  で 2 台見えるか確認してください"
