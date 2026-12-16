"""
RViz（WSL 側）をアプリと一緒に起動・終了する

  wsl -d <ディストリ> bash -lc "<config.RVIZ_COMMAND>"
"""

import os
import subprocess
import sys

import config


def wsl_cmd(command):
    """wsl で bash を動かすコマンド。WSL_DISTRO が空なら既定の WSL を使う"""
    base = ["wsl"]
    if config.WSL_DISTRO:
        base += ["-d", config.WSL_DISTRO]
    return base + ["bash", "-lc", command]

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wsl_log.txt")


class RvizLauncher:
    def __init__(self, log):
        self.log = log
        self.proc = None

    def start(self):
        if not config.RVIZ_AUTOSTART:
            return
        if not sys.platform.startswith("win"):
            self.log("RViz の自動起動は Windows でのみ動きます", "warn")
            return
        try:
            # WSL 側の出力は wsl_log.txt に残す（うまく起動しないときはこれを見る）
            self.logfile = open(LOG_FILE, "w", encoding="utf-8", errors="replace")
            self.proc = subprocess.Popen(
                wsl_cmd(config.RVIZ_COMMAND),
                stdout=self.logfile, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW)
            what = "仮想ロボット＋RViz" if config.SIM_MODE else "RViz"
            self.log(f"{what} を起動しています（WSL: {config.WSL_DISTRO or '既定'}）…")
        except Exception as e:
            self.log(f"RViz を起動できません: {e}", "err")

    def stop(self):
        if self.proc is None:
            return
        try:
            # wsl.exe を止めても中の RViz が残ることがあるので、WSL 側で止める
            subprocess.run(wsl_cmd("pkill -f 'hairo_description' ; pkill -x rviz2 ; pkill -f rosbridge ; pkill -f 'gz sim' ; pkill -f parameter_bridge"),
                           timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            self.proc.terminate()
            self.logfile.close()
        except Exception:
            pass
        self.proc = None
