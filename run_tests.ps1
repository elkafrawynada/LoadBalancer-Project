# run_tests.ps1 - Load Test Orchestration
# =========================================
# Runs Apache Benchmark against Round Robin, Random, and Least Connections,
# then runs a custom Python script for the Hash algorithm benchmark.
# Between each algorithm: reset + drain until all workers are idle.

$ErrorActionPreference = "Stop"

# Refresh PATH so newly installed tools (e.g. via winget) are found
$env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")

# -------------------------------------------------------------------
# Pre-flight checks
# -------------------------------------------------------------------
if (-not (Get-Command "ab" -ErrorAction SilentlyContinue)) {
    Write-Host "Error: Apache Benchmark (ab) is not installed or not in PATH." -ForegroundColor Red
    Write-Host "Install Apache HTTP server tools to get 'ab'."
    exit 1
}

# -------------------------------------------------------------------
# Prepare results directory
# -------------------------------------------------------------------
if (-not (Test-Path "results")) {
    New-Item -ItemType Directory -Force -Path "results" | Out-Null
}
if (-not (Test-Path "results/plots")) {
    New-Item -ItemType Directory -Force -Path "results/plots" | Out-Null
}

# -------------------------------------------------------------------
# Helper: Reset + Drain
# -------------------------------------------------------------------
function Reset-And-Drain
{
    Write-Host "`n--- Resetting and draining workers ---" -ForegroundColor Magenta

    # Step 1: Call /reset to clear counters and algorithm state
    try {
        Invoke-RestMethod -Uri "http://localhost:8090/reset" -Method Get | Out-Null
        Write-Host "  Reset sent." -ForegroundColor Magenta
    } catch {
        Write-Host "  Reset failed: $_" -ForegroundColor Red
    }

    # Step 2: Poll /workers/status until total_queue_depth = 0
    $maxWait = 300
    $elapsed = 0

    while ($elapsed -lt $maxWait) {
        try {
            $status = Invoke-RestMethod -Uri "http://localhost:8090/workers/status" -Method Get
            if ($status.all_idle -eq $true) {
                Write-Host "  All workers idle (queue_depth=0). Ready." -ForegroundColor Green
                Start-Sleep -Seconds 2
                return
            }
            Write-Host "  Workers draining... depth=$($status.total_queue_depth) ($elapsed s)" -ForegroundColor DarkGray
        } catch {
            Write-Host "  Health check failed ($elapsed s)" -ForegroundColor DarkGray
        }

        Start-Sleep -Seconds 5
        $elapsed += 5
    }

    Write-Host "  Drain timeout after $maxWait s - proceeding anyway." -ForegroundColor Yellow
    Start-Sleep -Seconds 2
}

# -------------------------------------------------------------------
# Start containers
# -------------------------------------------------------------------
Write-Host "`nEnsuring containers are running..." -ForegroundColor Cyan
docker compose up -d --build
Write-Host "Waiting 5 seconds for services to become ready..." -ForegroundColor Cyan
Start-Sleep -Seconds 5

# Quick health check
try {
    $health = Invoke-RestMethod -Uri "http://localhost:8090/health" -Method Get
    Write-Host "Load balancer health: $($health.status)" -ForegroundColor Green
} catch {
    Write-Host "Load balancer is not responding. Aborting." -ForegroundColor Red
    exit 1
}

# -------------------------------------------------------------------
# Apache Benchmark tests (fixed-URL algorithms)
# -------------------------------------------------------------------
$AbAlgorithms = @(
    @{ Name = "round-robin";       Url = "http://localhost:8090/cal/round-robin?n=5" },
    @{ Name = "random";            Url = "http://localhost:8090/cal/random?n=5" },
    @{ Name = "least-connections"; Url = "http://localhost:8090/cal/least-connections?n=5" }
)

foreach ($algo in $AbAlgorithms) {
    Reset-And-Drain

    Write-Host "`n=========================================" -ForegroundColor Yellow
    Write-Host "Testing: $($algo.Name)" -ForegroundColor Yellow
    Write-Host "=========================================" -ForegroundColor Yellow

    Write-Host "Running ab -n 10000 -c 200 -s 600 $($algo.Url)" -ForegroundColor Cyan
    ab -n 10000 -c 200 -s 600 $algo.Url

    Write-Host "Completed $($algo.Name)" -ForegroundColor Green
}

# -------------------------------------------------------------------
# Hash benchmark (requires varying keys, ab cannot do this)
# -------------------------------------------------------------------
Reset-And-Drain

Write-Host "`n=========================================" -ForegroundColor Yellow
Write-Host "Testing: hash (custom Python benchmark)" -ForegroundColor Yellow
Write-Host "=========================================" -ForegroundColor Yellow

if (Get-Command "py" -ErrorAction SilentlyContinue) {
    py hash_benchmark.py
} elseif (Get-Command "python" -ErrorAction SilentlyContinue) {
    python hash_benchmark.py
} else {
    Write-Host "Python not found - cannot run hash benchmark." -ForegroundColor Red
}

# -------------------------------------------------------------------
# Generate visualizations
# -------------------------------------------------------------------
Write-Host "`n=========================================" -ForegroundColor Yellow
Write-Host "Generating visualizations..." -ForegroundColor Cyan
Write-Host "=========================================" -ForegroundColor Yellow

if (Get-Command "py" -ErrorAction SilentlyContinue) {
    py visualize.py
} elseif (Get-Command "python" -ErrorAction SilentlyContinue) {
    python visualize.py
} else {
    Write-Host "Python not found - please run visualize.py manually." -ForegroundColor Red
}

Write-Host "`nDone!" -ForegroundColor Green
