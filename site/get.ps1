# Install Prontus on Windows with one line, and update it by running the same line again:
#   irm https://tanmayarya29.github.io/prontus/get.ps1 | iex
# To remove it, keeping your settings:
#   & ([scriptblock]::Create((irm https://tanmayarya29.github.io/prontus/get.ps1))) -Uninstall
# It needs no administrator rights. The code goes in %LOCALAPPDATA%\Programs\prontus-source.
param([switch]$Uninstall)

# Everything is in here, so a download that stops half way runs nothing.
function Install-Prontus([bool]$Remove) {
    $ErrorActionPreference = 'Stop'
    $dir = Join-Path $env:LOCALAPPDATA 'Programs\prontus-source'
    $mark = Join-Path $dir '.put-here-by-get'
    $menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Prontus.lnk'
    $run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
    $env:Path += ";$env:USERPROFILE\.local\bin"

    if ($Remove) {
        Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
            Where-Object { $_.CommandLine -match '-m prontus up|prontus(\.exe)?"? up' } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
        Remove-ItemProperty -Path $run -Name Prontus -ErrorAction SilentlyContinue
        Remove-Item $menu -ErrorAction SilentlyContinue
        if (Get-Command uv -ErrorAction SilentlyContinue) { cmd /c 'uv tool uninstall prontus >nul 2>&1' }
        if (Test-Path $mark) { Remove-Item -Recurse -Force $dir }
        Write-Host 'Prontus is removed.'
        if (Test-Path "$env:USERPROFILE\.prontus") { Write-Host 'Your settings are still in %USERPROFILE%\.prontus. Delete that folder to remove them too.' }
        return
    }

    if ((Test-Path $dir) -and -not (Test-Path $mark)) { throw "$dir is there already and this did not put it there. Move it away, then run this again." }
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host 'Installing uv, which Prontus needs, from https://astral.sh/uv'
        powershell -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex'
    }
    $ref = if ($env:PRONTUS_REF) { $env:PRONTUS_REF } else { 'main' }
    $work = Join-Path $env:TEMP ('prontus-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path "$work\new" | Out-Null
    try {
        Write-Host 'Getting Prontus...'
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing "https://codeload.github.com/tanmayarya29/prontus/zip/$ref" -OutFile "$work\prontus.zip"
        Expand-Archive "$work\prontus.zip" -DestinationPath "$work\new"
        $code = Get-ChildItem "$work\new" -Directory | Select-Object -First 1
        if (-not (Test-Path (Join-Path $code.FullName 'pyproject.toml'))) { throw 'That download is not complete. Run this again.' }
        if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
        New-Item -ItemType Directory -Path (Split-Path $dir) -Force | Out-Null
        Move-Item $code.FullName $dir
        New-Item -ItemType File -Path $mark | Out-Null
    } finally {
        Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
    }

    uv tool install --force --python 3.13 "$dir[desktop,voice,mcp,phone]"
    if ($LASTEXITCODE -ne 0) { throw 'uv could not install Prontus. The message above says why.' }
    cmd /c 'uv tool update-shell >nul 2>&1'  # it says on the error stream that there is nothing to do, which must not stop this
    $bin = Join-Path (uv tool dir --bin) 'prontus.exe'
    $pythonw = Join-Path (uv tool dir) 'prontus\Scripts\pythonw.exe'

    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($menu)
    $link.TargetPath = $pythonw
    $link.Arguments = '-m prontus up'
    $link.Description = 'Say it, and your computer does it'
    $link.Save()

    if (-not (Test-Path "$env:USERPROFILE\.prontus\config.toml")) {
        & $bin init --planner none --language both
        Write-Host 'Everyday commands need no model. For harder requests, install Ollama from https://ollama.com and run: prontus use local'
    }
    & $bin doctor
    Write-Host 'Ready. Open Prontus from the Start menu, then press Ctrl+Alt+Space.'
}

Install-Prontus $Uninstall.IsPresent
