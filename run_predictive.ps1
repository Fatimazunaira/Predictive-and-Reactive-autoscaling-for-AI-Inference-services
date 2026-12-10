$patterns = "bursts"
$runs = 1,2                   # trial: $runs = 0 ; $patterns = "daily"
$profile = "results\history\profile.csv"
$ready = '{"text":"I love this product"}'

foreach ($run in $runs) {
  foreach ($pat in $patterns) {
    $name = "predictive_${pat}_run${run}"
    $prof = if ($pat -eq "bursts") { "results\history_bursts\profile.csv" } else { $profile }
    if (Test-Path "results\${name}_stats.csv") { "skip $name (exists)"; continue }
    "=== $name  $(Get-Date -Format HH:mm:ss) ==="

    docker compose down | Out-Null
    docker compose up -d --scale model=1 | Out-Null
    while ($true) {
      try { Invoke-RestMethod -Method Post -Uri http://localhost:8080/predict -ContentType "application/json" -Body $ready | Out-Null; break }
      catch { Start-Sleep -Seconds 3 }
    }
    Start-Sleep -Seconds 60

    $env:PATTERN=$pat; $env:DURATION="600"; $env:PEAK="25"; $env:BASE="4"; $env:SEED="42"

    $start = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() + 10
    $sc = Start-Process py -ArgumentList "-3.15 -u controller\predictive.py --profile $prof --start $start --out results\${name}_metrics.csv --duration 620" -PassThru -NoNewWindow -RedirectStandardOutput "results\${name}_scaler.log"
    while ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -lt $start) { Start-Sleep -Milliseconds 50 }
    locust -f load-test\locustfile.py --headless --host http://localhost:8080 --csv "results\$name" *> "results\${name}_locust.log"
    Wait-Process -Id $sc.Id

    Get-Content "results\${name}_scaler.log" -Tail 3
    Get-Content "results\${name}_locust.log" -Tail 12
    Import-Csv "results\${name}_metrics.csv" | Where-Object { $_.action -in "up","down" } | Format-Table t_s,rps,forecast,trusted,p95_ms,replicas_running,target,action
    docker compose down | Out-Null
    Start-Sleep -Seconds 15
  }
}

Remove-Item Env:PATTERN, Env:DURATION, Env:PEAK, Env:BASE, Env:SEED
"done $(Get-Date -Format HH:mm:ss)"
