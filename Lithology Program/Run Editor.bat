@echo off
cd /d %~dp0

echo Installing required packages...
py -m pip install --user -r requirements.txt

echo Starting Predict Lithology Editor...
py -m core.gui_main_window

pause