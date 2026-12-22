param(
    [Parameter(Mandatory)][string]$Tag,
    [string]$Directory = (Join-Path $PSScriptRoot '..\dist')
)
$ErrorActionPreference = 'Stop'
$version = (Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '..\Engine\VERSION')).Trim()
if ($Tag -cne "v$version") { throw 'Tag mismatch' }
$setup = Get-Item -LiteralPath (Join-Path $Directory 'Rosette-Setup.exe')
$portable = Get-Item -LiteralPath (Join-Path $Directory "Rosette-$Tag-Windows-x64.zip")
$hashes = Get-Content -LiteralPath (Join-Path $Directory 'SHA256SUMS.txt')
foreach ($file in @($setup, $portable)) {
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
foreach ($file in Get-ChildItem -LiteralPath $app -Recurse -File) {
    $source = Join-Path $PSScriptRoot ('..\' + $file.FullName.Substring($app.Length + 1))
    if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne (Get-FileHash -LiteralPath $source).Hash) {
        throw "Payload mismatch for $file"
    }
}
Write-Output "Verified $Tag Windows packages and checksums"
