@echo off
setlocal
pushd "%~dp0"

if not exist "ai_runtime\llama-server.exe" (
    echo [1/4] Downloading private llama-server.exe runtime into ai_runtime\...
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
      "$ErrorActionPreference = 'Stop'; " ^
      "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; " ^
      "$releases = Invoke-RestMethod -Uri 'https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15' -Headers @{'User-Agent'='NaturalDocsTyper-Builder'}; " ^
      "$allAssets = $releases | ForEach-Object { $_.assets }; " ^
      "$asset = $allAssets | Where-Object { $_.name -match '^llama-.*win.*(cpu|avx2|blas).*x64.*\.zip$' } | Select-Object -First 1; " ^
      "if (-not $asset) { $asset = $allAssets | Where-Object { $_.name -match '^llama-.*win.*x64.*\.zip$' -and $_.name -notmatch 'cuda|hip|sycl|opencl' } | Select-Object -First 1 }; " ^
      "if (-not $asset) { throw 'Could not find Windows x64 llama.cpp release zip in recent releases.' }; " ^
      "Write-Host ('Downloading ' + $asset.name + '...'); " ^
      "$zip = Join-Path $env:TEMP 'llama_win_x64.zip'; " ^
      "$ext = Join-Path $env:TEMP 'llama_win_ext'; " ^
      "if (Test-Path $ext) { Remove-Item $ext -Recurse -Force }; " ^
      "curl.exe -L -f -s -S -o $zip $asset.browser_download_url; " ^
      "Expand-Archive -Path $zip -DestinationPath $ext -Force; " ^
      "New-Item -ItemType Directory -Force -Path 'ai_runtime' | Out-Null; " ^
      "Get-ChildItem -Path $ext -Recurse -Include 'llama-server.exe','*.dll' | Copy-Item -Destination 'ai_runtime' -Force"
    if not exist "ai_runtime\llama-server.exe" (
        echo [ERROR] Failed to download llama-server.exe into ai_runtime\.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Found existing ai_runtime\llama-server.exe.
)

echo [2/4] Installing PyInstaller and validating app.ico...
call .venv\Scripts\activate.bat
pip install --quiet --upgrade pyinstaller
pip install --quiet pillow >nul 2>nul
if exist "app.ico" (
    python -c "from PIL import Image; im=Image.open('app.ico'); im.save('app.ico', format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])" >nul 2>nul
    if errorlevel 1 (
        powershell -NoProfile -ExecutionPolicy Bypass -Command ^
          "$p = (Resolve-Path 'app.ico').Path; $b = [IO.File]::ReadAllBytes($p); " ^
          "if ($b.Length -ge 4 -and -not ($b[0] -eq 0 -and $b[1] -eq 0 -and $b[2] -eq 1 -and $b[3] -eq 0)) { " ^
          "  Add-Type -AssemblyName System.Drawing; " ^
          "  $src = [Drawing.Image]::FromFile($p); $sizes = @(16,32,48,64,128,256); $pngs = @(); " ^
          "  foreach ($sz in $sizes) { $bmp = New-Object Drawing.Bitmap($sz,$sz); $g = [Drawing.Graphics]::FromImage($bmp); $g.InterpolationMode = 'HighQualityBicubic'; $g.DrawImage($src,0,0,$sz,$sz); $g.Dispose(); $ms = New-Object IO.MemoryStream; $bmp.Save($ms,[Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose(); $pngs += ,($ms.ToArray()); $ms.Dispose() }; " ^
          "  $src.Dispose(); $out = New-Object IO.MemoryStream; $bw = New-Object IO.BinaryWriter($out); " ^
          "  $bw.Write([uint16]0); $bw.Write([uint16]1); $bw.Write([uint16]$sizes.Count); $off = 6 + 16*$sizes.Count; " ^
          "  for ($i=0; $i -lt $sizes.Count; $i++) { $dim = if ($sizes[$i] -ge 256) {[byte]0} else {[byte]$sizes[$i]}; $d = $pngs[$i]; $bw.Write($dim); $bw.Write($dim); $bw.Write([byte]0); $bw.Write([byte]0); $bw.Write([uint16]1); $bw.Write([uint16]32); $bw.Write([uint32]$d.Length); $bw.Write([uint32]$off); $off += $d.Length }; " ^
          "  foreach ($d in $pngs) { $bw.Write($d) }; $bw.Flush(); [IO.File]::WriteAllBytes($p, $out.ToArray()); $bw.Dispose(); $out.Dispose() " ^
          "}"
    )
)

echo [3/4] Packaging AutoType + ai_runtime + app.ico...
pyinstaller --noconfirm --onedir --windowed --name "AutoType" ^
  --icon "app.ico" ^
  --add-data "app.ico;." ^
  --add-data "ai_runtime;ai_runtime" ^
  natural_typer.py
if %errorlevel% neq 0 (
    echo [ERROR] PyInstaller build failed.
    pause
    exit /b 1
)

echo [4/4] Compiling single Windows installer via Inno Setup...
set "ISCC="
for %%P in (
    "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
    "%ProgramFiles%\Inno Setup 6\ISCC.exe"
    "%ProgramFiles%\Inno Setup 7\ISCC.exe"
    "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
    "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
    "%LocalAppData%\Programs\Inno Setup 7\ISCC.exe"
) do (
    if exist %%P set "ISCC=%%~P"
)

if not defined ISCC (
    where winget >nul 2>nul
    if %errorlevel%==0 (
        echo [INFO] Installing Inno Setup via winget...
        winget install -e --id JRSoftware.InnoSetup --accept-package-agreements --accept-source-agreements
        for %%P in (
            "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
            "%ProgramFiles%\Inno Setup 6\ISCC.exe"
            "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
        ) do (
            if exist %%P set "ISCC=%%~P"
        )
    )
)

if defined ISCC (
    "%ISCC%" installer.iss
    if %errorlevel% neq 0 (
        echo [ERROR] Inno Setup compilation failed.
        pause
        exit /b 1
    )
    echo.
    echo [DONE] Public installer ready: release\AutoType_Setup.exe
) else (
    echo [WARN] Inno Setup not found. Install it from jrsoftware.org and re-run Built_Release.bat.
)

popd
pause