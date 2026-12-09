param([string]$Python)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
if (!$Python) { $Python = Join-Path $repo '.venv-release/Scripts/python.exe' }
$Python = (Resolve-Path -LiteralPath $Python).Path

Push-Location $repo
try {
    $version = & $Python -c "import sys, tomllib, struct; assert struct.calcsize('P') == 8 and sys.platform == 'win32'; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') {
        throw 'Use 64-bit Windows Python 3.11 or newer and a release version such as 0.1.0.'
    }
    $base = & $Python -c "import sys; print(sys.base_prefix)"
    if ($LASTEXITCODE -ne 0) { throw 'Could not find the base Python installation.' }
    $env:TCL_LIBRARY = Join-Path $base 'tcl/tcl8.6'
    $env:TK_LIBRARY = Join-Path $base 'tcl/tk8.6'
    if (!(Test-Path -LiteralPath (Join-Path $env:TCL_LIBRARY 'init.tcl')) -or
        !(Test-Path -LiteralPath (Join-Path $env:TK_LIBRARY 'tk.tcl'))) {
        throw 'The base Python installation must include Tcl/Tk.'
    }

    $work = Join-Path $repo ('build/windows-' + [guid]::NewGuid())
    $name = "PhotoScore-Lyrics-v$version-windows-x64"
    $bundle = Join-Path $work $name
    $artifacts = Join-Path $repo 'dist'
    $null = New-Item -ItemType Directory -Path $bundle, $artifacts -Force
    & $Python -m PyInstaller --noconfirm --windowed --onedir --name PhotoScore-Lyrics --paths $repo `
        --distpath (Join-Path $work 'frozen') --workpath (Join-Path $work 'work') --specpath $work `
        --collect-data pypdfium2 --collect-data pypdfium2_raw --collect-binaries pypdfium2_raw `
        --exclude-module paddle --exclude-module paddleocr --exclude-module pymupdf `
        (Join-Path $PSScriptRoot 'desktop.py')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

    Move-Item -LiteralPath (Join-Path $work 'frozen/PhotoScore-Lyrics') -Destination (Join-Path $bundle 'app')
    Copy-Item -LiteralPath 'README.md', 'README.en.md', 'USAGE.md', 'USAGE.en.md', 'ARCHITECTURE.md', 'LICENSE' -Destination $bundle
    $bat = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'Start-PhotoScore-Lyrics.bat'))
    [IO.File]::WriteAllText((Join-Path $bundle 'Start-PhotoScore-Lyrics.bat'), ($bat -replace '\r?\n', "`r`n"))
    $launcher = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'Start-PhotoScore-Lyrics.ps1'))
    [IO.File]::WriteAllText((Join-Path $bundle 'Start-PhotoScore-Lyrics.ps1'), $launcher, [Text.UTF8Encoding]::new($true))
    & $Python (Join-Path $PSScriptRoot 'notices.py') (Join-Path $bundle 'Third-Party-Licenses')
    if ($LASTEXITCODE -ne 0) { throw 'Could not collect distribution notices.' }

    $zip = Join-Path $artifacts "$name.zip"
    Compress-Archive -LiteralPath $bundle -DestinationPath $zip -Force
    Get-Item -LiteralPath $zip
    Get-FileHash -LiteralPath $zip -Algorithm SHA256
}
finally {
    Pop-Location
}
