param(
    [string]$Sdk = "dotnet",
    [switch]$NoRestore,
    [switch]$Verify
)
$ErrorActionPreference="Stop"
function Write-RosetteCheckFailure([string]$Category, [string]$Detail) {
    if ($env:GITHUB_ACTIONS -eq 'true') {
        $brief = $Detail.Substring(0, [Math]::Min(2500, $Detail.Length))
        $escaped = $brief.Replace('%','%25').Replace([char]13, ' ').Replace([char]10, ' ')
        Write-Host "::error title=${Category}::$escaped"
    }
    throw "$Category failed"
}
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Verify) {
        Push-Location -LiteralPath .\Engine
        try {
            if ($env:GITHUB_ACTIONS -eq 'true') {
                $engineLog = & .\runtime\python.exe -I -X utf8 -B -m unittest -v 2>&1
                $testExit = $LASTEXITCODE
                $engineLog | ForEach-Object { Write-Output "$_" }
                if ($testExit -ne 0) {
                    $failure = ($engineLog | Select-String '^(FAIL|ERROR):|^  File |^(\w+Error|Exception):' | Select-Object -First 16) -join ' '
                    Write-RosetteCheckFailure "Engine checks" $failure
                }
            } else {
                & .\runtime\python.exe -I -B -m unittest -v
                if ($LASTEXITCODE -ne 0) {throw "Engine checks failed"}
            }
        } finally {Pop-Location}
    }
    $argsList = @("publish",".\Studio\Rosette.csproj","-c","Release","-o",".\Studio\bin\Package")
    if ($NoRestore) { $argsList+="--no-restore" }
    & $Sdk @argsList
    if ($LASTEXITCODE -ne 0) { Write-RosetteCheckFailure "Windows build" "dotnet publish returned $LASTEXITCODE" }
    Copy-Item -LiteralPath .\Studio\bin\Package\Rosette.exe -Destination .\Rosette.exe -Force
    if ($Verify) {
        $checks=Join-Path ([System.IO.Path]::GetTempPath()) ("Rosette-check-"+[guid]::NewGuid().ToString("N"))
        $process=Start-Process -FilePath (Join-Path $PSScriptRoot "Rosette.exe") -WorkingDirectory $PSScriptRoot -ArgumentList @("--offline-test",('"' + $checks + '"')) -WindowStyle Hidden -PassThru
        Write-Output "Test results in $checks"
        if (!$process.WaitForExit(90000)) {Write-RosetteCheckFailure "Desktop checks" "Timed out"}
        if ($process.ExitCode -ne 0 -or !(Test-Path -LiteralPath (Join-Path $checks 'passed.txt'))) {
            $report = Join-Path $checks 'error.txt'
            $detail = if (Test-Path -LiteralPath $report) {Get-Content -Raw -LiteralPath $report} else {"Process exit code $($process.ExitCode)"}
            Write-RosetteCheckFailure "Desktop checks" $detail
        }
        Get-Content -LiteralPath (Join-Path $checks 'passed.txt')
    }
    Get-Item -LiteralPath .\Rosette.exe
} finally {Pop-Location}
