@echo off
chcp 65001 >nul
title Fiscalizacao Art. 59 - Crea-MS
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
    echo Python nao encontrado. Instale em https://www.python.org/downloads/
    echo e marque a opcao "Add python.exe to PATH".
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Primeira execucao: criando ambiente...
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

rem Instala/completa as dependencias se faltar algum pacote (ex.: instalacao interrompida)
".venv\Scripts\python.exe" -c "import streamlit, pandas, sqlalchemy, dotenv, psycopg2, fpdf, openpyxl, requests" >nul 2>nul
if errorlevel 1 (
    echo Instalando dependencias, aguarde alguns minutos... NAO feche esta janela.
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto erro
)

if not exist ".env" (
    echo.
    echo ATENCAO: arquivo .env nao encontrado.
    echo Copie .env.example para .env e preencha SMTP e DATABASE_URL.
    echo.
)

echo Abrindo o sistema no navegador... (feche esta janela para encerrar)
".venv\Scripts\python.exe" -m streamlit run app.py --server.headless false
pause
exit /b 0

:erro
echo.
echo Falha na instalacao. Verifique a internet/proxy e tente de novo.
echo Se persistir, apague a pasta .venv e execute novamente.
pause
exit /b 1
