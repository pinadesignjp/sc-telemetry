@echo off
rem Undoes enable-telemetry.bat.
reg delete "HKCU\Environment" /v GRPC_CLIENT_SERVER_ENABLED /f
echo.
echo Telemetry setting removed. Restart the RSI Launcher for it to take effect.
echo.
pause
