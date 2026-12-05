# CSC611M Machine Project 2: Distributed OCR Pipeline

Lance Xavier Lim · Julian Johan Briones

This folder extends the Machine Project 1 pipeline (`../parallel_ocr`) into a
distributed system. One master node and two worker nodes run on separate
Ubuntu VMs on the CCS cloud (Proxmox), or as Docker containers on one PC (see
below), and communicate only over TCP
sockets. The master is the only node with the images. Each worker node runs
`n_workers` processes, and each process requests an image, preprocesses it,
runs Tesseract OCR on it and sends the text back. The master writes every
result to one `ocr_results.csv`.

| Node          | VM IP          | Files                       |
| ------------- | -------------- | --------------------------- |
| Master        | `10.20.201.40` | `master_node/` + `images/`  |
| Worker node 1 | `10.20.201.39` | `worker_node/`              |
| Worker node 2 | `10.20.201.41` | `worker_node/`              |

## Folder layout

```text
distributed_ocr/
├── README.md
├── requirements.txt         # Python packages for the worker VMs
├── .dockerignore
├── docker/                  # run all three nodes as containers on one PC
│   ├── docker-compose.yml
│   ├── Dockerfile.master
│   ├── Dockerfile.worker
│   └── run_in_docker.ps1
├── master_node/
│   ├── master.py            # image queue, task states, result collection, CSV
│   ├── master_config.txt    # image_dir, port
│   ├── socket_utils.py      # length-prefixed messages over TCP
│   ├── run_benchmark.py     # speedup / efficiency benchmark (1 vs 2 nodes)
│   ├── run_fault_test.py    # stops a worker node mid-run
│   ├── evaluate.py          # character accuracy against labels.txt
│   ├── labels.txt
│   └── images/              # the 100 dataset images (master only)
└── worker_node/
    ├── worker.py            # starts n_workers processes
    ├── worker_config.txt    # master_host, master_port, n_workers
    ├── socket_utils.py      # same file as on the master
    ├── preprocess.py        # median filter, opening, Otsu binarization
    ├── ocr.py               # tesserocr engine, one per process
    └── tessdata/eng.traineddata
```

## How it works

### Distribution (pull model)

Every message, including the raw image bytes, is a 4-byte big-endian length
followed by the data (`socket_utils.py`), so the receiver always reads a
whole message.

| Message                | Direction       | Meaning                                         |
| ---------------------- | --------------- | ----------------------------------------------- |
| `WAIT`, then `START`   | master → worker | wait until every expected process has connected |
| `REQ_TASK`             | worker → master | this process is free and wants one image        |
| `TASK:<file>` + bytes  | master → worker | the image's name, then its PNG bytes            |
| `RESULT:<file>\|<text>\|<ms>` | worker → master | extracted text and processing time on the worker |
| `SHUTDOWN`             | master → worker | every image is completed; exit                  |

Workers ask for an image only when they are free, so a faster node takes
more images. The processing time in the CSV is measured on the worker and
covers decoding the image, preprocessing and OCR. Network time is not
included.

### Synchronization

On the master (`master.py`), one thread handles each worker connection.
The threads share this state:

- `image_states`: every image is `PENDING`, `IN_PROGRESS` or `COMPLETED`.
- `image_results`: the first result received for each image.
- `worker_assignments`: which connection holds each `IN_PROGRESS` image.
- `completed_by`: which worker node returned each image.

One `threading.Lock` guards all of it. The rest of the coordination works
like this:

- `threading.Condition` (`state_changed`), built on that lock. A handler with
  nothing `PENDING` to hand out waits on it, and does not tell its worker to
  stop while other images are still `IN_PROGRESS`, because one of those may
  come back if its node fails. It is notified when images are reassigned and
  when the last image completes.
- `threading.Event start_event`: the main thread sets it once the expected
  number of worker processes has connected. Each handler waits on it before
  sending `START`.
- `threading.Event all_done_event`: set by the handler that records the last
  result. Waiting handlers then send `SHUTDOWN`.
- Results for an image that is already `COMPLETED` are ignored, so each image
  appears exactly once.
- The main thread joins every handler before it writes the CSV, so the CSV is
  written once, after all handlers have finished.

On each worker node (`worker.py`), the processes share no memory. Each one
has its own socket and its own Tesseract engine, so a node needs no lock. The
parent process only starts the children and joins them.

### Fault tolerance

