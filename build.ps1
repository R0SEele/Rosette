param(
    [string]$Sdk = "dotnet",
    [switch]$NoRestore,
    [switch]$Verify
)
$ErrorActionPreference="Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Verify) {
        Push-Location -LiteralPath .\Engine
        try {
            & .\runtime\python.exe -I -B -m unittest -v
            if ($LASTEXITCODE -ne 0) {throw "Engine checks failed"}
        } finally {Pop-Location}
    }
    $argsList = @("publish",".\Studio\Rosette.csproj","-c","Release","-o",".\Studio\bin\Package")
    if ($NoRestore) { $argsList+="--no-restore" }
    & $Sdk @argsList
    if ($LASTEXITCODE -ne 0) { throw "Publish failed" }
    Copy-Item -LiteralPath .\Studio\bin\Package\Rosette.exe -Destination .\Rosette.exe -Force
    if ($Verify) {
        $checks=Join-Path ([System.IO.Path]::GetTempPath()) ("Rosette-check-"+[guid]::NewGuid().ToString("N"))
        $process=Start-Process -FilePath (Join-Path $PSScriptRoot "Rosette.exe") -WorkingDirectory $PSScriptRoot -ArgumentList @("--offline-test",('"' + $checks + '"')) -WindowStyle Hidden -PassThru
        Write-Output "Test results in $checks"
        if (!$process.WaitForExit(90000)) {throw "Desktop checks timed out"}
        if ($process.ExitCode -ne 0 -or !(Test-Path -LiteralPath (Join-Path $checks 'passed.txt'))) {throw "Desktop checks failed"}
        Get-Content -LiteralPath (Join-Path $checks 'passed.txt')
    }
    Get-Item -LiteralPath .\Rosette.exe
} finally {Pop-Location}
