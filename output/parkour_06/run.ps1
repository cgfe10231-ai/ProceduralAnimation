
$env:PYTHONDONTWRITEBYTECODE='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:PYTHONUNBUFFERED='1'
$exe='C:\Program Files\Blender Foundation\Blender 5.1\blender.exe'
$d='output/parkour_06'
$arguments="--background --factory-startup --disable-autoexec --python-exit-code 1 --python $d/generate.py"

if(Test-Path "$d/run.log"){throw 'Run already archived'}
git rev-parse HEAD |Set-Content "$d/run_info.txt"
"$exe $arguments" |Add-Content "$d/run_info.txt"
$timer=[Diagnostics.Stopwatch]::StartNew()
$process=Start-Process -FilePath $exe -ArgumentList $arguments -WindowStyle Hidden -RedirectStandardOutput "$d/run.log" -RedirectStandardError "$d/stderr.log" -PassThru
if(!$process.WaitForExit(895000)){ $process.Kill(); 'deadline'|Add-Content "$d/run_info.txt" }
$process.WaitForExit()
"exit=$($process.ExitCode) elapsed=$($timer.Elapsed)" |Add-Content "$d/run_info.txt"
if((Get-Item "$d/stderr.log").Length){Get-Content "$d/stderr.log" |Add-Content "$d/run.log"}; Get-Content "$d/run.log" -Tail 6; Get-Content "$d/stderr.log" -Tail 13
exit $process.ExitCode


