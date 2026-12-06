@echo off
rem Same as start-bridge.bat, but also saves the telemetry to recordings\session-<date>-<time>.jsonl
rem so it can be replayed later. Your aUEC balance is left out of the file.
call "%~dp0start-bridge.bat" record
