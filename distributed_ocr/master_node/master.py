import socket
import threading
import csv
import time
import argparse
from pathlib import Path
from socket_utils import send_msg, recv_msg

# How long a worker may stay silent while it holds an image before the master
# treats it as failed and reassigns the image.
WORKER_TIMEOUT = 10.0

image_states = {}
image_results = {}
worker_assignments = {}
completed_by = {}  # filename -> IP of the worker node that returned its result
state_lock = threading.Lock()
# Built on state_lock. Handlers with nothing to hand out wait on it, and it is
# notified when an image goes back to PENDING or the last image completes.
state_changed = threading.Condition(state_lock)
all_done_event = threading.Event()
start_event = threading.Event()
finish_time = None  # perf_counter() when the last result arrived
print_lock = threading.Lock()  # keeps lines from different handler threads apart

def log(message):
    with print_lock:
        print(message, flush=True)

def load_master_config(filename="master_config.txt"):
    config = {}
    with open(filename, "r") as f:
        for line in f:
            if "=" in line:
                k, v = line.strip().split("=", 1)
                config[k.strip()] = v.strip()
    return config

def next_task(addr):
    """
    Assign a PENDING image to this worker and return its filename.

    If nothing is pending but other workers still hold images, wait instead
    of telling this worker to stop: one of those images may come back to
    PENDING if its worker fails. Returns None once every image is COMPLETED.
    """
    with state_changed:
        while True:
            for fname, state in image_states.items():
                if state == "PENDING":
                    image_states[fname] = "IN_PROGRESS"
                    worker_assignments[fname] = addr
                    return fname
            if all_done_event.is_set():
                return None
            state_changed.wait()

def record_result(fname, text, time_ms, addr):
    """Store a result once; mark the run finished when the last one arrives."""
    global finish_time
    with state_changed:
        if image_states.get(fname) not in ("PENDING", "IN_PROGRESS"):
            return  # unknown file or already completed: keep the first result
        image_states[fname] = "COMPLETED"
        image_results[fname] = {"text": text, "time": time_ms}
        completed_by[fname] = addr[0]
        worker_assignments.pop(fname, None)
        if all(s == "COMPLETED" for s in image_states.values()):
            finish_time = time.perf_counter()
            all_done_event.set()
            state_changed.notify_all()  # wake waiting handlers to send SHUTDOWN

def release_tasks(addr):
    """FAULT TOLERANCE: put a failed worker's unfinished images back to PENDING."""
    with state_changed:
        mine = [f for f, a in worker_assignments.items() if a == addr]
        for fname in mine:
            image_states[fname] = "PENDING"
            del worker_assignments[fname]
        if mine:
            log(f"[Master] Reassigned {len(mine)} images from {addr} back to PENDING: {', '.join(mine)}")
            state_changed.notify_all()  # wake idle handlers to pick them up

def handle_worker(client_socket, addr):
    log(f"[Master] Handling connection from {addr}")

    client_socket.settimeout(WORKER_TIMEOUT)

    try:
        send_msg(client_socket, b"WAIT")
        start_event.wait()
        send_msg(client_socket, b"START")
    except Exception:
        client_socket.close()
        return

    try:
        while True:
            req = recv_msg(client_socket)
            if not req:
                log(f"[Master] FAULT DETECTED: {addr} disconnected.")
                break

            req_str = req.decode('utf-8')

            if req_str == "REQ_TASK":
                filename_to_send = next_task(addr)

                if filename_to_send is None:
                    # Every image is completed: tell this worker to shut down.
                    send_msg(client_socket, b"SHUTDOWN")
                    break

                image_path = Path(config["image_dir"]) / filename_to_send
                with open(image_path, "rb") as f:
                    img_bytes = f.read()
                send_msg(client_socket, f"TASK:{filename_to_send}".encode('utf-8'))
                send_msg(client_socket, img_bytes)

            elif req_str.startswith("RESULT:"):
                # The worker strips "|" from the text, so split from the right.
                fname, text, time_ms = req_str[len("RESULT:"):].rsplit("|", 2)
                record_result(fname, text, time_ms, addr)

    except socket.timeout:
        log(f"[Master] WORKER TIMEOUT: {addr} went silent for {WORKER_TIMEOUT:.0f} seconds. Reassigning...")
    except Exception:
        log(f"[Master] FAULT DETECTED: {addr} disconnected.")
    finally:
        release_tasks(addr)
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

    if not image_states:
        raise SystemExit(f"[Master] No images found in {image_dir}")

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # Lets a new run reuse the port while the last run's closed connections
    # are still in TIME_WAIT (otherwise: "Address already in use" for ~60 s).
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("0.0.0.0", int(config["port"])))
    server.listen()
    server.settimeout(1.0)
    log(f"[Master] Listening on port {config['port']}...")

    start_time = None
    connected_workers_count = 0
    handlers = []
    last_print_time = time.time()

    while not all_done_event.is_set():
        try:
            client_sock, addr = server.accept()
            # Send small messages at once. With Nagle's algorithm on, the image
            # bytes that follow a TASK header wait ~40 ms for a delayed ACK.
            client_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            connected_workers_count += 1
            handler = threading.Thread(target=handle_worker, args=(client_sock, addr), daemon=True)
            handler.start()
            handlers.append(handler)

            if connected_workers_count == expected_workers and start_time is None:
                start_time = time.perf_counter()
                log("[Master] All expected workers connected! STARTING.")
                start_event.set()

        except socket.timeout:
            if start_time is not None and (time.time() - last_print_time) > 5.0:
                with state_lock:
                    pending = sum(1 for s in image_states.values() if s == "PENDING")
                    in_progress = sum(1 for s in image_states.values() if s == "IN_PROGRESS")
                    completed = sum(1 for s in image_states.values() if s == "COMPLETED")
                    log(f"[Status] Pending: {pending} | In Progress: {in_progress} | Completed: {completed} / {len(image_states)}")
                last_print_time = time.time()

    server.close()

    # Measured from START to the moment the last result arrived, so the
    # 1-second accept() poll above does not add to the time.
    total_time = finish_time - start_time
    log(f"[Master] All tasks done in {total_time:.3f} seconds! Writing CSV...")

    # Let every connected worker receive SHUTDOWN before the master exits.
    log("[Master] Signalling all workers to shut down...")
    for handler in handlers:
        handler.join(timeout=WORKER_TIMEOUT)

    with state_lock:
        results = sorted(image_results.items())
        per_node = {}
        for host in completed_by.values():
            per_node[host] = per_node.get(host, 0) + 1
    log("[Master] Images per worker node: " +
          ", ".join(f"{host}={count}" for host, count in sorted(per_node.items())))

    with open("ocr_results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "filename", "text", "processing_time_ms"])
        for i, (fname, res) in enumerate(results, start=1):
            writer.writerow([i, fname, res["text"], res["time"]])
    log("[Master] Shutdown complete.")
