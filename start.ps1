$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvFile = Join-Path $RepoRoot ".env"

if (-not (Test-Path $EnvFile)) {
    Write-Error "Missing .env file at '$EnvFile'. Run: Copy-Item .env.example .env and set GEMINI_API_KEY."
    exit 1
}

# Parse .env into process environment without overwriting existing shell overrides.
Get-Content $EnvFile | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#")) { return }
    $idx = $line.IndexOf("=")
    if ($idx -lt 1) { return }
    $key = $line.Substring(0, $idx).Trim()
    $val = $line.Substring($idx + 1).Trim().Trim('"').Trim("'")
    if (-not [Environment]::GetEnvironmentVariable($key, "Process")) {
        [Environment]::SetEnvironmentVariable($key, $val, "Process")
    }
}

$GeminiKey = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "Process")
if ([string]::IsNullOrWhiteSpace($GeminiKey)) {
    Write-Error "GEMINI_API_KEY is empty in .env. Please add a valid Gemini API key before starting."
    exit 1
}

$Task1Port = if ($env:TASK1_PORT) { $env:TASK1_PORT } else { "8000" }
$Task2Port = if ($env:TASK2_PORT) { $env:TASK2_PORT } else { "3001" }
[Environment]::SetEnvironmentVariable("TASK1_BASE_URL", "http://127.0.0.1:$Task1Port", "Process")

$Task1Dir = Join-Path $RepoRoot "task1-knowledge-brain"
$UvicornExe = Join-Path $Task1Dir ".venv\Scripts\uvicorn.exe"
$Task2Dir = Join-Path $RepoRoot "task2-inbox-agent"

if (-not (Test-Path $UvicornExe)) {
    Write-Error "Task 1 virtualenv not found at '$UvicornExe'. Run 'make setup' or install task1-knowledge-brain/requirements.txt first."
    exit 1
}
if (-not (Test-Path (Join-Path $Task2Dir "node_modules"))) {
    Write-Error "Task 2 node_modules not found in '$Task2Dir'. Run 'npm install' inside task2-inbox-agent/ first."
    exit 1
}

$Task1DataDir = Join-Path $Task1Dir "data"
if (-not (Test-Path $Task1DataDir)) {
    New-Item -ItemType Directory -Path $Task1DataDir -Force | Out-Null
}
$Task1OutLog = Join-Path $Task1DataDir "task1.log"
$Task1ErrLog = Join-Path $Task1DataDir "task1.err.log"

$Task1Proc = $null

try {
    Write-Host "[1/3] Starting Task 1 (Knowledge Brain) on http://127.0.0.1:$Task1Port ..." -ForegroundColor Cyan
    $Task1Proc = Start-Process -FilePath $UvicornExe `
        -ArgumentList @("app.main:app", "--host", "127.0.0.1", "--port", "$Task1Port") `
        -WorkingDirectory $Task1Dir `
        -RedirectStandardOutput $Task1OutLog `
        -RedirectStandardError $Task1ErrLog `
        -WindowStyle Hidden `
        -PassThru

    Write-Host "[2/3] Waiting for Task 1 /health (up to 15s)..." -ForegroundColor Cyan
    $HealthUrl = "http://127.0.0.1:$Task1Port/health"
    $Healthy = $false
    for ($i = 0; $i -lt 30; $i++) {
        if ($Task1Proc.HasExited) {
            Write-Host "Task 1 exited prematurely (code $($Task1Proc.ExitCode)). Error log:" -ForegroundColor Red
            if (Test-Path $Task1ErrLog) { Get-Content $Task1ErrLog -Tail 25 }
            exit 1
        }
        try {
            $resp = Invoke-RestMethod -Uri $HealthUrl -Method Get -TimeoutSec 2
            if ($resp.status -eq "ok") {
                $Healthy = $true
                Write-Host "Task 1 healthy (kb_articles=$($resp.kb_articles), kb_chunks=$($resp.kb_chunks), pending_human_tasks=$($resp.pending_human_tasks))" -ForegroundColor Green
                break
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }

    if (-not $Healthy) {
        Write-Host "Timed out waiting for Task 1 /health after 15 seconds." -ForegroundColor Red
        if (Test-Path $Task1ErrLog) { Get-Content $Task1ErrLog -Tail 25 }
        exit 1
    }

    Write-Host "[3/3] Starting Task 2 (Inbox Agent) on http://127.0.0.1:$Task2Port (Press Ctrl+C to stop both services)..." -ForegroundColor Cyan
    Write-Host "      Run .\demo.ps1 in a second terminal to execute the end-to-end smoke test." -ForegroundColor DarkGray

    Push-Location $Task2Dir
    try {
        & npx tsx src/index.ts
    } finally {
        Pop-Location
    }
}
finally {
    if ($null -ne $Task1Proc -and -not $Task1Proc.HasExited) {
        Write-Host "`nStopping Task 1 background process (PID $($Task1Proc.Id))..." -ForegroundColor Yellow
        cmd /c "taskkill /PID $($Task1Proc.Id) /T /F >nul 2>&1"
        if (-not $Task1Proc.HasExited) {
            Stop-Process -Id $Task1Proc.Id -Force -ErrorAction SilentlyContinue
        }
    }
}
