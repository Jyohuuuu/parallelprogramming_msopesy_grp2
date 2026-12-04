"""
Fault-tolerance run: stop one worker node while the images are being processed.

Run it on the MASTER VM, from the folder with master.py, with the venv active:

    python3 run_fault_test.py                 # kill worker node 2 (disconnect)
    python3 run_fault_test.py --mode freeze   # freeze it instead (silent node)

It starts master.py and both worker nodes (over SSH, like run_benchmark.py),
waits --stop-after seconds, then stops the second worker node:

    kill    pkill -KILL: the node's processes die and their sockets close, so
            the master sees a disconnect right away.
    freeze  pkill -STOP: the processes stay alive but stop answering, so the
            master detects the failure through its 10 s socket timeout.

Workers run with --delay so the run lasts long enough to stop a node midway;
the delay is not part of the processing time written to the CSV.

The master's output is shown live and saved to fault_test_log.txt. The run's
CSV is saved as fault_test_results.csv and checked: every image exactly once.
An existing ocr_results.csv is kept.
"""

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time

from run_benchmark import (WORKER_IPS, RESULTS_FILE, count_images, get_remote_procs,
                           read_results, start_remote_worker, stop_remote_worker)

LOG_FILE = "fault_test_log.txt"
OUTPUT_FILE = "fault_test_results.csv"
BACKUP_FILE = "ocr_results.csv.before_fault_test"


def main():
    parser = argparse.ArgumentParser(description="Stop a worker node mid-run")
    parser.add_argument("--mode", choices=["kill", "freeze"], default="kill")
    parser.add_argument("--stop-after", type=float, default=3.0,
                        help="seconds after the workers start (default 3)")
    parser.add_argument("--delay", type=float, default=0.2,
                        help="seconds each worker waits after an image (default 0.2)")
    parser.add_argument("--node", default=WORKER_IPS[-1], help="worker node to stop")
    args = parser.parse_args()

    procs = get_remote_procs(WORKER_IPS[0])
    n_images = count_images()
    if os.path.exists(RESULTS_FILE):
        shutil.copy2(RESULTS_FILE, BACKUP_FILE)

    log = open(LOG_FILE, "w", encoding="utf-8")
    log_lock = threading.Lock()  # the reader thread and this thread both log

    def say(line):
        with log_lock:
            print(line, flush=True)
            log.write(line + "\n")
            log.flush()

    say(f"[FaultTest] {n_images} images, {len(WORKER_IPS)} worker nodes x {procs} processes, "
        f"mode={args.mode}, stopping {args.node} after {args.stop_after:.1f} s")
    master = subprocess.Popen(
        [sys.executable, "-u", "master.py", "--workers", str(len(WORKER_IPS) * procs)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    reader = threading.Thread(target=lambda: [say(line.rstrip("\n")) for line in master.stdout])
    reader.start()
    try:
        time.sleep(1)
        for ip in WORKER_IPS:
            start_remote_worker(ip, f"--delay {args.delay}")
            say(f"[FaultTest] Started worker node {ip}")
        time.sleep(args.stop_after)
        stop_remote_worker(args.node, "KILL" if args.mode == "kill" else "STOP")
        say(f"[FaultTest] >>> Worker node {args.node} "
            f"{'killed' if args.mode == 'kill' else 'frozen'} <<<")
        master.wait(timeout=600)
    finally:
        if master.poll() is None:
            master.kill()
        reader.join()
        for ip in WORKER_IPS:
            stop_remote_worker(ip, "KILL")  # also ends frozen processes

    try:
        if master.returncode != 0:
            raise RuntimeError(f"master exited with code {master.returncode}")
        results = read_results(n_images)
        say(f"[FaultTest] PASS: {len(results)} images in the CSV, each exactly once.")
        shutil.copy2(RESULTS_FILE, OUTPUT_FILE)
    except RuntimeError as e:
        say(f"[FaultTest] FAIL: {e}")
        raise SystemExit(1)
    finally:
        if os.path.exists(BACKUP_FILE):
            shutil.move(BACKUP_FILE, RESULTS_FILE)
        log.close()
    print(f"Saved {LOG_FILE} and {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
