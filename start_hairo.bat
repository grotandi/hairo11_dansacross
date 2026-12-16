@echo off
rem ============================================================
rem  hairo26 : start everything
rem   ROBOT_LINK = "udp" (app/config.py) : copy robot_drive.py to the robot and run it
rem                                         (in a second window), then start the app
rem                                         (2nd window: field map + roll / pitch)
rem   ROBOT_LINK = "ros"                  : app + WSL (virtual robot / RViz)
rem  Just run this again to restart everything: it closes the old app / robot windows,
rem  copies the latest robot programs and restarts them (stop_robot.bat is not needed).
rem ============================================================
cd /d "%~dp0app"
rem numpy (OpenBLAS) uses less memory with one thread
set OPENBLAS_NUM_THREADS=1
set PY=python
where python >nul 2>nul || set PY=py

echo [0/3] closing the app / robot windows from the last start ...
rem  (apps started by this bat carry the marker --hairo26, so other Python programs are not touched)
powershell -NoProfile -Command "$me = $PID; $parent = (Get-CimInstance Win32_Process -Filter ('ProcessId=' + $PID)).ParentProcessId; Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $me -and $_.ProcessId -ne $parent -and (($_.CommandLine -match '--hairo26') -or ($_.Name -eq 'cmd.exe' -and $_.CommandLine -match 'start_robot\.bat|start_hairo\.bat')) } | ForEach-Object { taskkill /T /F /PID $_.ProcessId 2>$null | Out-Null }"

echo.
echo   1 = practice (adjust / test on a flat floor)     2 = match (start inside the pene pipe)
choice /c 12 /n /t 15 /d 1 /m "  1 or 2 (15 s -> 1): "
if errorlevel 2 (set HAIRO_MODE=match) else (set HAIRO_MODE=practice)
set HAIRO_START_PIPE=left
if /i not "%HAIRO_MODE%"=="match" goto mode_done
echo   Which pene (pipe)?  (seen from the pene, looking at the field)   L = left   R = right
choice /c LR /n /m "  L or R: "
if errorlevel 2 (set HAIRO_START_PIPE=right) else (set HAIRO_START_PIPE=left)
:mode_done
echo        mode: %HAIRO_MODE%   pipe: %HAIRO_START_PIPE%   (initial pose / IMU origin: press RB on a flat place)
echo.

echo [1/3] checking Python libraries...
rem pip only when something is missing (on the robot Wi-Fi there is no internet, pip would hang)
%PY% -c "import PySide6, sdl3, roslibpy, cv2, pyqtgraph, yaml, numpy" >nul 2>nul
if errorlevel 1 (
    echo        some libraries are missing - installing ^(needs internet^)
    %PY% -m pip install --disable-pip-version-check --timeout 10 --retries 1 -r requirements.txt
)

echo [2/3] reading app\config.py ...
%PY% -c "import config;print(config.ROBOT_LINK);print(config.UDP_TEST_LOCAL);print(config.ROBOT_HOST)" > "%TEMP%\hairo_cfg.txt"
if errorlevel 1 (
    echo !!! could not read app\config.py
    pause
    exit /b 1
)
set LINK=
set LOCAL=
set HOST=
set /p LINK=<"%TEMP%\hairo_cfg.txt"
for /f "skip=1 delims=" %%a in ('type "%TEMP%\hairo_cfg.txt"') do (
    if not defined LOCAL (set LOCAL=%%a) else if not defined HOST set HOST=%%a
)
echo        ROBOT_LINK=%LINK%  UDP_TEST_LOCAL=%LOCAL%  ROBOT_HOST=%HOST%

if /i "%LINK%"=="udp" (
    if /i "%LOCAL%"=="True" (
        echo        test: robot_drive.py --dry on this PC ^(no motors^)
        start "robot (dry run on PC)" cmd /k %PY% "%~dp0robot\robot_drive.py" --dry --hairo26
    ) else (
        echo        logs: copying the robot's CSV logs to logs\ in the background
        if not exist "%~dp0logs" mkdir "%~dp0logs"
        start "hairo26 log copy" /min cmd /c scp -q -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=3 -o ServerAliveInterval=2 -o ServerAliveCountMax=2 "robot@%HOST%:~/hairo26_logs/*.csv" "%~dp0logs"
        echo        robot: copy robot_drive.py to %HOST% and start it in another window
        start "robot %HOST%" cmd /k call "%~dp0robot\start_robot.bat" %HOST%
    )
)

echo [3/3] starting the app ...
rem attitude viewer is now inside the app (2nd window). Run "python attitude_app.py" alone if needed.
%PY% main.py --hairo26
if errorlevel 1 pause
