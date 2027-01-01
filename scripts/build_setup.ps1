# Builds Gemini Helium Dive Windows app bundle + Inno Setup installer at BelowNormal CPU priority.
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Py = Join-Path $Root ".venv\Scripts\python.exe"
$Spec = Join-Path $Root "GeminiHeliumDive.spec"
$Iss = Join-Path $Root "installer\GeminiHeliumDive.iss"

# Locate Inno Setup compiler
$IsccCandidates = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
)
$Iscc = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc) {
    throw "Inno Setup 6 compiler (ISCC.exe) not found."
}

Write-Host "==> Step 1/2: Running PyInstaller at BelowNormal CPU priority..."
$pyProc = Start-Process -FilePath $Py `
    -ArgumentList @("-m", "PyInstaller", "--noconfirm", "--clean", "`"$Spec`"") `
    -WorkingDirectory $Root `
    -NoNewWindow `
    -PassThru
$null = $pyProc.Handle
try { $pyProc.PriorityClass = [System.Diagnostics.ProcessPriorityClass]::BelowNormal } catch {}
$pyProc.WaitForExit()
if ($pyProc.ExitCode -ne 0) {
    throw "PyInstaller failed with exit code $($pyProc.ExitCode)"
}

Write-Host "==> Step 2/2: Compiling Inno Setup installer at BelowNormal CPU priority..."
$isccProc = Start-Process -FilePath $Iscc `
    -ArgumentList @("`"$Iss`"") `
    -WorkingDirectory $Root `
    -NoNewWindow `
    -PassThru
$null = $isccProc.Handle
try { $isccProc.PriorityClass = [System.Diagnostics.ProcessPriorityClass]::BelowNormal } catch {}
$isccProc.WaitForExit()
if ($isccProc.ExitCode -ne 0) {
    throw "ISCC failed with exit code $($isccProc.ExitCode)"
}

$SetupExe = Join-Path $Root "dist\installer\GeminiHeliumDive-Setup-1.1.0.exe"
if (-not (Test-Path $SetupExe)) {
    throw "Expected installer not found at $SetupExe"
}
# Clean intermediate PyInstaller build folder so users never open the wrong .exe
$BuildDir = Join-Path $Root "build"
if (Test-Path $BuildDir) {
    Remove-Item -Recurse -Force $BuildDir -ErrorAction SilentlyContinue
}
$SizeMB = [math]::Round((Get-Item $SetupExe).Length / 1MB, 2)
Write-Host "==> SUCCESS: $SetupExe ($SizeMB MB)"
