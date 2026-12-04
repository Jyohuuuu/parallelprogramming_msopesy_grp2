import subprocess
import time
import os

WORKER_1_IP = "10.20.201.39"  # hera
WORKER_2_IP = "10.20.201.41"  # athena
MASTER_DIR = "~/msopesy"

def start_remote_worker(ip):
    """SSH into a worker VM, activate venv, and run worker.py in the background."""
    cmd = f"ssh root@{ip} 'cd {MASTER_DIR} && source venv/bin/activate && nohup python3 worker.py > worker.log 2>&1 &'"
    subprocess.run(cmd, shell=True, check=True)
    print(f"[Runner] Started Worker on {ip}")

def kill_remote_worker(ip):
    """Kill any running python3 worker.py on the remote VM."""
    cmd = f"ssh root@{ip} 'pkill -f worker.py'"
    subprocess.run(cmd, shell=True)
    print(f"[Runner] Killed Worker on {ip}")

def run_test(n_workers, label):
    print(f"\n--- Starting Test: {label} ---")
    
    if os.path.exists("ocr_results.csv"):
        os.remove("ocr_results.csv")
        
    start_remote_worker(WORKER_1_IP)
    if n_workers == 2:
        start_remote_worker(WORKER_2_IP)
        
    time.sleep(5)
    
    print(f"[Runner] Starting Master...")
    start_time = time.time()
    
    subprocess.run("source venv/bin/activate && python3 master.py", shell=True, executable="/bin/bash")
    
    end_time = time.time()
    total_time = end_time - start_time
    
    print(f"[Runner] {label} Finished in {total_time:.2f} seconds!")
    
    kill_remote_worker(WORKER_1_IP)
    if n_workers == 2:
        kill_remote_worker(WORKER_2_IP)
        
    return total_time

if __name__ == "__main__":
    print("Starting Automated Benchmark...")
    
    t1 = run_test(1, "1 Worker Node (T1)")
    
    t2 = run_test(2, "2 Worker Nodes (T2)")
    
    speedup = t1 / t2
    efficiency = speedup / 2
    
    print("\n" + "="*40)
    print("BENCHMARK RESULTS")
    print("="*40)
    print(f"T1 (1 Worker): {t1:.2f} sec")
    print(f"T2 (2 Workers): {t2:.2f} sec")
    print(f"Speedup (S = T1/T2): {speedup:.2f}")
    print(f"Efficiency (E = S/2): {efficiency:.2f}")
    print("="*40)
    print("Take a screenshot of this for your PPT!")