The master notices a failed worker in two ways. If the worker disconnects,
`recv` returns nothing or the socket raises an error; this happens when a
process or node dies or is stopped with Ctrl+C. If the worker goes silent,
sending nothing for `WORKER_TIMEOUT` = 10 s after `START`, the socket times
out. The timeout catches a frozen node or a cut network, where no disconnect
ever arrives.

In both cases the handler's `finally` block calls `release_tasks()`. Under the
lock, every image that connection held goes back to `PENDING`, and
`notify_all()` wakes idle handlers so the surviving workers pick the images
up. A late result from the failed worker cannot create a duplicate. A new
worker can also connect during a run and is started immediately.

## Setup (every VM)

```bash
sudo apt update
sudo apt install -y python3 python3-pip python3-venv python3-full \
    tesseract-ocr libtesseract-dev libleptonica-dev pkg-config python3-dev
mkdir -p ~/msopesy && cd ~/msopesy
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt   # worker VMs; the master only needs the standard library
```

Copy the files into `~/msopesy` (scp, not a shared folder):

- Master VM: everything in `master_node/`, including `images/`.
- Each worker VM: everything in `worker_node/`, including `tessdata/`, plus `requirements.txt`.

Configuration (the same `worker_config.txt` on both worker nodes):

```text
# master_config.txt            # worker_config.txt
image_dir=/root/msopesy/images  master_host=10.20.201.40
port=5000                       master_port=5000
                                n_workers=2
```

## Running one job

On the master VM:

```bash
cd ~/msopesy && source venv/bin/activate
python3 master.py --workers 4      # total processes = 2 nodes x n_workers=2
```

On each worker VM:

```bash
cd ~/msopesy && source venv/bin/activate
python3 worker.py
```

The master starts the clock once all 4 processes have connected, by which
time their OCR engines are loaded. It prints its progress, how many
images each node completed and the total time, then writes `ocr_results.csv`
(`id, filename, text, processing_time_ms`). Every node then exits.

```bash
python3 evaluate.py --results ocr_results.csv --labels labels.txt
```

`evaluate.py` reports character accuracy; the project requires at least 50%.
On this dataset the pipeline reaches 94.15%.

## Fault-tolerance run

Allow SSH without a password from the master to both workers once:

```bash
ssh-keygen -t ed25519            # press Enter at every prompt
ssh-copy-id root@10.20.201.39
ssh-copy-id root@10.20.201.41
```

On the CCS cloud VMs, root password login is usually disabled, so
`ssh-copy-id` can fail with `Permission denied`. Add the key by hand instead
(see "SSH from the master to the workers" in the Proxmox section below).

To run it automatically, use `run_fault_test.py` on the master. It also saves
the output to `fault_test_log.txt`.

```bash
python3 run_fault_test.py                 # kills worker node 2 after 3 s
python3 run_fault_test.py --mode freeze   # freezes it; detected by the 10 s timeout
```

For a live demo, run it by hand: start `master.py --workers 4`, then
`python3 worker.py --delay 0.5` on both workers. `--delay` makes each process
wait 0.5 s after every image, so the run lasts about 15 seconds (about 20 if
a node is stopped). The wait is not counted in the processing time. Press
Ctrl+C on worker node 2 and the master prints `FAULT DETECTED`, then
`Reassigned ... back to PENDING`. Worker node 1 finishes the remaining
images, and the CSV still has each image exactly once.

## Benchmark

On the master, after the SSH setup above:

```bash
python3 run_benchmark.py                # 1 and 2 worker nodes, n_workers from the config
python3 run_benchmark.py --procs 1 2 4  # also vary processes per node
```

For every run, the script starts `master.py` and then `worker.py` on the
first n worker VMs over SSH, and reads the time the master reports from
`START` to the last result. Every node in a run uses the same `n_workers`,
and the script restores the original value afterwards. After one discarded
warm-up run, it repeats every configuration 5 times (`--runs`). The
configurations take turns, so any drift on the VMs affects each of them
equally. The benchmark stops if any run's CSV is missing an image, has a
duplicate, or differs from the warm-up text.

```text
S = T1 / Tn      E = S / n      (n = worker nodes; T1 and Tn use the same n_workers)
```

Output: `benchmark_results.csv` (mean, std dev, min, max, S and E per
configuration) and `benchmark_runs.csv` (every run, with images per node).
An existing `ocr_results.csv` is kept.

