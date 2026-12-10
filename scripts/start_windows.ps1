$ErrorActionPreference = "Stop"

# Overridable via environment, e.g. $env:FINALLY_PORT = 8010
$ContainerName = if ($env:FINALLY_CONTAINER) { $env:FINALLY_CONTAINER } else { "finally" }
$ImageName = if ($env:FINALLY_IMAGE) { $env:FINALLY_IMAGE } else { "finally" }
$VolumeName = if ($env:FINALLY_VOLUME) { $env:FINALLY_VOLUME } else { "finally-data" }
$Port = if ($env:FINALLY_PORT) { $env:FINALLY_PORT } else { 8000 }

Set-Location "$PSScriptRoot\.."

# Build if image doesn't exist or -Build flag passed
$needsBuild = $args -contains "--build"
if (-not $needsBuild) {
    docker image inspect $ImageName 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { $needsBuild = $true }
}

if ($needsBuild) {
    Write-Host "Building image..."
    docker build -t $ImageName .
}

# Stop existing container if running (idempotent)
docker rm -f $ContainerName 2>$null | Out-Null

# Run container
docker run -d `
    --name $ContainerName `
    -p "${Port}:8000" `
    -v "${VolumeName}:/app/db" `
    --env-file .env `
    $ImageName

Write-Host "FinAlly running at http://localhost:$Port"
Start-Process "http://localhost:$Port"
