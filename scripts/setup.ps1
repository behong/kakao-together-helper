$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$venvPython = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    & python -m venv .venv
    if ($LASTEXITCODE -ne 0 -and -not (Test-Path -LiteralPath $venvPython)) {
        throw 'Python 3.12 or newer is required. Install Python and enable Add Python to PATH.'
    }
}
& $venvPython -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)"
if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 or newer is required. Recreate .venv with a supported Python before continuing.' }
$pipAvailable = & $venvPython -c "import importlib.util; print(int(importlib.util.find_spec('pip') is not None))"
if ($pipAvailable -ne '1') {
    & python -m pip --python $venvPython install pip
    if ($LASTEXITCODE -ne 0) { throw 'Could not install pip into .venv.' }
}
& $venvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $projectRoot '.browsers'
& $venvPython -m playwright install --no-shell chromium
if ($LASTEXITCODE -ne 0) { throw 'Chromium installation failed. Check the network and retry install.cmd.' }
& $venvPython main.py --check
if ($LASTEXITCODE -ne 0) { throw 'Configuration check failed.' }
