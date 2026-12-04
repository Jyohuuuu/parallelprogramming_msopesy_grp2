"""
Benchmark the distributed pipeline with different numbers of worker nodes.

Run it on the MASTER VM, from the folder with master.py, with the venv active:

    python3 run_benchmark.py                   # 1 and 2 nodes, 5 timed runs each
    python3 run_benchmark.py --procs 1 2 4     # also vary processes per node

The master VM must reach every worker VM over SSH without a password
(ssh-copy-id root@<worker>). For every run this script starts master.py,
then worker.py on the first n worker VMs, and reads the time the master
prints: from START (all workers connected, OCR engines already loaded) until
the last result arrived. Every worker node gets the same n_workers value in
its worker_config.txt; the original value is restored at the end.

Runs are interleaved (1 node, 2 nodes, 1 node, ...) after one discarded
warm-up run, so slow drift on the VMs affects every configuration equally.
Every run's ocr_results.csv must contain every image exactly once and the same
text as the warm-up run, otherwise the benchmark stops.

    S = T1 / Tn      E = S / n      (n = number of worker nodes, T1 and Tn
                                     measured with the same processes per node)

Writes benchmark_results.csv (one row per configuration) and
benchmark_runs.csv (every timed run). An existing ocr_results.csv is kept.
"""

import argparse
import csv
import os
import re
import shutil
import statistics
import subprocess
import sys
import time

WORKER_IPS = ["10.20.201.39", "10.20.201.41"]  # hera, athena
REMOTE_USER = "root"
REMOTE_DIR = "~/msopesy"  # folder on each worker VM holding worker.py and venv/
RUN_TIMEOUT = 600  # seconds before a run is treated as hung
TIME_PATTERN = re.compile(r"All tasks done in ([0-9.]+) seconds")
NODES_PATTERN = re.compile(r"Images per worker node: (.*)")
RESULTS_FILE = "ocr_results.csv"
BACKUP_FILE = "ocr_results.csv.before_benchmark"


def ssh(ip, command, check=True):
    """Run a shell command on a worker VM; return its standard output."""
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
         f"{REMOTE_USER}@{ip}", command],
        capture_output=True, text=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"ssh {ip} failed ({result.returncode}): {command}\n{result.stderr}")
    return result.stdout


def start_remote_worker(ip, extra_args=""):
    """Start worker.py in the background on a worker VM (venv activated)."""
    # Only nohup is backgrounded (inside { }). Backgrounding the whole && chain
    # would leave a shell holding ssh's output open until worker.py exits.
    ssh(ip, f"cd {REMOTE_DIR} && source venv/bin/activate && "
            f"{{ nohup python3 worker.py {extra_args} > worker.log 2>&1 < /dev/null & }}")


def stop_remote_worker(ip, signal="TERM"):
    """Stop every worker.py process on a worker VM (no error if none run)."""
    ssh(ip, f"pkill -{signal} -f worker.py", check=False)


def get_remote_procs(ip):
    out = ssh(ip, f"sed -n 's/^n_workers=//p' {REMOTE_DIR}/worker_config.txt").strip()
    if not out.isdigit():
        raise RuntimeError(f"could not read n_workers from {ip}: {out!r}")
    return int(out)


def set_remote_procs(ip, procs):
    ssh(ip, f"sed -i 's/^n_workers=.*/n_workers={procs}/' {REMOTE_DIR}/worker_config.txt")
    if get_remote_procs(ip) != procs:
        raise RuntimeError(f"could not set n_workers={procs} on {ip}")


