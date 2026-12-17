# GitHub Intelligence installer for Windows 10/11.
#
#   irm https://raw.githubusercontent.com/chsrajavarma8/githubintelligence/main/install.ps1 | iex
#
# Installs Git, Python 3.11+ and Node.js 22+ with winget when they are missing, downloads the app to
# %USERPROFILE%\GitHubIntelligence (or updates it), installs its dependencies, builds the interface, adds Start menu and
# desktop shortcuts, then starts it on http://127.0.0.1:8765. Running it again updates an existing install.
#
# Options (set before running):  $env:GHI_DIR = "D:\Apps\GitHubIntelligence"   install somewhere else
#                                 $env:GHI_NO_START = "1"                       do not start after installing
#                                 $env:GHI_BRANCH = "main"                      branch or tag to install

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Repo = "https://github.com/chsrajavarma8/githubintelligence.git"
$Dir = if ($env:GHI_DIR) { $env:GHI_DIR } else { Join-Path $HOME "GitHubIntelligence" }
$Branch = if ($env:GHI_BRANCH) { $env:GHI_BRANCH } else { "main" }

function Say($m) { Write-Host "==> $m" -ForegroundColor Cyan }
function Fail($m) { Write-Host "ERROR: $m" -ForegroundColor Red; throw $m }

function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}

function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

function Winget-Install($id, $name) {
    if (-not (Have "winget")) {
        Fail "$name is missing and winget is not available. Install $name yourself, then run this command again."
    }
    Say "Installing $name with winget"
    winget install --id $id --exact --silent --accept-package-agreements --accept-source-agreements --scope user
    if ($LASTEXITCODE -ne 0) {
        # Some packages only offer a machine-wide installer.
        winget install --id $id --exact --silent --accept-package-agreements --accept-source-agreements
    }
    Refresh-Path
}

function Python-Exe {
    foreach ($c in @("py -3.13", "py -3.12", "py -3.11", "python", "python3")) {
        $parts = $c.Split(" ")
        if (-not (Have $parts[0])) { continue }
        try {
            $v = & $parts[0] @($parts[1..9] | Where-Object { $_ }) -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($v -and [version]$v -ge [version]"3.11") { return $c }
        } catch {}
    }
    return $null
}

function Node-Ok {
    if (-not (Have "node")) { return $false }
    $v = (node --version).TrimStart("v")
    return [version]$v -ge [version]"22.12.0"
}

Write-Host ""
Write-Host "GitHub Intelligence installer (Windows)" -ForegroundColor Yellow
Write-Host "Install folder: $Dir"
Write-Host ""

# --- prerequisites ------------------------------------------------------------------
if (-not (Have "git")) { Winget-Install "Git.Git" "Git" }
if (-not (Python-Exe)) { Winget-Install "Python.Python.3.13" "Python 3.13" }
if (-not (Node-Ok)) { Winget-Install "OpenJS.NodeJS.LTS" "Node.js LTS" }
Refresh-Path
$py = Python-Exe
if (-not $py) { Fail "Python 3.11 or newer was not found after installing. Open a new PowerShell window and run the command again." }
if (-not (Node-Ok)) { Fail "Node.js 22.12 or newer was not found after installing. Open a new PowerShell window and run the command again." }
Say "Using Python: $py, Node $(node --version), $(git --version)"

# --- download or update -------------------------------------------------------------
if (Test-Path (Join-Path $Dir ".git")) {
    Say "Updating the existing install"
    git -C $Dir fetch --depth 1 origin $Branch
    git -C $Dir checkout -q $Branch
    git -C $Dir reset -q --hard "origin/$Branch"   # your data (backend\data, backend\.env) is git-ignored and kept
} elseif (Test-Path $Dir) {
    Fail "$Dir exists but is not a GitHub Intelligence install. Remove it or set `$env:GHI_DIR to another folder."
} else {
    Say "Downloading GitHub Intelligence"
    git clone --depth 1 --branch $Branch $Repo $Dir
}

# --- backend ------------------------------------------------------------------------
Set-Location $Dir
$venvPy = Join-Path $Dir "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Say "Creating the Python environment"
    $parts = $py.Split(" ")
    & $parts[0] @($parts[1..9] | Where-Object { $_ }) -m venv (Join-Path $Dir "backend\.venv")
}
Say "Installing Python packages"
& $venvPy -m pip install -q --upgrade pip
& $venvPy -m pip install -q -r (Join-Path $Dir "backend\requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "pip could not install the Python packages." }
$envFile = Join-Path $Dir "backend\.env"
if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $Dir "backend\.env.example") $envFile }

# --- frontend -----------------------------------------------------------------------
Say "Installing and building the web interface"
Push-Location (Join-Path $Dir "frontend")
npm ci --no-audit --no-fund --loglevel=error
if ($LASTEXITCODE -ne 0) { Pop-Location; Fail "npm could not install the interface packages." }
npm run build --silent
if ($LASTEXITCODE -ne 0) { Pop-Location; Fail "The interface build failed." }
Pop-Location

# --- shortcuts ----------------------------------------------------------------------
try {
    $shell = New-Object -ComObject WScript.Shell
    $targets = @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("Programs")) ""))
    foreach ($folder in $targets) {
        $lnk = $shell.CreateShortcut((Join-Path $folder "GitHub Intelligence.lnk"))
        $lnk.TargetPath = Join-Path $Dir "start.bat"
        $lnk.WorkingDirectory = $Dir
        $lnk.Description = "Start GitHub Intelligence on http://127.0.0.1:8765"
        $lnk.Save()
    }
    Say "Added 'GitHub Intelligence' to the Start menu and desktop"
} catch {
    Write-Host "Shortcuts were not created ($($_.Exception.Message)). Start the app with $Dir\start.bat"
}

Write-Host ""
Write-Host "Installed. Next time, start it from the Start menu or run:  $Dir\start.bat" -ForegroundColor Green
Write-Host "Then open http://127.0.0.1:8765 and paste your GitHub token and Gemini key in Settings."
Write-Host "To update later, run the same install command again."
Write-Host ""
if (-not $env:GHI_NO_START) { & (Join-Path $Dir "start.ps1") }
