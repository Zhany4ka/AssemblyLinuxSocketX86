#!/usr/bin/env pwsh
<#
.SYNOPSIS
Assemble the echo examples with Zig and run every host-side check.

.DESCRIPTION
Builds build/echo-x86_64, build/echo-armv7 and build/echo-aarch64, then runs
the ELF checker on each binary, the source ABI checker and the Python unit
tests. It does not run the binaries: that needs Linux (or qemu user mode) and
is done by test_echo.py.

.PARAMETER Zig
Path to the Zig executable (default: the ZIG environment variable, then
"zig" from PATH). Zig 0.15.x was used to develop the build commands.

.PARAMETER Python
Python 3.8+ interpreter (default: the PYTHON environment variable, then
"python3" from PATH; pass "python" on Windows if that is the only name).

.EXAMPLE
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1 -Zig .\tools\zig.exe -Python python
#>
[CmdletBinding()]
param(
    [string]$Zig = $(if ($env:ZIG) { $env:ZIG } else { 'zig' }),
    [string]$Python = $(if ($env:PYTHON) { $env:PYTHON } else { 'python3' })
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$buildDir = Join-Path $root 'build'

function Invoke-Checked {
    param(
        [string]$Label,
        [scriptblock]$Command
    )
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed with exit status $LASTEXITCODE"
    }
}

foreach ($tool in @($Zig, $Python)) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "Required tool '$tool' was not found. Install it, pass -Zig/-Python, or set ZIG/PYTHON."
    }
}

New-Item -ItemType Directory -Force -Path $buildDir | Out-Null

$targets = @(
    [pscustomobject]@{ Arch = 'x86_64'; Source = 'main.asm'; Triple = 'x86_64-linux-musl'; Output = 'echo-x86_64' },
    [pscustomobject]@{ Arch = 'arm'; Source = 'ARM.asm'; Triple = 'arm-linux-musleabi'; Output = 'echo-armv7' },
    [pscustomobject]@{ Arch = 'aarch64'; Source = 'aarch64.asm'; Triple = 'aarch64-linux-musl'; Output = 'echo-aarch64' }
)

foreach ($target in $targets) {
    $output = Join-Path $buildDir $target.Output
    Write-Host "Assembling $($target.Source) for $($target.Triple)"
    Invoke-Checked "Assemble $($target.Source)" {
        & $Zig cc -x assembler -nostdlib -static -target $target.Triple (Join-Path $root $target.Source) -o $output
    }
    Invoke-Checked "ELF check for $($target.Output)" {
        & $Python (Join-Path $root 'scripts/check_elf.py') --arch $target.Arch $output
    }
}

Invoke-Checked 'Source ABI check' {
    & $Python (Join-Path $root 'scripts/check_sources.py')
}

Push-Location $root
try {
    Invoke-Checked 'Unit tests' {
        & $Python -m unittest discover -s tests -p 'test_*.py'
    }
} finally {
    Pop-Location
}

Write-Host 'All checks passed.'
