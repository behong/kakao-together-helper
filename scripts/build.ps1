param(
    [ValidateSet('onefile', 'onedir')]
    [string]$Layout = 'onefile'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$venvPython = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) { throw 'Run install.cmd first.' }
$browserPath = Join-Path $projectRoot '.browsers'
$env:PLAYWRIGHT_BROWSERS_PATH = $browserPath
& $venvPython -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw 'Build dependencies could not be installed.' }
& $venvPython -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Tests failed; build stopped.' }
$chromiumExecutable = & $venvPython -c "from playwright.sync_api import sync_playwright; p=sync_playwright().start(); print(p.chromium.executable_path); p.stop()"
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $chromiumExecutable)) { throw 'Chromium is missing. Run install.cmd successfully before building.' }
$chromiumRoot = Split-Path -Parent (Split-Path -Parent $chromiumExecutable)
$chromiumDirectory = Split-Path -Leaf $chromiumRoot
$noticesFile = Join-Path $projectRoot 'build/THIRD_PARTY_NOTICES.txt'
& $venvPython scripts/generate_notices.py $noticesFile
if ($LASTEXITCODE -ne 0) { throw 'Could not collect runtime license notices.' }
$versionInfoFile = Join-Path $projectRoot 'build/version-info.txt'
& $venvPython scripts/write_version_info.py $versionInfoFile
if ($LASTEXITCODE -ne 0) { throw 'Could not generate Windows product metadata.' }
$bundleArguments = @(
    '--noconfirm', "--$Layout", '--windowed', '--name', 'KakaoTogetherV2',
    '--version-file', $versionInfoFile,
    '--specpath', 'build', '--collect-data', 'customtkinter',
    '--add-data', "$chromiumRoot;browsers/$chromiumDirectory",
    '--add-data', "$(Join-Path $projectRoot 'LICENSE');.",
    '--add-data', "$noticesFile;.",
    '--add-data', "$(Join-Path $projectRoot 'docs/packaged-readme.md');docs",
    '--add-data', "$(Join-Path $projectRoot 'docs/site-review.md');docs",
    '--add-data', "$(Join-Path $projectRoot 'docs/validation.md');docs"
)
foreach ($tool in (Get-ChildItem -LiteralPath $browserPath -Directory | Where-Object { $_.Name -like 'ffmpeg-*' -or $_.Name -like 'winldd-*' })) {
    $bundleArguments += @('--add-data', "$($tool.FullName);browsers/$($tool.Name)")
}
$bundleArguments += 'gui_main.py'
& $venvPython -m PyInstaller @bundleArguments
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
if ($Layout -eq 'onedir') {
    $packageRoot = Join-Path $projectRoot 'dist/KakaoTogetherV2'
    Copy-Item -LiteralPath (Join-Path $projectRoot 'docs/packaged-readme.md') -Destination (Join-Path $packageRoot 'README.md')
    foreach ($document in @('site-review.md', 'validation.md')) {
        Copy-Item -LiteralPath (Join-Path $projectRoot "docs/$document") -Destination (Join-Path $packageRoot $document)
    }
    Copy-Item -LiteralPath (Join-Path $projectRoot 'LICENSE') -Destination $packageRoot
    Copy-Item -LiteralPath $noticesFile -Destination $packageRoot
    Write-Host 'Built: dist/KakaoTogetherV2/KakaoTogetherV2.exe (keep the whole folder).'
} else {
    $executable = Join-Path $projectRoot 'dist/KakaoTogetherV2.exe'
    $digest = (Get-FileHash -Algorithm SHA256 -LiteralPath $executable).Hash.ToLowerInvariant()
    "$digest  KakaoTogetherV2.exe" | Set-Content -LiteralPath (Join-Path $projectRoot 'dist/SHA256SUMS.txt') -Encoding ascii
    Write-Host 'Built: dist/KakaoTogetherV2.exe (single file, bundled Chromium).'
}
