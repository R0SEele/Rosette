param(
    [Parameter(Mandatory)][string]$Tag,
    [string]$Directory = (Join-Path $PSScriptRoot '..\dist'),
    [string]$Executable = (Join-Path $PSScriptRoot '..\Rosette.exe')
)
$ErrorActionPreference = 'Stop'
$version = (Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '..\Engine\VERSION')).Trim()
if ($Tag -cne "v$version") { throw 'Tag mismatch' }
$setup = Get-Item -LiteralPath (Join-Path $Directory 'Rosette-Setup.exe')
$portable = Get-Item -LiteralPath (Join-Path $Directory "Rosette-$Tag-Windows-x64.zip")
$hashes = Get-Content -LiteralPath (Join-Path $Directory 'SHA256SUMS.txt')
$deltas = @(Get-ChildItem -LiteralPath $Directory -Filter 'Rosette-from-*.delta.zip' -File)
if ($deltas.Count -gt 1 -or $hashes.Count -ne 2+$deltas.Count) {throw 'Unexpected update inventory'}
foreach ($file in (@($setup, $portable) + $deltas)) {
    $line = (Get-FileHash -LiteralPath $file.FullName).Hash + '  ' + $file.Name
    if ($hashes -notcontains $line) { throw "Checksum mismatch for $file" }
}
if ($setup.VersionInfo.FileVersion -ne $version) { throw 'Installer version mismatch' }
$test = Join-Path ([IO.Path]::GetTempPath()) ("Rosette-package-" + [guid]::NewGuid().ToString('N'))
Write-Output "Testing $Tag in $test"
Expand-Archive -LiteralPath $portable.FullName -DestinationPath $test
$app = Join-Path $test 'Rosette'
if ((Get-Item -LiteralPath "$app\Rosette.exe").VersionInfo.FileVersion -ne "$version.0" -or
    (Get-Content -Raw -LiteralPath "$app\Engine\VERSION").Trim() -ne $version) {
    throw 'Client or engine version mismatch'
}
$index=Get-Content -Raw -LiteralPath "$app\Rosette.files.json" | ConvertFrom-Json
$payload=@(Get-ChildItem -LiteralPath $app -Recurse -File | Where-Object Name -ne 'Rosette.files.json')
if ($index.version -ne $version -or @($index.files.PSObject.Properties).Count -ne $payload.Count) {throw 'Invalid file index'}
foreach ($file in $payload) {
    $name = $file.FullName.Substring($app.Length + 1).Replace('\','/')
    $source = if ($name -eq 'Rosette.exe') { $Executable } else { Join-Path $PSScriptRoot ('..\' + $name) }
    $hash=(Get-FileHash -LiteralPath $file.FullName).Hash
    if ($hash -ne (Get-FileHash -LiteralPath $source).Hash -or $hash -ne $index.files.$name) {
        throw "Payload mismatch for $file"
    }
}
$probe=Start-Process -FilePath "$app\Rosette.exe" -WindowStyle Hidden -ArgumentList @('--update-check',$version) -PassThru
if (!$probe.WaitForExit(90000) -or $probe.ExitCode -ne 0) {throw 'Update health check failed'}
Write-Output "Verified $Tag Windows packages and checksums"
