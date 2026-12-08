$patterns = "daily","spikes","growth"
$ready = '{"text":"I love this product"}'

foreach ($run in 1,2) {
  foreach ($pat in $patterns) {
    $name = "reactive_${pat}_run${run}"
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

    $sc = Start-Process py -ArgumentList "-3.15 -u controller\reactive.py --out results\${name}_metrics.csv --duration 610" -PassThru -NoNewWindow -RedirectStandardOutput "results\${name}_scaler.log"
    locust -f load-test\locustfile.py --headless --host http://localhost:8080 --csv "results\$name" *> "results\${name}_locust.log"
    Wait-Process -Id $sc.Id

    Get-Content "results\${name}_scaler.log" -Tail 3
    Get-Content "results\${name}_locust.log" -Tail 12
    Import-Csv "results\${name}_metrics.csv" | Where-Object { $_.action -in "up","down" } | Format-Table t_s,rps,p95_ms,replicas_running,target,action
    docker compose down | Out-Null
    Start-Sleep -Seconds 15
  }
}

Remove-Item Env:PATTERN, Env:DURATION, Env:PEAK, Env:BASE, Env:SEED
"done $(Get-Date -Format HH:mm:ss)"