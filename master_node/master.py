import socket
import threading
import csv
from pathlib import Path
from socket_utils import send_msg, recv_msg

image_states = {}
image_results = {}
state_lock = threading.Lock()
all_done_event = threading.Event()

def load_master_config(filename="master_config.txt"):
    config = {}
    with open(filename, "r") as f:
        for line in f:
            if "=" in line:
                k, v = line.strip().split("=", 1)
                config[k.strip()] = v.strip()
    return config

def handle_worker(client_socket, addr):
    print(f"[Master] Worker connected: {addr}")
    while True:
        try:
            req = recv_msg(client_socket)
            if not req: 
                break
            
            req_str = req.decode('utf-8')
            
            if req_str == "REQ_TASK":
                filename_to_send = None
                with state_lock:
                    for fname, state in image_states.items():
                        if state == "PENDING":
                            image_states[fname] = "IN_PROGRESS"
                            filename_to_send = fname
                            break
                
                if filename_to_send:
                    image_path = Path(config["image_dir"]) / filename_to_send
                    with open(image_path, "rb") as f:
                        img_bytes = f.read()
                    
                    send_msg(client_socket, f"TASK:{filename_to_send}".encode('utf-8'))
                    send_msg(client_socket, img_bytes)
                    print(f"[Master] Sent task: {filename_to_send} to {addr}")
                else:
                    send_msg(client_socket, b"NO_TASKS")
                    with state_lock:
                        if all(s == "COMPLETED" for s in image_states.values()):
                            all_done_event.set()

            elif req_str.startswith("RESULT:"):
                parts = req_str.split("|")
                fname = parts[0].replace("RESULT:", "")
                text = parts[1]
                p_time = parts[2]
                
                with state_lock:
                    image_states[fname] = "COMPLETED"
                    image_results[fname] = {"text": text, "time": p_time}
                print(f"[Master] Received result for {fname}")

        except Exception as e:
            print(f"[Master] Error with {addr}: {e}")
            break
            
    client_socket.close()
    print(f"[Master] Connection closed for {addr}")

if __name__ == "__main__":
    config = load_master_config()
    
    # 1. Load images into memory
    image_dir = Path(config["image_dir"])
    if not image_dir.exists():
        print(f"Error: Image dir {image_dir} does not exist.")
        exit(1)
        
    for p in image_dir.iterdir():
        if p.is_file() and p.suffix.lower() in [".png", ".jpg", ".jpeg"]:
            image_states[p.name] = "PENDING"
            
    print(f"[Master] Loaded {len(image_states)} images.")
    
    # 2. Start Socket Server
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("0.0.0.0", int(config["port"])))
    server.listen()
    server.settimeout(1.0)
    print(f"[Master] Listening on port {config['port']}...")

    # 3. Accept connections
    while not all_done_event.is_set():
        try:
            client_sock, addr = server.accept()
            threading.Thread(target=handle_worker, args=(client_sock, addr), daemon=True).start()
        except socket.timeout:
            pass

    print("[Master] All tasks done. Writing CSV...")
    
    with open("ocr_results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["ID", "image_filename", "extracted_text", "processing_time_ms"])
        for i, (fname, res) in enumerate(image_results.items(), start=1):
            writer.writerow([i, fname, res["text"], res["time"]])
            
    print("[Master] Shutdown complete. CSV written to ocr_results.csv")