@echo off
rem Star Citizen 4.x only sends telemetry when this Windows setting exists.
rem It is a per-user environment variable; nothing else on your PC changes.
setx GRPC_CLIENT_SERVER_ENABLED true
echo.
echo Telemetry is switched on for your Windows user.
echo Now QUIT the RSI Launcher completely (also from the tray icon) and start it again,
echo then start Star Citizen from it. A launcher that was already open won't see the change.
echo.
pause
