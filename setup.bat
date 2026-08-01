@echo off
echo ============================================
echo   Audiolibro AXL - Configuracion inicial
echo ============================================
echo.

python -m venv venv
call venv\Scripts\activate.bat

pip install --upgrade pip
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
pip install fastapi "uvicorn[standard]" python-multipart Pillow numpy PyMuPDF pydub requests

echo.
echo ============================================
echo   Configuracion completa!
echo   Ejecuta start.bat para iniciar la app
echo ============================================
echo.
echo   REQUISITO: Voicebox debe estar corriendo
echo   en http://127.0.0.1:17493
echo ============================================
pause
