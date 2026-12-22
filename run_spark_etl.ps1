param(
    [ValidateSet('check', 'bronze-check', 'commit')]
    [string]$Mode = 'check'
)

$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $cleaningArgs = @()
    if ($Mode -ne 'bronze-check') {
        $source = (Resolve-Path 'pipeline/silver/cleaning.py').Path
        $dest = Join-Path (Join-Path $PSScriptRoot 'spark\jobs') 'cleaning.py'
        if (-not (Test-Path $dest)) {
            Copy-Item -LiteralPath $source -Destination $dest
            Write-Host 'Copied existing project cleaning.py to spark/jobs/cleaning.py for Spark workers.'
        }
        elseif ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ne
                (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash) {
            throw 'spark/jobs/cleaning.py differs from project cleaning.py. Do not silently overwrite. Reconcile versions first.'
        }
        $cleaningArgs = @('--py-files', '/opt/spark/jobs/cleaning.py')
    }

    $argsToDocker = @(
        'compose', '-f', 'compose.spark.yml', 'exec', '-T', 'spark-master',
        '/opt/spark/bin/spark-submit',
        '--master', 'spark://spark-master:7077',
        '--deploy-mode', 'client',
        '--conf', 'spark.driver.host=spark-master',
        '--conf', 'spark.driver.bindAddress=0.0.0.0',
        '--conf', 'spark.cores.max=2',
        '--conf', 'spark.executor.cores=1',
        '--conf', 'spark.executor.memory=1g',
        '--conf', 'spark.sql.shuffle.partitions=4',
        '--packages', 'io.delta:delta-spark_2.12:3.3.2,org.apache.hadoop:hadoop-aws:3.3.4'
    ) + $cleaningArgs + @(
        '/opt/spark/jobs/etl_silver_gold_spark.py',
        '--mode', $Mode
    )
    Write-Host "RUN Spark ETL mode: $Mode"
    & docker @argsToDocker
    if ($LASTEXITCODE -ne 0) {
        throw "Spark ETL mode=$Mode FAILED, exit code $LASTEXITCODE. Preserve logs; no overwrite was requested."
    }
    Write-Host "SPARK ETL $($Mode.ToUpperInvariant()): PASS"
}
finally { Pop-Location }
