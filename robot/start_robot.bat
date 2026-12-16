@echo off
rem ============================================================
rem  Copy robot_drive.py / camera_server.py to the Raspberry Pi, start them, and show their output.
rem  usage: start_robot.bat [hostname]     default: robot.local
rem
rem  - robot_drive.py keeps running on the robot even if Wi-Fi / ssh drops.
rem    (motors stop by themselves 0.3 s after the app's signal is lost)
rem  - If the connection to the robot drops, this window retries every 3 s
rem    and starts robot_drive.py again if it is not running any more.
rem  - Closing this window does NOT stop robot_drive.py. To stop it: stop_robot.bat
rem  First time only: registers this PC's ssh key on the robot (asks the password once).
rem ============================================================
set HOST=%1
if "%HOST%"=="" set HOST=robot.local
set RUSER=robot
set KEY=%USERPROFILE%\.ssh\id_ed25519
set RETRY=3

:login
rem --- can we log in without a password? ---
ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=5 %RUSER%@%HOST% exit > "%TEMP%\hairo_ssh.txt" 2>&1
if not errorlevel 1 goto copy
find "Permission denied" "%TEMP%\hairo_ssh.txt" >nul
if errorlevel 1 (
    echo !!! robot %HOST% not reachable. retry in %RETRY% s ...
    timeout /t %RETRY% /nobreak >nul
    goto login
)
echo === first time: register this PC's key on the robot ^(enter the robot password once^) ===
if not exist "%KEY%.pub" ssh-keygen -q -t ed25519 -N "" -f "%KEY%"
type "%KEY%.pub" | ssh -o StrictHostKeyChecking=accept-new %RUSER%@%HOST% "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"

:copy

echo === copy robot_drive.py / camera_server.py to %RUSER%@%HOST% ===
scp -q -o StrictHostKeyChecking=accept-new "%~dp0robot_drive.py" "%~dp0camera_server.py" %RUSER%@%HOST%:~/
if errorlevel 1 (
    echo !!! could not copy. retry in %RETRY% s ...
    timeout /t %RETRY% /nobreak >nul
    goto login
)
rem restart once so that the new robot_drive.py is used (it stops the old copy by itself)
set FRESH=1

:run
if "%FRESH%"=="1" (
    echo === start robot_drive.py and camera_server.py on the robot ===
    ssh -o StrictHostKeyChecking=accept-new -o ConnectTimeout=5 %RUSER%@%HOST% "nohup python3 -u ~/robot_drive.py > ~/robot_drive.log 2>&1 < /dev/null & nohup python3 -u ~/camera_server.py > ~/camera_server.log 2>&1 < /dev/null & sleep 1"
    set FRESH=0
)
echo === robot output (Ctrl+C / closing this window does not stop the robot program) ===
rem show the output. if robot_drive.py is not running any more, start it again first
ssh -o StrictHostKeyChecking=accept-new -o ConnectTimeout=5 -o ServerAliveInterval=2 -o ServerAliveCountMax=3 -t %RUSER%@%HOST% "if ! kill -0 $(cat ~/.robot_drive.pid 2>/dev/null) 2>/dev/null; then echo '(robot_drive.py was not running - starting it)'; nohup python3 -u ~/robot_drive.py > ~/robot_drive.log 2>&1 < /dev/null & sleep 1; fi; if ! kill -0 $(cat ~/.camera_server.pid 2>/dev/null) 2>/dev/null; then nohup python3 -u ~/camera_server.py > ~/camera_server.log 2>&1 < /dev/null & fi; tail -n 5 -f ~/robot_drive.log ~/camera_server.log"
echo.
echo !!! connection to the robot lost. reconnecting in %RETRY% s ...
timeout /t %RETRY% /nobreak >nul
goto run
