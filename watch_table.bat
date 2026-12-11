@echo off
rem Watch table PLC Omron (qua mang FINS/UDP hoac cap USB, CHI DOC). Dung USB thi CX-Programmer phai offline.
rem   Bam dup: chon file .cxt trong danh sach, chon PLC that hoac PLC gia lap, trinh duyet tu mo.
rem   Keo tha 1 file .cxt vao file nay: bo qua buoc chon file.
rem   Tuy chon them (sua dong "launch" ben duoi neu can): --local-port 9600  --timer-binary  --http-port 8766
rem     --csv-every 5   ghi CSV lich su vao live\TEN_DU_AN\history\ moi 5 s (mac dinh 1 s, 0 = tat)
title Watch table PLC (chi doc)
cd /d "%~dp0"

set "PY="
python -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul && set "PY=python"
if not defined PY py -3 -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul && set "PY=py -3"
if not defined PY (
  echo Khong tim thay Python 3.8 tro len.
  echo Cai Python tu https://www.python.org/downloads/ va tick "Add python.exe to PATH".
  pause
  exit /b 1
)

%PY% "%~dp0watch.py" launch %*
if errorlevel 1 pause
