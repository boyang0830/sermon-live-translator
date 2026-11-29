$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv")) {
    Write-Host "Creating Python virtual environment..."
    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install --upgrade pip
    .\.venv\Scripts\pip.exe install -r requirements.txt
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example. You can edit .env or enter your API keys in the web UI."
}

$envHost = if ($env:HOST) { $env:HOST } else { "0.0.0.0" }
$envPort = if ($env:PORT) { $env:PORT } else { "8765" }

Write-Host "================================================================"
Write-Host "  Sermon Live Translator (Mode 1 Soundbooth + Mode 2 Broadcast)"
Write-Host "  Soundbooth Console (Local): http://127.0.0.1:$envPort"
Write-Host "  Congregation Listener:      http://<YOUR-LAN-IP>:$envPort/listen"
Write-Host "================================================================"

& .\.venv\Scripts\uvicorn.exe server:app --host $envHost --port $envPort
