[Setup]
AppName=AutoType
AppVersion=1.0.0
AppPublisher=AutoType
DefaultDirName={autopf}\AutoType
DefaultGroupName=AutoType
SetupIconFile=app.ico
UninstallDisplayIcon={app}\AutoType.exe
OutputDir=release
OutputBaseFilename=AutoType_Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Types]
Name: "noai"; Description: "No AI Download — Built-in Pre-Trained Human Engine (~60 MB, works on any PC)"
Name: "light"; Description: "Light AI — Qwen 2.5 Coder 3B Instruct (~2.1 GB, for standard PCs)"
Name: "heavy"; Description: "Heavy AI — Qwen 2.5 Coder 32B Instruct (~19.8 GB, for high-VRAM GPUs / 32GB+ RAM)"
Name: "both"; Description: "Both Light (3B) and Heavy (32B) AI Models (~21.9 GB)"

[Components]
Name: "core"; Description: "AutoType Application + Pre-Trained Human Engine"; Types: noai light heavy both; Flags: fixed
Name: "ai_light"; Description: "Light AI Model: Qwen2.5-Coder-3B-Instruct (Q4_K_M, ~2.1 GB)"; Types: light both
Name: "ai_heavy"; Description: "Heavy AI Model: Qwen2.5-Coder-32B-Instruct (Q4_K_M, ~19.8 GB)"; Types: heavy both

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "dist\AutoType\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\AutoType"; Filename: "{app}\AutoType.exe"
Name: "{group}\Uninstall AutoType"; Filename: "{uninstallexe}"
Name: "{autodesktop}\AutoType"; Filename: "{app}\AutoType.exe"; Tasks: desktopicon

[Run]
Filename: "cmd.exe"; Parameters: "/c title Downloading Light AI Model (~2.1 GB) && if not exist ""%LOCALAPPDATA%\AutoType\models"" mkdir ""%LOCALAPPDATA%\AutoType\models"" && (curl.exe -L -f -C - --retry 5 -o ""%LOCALAPPDATA%\AutoType\models\qwen2.5-coder-3b-instruct-q4_k_m.gguf"" ""https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF/resolve/main/qwen2.5-coder-3b-instruct-q4_k_m.gguf"" || curl.exe -L -f -C - --retry 5 -o ""%LOCALAPPDATA%\AutoType\models\qwen2.5-coder-3b-instruct-q4_k_m.gguf"" ""https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF/resolve/main/Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf"")"; StatusMsg: "Downloading Light AI Model (Qwen 2.5 Coder 3B Instruct, ~2.1 GB)..."; Components: ai_light
Filename: "cmd.exe"; Parameters: "/c title Downloading Heavy AI Model (~19.8 GB) && if not exist ""%LOCALAPPDATA%\AutoType\models"" mkdir ""%LOCALAPPDATA%\AutoType\models"" && (curl.exe -L -f -C - --retry 5 -o ""%LOCALAPPDATA%\AutoType\models\qwen2.5-coder-32b-instruct-q4_k_m.gguf"" ""https://huggingface.co/Qwen/Qwen2.5-Coder-32B-Instruct-GGUF/resolve/main/qwen2.5-coder-32b-instruct-q4_k_m.gguf"" || curl.exe -L -f -C - --retry 5 -o ""%LOCALAPPDATA%\AutoType\models\qwen2.5-coder-32b-instruct-q4_k_m.gguf"" ""https://huggingface.co/Qwen/Qwen2.5-Coder-32B-Instruct-GGUF/resolve/main/Qwen2.5-Coder-32B-Instruct-Q4_K_M.gguf"")"; StatusMsg: "Downloading Heavy AI Model (Qwen 2.5 Coder 32B Instruct, ~19.8 GB)..."; Components: ai_heavy
Filename: "{app}\AutoType.exe"; Description: "Launch AutoType"; Flags: nowait postinstall skipifsilent