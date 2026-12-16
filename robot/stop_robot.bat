@echo off
rem ============================================================
rem  Stop robot_drive.py on the robot (all motors stop)
rem  usage: stop_robot.bat [hostname]     default: ROBOT_HOST in app\config.py
rem ============================================================
set HOST=%1
set PY=python
where python >nul 2>nul || set PY=py
if "%HOST%"=="" (
    pushd "%~dp0..\app"
    for /f "delims=" %%h in ('%PY% -c "import config;print(config.ROBOT_HOST)"') do set HOST=%%h
    popd
)
if "%HOST%"=="" set HOST=robot.local
ssh -o ConnectTimeout=5 robot@%HOST% "kill $(cat ~/.robot_drive.pid) 2>/dev/null && echo stopped robot_drive.py || echo robot_drive.py was not running; kill $(cat ~/.camera_server.pid) 2>/dev/null && echo stopped camera_server.py; pkill -x rpicam-vid; pkill -f '^ffmpeg -hide_banner -loglevel error -f v4l2'"
pause
