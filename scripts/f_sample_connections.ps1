# Phase F: sample a process's TCP connections every 200 ms and log any remote address.
# Observes what the in-process guard cannot block (libpq opens sockets in C).
#   powershell -File scripts/f_sample_connections.ps1 -ProcessId 1234 -Out var/f_run/connections.jsonl -Seconds 600
param([int]$ProcessId, [string]$Out, [int]$Seconds = 600)
$deadline = (Get-Date).AddSeconds($Seconds)
$samples = 0
Set-Content -Path $Out -Value "" -Encoding utf8
while ((Get-Date) -lt $deadline -and (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) {
    $samples++
    Get-NetTCPConnection -OwningProcess $ProcessId -ErrorAction SilentlyContinue |
        Where-Object { $_.RemoteAddress -notin @('0.0.0.0', '::') } |
        ForEach-Object {
            [pscustomobject]@{ at = (Get-Date).ToString('o'); local = "$($_.LocalAddress):$($_.LocalPort)"; remote = "$($_.RemoteAddress):$($_.RemotePort)"; state = "$($_.State)" } |
                ConvertTo-Json -Compress | Add-Content -Path $Out -Encoding utf8
        }
    Start-Sleep -Milliseconds 200
}
Add-Content -Path $Out -Value (@{ samples = $samples; ended = (Get-Date).ToString('o') } | ConvertTo-Json -Compress) -Encoding utf8
