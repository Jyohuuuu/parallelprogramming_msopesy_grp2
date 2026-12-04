# Copies the updated MP2 files to the three VMs (old versions are kept in ~/msopesy/backup).
# Run from the repository root (the folder with distributed_ocr\ and presentation\),
# on a PC that can reach 10.20.201.x. It asks for each VM's root password.
#
#     powershell -ExecutionPolicy Bypass -File presentation\copy_to_vms.ps1

$ErrorActionPreference = "Stop"
$master = "root@10.20.201.40"
$workers = @("root@10.20.201.39", "root@10.20.201.41")

function Invoke-Checked($exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$exe $($arguments -join ' ') failed" }
}

# One SSH call per VM: back up the old files, then copy the new ones.
Invoke-Checked ssh @($master, "cd ~/msopesy && mkdir -p backup && cp -f master.py run_benchmark.py backup/ 2>/dev/null; true")
Invoke-Checked scp @(
    "distributed_ocr/master_node/master.py",
    "distributed_ocr/master_node/run_benchmark.py",
    "distributed_ocr/master_node/run_fault_test.py",
    "presentation/vm_session.sh",
    "${master}:~/msopesy/")
# vm_session.sh must have Linux line endings.
Invoke-Checked ssh @($master, "sed -i 's/\r$//' ~/msopesy/vm_session.sh && ls -l ~/msopesy/*.py ~/msopesy/vm_session.sh")

foreach ($w in $workers) {
    Invoke-Checked ssh @($w, "cd ~/msopesy && mkdir -p backup && cp -f worker.py backup/ 2>/dev/null; true")
    Invoke-Checked scp @("distributed_ocr/worker_node/worker.py", "${w}:~/msopesy/")
}

Write-Host ""
Write-Host "Copied. Next, on the master:  ssh $master"
Write-Host "  cd ~/msopesy"
Write-Host "  ssh-keygen -t ed25519        # only if ~/.ssh/id_ed25519 does not exist; press Enter at every prompt"
Write-Host "  ssh-copy-id root@10.20.201.39"
Write-Host "  ssh-copy-id root@10.20.201.41"
Write-Host "  bash vm_session.sh           # about 10 minutes; screenshot step 2"
Write-Host "Then, back on this PC:  scp ${master}:~/msopesy/results_*.tar.gz ."
