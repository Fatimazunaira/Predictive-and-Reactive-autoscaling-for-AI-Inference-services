$patterns = "daily","spikes","growth"
$ready = '{"text":"I love this product"}'

foreach ($run in 1,2) {
  foreach ($pat in $patterns) {
    $name = "fixed_${pat}_run${run}"
    if (Test-Path "results\${name}_stats.csv") { "skip $name (exists)"; continue }
    "=== $name  $(Get-Date -Format HH:mm:ss) ==="

    docker compose down | Out-Null
    docker compose up -d --scale model=5 | Out-Null
    while ($true) {
      try { Invoke-RestMethod -Method Post -Uri http://localhost:8080/predict -ContentType "application/json" -Body $ready | Out-Null; break }
      catch { Start-Sleep -Seconds 3 }
    }
    Start-Sleep -Seconds 60

    $env:PATTERN=$pat; $env:DURATION="600"; $env:PEAK="25"; $env:BASE="4"; $env:SEED="42"

    $col = Start-Process py -ArgumentList "-3.15 controller\metrics.py --out results\${name}_metrics.csv --duration 610" -PassThru -NoNewWindow
    locust -f load-test\locustfile.py --headless --host http://localhost:8080 --csv "results\$name" *> "results\${name}_locust.log"
    Wait-Process -Id $col.Id

    Get-Content "results\${name}_locust.log" -Tail 12
    docker compose down | Out-Null
    Start-Sleep -Seconds 15
  }
}

Remove-Item Env:PATTERN, Env:DURATION, Env:PEAK, Env:BASE, Env:SEED
"done $(Get-Date -Format HH:mm:ss)"