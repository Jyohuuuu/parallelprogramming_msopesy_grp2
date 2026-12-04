# CSC611M Machine Projects: OCR Pipelines

This repository contains the submission for Machine Project 2 (Distributed OCR).

---

## Project Structure

```text
submission/
│
├── MP1_Parallel_OCR/        # Single-machine multi-threaded pipeline
│
├── MP2_Distributed_OCR/     # Multi-machine socket-based pipeline
│   ├── README.md/
│   ├── master_node/
│   │   ├── master.py
│   │   ├── master_config.txt
│   │   ├── socket_utils.py
│   │   ├── evaluate.py
│   │   ├── labels.txt
│   │   └── images/
│   │
│   └── worker_node/
│       ├── worker.py
│       ├── worker_config.txt
│       ├── socket_utils.py
│       ├── ocr.py
│       ├── preprocess.py
│       └── tessdata/
│           └── eng.traineddata
```

## General Setup

The following steps describe how to prepare a fresh Ubuntu Virtual Machine (VM) to run either the Master or Worker nodes. You must run this setup on **every** VM you use.

### 1. System Dependencies

Update your package list and install Python, Pip, Tesseract, and the required C++ build tools for `tesserocr`.

```bash
sudo apt update
sudo apt install python3 python3-pip python3-venv tesseract-ocr libtesseract-dev -y
sudo apt install python3-venv python3-full -y
sudo apt install -y libtesseract-dev libleptonica-dev pkg-config python3-dev
```

### 2. Python Virtual Environment

Because Ubuntu uses an "externally managed" system environment, we must use a virtual environment to install our Python packages.

```bash
# Create the environment
python3 -m venv venv

# Activate the environment
source venv/bin/activate

# Install the Python dependencies
pip install tesserocr
pip install pytesseract Pillow numpy
```

### 3. Directory Setup

Create the project folders. (Note: `~/msopesy` was the root folder used during development; you can name it whatever you prefer, but ensure you update the paths in the config files accordingly).

```bash
# For the Master VM and Worker VMS
mkdir -p ~/msopesy/
cd ~/msopesy/

```

## CRITICAL: File Placement

### On the MASTER VM (`~/msopesy/`)

- `master.py`
- `master_config.txt`
- `socket_utils.py`
- `evaluate.py`
- `labels.txt`
- `images/` _(the folder containing all images)_

### 💻 On the WORKER VMs (`~/msopesy/` on BOTH Worker 1 and Worker 2)

- `worker.py`
- `worker_config.txt`
- `socket_utils.py`
- `ocr.py`
- `preprocess.py`
- `tessdata/` _(the folder containing `eng.traineddata`)_

## How to Run MP2 (Distributed)

MP2 requires at least three separate machines/containers (1 Master, 2 Workers).

### Step 1: Configure the Nodes

- **Master Node:** Open `master_config.txt` and set `image_dir` to the absolute path of your images folder, and set `port=5000`.
- **Worker Nodes:** Open `worker_config.txt` on both workers. Set `master_host` to the IP address of your Master VM, and set `n_workers=2` (or however many processes you want to run per machine).

### Step 2: Start the System

1. **On the Master VM**, run:

   ```bash
   cd ~/msopesy/master_node
   source venv/bin/activate
   python3 master.py --workers 4
   ```

   _(Note: `--workers 4` tells the Master to wait for 4 connections total. If you have 2 VMs with `n_workers=2`, that equals 4 connections)._

2. **On Worker VM 1**, run:

   ```bash
   cd ~/msopesy/worker_node
   source venv/bin/activate
   python3 worker.py
   ```

3. **On Worker VM 2**, run:

   ```bash
   cd ~/msopesy/worker_node
   source venv/bin/activate
   python3 worker.py
   ```

### Step 3: Output

Once all images are processed, the Master will automatically write `ocr_results.csv` and shut down. You can verify the accuracy by running the provided `evaluate.py` script on the Master VM:

```bash
python3 evaluate.py --results ocr_results.csv --labels labels.txt
```

---
