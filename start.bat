@echo off
cd /d d:\audiolibro_axl
call venv\Scripts\activate.bat
echo.
echo  Iniciando Audiolibro AXL en http://127.0.0.1:8766
echo  Presiona Ctrl+C para detener
echo.
echo  REQUISITO: Voicebox debe estar corriendo
echo  en http://127.0.0.1:17493
echo.
python app.py
pause
