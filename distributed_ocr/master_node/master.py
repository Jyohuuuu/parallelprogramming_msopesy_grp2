import socket
import threading
import csv
import time
import argparse
from pathlib import Path
from socket_utils import send_msg, recv_msg

image_states = {}
image_results = {}
worker_assignments = {}
state_lock = threading.Lock()
all_done_event = threading.Event()
start_event = threading.Event() 

def load_master_config(filename="master_config.txt"):
    config = {}
    with open(filename, "r") as f:
        for line in f:
            if "=" in line:
                k, v = line.strip().split("=", 1)
                config[k.strip()] = v.strip()
    return config

def handle_worker(client_socket, addr):
    print(f"[Master] Handling connection from {addr}")
    
    client_socket.settimeout(5.0)
    
    try:
        send_msg(client_socket, b"WAIT")
        start_event.wait()
        send_msg(client_socket, b"START")
    except Exception:
        return

    while True:
        try:
            req = recv_msg(client_socket)
            if not req: break
            
            req_str = req.decode('utf-8')
            
            if req_str == "REQ_TASK":
                filename_to_send = None
                with state_lock:
                    for fname, state in image_states.items():
                        if state == "PENDING":
                            image_states[fname] = "IN_PROGRESS"
                            worker_assignments[fname] = addr
                            filename_to_send = fname
                            break
                
                if filename_to_send:
                    image_path = Path(config["image_dir"]) / filename_to_send
                    with open(image_path, "rb") as f:
                        img_bytes = f.read()
                    send_msg(client_socket, f"TASK:{filename_to_send}".encode('utf-8'))
                    send_msg(client_socket, img_bytes)
                else:
                    send_msg(client_socket, b"NO_TASKS")
                    with state_lock:
                        if all(s == "COMPLETED" for s in image_states.values()):
                            all_done_event.set()

            elif req_str.startswith("RESULT:"):
                parts = req_str.split("|")
                fname = parts[0].replace("RESULT:", "")
                with state_lock:
                    image_states[fname] = "COMPLETED"
                    image_results[fname] = {"text": parts[1], "time": parts[2]}
                    if fname in worker_assignments:
                        del worker_assignments[fname]

        except socket.timeout:
            print(f"\n[Master] WORKER TIMEOUT: {addr} went silent for 10 seconds. Reassigning...")
            break # Breaks out of the loop to trigger the fault tolerance below
        except Exception as e:
            print(f"\n[Master] FAULT DETECTED: {addr} disconnected.")
            break
            
    # FAULT TOLERANCE
    with state_lock:
        reassigned_count = 0
        for fname, worker_addr in list(worker_assignments.items()):
            if worker_addr == addr:
                image_states[fname] = "PENDING"
                del worker_assignments[fname]
                reassigned_count += 1
        if reassigned_count > 0:
            print(f"[Master] Reassigned {reassigned_count} images back to PENDING.")
            
    client_socket.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    expected_workers = args.workers

    config = load_master_config()
    image_dir = Path(config["image_dir"])
    
    for p in image_dir.iterdir():
        if p.is_file() and p.suffix.lower() in [".png", ".jpg", ".jpeg", ".tif"]:
            image_states[p.name] = "PENDING"
            
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("0.0.0.0", int(config["port"])))
    server.listen()
    server.settimeout(1.0)
    print(f"[Master] Listening on port {config['port']}...")

    start_time = None
    connected_workers_count = 0
    last_print_time = time.time() 
    
    while not all_done_event.is_set():
        try:
            client_sock, addr = server.accept()
            connected_workers_count += 1
            threading.Thread(target=handle_worker, args=(client_sock, addr), daemon=True).start()
            
            if connected_workers_count == expected_workers and start_time is None:
                start_time = time.time()
                print(f"\n[Master] All expected workers connected! STARTING.\n")
                start_event.set() 
                
        except socket.timeout:
            if start_time is not None and (time.time() - last_print_time) > 5.0:
                with state_lock:
                    pending = sum(1 for s in image_states.values() if s == "PENDING")
                    in_progress = sum(1 for s in image_states.values() if s == "IN_PROGRESS")
                    completed = sum(1 for s in image_states.values() if s == "COMPLETED")
                    print(f"[Status] Pending: {pending} | In Progress: {in_progress} | Completed: {completed} / {len(image_states)}")
                last_print_time = time.time()

    total_time = time.time() - start_time
    print(f"\n[Master] All tasks done in {total_time:.2f} seconds! Writing CSV...")
    
    with open("ocr_results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "filename", "text", "processing_time_ms"])
        for i, (fname, res) in enumerate(sorted(image_results.items()), start=1):
            writer.writerow([i, fname, res["text"], res["time"]])
    print("[Master] Shutdown complete.")