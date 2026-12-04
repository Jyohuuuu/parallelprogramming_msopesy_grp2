import argparse
import socket
import multiprocessing
import time
import io
import sys
from PIL import Image
from socket_utils import send_msg, recv_msg
from preprocess import preprocess
from ocr import create_engine, recognize, check_ocr_setup

# How long a worker keeps retrying if the master is not listening yet.
CONNECT_RETRY_SECONDS = 60

def load_worker_config(filename="worker_config.txt"):
    config = {}
    with open(filename, "r") as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                config[k.strip()] = v.strip()
    return config

def connect_to_master(worker_id, master_host, master_port):
    """Connect to the master, retrying every second while it is not up yet."""
    deadline = time.monotonic() + CONNECT_RETRY_SECONDS
    while True:
        try:
            client_socket = socket.create_connection((master_host, master_port), timeout=5)
            # Send small messages at once (RESULT then REQ_TASK would otherwise
            # wait ~40 ms for the master's delayed ACK).
            client_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            client_socket.settimeout(None)  # wait as long as needed for START and tasks
            return client_socket
        except OSError as e:
            if time.monotonic() >= deadline:
                print(f"[Worker {worker_id}] Could not reach Master at {master_host}:{master_port}: {e}")
                return None
            time.sleep(1)

def worker_process(worker_id, master_host, master_port, delay):
    # Load the Tesseract model BEFORE connecting. The master starts its clock
    # when the last worker connects, so engine loading stays out of the timed run.
    engine = create_engine()
    client_socket = connect_to_master(worker_id, master_host, master_port)
    if client_socket is None:
        engine.End()
        return

    try:
        init_msg = recv_msg(client_socket)
        if init_msg == b"WAIT":
            start_msg = recv_msg(client_socket)
            if start_msg != b"START":
                return

        while True:
            send_msg(client_socket, b"REQ_TASK")
            header = recv_msg(client_socket)

            if header is None:
                print(f"[Worker {worker_id}] Lost connection to Master. Exiting.")
                break

            header_str = header.decode('utf-8')

            if header_str == "SHUTDOWN":
                print(f"[Worker {worker_id}] Master signalled shutdown. Exiting.")
                break

            elif header_str.startswith("TASK:"):
                filename = header_str.split(":", 1)[1]
                img_bytes = recv_msg(client_socket)
                if not img_bytes:
                    break

                start_time = time.perf_counter()
                try:
                    image = Image.open(io.BytesIO(img_bytes))
                    processed_img = preprocess(image)
                    text = recognize(engine, processed_img)
                except Exception:
                    text = "ERROR"

                processing_time_ms = round((time.perf_counter() - start_time) * 1000, 2)
                text_safe = text.replace("\n", " ").replace("|", " ")

                if delay:
                    # Demo only (--delay): slows the run down so a node can be
                    # stopped by hand. Not part of the measured processing time.
                    time.sleep(delay)

                send_msg(client_socket, f"RESULT:{filename}|{text_safe}|{processing_time_ms}".encode('utf-8'))
                print(f"[Worker {worker_id}] Finished {filename}")

    except KeyboardInterrupt:
        print(f"[Worker {worker_id}] Stopped by user.")
    except Exception as e:
        print(f"[Worker {worker_id}] Connection error: {e}")
    finally:
        engine.End()
        client_socket.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Distributed OCR worker node")
    parser.add_argument("--delay", type=float, default=0.0,
                        help="demo only: seconds to wait after each image (default 0)")
    args = parser.parse_args()

    # On Linux, fork keeps "worker.py" in every child's command line, so
    # `pkill -f worker.py` stops the whole node (Python 3.14 defaults to forkserver).
    if "fork" in multiprocessing.get_all_start_methods():
        multiprocessing.set_start_method("fork")

    config = load_worker_config()
    host = config["master_host"]
    port = int(config["master_port"])
    n_workers = int(config["n_workers"])

    check_ocr_setup()

    processes = []
    for i in range(n_workers):
        p = multiprocessing.Process(target=worker_process, args=(i+1, host, port, args.delay))
        processes.append(p)
        p.start()

    try:
        for p in processes:
            p.join()
    except KeyboardInterrupt:
        print("\n[Worker Node] Forcefully terminating...")
        for p in processes:
            p.terminate()
        sys.exit(0)
