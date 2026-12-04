import socket
import multiprocessing
import time
import io
import sys
from PIL import Image
from socket_utils import send_msg, recv_msg
from preprocess import preprocess
from ocr import create_engine, recognize, check_ocr_setup

def load_worker_config(filename="worker_config.txt"):
    config = {}
    with open(filename, "r") as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                config[k.strip()] = v.strip()
    return config

def worker_process(worker_id, master_host, master_port):
    try:
        client_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client_socket.connect((master_host, master_port))
    except Exception:
        return

    engine = create_engine()

    try:
        init_msg = recv_msg(client_socket)
        if init_msg == b"WAIT":
            start_msg = recv_msg(client_socket)
            if start_msg != b"START": return
    except Exception:
        return

    while True:
        try:
            send_msg(client_socket, b"REQ_TASK")
            header = recv_msg(client_socket)
            
            if header is None:
                print(f"[Worker {worker_id}] Lost connection to Master. Exiting.")
                break
                
            header_str = header.decode('utf-8')
            
            if header_str == "NO_TASKS":
                break
                
            elif header_str.startswith("TASK:"):
                filename = header_str.split(":")[1]
                img_bytes = recv_msg(client_socket)
                if not img_bytes: break
                
                start_time = time.time()
                try:
                    image = Image.open(io.BytesIO(img_bytes))
                    processed_img = preprocess(image)
                    text = recognize(engine, processed_img)
                except Exception:
                    text = "ERROR"
                
                processing_time_ms = int((time.time() - start_time) * 1000)
                text_safe = text.replace("\n", " ").replace("|", " ")
                
                send_msg(client_socket, f"RESULT:{filename}|{text_safe}|{processing_time_ms}".encode('utf-8'))
                print(f"[Worker {worker_id}] Finished {filename}")

        except Exception as e:
            print(f"[Worker {worker_id}] Connection error: {e}")
            break
            
    engine.End()
    client_socket.close()

if __name__ == "__main__":
    config = load_worker_config()
    host = config["master_host"]
    port = int(config["master_port"])
    n_workers = int(config["n_workers"])
    
    check_ocr_setup()
    
    processes = []
    for i in range(n_workers):
        p = multiprocessing.Process(target=worker_process, args=(i+1, host, port))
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