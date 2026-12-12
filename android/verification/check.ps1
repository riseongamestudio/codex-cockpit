param([string]$JsonJar = '')
$ErrorActionPreference = 'Stop'
$androidRoot = Split-Path $PSScriptRoot -Parent
$classes = Join-Path $androidRoot 'app/build/url-policy-check'
New-Item -ItemType Directory -Force -Path $classes | Out-Null
$javaBin = if ($env:JAVA_HOME) { Join-Path $env:JAVA_HOME 'bin' } else { '' }
$javac = if ($javaBin) { Join-Path $javaBin 'javac.exe' } else { 'javac' }
$java = if ($javaBin) { Join-Path $javaBin 'java.exe' } else { 'java' }
& $javac -encoding UTF-8 -d $classes (Join-Path $androidRoot 'app/src/main/java/com/riseon/cockdex/ServerAddress.java') (Join-Path $androidRoot 'app/src/main/java/com/riseon/cockdex/ConnectionProof.java') (Join-Path $PSScriptRoot 'ServerAddressCheck.java')
if ($LASTEXITCODE -ne 0) { throw 'URL policy compilation failed' }
& $java -cp $classes ServerAddressCheck
if ($LASTEXITCODE -ne 0) { throw 'URL policy checks failed' }
& $javac -encoding UTF-8 -d $classes (Join-Path $androidRoot 'app/src/main/java/com/riseon/cockdex/ExternalUrl.java') (Join-Path $PSScriptRoot 'ExternalUrlCheck.java')
if ($LASTEXITCODE -ne 0) { throw 'External URL policy compilation failed' }
& $java -cp $classes com.riseon.cockdex.ExternalUrlCheck
if ($LASTEXITCODE -ne 0) { throw 'External URL policy checks failed' }
& $javac -encoding UTF-8 -cp $classes -d $classes (Join-Path $androidRoot 'app/src/main/java/com/riseon/cockdex/ConnectionRoutes.java') (Join-Path $PSScriptRoot 'ConnectionRoutesCheck.java')
if ($LASTEXITCODE -ne 0) { throw 'Connection route compilation failed' }
& $java -cp $classes com.riseon.cockdex.ConnectionRoutesCheck
if ($LASTEXITCODE -ne 0) { throw 'Connection route checks failed' }
& $javac -encoding UTF-8 -d $classes (Join-Path $androidRoot 'app/src/main/java/com/riseon/cockdex/NotificationPreview.java') (Join-Path $PSScriptRoot 'NotificationPreviewCheck.java')
if ($LASTEXITCODE -ne 0) { throw 'Notification preview compilation failed' }
& $java -cp $classes com.riseon.cockdex.NotificationPreviewCheck
if ($LASTEXITCODE -ne 0) { throw 'Notification preview checks failed' }
& $javac -encoding UTF-8 -d $classes (Join-Path $androidRoot 'app/src/main/java/com/riseon/cockdex/NotificationLifecycle.java') (Join-Path $PSScriptRoot 'NotificationLifecycleCheck.java')
if ($LASTEXITCODE -ne 0) { throw 'Notification lifecycle compilation failed' }
& $java -cp $classes com.riseon.cockdex.NotificationLifecycleCheck
if ($LASTEXITCODE -ne 0) { throw 'Notification lifecycle checks failed' }
if (-not $JsonJar) {
    $cachedJson = Join-Path $env:USERPROFILE '.gradle/caches/modules-2/files-2.1/org.json/json'
    if (Test-Path -LiteralPath $cachedJson) {
        $JsonJar = Get-ChildItem -LiteralPath $cachedJson -Filter 'json-*.jar' -Recurse | Select-Object -First 1 -ExpandProperty FullName
    }
}
if (-not $JsonJar -or -not (Test-Path -LiteralPath $JsonJar)) { throw 'Pass -JsonJar with an org.json runtime JAR to check notification actions' }
& $javac -encoding UTF-8 -cp "$classes;$JsonJar" -d $classes (Join-Path $androidRoot 'app/src/main/java/com/riseon/cockdex/NotificationPreview.java') (Join-Path $androidRoot 'app/src/main/java/com/riseon/cockdex/NotificationActions.java') (Join-Path $PSScriptRoot 'NotificationActionsCheck.java')
if ($LASTEXITCODE -ne 0) { throw 'Notification action compilation failed' }
& $java -cp "$classes;$JsonJar" com.riseon.cockdex.NotificationActionsCheck
if ($LASTEXITCODE -ne 0) { throw 'Notification action checks failed' }