## Running on the CCS cloud (Proxmox)

The project also runs on three Ubuntu VMs on the CCS cloud, which is hosted on
Proxmox. The VMs use the addresses in the table at the top and need no Docker.
"Setup (every VM)" and "Running one job" above apply unchanged; this section
covers what is specific to the VMs.

### Before the first run

On the master (`10.20.201.40`):

```bash
cd ~/msopesy && cat master_config.txt     # image_dir=/root/msopesy/images, port=5000
ip a | grep 10.20.201                     # confirms this VM is 10.20.201.40
ls                                        # master.py, images/, run_fault_test.py, run_benchmark.py, evaluate.py, labels.txt
```

On each worker (`10.20.201.39`, `10.20.201.41`):

```bash
cd ~/msopesy && cat worker_config.txt     # master_host=10.20.201.40, master_port=5000, n_workers=2
ls                                        # worker.py, ocr.py, preprocess.py, socket_utils.py, tessdata/
```

The virtual environment must be at exactly `~/msopesy/venv` on both workers.
`run_fault_test.py` and `run_benchmark.py` start the workers over SSH with
`cd ~/msopesy && source venv/bin/activate`, and fail with
`venv/bin/activate: No such file or directory` if it is somewhere else. If it
was created elsewhere (for example `/root/venv`), link it:

```bash
ln -s /root/venv ~/msopesy/venv
```

Check both workers from the master, exactly as the scripts will run them:

```bash
for ip in 10.20.201.39 10.20.201.41; do
  ssh root@$ip "cd ~/msopesy && source venv/bin/activate && python3 -c 'import tesserocr; print(\"ok\")'"
done
```

Each should print `ok`.

### SSH from the master to the workers

`ssh-copy-id` only works if the worker accepts root password login. Ubuntu's
default (`PermitRootLogin prohibit-password`) rejects it, so it can fail even
with the right password. Add the key by hand from each worker's Proxmox console:

```bash
# on the master
ssh-keygen -t ed25519                  # press Enter at every prompt
cat ~/.ssh/id_ed25519.pub              # copy the whole line (public key only)

# on each worker, in the Proxmox console
mkdir -p ~/.ssh && chmod 700 ~/.ssh
echo "<paste the full public key line here>" >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

Test from the master. Both commands must print the worker's hostname without
asking for a password:

```bash
ssh -o PasswordAuthentication=no root@10.20.201.39 hostname
ssh -o PasswordAuthentication=no root@10.20.201.41 hostname
```

### Running on the VMs

For a manual run, start the master first. The workers connect to it and wait
for `START`.

```bash
# master
cd ~/msopesy && source venv/bin/activate
python3 master.py --workers 4

