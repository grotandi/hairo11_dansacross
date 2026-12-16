# robot/ … ラズパイ5 で動かすプログラム（ROS2 なし）

| ファイル | どこで | 中身 |
|---|---|---|
| `robot_drive.py` | ラズパイ | 操縦アプリから UDP で届いたコントローラーの状態で、MDD3A ×3・モーター 6 個を動かす。状態（モード・出力・位置）をアプリに送り返す |
| `start_robot.bat` | PC | `robot_drive.py` をラズパイにコピーして起動する（`start_hairo.bat` から自動で呼ばれる） |
| `camera_server.py` | ラズパイ | カメラ 2 台（メイン＝CAM/DISP0、サブ＝CAM/DISP1）を MJPEG で配信（`http://<ラズパイ>:8080/main`・`/sub`）。`start_robot.bat` が一緒に起動する |
| `setup_camera.sh` | ラズパイ | 1 回だけ。Ubuntu 24.04 でカメラを使えるようにする（libcamera・rpicam-apps をビルド） |
| `stop_robot.bat` | PC | ラズパイの `robot_drive.py` を止める（ウィンドウを閉じても止まらないので、止めたいときはこれ） |
| `setup_ssh_key.bat` | PC | （手動用）ssh の鍵登録。`start_robot.bat` が初回に自動でやるので普段は不要 |

## 使い方
1. ロボットの電源を入れる（ラズパイが Wi-Fi「<研究室の Wi-Fi>」につながるまで 1 分ほど待つ）
2. 車輪を床から浮かせる（最初の確認のとき）
3. `start_hairo.bat` をダブルクリック
   - 2 つ目の黒い画面が開いて、`robot_drive.py` をラズパイにコピー → 起動する
     （初回だけパスワードを 1 回聞かれる。2 回目からは聞かれない）
   - 操縦アプリが開き、「ロボットとつながりました」と出れば OK
4. 止めるとき：アプリを閉じる（ロボットは 0.3 秒で全停止）。プログラムごと止めるなら `stop_robot.bat`

## 接続が切れたとき（自動でつなぎ直す）
- `robot_drive.py` は Wi-Fi・ssh が切れても止まらずに動き続ける（信号が 0.3 秒途切れればモーターは止まる）
- 操縦アプリ：返事がない間もずっと信号を送り続け（1 秒に約 30 回）、戻った瞬間につながる。2 秒ごとにアドレスも調べ直す
- 2 つ目の画面：ロボットとの ssh が切れたら 3 秒ごとにつなぎ直し、`robot_drive.py` が止まっていたら起動し直す

## PC だけで確認する（ロボットなし）
`app/config.py` の `UDP_TEST_LOCAL = True` にして `start_hairo.bat`。
PC 上で `robot_drive.py --dry` が動き、モーターは動かさずに出力だけ表示する。

## 設定
`robot_drive.py` の先頭。配線（`MOTOR_PINS`）・回転の向き（`INVERT`）・速さ（`DRIVE_SPEED` など）。
`MPS_AT_FULL`（デューティ 1.0 のときの車輪の速さ）は推定値。実機で測って直すと、2D マップの位置が合う。

## ボタン
操縦アプリ・シミュレーターと同じ（`robot_drive.py` の先頭のコメント）。
背面ボタン（L4・R4・M1）は操縦アプリ（SDL3）が読む。読めないときは、非常停止は Menu で解除・アプリを閉じる、で止められる。

## IMU（アールティ USB出力9軸IMU）
- micro USB でラズパイにつなぐだけ（どの USB 口でもよい。自動で探す）
- `robot_drive.py` が起動したとき 1 秒でジャイロのずれを測る → 平らな床で動かさない
- 抜けても、データが 3 秒来なくても、自動で開き直す。ラズパイを再起動しても同じ
- **ModemManager を止めておく**（1 回だけ）：Ubuntu の ModemManager は、USB のシリアル機器を見つけると
  モデムかどうか調べるために勝手に文字を送るので、IMU が変な状態になることがある
  ```
  sudo systemctl disable --now ModemManager
  ```
- ログに「データは来ていますが、形が違います」と出たら、IMU の USB を抜き挿しする

## カメラ（1 回だけ準備）
メイン = ラズパイ用カメラ（CAM/DISP0）、サブ = USB カメラ。

**メイン（ラズパイ用カメラ）**
Ubuntu 24.04 の標準の libcamera はラズパイのカメラに対応していないので、Raspberry Pi 版をビルドして入れる。
1. 電源を切ってカメラを CAM/DISP0 に配線（ラズパイ5 用の 22 ピンのケーブル）
2. PC の cmd で（`robot` フォルダで）
   ```
   scp setup_camera.sh robot@192.168.1.200:~/
   ssh robot@192.168.1.200
   ```
3. ラズパイで（センサー名は付けない。自動検出の `camera_auto_detect=1` のままにする）
   ```
   bash setup_camera.sh
   sudo reboot
   ```
4. 再起動したら `rpicam-hello --list-cameras` で 0 番が見えれば OK（見えないときはケーブルの差し直し）

**サブ（USB カメラ）**
1. USB カメラを USB ポートにつなぐ
2. ラズパイで
   ```
   sudo apt install -y ffmpeg v4l-utils
   ```
3. `ls /dev/v4l/by-id/` に `usb-...-video-index0` が出れば OK

`start_hairo.bat` で起動すると、アプリのメイン・サブの枠に映る（ブラウザで `http://192.168.1.200:8080/` を開いても見られる）。
USB カメラは起動中に抜き差ししても、つなぎ直せば自動で映る。

映像が上下逆なら `camera_server.py` の `ROTATE` を 180 に、重ければ `WIDTH`・`HEIGHT`・`FPS` を下げる。
USB カメラが映らず、ログに `input_format` や `mjpeg` のエラーが出るときは `USB_MJPEG = False` にする。
