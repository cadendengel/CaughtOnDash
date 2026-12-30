# Fetch the detection weights, and the optional sound model (Windows).
#
# PowerShell twin of fetch-weights.sh -- the Windows worker host has no bash.
# Keep the URLs and SHA256s in step with that script if either changes.
#
# See fetch-weights.sh for why this exists: detect-2.0.pt is a custom BDD100K
# checkpoint and ultralytics will not download it on demand. The sound model is
# optional, so its failed download is a warning and not an error.
$ErrorActionPreference = 'Stop'
# Invoke-WebRequest's progress bar makes the download dramatically slower.
$ProgressPreference = 'SilentlyContinue'

$DestDir = Split-Path -Parent $MyInvocation.MyCommand.Path

function Install-Weights([string]$Name, [string]$Url, [string]$Sha256) {
    $Dest = Join-Path $DestDir $Name
    if ((Test-Path $Dest) -and (Get-FileHash $Dest -Algorithm SHA256).Hash -eq $Sha256) {
        Write-Host "$Name already present and verified."
        return
    }

    Write-Host "Downloading $Name (~20 MB)..."
    $Tmp = "$Dest.partial"
    try {
        Invoke-WebRequest -Uri $Url -OutFile $Tmp -UseBasicParsing
        $actual = (Get-FileHash $Tmp -Algorithm SHA256).Hash
        if ($actual -ne $Sha256) {
            throw "Checksum mismatch -- refusing to install $Name. Expected $Sha256, actual $actual."
        }
        Move-Item -Force $Tmp $Dest
        Write-Host "Installed $Dest"
    }
    finally {
        if (Test-Path $Tmp) { Remove-Item -Force $Tmp }
    }
}

# [Console]::Error rather than Write-Error: $ErrorActionPreference is 'Stop', so
# Write-Error would raise again and bury the message behind a stack trace.
try {
    Install-Weights 'detect-2.0.pt' `
        'https://huggingface.co/shravanda/yolo26-bdd100k/resolve/main/yolo26-bdd100k.pt' `
        'CB4868FA302584FEDD95B0F08EF5555AE8F16999F6DCD38C18172F68846FD07E'
}
catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}

try {
    Install-Weights 'sounds-mn10-as.pt' `
        'https://github.com/fschmid56/EfficientAT/releases/download/v0.0.1/mn10_as_mAP_471.pt' `
        '0BD7DC2443AF498C289A2E739F02EBB515D6AA3FD3AB9DB539C86123AE368A4E'
}
catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    [Console]::Error.WriteLine('The sound model was not installed: sounds will not be named. Run this again to retry.')
}
exit 0
