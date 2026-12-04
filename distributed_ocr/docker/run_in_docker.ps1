# Builds the three containers, lets the master SSH into both workers, runs
# vm_session.sh on the master (fault tests, benchmark, final run, accuracy) and
# copies the results archive out to .\results\ on this PC.
# Run from the repository root:
#
#     powershell -ExecutionPolicy Bypass -File distributed_ocr\docker\run_in_docker.ps1

$ErrorActionPreference = "Stop"
$compose = "distributed_ocr/docker/docker-compose.yml"
$workers = @("hera", "athena")

function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe $($Arguments -join ' ') failed ($LASTEXITCODE)" }
}

Invoke-Checked docker @("compose", "-f", $compose, "up", "-d", "--build")

# Passwordless SSH from the master to each worker (what ssh-copy-id does on the VMs).
Invoke-Checked docker @("exec", "ocr-master", "sh", "-c",
    "test -f /root/.ssh/id_ed25519 || ssh-keygen -q -t ed25519 -N '' -f /root/.ssh/id_ed25519")
$pub = (& docker exec ocr-master cat /root/.ssh/id_ed25519.pub).Trim()
foreach ($w in $workers) {
    Invoke-Checked docker @("exec", "ocr-$w", "sh", "-c",
        "grep -qxF '$pub' /root/.ssh/authorized_keys 2>/dev/null || echo '$pub' >> /root/.ssh/authorized_keys; chmod 600 /root/.ssh/authorized_keys")
}
Invoke-Checked docker @("exec", "ocr-master", "sh", "-c",
    "ssh-keyscan -q -t ed25519 10.20.201.39 10.20.201.41 > /root/.ssh/known_hosts")

Invoke-Checked docker @("cp", "presentation/vm_session.sh", "ocr-master:/root/msopesy/vm_session.sh")
Invoke-Checked docker @("exec", "ocr-master", "sed", "-i", 's/\r$//', "/root/msopesy/vm_session.sh")
Invoke-Checked docker @("exec", "ocr-master", "bash", "/root/msopesy/vm_session.sh")

$archive = (& docker exec ocr-master sh -c "ls -t /root/msopesy/results_*.tar.gz | head -1").Trim()
New-Item -ItemType Directory -Force results | Out-Null
Invoke-Checked docker @("cp", "ocr-master:$archive", "results/")
Write-Host "Copied $archive to .\results\"
