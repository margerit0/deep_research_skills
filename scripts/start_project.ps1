[CmdletBinding()]
param(
    [switch]$Stop,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$frontendRoot = Join-Path $projectRoot 'frontend'
$runtimeRoot = Join-Path $projectRoot '.local\launcher'
$statePath = Join-Path $runtimeRoot 'processes.json'
$state = @{}
$started = @()
$env:PYTHONUTF8 = '1'

function Save-State {
    $temporaryPath = "$statePath.tmp"
    [IO.File]::WriteAllText($temporaryPath, ($state | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $temporaryPath -Destination $statePath -Force
}

function Get-OwnedProcess($record) {
    if ($null -eq $record) { return $null }
    $process = Get-Process -Id $record.id -ErrorAction SilentlyContinue
    if ($null -ne $process -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $record.started) {
        return $process
    }
    return $null
}

function Stop-OwnedProcess([string]$name) {
    $process = Get-OwnedProcess $state[$name]
    if ($null -ne $process) {
        # Match both PID and creation time before terminating this launcher's tree.
        & "$env:SystemRoot\System32\taskkill.exe" /PID $process.Id /T /F | Out-Null
        if ($LASTEXITCODE -ne 0 -and $null -ne (Get-OwnedProcess $state[$name])) {
            throw "Could not stop $name (PID $($process.Id))."
        }
        Write-Host "Stopped $name."
    }
    $state.Remove($name)
    Save-State
}

function Find-Command([string]$name) {
    $command = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $command) { throw "$name was not found. Install it or add it to PATH, then run start.cmd again." }
    return $command.Source
}

function Get-Setting([string]$name) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ($null -ne $value) { return $value }
    $value = ''
    foreach ($line in Get-Content -LiteralPath (Join-Path $projectRoot '.env')) {
        if ($line -match "^\s*(?:export\s+)?$name\s*=\s*(.*?)\s*$") {
            $value = $matches[1]
            if ($value -match '^(["''])(.*)\1\s*(?:#.*)?$') {
                $value = $matches[2]
            } else {
                $value = ($value -replace '\s+#.*$', '').Trim()
            }
        }
    }
    return $value
}

function Test-Port([int]$port) {
    $socket = New-Object Net.Sockets.TcpClient
    try {
        $socket.Connect('127.0.0.1', $port)
        return $true
    } catch {
        return $false
    } finally {
        $socket.Dispose()
    }
}

function Get-LocalResponse([string]$url) {
    $response = $null
    try {
        $response = $http.GetAsync($url).GetAwaiter().GetResult()
        if (-not $response.IsSuccessStatusCode) { return $null }
        return $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
    } catch {
        return $null
    } finally {
        if ($null -ne $response) { $response.Dispose() }
    }
}

function Test-Backend([string]$url = 'http://127.0.0.1:2024/atlas/config') {
    try {
        $content = Get-LocalResponse $url
        if ($null -eq $content) { return $false }
        $config = $content | ConvertFrom-Json
        return $config.contract_version -eq 1 -and $config.graph_id -eq 'research_agent_full'
    } catch {
        return $false
    }
}

function Test-Frontend {
    $content = Get-LocalResponse 'http://127.0.0.1:5173/'
    return $null -ne $content -and $content.Contains('Deep Research</title>') -and $content.Contains('/src/main.tsx')
}

function Start-ProjectProcess([string]$name, [string]$executable, [string[]]$commandArguments, [string]$directory) {
    $arguments = ($commandArguments | ForEach-Object { '"' + $_ + '"' }) -join ' '
    $process = Start-Process -FilePath $executable -ArgumentList $arguments -WorkingDirectory $directory -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $runtimeRoot "$name.stdout.log") `
        -RedirectStandardError (Join-Path $runtimeRoot "$name.stderr.log") -PassThru
    $state[$name] = @{ id = $process.Id; started = $process.StartTime.ToUniversalTime().Ticks.ToString() }
    $script:started += $name
    Save-State
    return $process
}

function Wait-Ready([string]$name, $process, [scriptblock]$probe) {
    $deadline = [DateTime]::UtcNow.AddSeconds(180)
    while ([DateTime]::UtcNow -lt $deadline) {
        if (& $probe) {
            Write-Host "$name is ready."
            return
        }
        if ($process.HasExited) { throw "$name exited with code $($process.ExitCode). See $runtimeRoot\$name.stderr.log." }
        Start-Sleep -Milliseconds 500
    }
    throw "$name did not become ready within 180 seconds. See the logs in $runtimeRoot."
}

$hash = [Security.Cryptography.SHA256]::Create()
$identity = [BitConverter]::ToString($hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($projectRoot.ToLowerInvariant()))).Replace('-', '')
$hash.Dispose()
$mutex = New-Object Threading.Mutex($false, "Local\DeepResearchLauncher_$identity")
$locked = $false
$http = $null

try {
    try { $locked = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) {
        Write-Host 'Another start/stop is in progress. Please wait for that window to finish.'
        exit 0
    }
    New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null
    if (Test-Path -LiteralPath $statePath) {
        $saved = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
        foreach ($property in $saved.PSObject.Properties) { $state[$property.Name] = $property.Value }
    }

    if ($Stop) {
        foreach ($name in @('worker', 'frontend', 'backend')) { Stop-OwnedProcess $name }
        Write-Host 'Project stopped. Saved research data is kept.'
        exit 0
    }

    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot '.env'))) {
        throw 'The backend .env is missing. Create it from .env.example and configure your model/search credentials.'
    }
    $uv = Find-Command 'uv.exe'
    $node = Find-Command 'node.exe'
    $nodeVersion = (& $node --version).Trim().TrimStart('v')
    if ([version]$nodeVersion -lt [version]'22.12.0') { throw "Node.js 22.12+ is required; found $nodeVersion." }

    Add-Type -AssemblyName System.Net.Http
    $handler = New-Object Net.Http.HttpClientHandler
    $handler.UseProxy = $false
    $http = New-Object Net.Http.HttpClient($handler)
    $http.Timeout = [TimeSpan]::FromSeconds(2)

    Write-Host 'Starting Deep Research...'
    if (Test-Backend) {
        Write-Host 'Reusing the backend on port 2024.'
    } else {
        $backend = Get-OwnedProcess $state['backend']
        if ($null -eq $backend) {
            if (Test-Port 2024) { throw 'Port 2024 is occupied by a different or unready service. Free the port and retry.' }
            $backend = Start-ProjectProcess 'backend' $uv @('run', '--locked', '--extra', 'dev', 'langgraph', 'dev', '--no-browser', '--allow-blocking', '--host', '127.0.0.1', '--port', '2024') $projectRoot
        }
        Wait-Ready 'backend' $backend { Test-Backend }
    }

    if ((Get-Setting 'ATLAS_RESEARCH_WORKERS') -eq 'external') {
        if ($null -eq (Get-OwnedProcess $state['worker'])) {
            $worker = Start-ProjectProcess 'worker' $uv @('run', '--locked', '--extra', 'dev', 'python', '-m', 'deep_research.research_worker') $projectRoot
            Start-Sleep -Seconds 2
            if ($worker.HasExited) { throw "worker exited. See $runtimeRoot\worker.stderr.log." }
        }
        Write-Host 'External research worker is running.'
    }

    if (Test-Frontend) {
        Write-Host 'Reusing the frontend on port 5173.'
    } else {
        $frontend = Get-OwnedProcess $state['frontend']
        if ($null -eq $frontend) {
            if (Test-Port 5173) { throw 'Port 5173 is occupied by a different or unready service. Free the port and retry.' }
            $vite = Join-Path $frontendRoot 'node_modules\vite\bin\vite.js'
            if (-not (Test-Path -LiteralPath $vite)) {
                Write-Host 'Installing missing frontend dependencies...'
                $npm = Find-Command 'npm.cmd'
                Push-Location $frontendRoot
                try {
                    & $npm ci
                    if ($LASTEXITCODE -ne 0) { throw 'npm ci failed. Check the installation output above.' }
                } finally { Pop-Location }
            }
            $frontend = Start-ProjectProcess 'frontend' $node @($vite, '--host', '127.0.0.1', '--port', '5173', '--strictPort') $frontendRoot
        }
        Wait-Ready 'frontend' $frontend { Test-Frontend }
    }

    if (-not (Test-Backend 'http://127.0.0.1:5173/api/atlas/config')) {
        throw 'The frontend cannot reach the backend. Check frontend/.env.local for an overridden backend address.'
    }
    Write-Host 'Ready: http://127.0.0.1:5173'
    Write-Host "Services run in the background. Logs: $runtimeRoot"
    Write-Host 'Double-click stop.cmd to stop them.'
    if (-not $NoBrowser) {
        try { Start-Process 'http://127.0.0.1:5173' } catch { Write-Host 'Open http://127.0.0.1:5173 in your browser.' }
    }
} catch {
    $failure = $_.Exception.Message
    foreach ($name in @($started | Select-Object -Last 3)) {
        try { Stop-OwnedProcess $name } catch { Write-Warning "Could not clean up $name; use stop.cmd." }
    }
    Write-Host "ERROR: $failure" -ForegroundColor Red
    exit 1
} finally {
    if ($null -ne $http) { $http.Dispose() }
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
