# Builds Prontus for Windows: the app, its own copy of Python with the engine inside, and the installer.
#   powershell -ExecutionPolicy Bypass -File windows\build.ps1
# Needs the .NET 10 SDK and Inno Setup 6 (winget install JRSoftware.InnoSetup). The installer is left in windows\build\out.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$here = $PSScriptRoot
$root = Split-Path $here
$build = Join-Path $here 'build'
$app = Join-Path $build 'app'
$python = '3.13.17'  # Python's own NuGet package: a full copy that runs from any folder

function Invoke-Checked([string]$what, [scriptblock]$run) {
    & $run
    if ($LASTEXITCODE -ne 0) { throw "$what failed with exit code $LASTEXITCODE" }
}

$version = [regex]::Match((Get-Content -Raw (Join-Path $root 'pyproject.toml')), '(?m)^version = "([^"]+)"').Groups[1].Value
if (-not $version) { throw 'No version in pyproject.toml' }
if (Test-Path $build) { Remove-Item -Recurse -Force $build }
New-Item -ItemType Directory -Path $app | Out-Null

Invoke-Checked 'Building the app' {
    dotnet publish (Join-Path $here 'Prontus\Prontus.csproj') -c Release -r win-x64 --self-contained -p:Version=$version -o $app
}

$package = Join-Path $build 'python.zip'
Invoke-WebRequest -UseBasicParsing "https://api.nuget.org/v3-flatcontainer/python/$python/python.$python.nupkg" -OutFile $package
Expand-Archive $package -DestinationPath (Join-Path $build 'python-package')
Move-Item (Join-Path $build 'python-package\tools') (Join-Path $app 'python')
$exe = Join-Path $app 'python\python.exe'
cmd /c "`"$exe`" -m ensurepip >nul 2>&1"
Invoke-Checked 'Putting the engine in' { & $exe -m pip install --no-warn-script-location --disable-pip-version-check "$root[voice,mcp,phone]" }

# For a terminal: the same command the other installs give.
Set-Content -Encoding ascii (Join-Path $app 'prontus.cmd') "@`"%~dp0python\python.exe`" -m prontus %*"
Copy-Item (Join-Path $root 'LICENSE') $app

$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    $iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw 'Inno Setup 6 is missing: winget install JRSoftware.InnoSetup' }
Invoke-Checked 'Making the installer' { & $iscc "/DVersion=$version" (Join-Path $here 'installer.iss') }
Write-Host "Made $build\out\Prontus-Setup-$version.exe"
