@echo off
setlocal
"%~dp0.venv\Scripts\python.exe" -m ws_mock_server %*
