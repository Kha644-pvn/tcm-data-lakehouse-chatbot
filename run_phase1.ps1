param(
    [ValidateSet("cluster", "delta")]
    [string]$Test = "cluster"
)

$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    $base = @(
        'compose', '-f', 'compose.spark.yml', 'exec', '-T', 'spark-master',
        '/opt/spark/bin/spark-submit',
        '--master', 'spark://spark-master:7077',
        '--deploy-mode', 'client',
        '--conf', 'spark.driver.host=spark-master',
        '--conf', 'spark.driver.bindAddress=0.0.0.0',
        '--conf', 'spark.cores.max=2',
        '--conf', 'spark.executor.cores=1',
        '--conf', 'spark.executor.memory=1g',
        '--conf', 'spark.sql.shuffle.partitions=4'
    )
    if ($Test -eq 'cluster') {
        $extra = @('/opt/spark/jobs/smoke_cluster.py')
    }
    else {
        $extra = @(
            '--packages', 'io.delta:delta-spark_2.12:3.3.2,org.apache.hadoop:hadoop-aws:3.3.4',
            '/opt/spark/jobs/read_bronze_delta.py'
        )
    }
    Write-Host "RUNNING Spark test: $Test"
    & docker @base @extra
    if ($LASTEXITCODE -ne 0) {
        throw "Spark $Test test FAILED (exit $LASTEXITCODE); preserve error log."
    }
    Write-Host "SPARK $($Test.ToUpperInvariant()) TEST: PASS"
}
finally {
    Pop-Location
}
