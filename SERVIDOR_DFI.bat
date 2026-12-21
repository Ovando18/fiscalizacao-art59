@echo off
chcp 65001 >nul
title SERVIDOR DFI - Fiscalizacao Art. 59 (NAO FECHE)
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
    echo Python nao encontrado. Instale em https://www.python.org/downloads/
    pause
    exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
    rem Prefere Python 3.13/3.12 (versoes estaveis com o Streamlit no Windows)
    set "PYV="
    py -3.13 -c "1" >nul 2>nul && set "PYV=-3.13"
    if not defined PYV py -3.12 -c "1" >nul 2>nul && set "PYV=-3.12"
    if not defined PYV (
        echo AVISO: Python 3.13 ou 3.12 nao encontrado. Usando a versao padrao.
        echo Recomendado instalar o Python 3.13: https://www.python.org/downloads/
    )
    py %PYV% -m venv .venv || goto erro
)
".venv\Scripts\python.exe" -c "import streamlit, pandas, sqlalchemy, dotenv, psycopg2, fpdf, openpyxl, requests" >nul 2>nul
if errorlevel 1 (
    echo Instalando dependencias, aguarde... NAO feche esta janela.
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto erro
)
if not exist ".env" (
    echo ERRO: arquivo .env nao encontrado. Copie .env.example para .env e preencha.
    pause
    exit /b 1
)

echo.
echo ==============================================================
echo  SERVIDOR DO DFI EM EXECUCAO - nao feche esta janela.
echo  Os colegas acessam pelo navegador em um destes enderecos:
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do echo     http://%%a:8501
echo  (sem o espaco depois de http://)
echo ==============================================================
echo.

:loop
".venv\Scripts\python.exe" -m streamlit run app.py --server.address 0.0.0.0 --server.port 8501 --server.headless true
echo O sistema parou. Reiniciando em 10 segundos... (feche a janela para encerrar)
timeout /t 10 >nul
goto loop

:erro
echo Falha na instalacao. Verifique a internet/proxy.
pause
exit /b 1