# each worker
cd ~/msopesy && source venv/bin/activate
python3 worker.py
```

`run_fault_test.py` and `run_benchmark.py` (run on the master) start the
master and the workers themselves over SSH, so do not start them by hand at
the same time. A worker started this way writes its output to
`~/msopesy/worker.log` on that worker, not to the console. The master's output
is saved to `fault_test_log.txt` and the benchmark CSVs.

```bash
python3 run_fault_test.py                 # kill mode
python3 run_fault_test.py --mode freeze   # freeze mode, caught by the 10 s timeout
python3 run_benchmark.py --procs 1 2 4
```

Leave the VMs idle while the benchmark runs, because other work distorts the
timings. After an interrupted or failed run, clean up before starting again:

```bash
pkill -f master.py
ssh root@10.20.201.39 "pkill -f worker.py"
ssh root@10.20.201.41 "pkill -f worker.py"
```

### Troubleshooting

- **Workers report `Connection refused`.** The master is not running yet, or
  `master_host` is wrong. From a worker, `nc -zv 10.20.201.40 5000` should
  succeed while the master is waiting.
- **The master waits forever.** Fewer processes connected than `--workers`.
  `--workers` must equal worker nodes x `n_workers`, and `n_workers` must match
  on both workers.
- **`Address already in use` on port 5000.** A master from an earlier run is
  still alive. Run `pkill -f master.py`.
- **`Permission denied (publickey)` from the scripts.** Passwordless SSH is
  not set up for that worker; repeat the SSH steps above.

## Running on Docker (one PC)

The spec allows a node to be a container. `docker/docker-compose.yml` starts
three containers on a private Docker network that uses the VMs' addresses, so
the code, config files and scripts are unchanged:

| Container    | Role          | IP             | Logical CPUs |
| ------------ | ------------- | -------------- | ------------ |
| `ocr-master` | master        | `10.20.201.40` | 8-11         |
| `ocr-hera`   | worker node 1 | `10.20.201.39` | 0-3          |
| `ocr-athena` | worker node 2 | `10.20.201.41` | 4-7          |

The containers share no volume or folder. Only the master's image contains
the images, the worker image holds only `worker_node/`, and results come out
with `docker cp`. Each node is pinned to its own 4 logical CPUs, so adding a
worker node adds CPUs as it would on separate machines. All three still share
one physical CPU and memory bus.

Requires Docker Desktop (WSL 2 backend, virtualization enabled in the BIOS).
From the repository root:

```powershell
docker compose -f distributed_ocr/docker/docker-compose.yml up -d --build
powershell -ExecutionPolicy Bypass -File distributed_ocr/docker/run_in_docker.ps1
```

`run_in_docker.ps1` sets up SSH from the master to both workers, runs the
full session on the master (`presentation/vm_session.sh`: both fault tests,
the benchmark, the final run and `evaluate.py`), and copies the results archive
to `results/`. Stop the containers with
`docker compose -f distributed_ocr/docker/docker-compose.yml down`.

## Results

### Docker run

From the Docker run in `results/results_20261204_1847/` (100 images, mean of
5 runs per configuration, T in seconds):

| Processes/node | Worker nodes | Mean T | Std dev | S = T1/Tn | E = S/n |
| -------------- | ------------ | ------ | ------- | --------- | ------- |
| 1              | 1            | 0.503  | 0.027   | 1.00      | 1.00    |
| 1              | 2            | 0.270  | 0.028   | 1.86      | 0.93    |
| 2              | 1            | 0.255  | 0.010   | 1.00      | 1.00    |
| 2              | 2            | 0.153  | 0.017   | 1.66      | 0.83    |
| 4              | 1            | 0.143  | 0.007   | 1.00      | 1.00    |
| 4              | 2            | 0.097  | 0.009   | 1.47      | 0.73    |

The optimal configuration is 2 worker nodes x 4 processes at 0.097 s. That is
S = 1.47 against one node with 4 processes, and about 5x faster than one node
with one process. The pull model split the images about 50/50.

Both fault-tolerance runs passed with all 100 images exactly once. Killing
worker node 2 reassigned 2 images and left a 74/26 split. Freezing it was
detected by the 10 s timeout, reassigned 2 images and left a 72/28 split.
Character accuracy is 94.15% (`evaluate_output.txt`).

### CCS cloud (Proxmox) run

From the CCS cloud run (`python3 run_benchmark.py --procs 1 2 4`, 100 images,
mean of 5 runs per configuration, T in seconds):

| Processes/node | Worker nodes | Mean T | Std dev | S = T1/Tn | E = S/n |
| -------------- | ------------ | ------ | ------- | --------- | ------- |
| 1              | 1            | 0.493  | 0.003   | 1.00      | 1.00    |
| 1              | 2            | 0.254  | 0.002   | 1.94      | 0.97    |
| 2              | 1            | 0.250  | 0.002   | 1.00      | 1.00    |
| 2              | 2            | 0.133  | 0.004   | 1.88      | 0.94    |
| 4              | 1            | 0.240  | 0.004   | 1.00      | 1.00    |
| 4              | 2            | 0.132  | 0.002   | 1.81      | 0.91    |

The optimal configuration is 2 worker nodes x 4 processes at 0.132 s. That is
S = 1.81 against one node with 4 processes, and about 3.7x faster than one node
with one process. Adding a second node gives E between 0.91 and 0.97 in every
case. Going from 2 to 4 processes per node barely helps (0.250 s to 0.240 s on
one node, 0.133 s to 0.132 s on two).

Fault-tolerance runs (kill and freeze): TBD. Record the number of images
reassigned, the per-node split and whether all 100 images appear exactly once
(`fault_test_log.txt`). Character accuracy: TBD (`evaluate.py`).

### Network note

The master and the workers set `TCP_NODELAY` on every connection. Without it,
Nagle's algorithm held back the image bytes that follow each `TASK` header
until a delayed ACK arrived, which added about 40 ms per image. One process
then took 4.5 s for 100 images instead of 0.5 s.
