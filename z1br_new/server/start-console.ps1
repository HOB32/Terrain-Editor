$ErrorActionPreference = 'Stop'

# Change only this console's input mode; no registry or global console settings.
try {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class Z1LocalConsole {
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern IntPtr GetStdHandle(int which);
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern bool GetConsoleMode(IntPtr handle, out uint mode);
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern bool SetConsoleMode(IntPtr handle, uint mode);
}
'@
    $inputHandle = [Z1LocalConsole]::GetStdHandle(-10)
    [uint32]$inputMode = 0
    if ([Z1LocalConsole]::GetConsoleMode($inputHandle, [ref]$inputMode)) {
        # ENABLE_EXTENDED_FLAGS=0x80; clear ENABLE_QUICK_EDIT_MODE=0x40.
        $newMode = ($inputMode -bor 0x80) -band 0xffffffbfL
        if (-not [Z1LocalConsole]::SetConsoleMode($inputHandle, [uint32]$newMode)) {
            Write-Warning 'Could not disable QuickEdit. If the title says Select, press Esc.'
        }
    }
} catch {
    Write-Warning 'Could not configure console input. If the title says Select, press Esc.'
}

& node (Join-Path $PSScriptRoot 'run-local.cjs') @args
exit $LASTEXITCODE
