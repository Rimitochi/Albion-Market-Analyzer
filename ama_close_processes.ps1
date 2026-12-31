param (
    [Parameter(Mandatory=$true)][string]$Target
)
$ErrorActionPreference = 'Stop'
$expected = [System.IO.Path]::GetFullPath($Target)
if ([System.IO.Path]::GetFileName($expected) -ine 'AlbionMarketAnalyzer.exe') { exit 3 }

# An open Windows process handle identifies the same process even if its PID
# later becomes available again. Query the full image path before terminating.
# QueryFullProcessImageName also works when caller and target differ in bitness.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class AmaProcessHandle {
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)]
    public static extern bool QueryFullProcessImageNameW(IntPtr h, uint flags, StringBuilder name, ref uint size);
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern bool TerminateProcess(IntPtr h, uint code);
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern uint WaitForSingleObject(IntPtr h, uint ms);
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern bool CloseHandle(IntPtr h);
}
'@

function Get-VerifiedProcesses([bool]$allowTerminate) {
    $access = [uint32]0x101000 # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    if ($allowTerminate) { $access = $access -bor 1 }
    foreach ($p in @(Get-Process -Name 'AlbionMarketAnalyzer' -ErrorAction SilentlyContinue)) {
        $h = [AmaProcessHandle]::OpenProcess($access,$false,$p.Id)
        if ($h -eq [IntPtr]::Zero) { $p.Dispose(); continue }
        $keep = $false
        try {
            [uint32]$length = 32768
            $path = New-Object System.Text.StringBuilder ([int]$length)
            if ([AmaProcessHandle]::QueryFullProcessImageNameW($h,0,$path,[ref]$length) -and
                [string]::Equals($path.ToString(),$expected,[StringComparison]::OrdinalIgnoreCase) -and
                [AmaProcessHandle]::WaitForSingleObject($h,0) -eq 258) {
                $keep = $true
                [pscustomobject]@{ Process=$p; Handle=$h }
            }
        }
        finally {
            if (!$keep) { [void][AmaProcessHandle]::CloseHandle($h); $p.Dispose() }
        }
    }
}

function Release-Verified($entry) {
    [void][AmaProcessHandle]::CloseHandle($entry.Handle)
    $entry.Process.Dispose()
}

# Ask the app to close normally. This allows the fame session, local prices
# and other durable data to be saved. Give both PyInstaller processes time.
$deadline = [DateTime]::UtcNow.AddSeconds(15)
$asked = @{}
do {
    $matched = @(Get-VerifiedProcesses $false)
    if (!$matched.Count) { break }
    foreach ($entry in $matched) {
        try {
            if (!$entry.Process.HasExited -and !$asked.ContainsKey($entry.Process.Id)) {
                $asked[$entry.Process.Id] = $true
                [void]$entry.Process.CloseMainWindow()
            }
        } catch { } finally { Release-Verified $entry }
    }
    Start-Sleep -Milliseconds 500
} while ([DateTime]::UtcNow -lt $deadline)

# Only verified images at the exact installation path may be forced closed.
# Never use taskkill /IM, /T or terminate Python, the game, or unrelated apps.
$deadline = [DateTime]::UtcNow.AddSeconds(12)
$quiet = 0
do {
    $matched = @(Get-VerifiedProcesses $true)
    if (!$matched.Count) {
        # Query-only handles also detect matching processes that we lack
        # termination rights for. Those must not be treated as gone.
        $remaining = @(Get-VerifiedProcesses $false)
        foreach ($entry in $remaining) { Release-Verified $entry }
        if (!$remaining.Count) { $quiet++ } else { $quiet = 0 }
        if ($quiet -ge 3) { exit 0 }
    }
    else {
        $quiet = 0
        foreach ($entry in $matched) {
            try {
                if ([AmaProcessHandle]::WaitForSingleObject($entry.Handle,0) -eq 258) {
                    [void][AmaProcessHandle]::TerminateProcess($entry.Handle,0)
                }
            } finally { Release-Verified $entry }
        }
    }
    Start-Sleep -Milliseconds 400
} while ([DateTime]::UtcNow -lt $deadline)
exit 2
