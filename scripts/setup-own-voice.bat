@echo off
rem Double-click once to let ARVEX speak in your own voice (OpenVoice v2, runs on this PC only).
rem Your recording must already be in data\voice\ (a .wav file). Nothing is uploaded anywhere.
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
    echo Run scripts\setup.bat first.
    pause
    exit /b 1
)
echo Installing the voice converter (about 1 GB, this takes a few minutes)...
.venv\Scripts\python -m pip install "torch>=2.6,<3" --index-url https://download.pytorch.org/whl/cpu || goto :failed
.venv\Scripts\python -m pip install -r requirements-own-voice.txt || goto :failed
.venv\Scripts\python -m pip install --no-deps "git+https://github.com/myshell-ai/OpenVoice.git@74a1d147b17a8c3092dd5430504bd83ef6c7eb23" || goto :failed
if not exist "models\openvoice\converter" mkdir "models\openvoice\converter"
rem A fixed Hugging Face commit and the SHA-256 of each file, so a changed upstream file is refused.
call :fetch config.json 9dfff60350b8c63f2c664efd92a61b2516efb22671466960f0e5dfebd881fa47 || goto :failed
call :fetch checkpoint.pth 9652c27e92b6b2a91632590ac9962ef7ae2b712e5c5b7f4c34ec55ee2b37ab9e || goto :failed
echo.
echo Done. Start ARVEX and say "ARVEX, change voice to Dilshan".
pause
exit /b 0
:failed
echo.
echo Something went wrong above. Check the internet and run this again.
pause
exit /b 1

:fetch
set "OUT=models\openvoice\converter\%~1"
if exist "%OUT%" (
    certutil -hashfile "%OUT%" SHA256 | findstr /i /x "%~2" >nul && exit /b 0
    echo %~1 doesn't match the tested file, downloading it again...
)
echo Downloading %~1...
curl.exe -L --fail --retry 3 -o "%OUT%.part" "https://huggingface.co/myshell-ai/OpenVoiceV2/resolve/f36e7edfe1684461a8343844af60babc2efbb727/converter/%~1" || exit /b 1
certutil -hashfile "%OUT%.part" SHA256 | findstr /i /x "%~2" >nul || (
    del "%OUT%.part"
    echo The downloaded %~1 isn't the tested file, so it was not used.
    exit /b 1
)
move /y "%OUT%.part" "%OUT%" >nul || exit /b 1
exit /b 0
