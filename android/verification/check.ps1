$ErrorActionPreference = 'Stop'
$androidRoot = Split-Path $PSScriptRoot -Parent
$classes = Join-Path $androidRoot 'app/build/url-policy-check'
New-Item -ItemType Directory -Force -Path $classes | Out-Null
$javaBin = if ($env:JAVA_HOME) { Join-Path $env:JAVA_HOME 'bin' } else { '' }
$javac = if ($javaBin) { Join-Path $javaBin 'javac.exe' } else { 'javac' }
$java = if ($javaBin) { Join-Path $javaBin 'java.exe' } else { 'java' }
& $javac -encoding UTF-8 -d $classes (Join-Path $androidRoot 'app/src/main/java/io/codexcockpit/app/ServerAddress.java') (Join-Path $androidRoot 'app/src/main/java/io/codexcockpit/app/ConnectionProof.java') (Join-Path $PSScriptRoot 'ServerAddressCheck.java')
if ($LASTEXITCODE -ne 0) { throw 'URL policy compilation failed' }
& $java -cp $classes ServerAddressCheck
if ($LASTEXITCODE -ne 0) { throw 'URL policy checks failed' }
