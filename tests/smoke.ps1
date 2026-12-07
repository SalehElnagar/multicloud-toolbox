param(
    [Parameter(Mandatory = $true)]
    [string]$Image
)

$ErrorActionPreference = 'Stop'
$scratch = Join-Path ([IO.Path]::GetTempPath()) ('multicloud toolbox smoke ' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $scratch

try {
    docker run --rm --pull=never --network=none $Image terraform version
    if ($LASTEXITCODE -ne 0) { throw 'Direct Terraform invocation failed.' }

    $mount = "type=bind,source=$scratch,target=/workspace"
    $fromHost = Join-Path $scratch 'from-host.txt'
    $fromContainer = Join-Path $scratch 'from-container.txt'
    [IO.File]::WriteAllText($fromHost, 'checking a writable mount')

    docker run --rm --pull=never --network=none --mount $mount $Image sh -ec `
        'test $(id -u) -ne 0 && cat /workspace/from-host.txt > /workspace/from-container.txt'
    if ($LASTEXITCODE -ne 0) { throw 'The non-root container could not read and write the bind mount.' }
    if ([IO.File]::ReadAllText($fromContainer) -cne [IO.File]::ReadAllText($fromHost)) {
        throw 'The mounted output differs from the host input.'
    }

    Write-Output 'PowerShell invocation and bind mount passed'
} finally {
    Remove-Item -LiteralPath $scratch -Recurse -Force
}
