$ErrorActionPreference = 'Stop'
$blender = 'C:\Program Files\Blender Foundation\Blender 5.1\blender.exe'
Set-Location $PSScriptRoot
$base = $PSScriptRoot
$jobs = foreach ($case in 'HeavyHammer') {
    foreach ($group in 'A','B','C') { "$case/$group" }
}
$jobs | ForEach-Object -Parallel {
        $ErrorActionPreference = 'Stop'
        Set-Location $using:base
        $blender = $using:blender
        $case,$group = $_.Split('/')
        $env:OPENBLAS_NUM_THREADS = '1'
        $dir = "$case/$group"
        New-Item -ItemType Directory $dir
        foreach ($step in 'generate','bake') {
            $params = @('-b','-t','4','--factory-startup','--disable-autoexec')
            if ($step -eq 'bake') { $params += "$dir/Source.blend" }
            $script = if ($step -eq 'bake') { '../wbcp_02/bake.py' } else { 'generate.py' }
            $params += @('--python-exit-code','1','--python',$script,'--',$case,$group)
            "$(Get-Date -Format o) $blender $params" | Add-Content "$dir/run.log"
            $proc = Start-Process $blender -ArgumentList $params -PassThru -WindowStyle Hidden -RedirectStandardOutput "$dir/$step.stdout" -RedirectStandardError "$dir/$step.stderr"
            if (!$proc.WaitForExit(890000)) { $proc.Kill(); $proc.WaitForExit() }
            $proc.WaitForExit()
            Get-Content "$dir/$step.stdout","$dir/$step.stderr" | Add-Content "$dir/run.log"
            "EXIT $($proc.ExitCode) $(Get-Date -Format o)" | Add-Content "$dir/run.log"
            if ($proc.ExitCode -ne 0) { break }
        }
} -ThrottleLimit 3
foreach ($case in 'HeavyHammer') {
    if ((Test-Path "$case/A/Baked.blend") -and (Test-Path "$case/B/Baked.blend") -and (Test-Path "$case/C/Baked.blend")) {
        $proc = Start-Process $blender -ArgumentList "-b --factory-startup --disable-autoexec $case/A/Baked.blend --python-exit-code 1 --python compare.py" -PassThru -WindowStyle Hidden -RedirectStandardOutput "$case/compare.stdout" -RedirectStandardError "$case/compare.stderr"
        if (!$proc.WaitForExit(890000)) { $proc.Kill(); $proc.WaitForExit() }
        $proc.WaitForExit()
        if ($proc.ExitCode -eq 0) { Start-Process $blender -ArgumentList "--disable-autoexec $case/Comparison.blend" }
    }
}




