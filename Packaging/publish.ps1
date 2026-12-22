# Run only from the release job after verification. Public assets are never replaced.
param([Parameter(Mandatory)][string]$Tag)
$ErrorActionPreference = 'Stop'
$repo = 'R0SEele/Rosette'
if ($env:GITHUB_REPOSITORY -cne $repo -or $env:GITHUB_ACTIONS -ne 'true') { throw 'Unexpected repository' }
$version = (Get-Content -Raw Engine/VERSION).Trim()
if ($Tag -cne "v$version" -or $Tag -cnotmatch '^v[0-9]+\.[0-9]+\.[0-9]+$') { throw 'Invalid tag' }
$title = "Rosette $version · 墨玫"
$files = @('Rosette-Setup.exe', "Rosette-$Tag-Windows-x64.zip", 'SHA256SUMS.txt') |
    ForEach-Object { (Resolve-Path -LiteralPath "dist/$_").Path }
$files += @(Get-ChildItem -LiteralPath dist -File -Filter 'Rosette-from-*.delta.zip' | ForEach-Object { $_.FullName })

function Get-RosetteReleases {
    $json = gh api "repos/$repo/releases?per_page=100"
    if ($LASTEXITCODE) { throw 'Cannot list releases' }
    $json | ConvertFrom-Json
}

function Test-RosetteAssets($release) {
    if (!$release -or $release.tag_name -cne $Tag -or $release.assets.Count -ne $files.Count) {
        throw 'Incomplete release'
    }
    foreach ($path in $files) {
        $local = Get-Item -LiteralPath $path
        $asset = $release.assets | Where-Object name -CEQ $local.Name
        $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($asset.state -ne 'uploaded' -or $asset.size -ne $local.Length -or $asset.digest -cne "sha256:$hash") {
            throw "Upload verification failed for $($local.Name)"
        }
        if (!$release.draft -and $asset.browser_download_url -cne "https://github.com/$repo/releases/download/$Tag/$($local.Name)") {
            throw 'Unexpected public asset URL'
        }
    }
}

$releases = @(Get-RosetteReleases)
foreach ($item in $releases) {
    # The first stable series supersedes the three pre-launch releases.
    if ($Tag -ceq 'v1.0.0' -and $item.tag_name -cin @('v1.0','v1.1','v1.4.1','v1.4.2')) {continue}
    if (!$item.draft -and !$item.prerelease -and $item.tag_name -match '^v[0-9]+\.[0-9]+(\.[0-9]+)?$' -and
        [version]$item.tag_name.Substring(1) -ge [version]$version) {
        throw "Refusing to replace or downgrade $($item.tag_name)"
    }
}
$draft = $releases | Where-Object tag_name -CEQ $Tag
if ($draft) {
    if (!$draft.draft -or $draft.name -cne $title -or $draft.author.login -ne 'github-actions[bot]') {
        throw 'Existing release requires manual review'
    }
    gh release upload $Tag @files --clobber
} else {
    gh release create $Tag @files --draft --verify-tag --title $title --notes-file "docs/$Tag.md"
}
if ($LASTEXITCODE) { throw 'Draft upload failed' }
$draft = Get-RosetteReleases | Where-Object tag_name -CEQ $Tag
if (!$draft.draft -or $draft.prerelease) { throw 'Unexpected release status' }
Test-RosetteAssets $draft
$published = gh api --method PATCH "repos/$repo/releases/$($draft.id)" -F draft=false -f make_latest=true | ConvertFrom-Json
if ($LASTEXITCODE -or $published.draft -or $published.prerelease) { throw 'Publication failed' }
Test-RosetteAssets $published
# Verify what an unauthenticated desktop user actually receives.
$check = Join-Path $env:RUNNER_TEMP ("Rosette-public-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $check | Out-Null
foreach ($path in $files) {
    $name = Split-Path $path -Leaf
    $asset = $published.assets | Where-Object name -CEQ $name
    $download = Join-Path $check $name
    curl.exe -fsSL --retry 3 --retry-all-errors --max-time 120 $asset.browser_download_url -o $download
    if ($LASTEXITCODE -or (Get-FileHash -LiteralPath $download).Hash -ne (Get-FileHash -LiteralPath $path).Hash) {
        throw "Public download verification failed for $name"
    }
    Write-Output "Verified public download of $name"
}
Write-Output $published.html_url
Get-Content dist/SHA256SUMS.txt

# One-time retirement of the pre-launch downloads. No tag or commit is deleted here.
if ($Tag -ceq 'v1.0.0' -and $env:GITHUB_REF -ceq 'refs/tags/v1.0.0') {
    $latest = gh api "repos/$repo/releases/latest" | ConvertFrom-Json
    if ($LASTEXITCODE -or $latest.id -ne $published.id) {throw 'New release is not the latest'}
    Test-RosetteAssets $latest
    $previous = @{
        'v1.1'   = '0bd6eae1fb4925855d7b3eec60b752b6510d4a28'
        'v1.4.1' = '3adab15d450dae3878c8b12b166b570873867f1d'
        'v1.4.2' = '56bd26ddc83d344c1ba32d8eefc8f4c36e93251f'
    }
    $old = @(Get-RosetteReleases | Where-Object { $_.tag_name -cin $previous.Keys })
    foreach ($release in $old) {
        $name = $release.tag_name
        $ref = gh api "repos/$repo/git/ref/tags/$name" | ConvertFrom-Json
        if ($LASTEXITCODE -or $ref.object.sha -cne $previous[$name] -or $release.draft -or $release.prerelease -or
            $release.html_url -cne "https://github.com/$repo/releases/tag/$name" -or $release.id -eq $latest.id) {
            throw "Unexpected old release $name"
        }
    }
    foreach ($release in $old) {
        gh api --method DELETE "repos/$repo/releases/$($release.id)"
        if ($LASTEXITCODE) {throw "Cannot retire $($release.tag_name)"}
        Write-Output "Retired $($release.tag_name)"
    }
    $remaining = @(Get-RosetteReleases)
    if (@($remaining | Where-Object { $_.tag_name -cin $previous.Keys }).Count -or
        !($remaining | Where-Object id -EQ $published.id)) {throw 'Retirement verification failed'}
}
