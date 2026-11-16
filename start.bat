with open("start.bat", "w", encoding="utf-8") as f:
    f.write("""@echo off
echo HTW Dresden - AAS Supply Chain Demonstrator
echo Starte Mock-Datenbank (Port 8001)...
start "HTW Datenbank-Service" powershell -NoExit -Command "python mock_db_service.py"

echo Starte Core-Backend (Port 8000)...
start "HTW Core-Agent" powershell -NoExit -Command "python core_backend.py"

echo Warte 3 Sekunden, damit die Server hochfahren koennen...
timeout /t 3 /nobreak >nul

echo Oeffne das Dashboard im Browser...
start http://127.0.0.1:8090
""")