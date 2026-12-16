$ErrorActionPreference = 'Stop'
$name = 'GFL2-CHA-Optimizer-0.1.0-portable'
$out = Join-Path $PSScriptRoot 'release'
$work = Join-Path $env:TEMP ("gfl2-build-" + [guid]::NewGuid())
$src = Join-Path $PSScriptRoot 'collector'
python -m PyInstaller --clean --noconfirm --onefile --windowed --name $name `
    --specpath $work --workpath "$work/work" --distpath $out `
    --add-data "$src/names.txt:." --add-data "$src/doll_names_ko.json:." "$src/desktop.py"
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
$hash = (Get-FileHash "$out/$name.exe" -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -LiteralPath "$out/SHA256SUMS.txt" -Value "$hash  $name.exe" -Encoding ascii
