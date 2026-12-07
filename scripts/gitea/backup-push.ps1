# The nightly backup's failure push to Dilshan (#1486), dot-sourced by backup.ps1 from the same folder (#1776: moved
# out to keep it under 200 lines), and by gitea-watchdog.ps1 (#1692). SYSTEM has no per-user Python, so plain
# PowerShell; the topic is read, never printed. Like scripts/office-pc/office_push.py (#2306): tapping the push opens
# the office thread (ARVEX_OFFICE_THREAD_URL in the same .env), and a push that went out is logged in ntfy-sent.log.
function Send-Push($Title, $Msg) {
  $envFile = "C:\Users\dilsh\ARVEX\.env"
  $hit = Select-String -Path $envFile -Pattern '^ARVEX_NTFY_TOPIC=([A-Za-z0-9_-]{6,})\s*$' -ErrorAction SilentlyContinue |
         Select-Object -First 1
  $topic = if ($hit) { $hit.Matches[0].Groups[1].Value } else { "" }
  if ($topic) {
    $headers = @{ Title = $Title; Priority = "high" }
    $link = Select-String -Path $envFile -Pattern '^ARVEX_OFFICE_THREAD_URL=(https://[!-~]+?)\s*$' `
              -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($link) { $headers.Click = $link.Matches[0].Groups[1].Value }  # blank or not https: no Click, still sent
    # Windows PowerShell 5.1 as SYSTEM may not offer TLS 1.2 on its own; the timeout keeps a hung send from
    # holding the task open.
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Invoke-RestMethod -Method Post -Uri "https://ntfy.sh/$topic" -Body $Msg -TimeoutSec 20 -Headers $headers | Out-Null
    try {  # time, sender, title, message: never the topic or the link. A lost line never stops the push.
      $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') backup | $Title | $(($Msg -split "`r?`n") -join ' / ')"
      Add-Content -Path "C:\gitea\log\ntfy-sent.log" -Value $line.Replace($topic, "***") -Encoding UTF8 -ErrorAction Stop
    } catch {
      Write-Host "Couldn't write the push to ntfy-sent.log"
    }
  } else {
    Write-Host "PROBLEM: no push, ARVEX_NTFY_TOPIC not found in $envFile"
  }
}

function Send-FailurePush($Problems) {
  Send-Push "ARVEX backup failed" "Last night's backup failed: $($Problems -join '; ')"
}