def read_results(expected_count=None):
    """Return {filename: text}; fail on duplicate, missing or extra rows."""
    with open(RESULTS_FILE, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    names = [row["filename"] for row in rows]
    if len(set(names)) != len(names):
        raise RuntimeError("ocr_results.csv lists an image more than once")
    if [row["id"] for row in rows] != [str(i) for i in range(1, len(rows) + 1)]:
        raise RuntimeError("ocr_results.csv IDs are not 1..N")
    if expected_count is not None and len(rows) != expected_count:
        raise RuntimeError(f"ocr_results.csv has {len(rows)} rows, expected {expected_count}")
    return {row["filename"]: row["text"] for row in rows}


def count_images():
    with open("master_config.txt") as f:
        image_dir = next(line.split("=", 1)[1].strip() for line in f
                         if line.startswith("image_dir="))
    return sum(1 for name in os.listdir(image_dir)
               if name.lower().endswith((".png", ".jpg", ".jpeg", ".tif")))


def run_once(n_nodes, procs, worker_args=""):
    """One complete run; returns (seconds, images-per-node text, master output)."""
    nodes = WORKER_IPS[:n_nodes]
    # Start the master first so it is listening when the workers connect.
    master = subprocess.Popen(
        [sys.executable, "-u", "master.py", "--workers", str(n_nodes * procs)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        time.sleep(1)
        for ip in nodes:
            start_remote_worker(ip, worker_args)
        output, _ = master.communicate(timeout=RUN_TIMEOUT)
    except subprocess.TimeoutExpired:
        master.kill()
        master.communicate()
        raise RuntimeError(f"master did not finish within {RUN_TIMEOUT} s")
    finally:
        if master.poll() is None:
            master.kill()
        time.sleep(1)  # workers exit by themselves after SHUTDOWN
        for ip in nodes:
            stop_remote_worker(ip)  # clean-up only

    match = TIME_PATTERN.search(output)
    if master.returncode != 0 or match is None:
        raise RuntimeError("master failed:\n" + output[-2000:])
    per_node = NODES_PATTERN.search(output)
    return float(match.group(1)), (per_node.group(1).strip() if per_node else ""), output


def main():
    parser = argparse.ArgumentParser(description="Benchmark the distributed OCR pipeline")
    parser.add_argument("--runs", type=int, default=5, help="timed runs per configuration")
    parser.add_argument("--nodes", type=int, nargs="+",
                        default=list(range(1, len(WORKER_IPS) + 1)),
                        help="worker node counts to test (default: 1 up to all)")
    parser.add_argument("--procs", type=int, nargs="+",
                        help="processes per worker node to test "
                             "(default: the n_workers already in worker_config.txt)")
    args = parser.parse_args()

    node_counts = sorted(set(args.nodes))
    if args.runs < 1 or node_counts[0] < 1 or node_counts[-1] > len(WORKER_IPS):
        parser.error(f"--runs must be >= 1 and --nodes between 1 and {len(WORKER_IPS)}")
    if node_counts[0] != 1:
        node_counts.insert(0, 1)  # T1 is needed for S = T1 / Tn
    if args.procs and min(args.procs) < 1:
        parser.error("--procs values must be >= 1")

    original = {ip: get_remote_procs(ip) for ip in WORKER_IPS}
    if len(set(original.values())) != 1:
        raise SystemExit(f"worker_config.txt differs between nodes: {original}")
    proc_counts = sorted(set(args.procs or original.values()))
    n_images = count_images()
    print(f"[Runner] {n_images} images, nodes {node_counts}, processes per node "
          f"{proc_counts}, {args.runs} timed runs each")

    if os.path.exists(RESULTS_FILE):
        shutil.copy2(RESULTS_FILE, BACKUP_FILE)

    current = None
    times = {}
    run_rows = []
    try:
        def use_procs(procs):
            nonlocal current
            if procs != current:
                for ip in WORKER_IPS:
                    set_remote_procs(ip, procs)
                current = procs

        print("[Runner] Warm-up run (discarded)...")
        use_procs(proc_counts[0])
        run_once(1, proc_counts[0])
        baseline = read_results(n_images)

        for run in range(1, args.runs + 1):
            for procs in proc_counts:
                use_procs(procs)
                for n in node_counts:
                    seconds, per_node, _ = run_once(n, procs)
                    if read_results(n_images) != baseline:
                        raise RuntimeError(f"output with {n} node(s) x {procs} differs from the warm-up run")
                    times.setdefault((procs, n), []).append(seconds)
                    run_rows.append([run, procs, n, n * procs, seconds, per_node])
                    print(f"[Runner] round {run}: {n} node(s) x {procs} processes -> "
                          f"{seconds:.3f} s  ({per_node})")
    finally:
        for ip, procs in original.items():
            try:
                set_remote_procs(ip, procs)
            except RuntimeError as e:
                print(f"[Runner] WARNING: {e}")
        if os.path.exists(BACKUP_FILE):
            shutil.move(BACKUP_FILE, RESULTS_FILE)

    rows = []
    for procs in proc_counts:
        t1 = statistics.mean(times[(procs, 1)])
        for n in node_counts:
            samples = times[(procs, n)]
            tn = statistics.mean(samples)
            speedup = t1 / tn
            rows.append({
                "processes_per_node": procs,
                "worker_nodes": n,
                "total_processes": n * procs,
                "runs": len(samples),
                "mean_s": round(tn, 4),
                "stdev_s": round(statistics.stdev(samples), 4) if len(samples) > 1 else 0.0,
                "min_s": round(min(samples), 4),
                "max_s": round(max(samples), 4),
                "speedup": round(speedup, 4),
                "efficiency": round(speedup / n, 4),
            })

    with open("benchmark_results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    with open("benchmark_runs.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["round", "processes_per_node", "worker_nodes", "total_processes",
                         "total_s", "images_per_node"])
        writer.writerows(run_rows)

    print("\n" + "=" * 72)
    print("BENCHMARK RESULTS")
    print("=" * 72)
    print(f"{'Procs/node':>10} {'Nodes':>5} {'Mean T (s)':>11} {'Std dev':>8} "
          f"{'S = T1/Tn':>10} {'E = S/n':>8}")
    for row in rows:
        print(f"{row['processes_per_node']:>10} {row['worker_nodes']:>5} {row['mean_s']:>11.3f} "
              f"{row['stdev_s']:>8.3f} {row['speedup']:>10.2f} {row['efficiency']:>8.2f}")
    best = min(rows, key=lambda row: row["mean_s"])
    print(f"\nFastest configuration: {best['worker_nodes']} worker node(s) x "
          f"{best['processes_per_node']} processes, T = {best['mean_s']:.3f} s, "
          f"S = {best['speedup']:.2f}, E = {best['efficiency']:.2f}")
    print("Wrote benchmark_results.csv and benchmark_runs.csv")


if __name__ == "__main__":
    main()
