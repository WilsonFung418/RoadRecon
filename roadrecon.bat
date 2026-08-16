@echo off
REM ============================================================
REM  RoadRecon PC CLI - Windows wrapper
REM  Usage: roadrecon.bat <command> [options]
REM  e.g.   roadrecon.bat --help
REM         roadrecon.bat gather --db C:\recon\roadrecon.db
REM         roadrecon.bat export-prt --output prt_qr.png
REM ============================================================
cd /d "%~dp0"
python roadrecon.py %*
