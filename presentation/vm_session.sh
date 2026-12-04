#!/usr/bin/env bash
# Produces every MP2 result in one go. Run it on the MASTER VM:
#
#     cd ~/msopesy && bash vm_session.sh
#
# Before running:
#   * the updated master.py, run_benchmark.py, run_fault_test.py are in ~/msopesy
#     on the master, and the updated worker.py is in ~/msopesy on both workers;
#   * the master can SSH to both workers without a password
#     (ssh-keygen -t ed25519; ssh-copy-id root@10.20.201.39; ssh-copy-id root@10.20.201.41).
#
# Takes about 10 minutes. Everything ends up in results_<date>/ and results_<date>.tar.gz.
# Screenshot the terminal during step 2 (the fault-tolerance run) for slide 11.

set -euo pipefail
cd ~/msopesy
source venv/bin/activate

WORKERS="10.20.201.39 10.20.201.41"
OUT="results_$(date +%Y%m%d_%H%M)"
mkdir -p "$OUT"

echo "===== 1. Checks"
for f in master.py run_benchmark.py run_fault_test.py evaluate.py labels.txt master_config.txt; do
    [ -f "$f" ] || { echo "Missing $f on the master"; exit 1; }
done
grep -q "Images per worker node" master.py || { echo "master.py is the OLD version: copy the new one"; exit 1; }
for ip in $WORKERS; do
    ssh -o BatchMode=yes -o ConnectTimeout=10 "root@$ip" \
        "echo \"$ip \$(uname -n): \$(nproc) CPUs, \$(free -m | awk '/Mem:/{print \$2}') MB RAM\";
         grep -q -- '--delay' ~/msopesy/worker.py || { echo 'worker.py on $ip is the OLD version: copy the new one'; exit 1; }
         grep n_workers ~/msopesy/worker_config.txt" || { echo "SSH to $ip failed (run ssh-copy-id root@$ip)"; exit 1; }
done | tee "$OUT/vm_info.txt"
echo "master $(uname -n): $(nproc) CPUs, python $(python3 --version)" | tee -a "$OUT/vm_info.txt"

echo
echo "===== 2. Fault-tolerance run: kill worker node 2 mid-run (SCREENSHOT THIS)"
python3 run_fault_test.py --mode kill
cp fault_test_log.txt "$OUT/fault_test_kill_log.txt"
cp fault_test_results.csv "$OUT/fault_test_kill_results.csv"

echo
echo "===== 3. Fault-tolerance run: freeze worker node 2 (detected by the 10 s timeout)"
python3 run_fault_test.py --mode freeze
cp fault_test_log.txt "$OUT/fault_test_freeze_log.txt"
cp fault_test_results.csv "$OUT/fault_test_freeze_results.csv"

echo
echo "===== 4. Benchmark: 1 and 2 worker nodes x 1, 2, 4 processes per node, 5 runs each"
python3 -u run_benchmark.py --procs 1 2 4 | tee "$OUT/benchmark_output.txt"
cp benchmark_results.csv benchmark_runs.csv "$OUT/"

echo
echo "===== 5. Final run with the configured setting -> ocr_results.csv (the deliverable)"
python3 - <<'PY' | tee "$OUT/final_run_log.txt"
import run_benchmark as rb
procs = rb.get_remote_procs(rb.WORKER_IPS[0])
seconds, per_node, output = rb.run_once(len(rb.WORKER_IPS), procs)
print(output)
rb.read_results(rb.count_images())  # every image exactly once, IDs 1..N
print(f"Final run: {len(rb.WORKER_IPS)} worker nodes x {procs} processes, "
      f"{seconds:.3f} s, images per node: {per_node}")
PY
cp ocr_results.csv "$OUT/"

echo
echo "===== 6. Accuracy"
python3 evaluate.py --results ocr_results.csv --labels labels.txt | tee "$OUT/evaluate_output.txt"

tar czf "$OUT.tar.gz" "$OUT"
echo
echo "Done. Send $HOME/msopesy/$OUT.tar.gz (and the screenshot from step 2)."
