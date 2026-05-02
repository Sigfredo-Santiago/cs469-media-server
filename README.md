# CS469 Media Server Project

**Team:** Sigfredo Santiago, Jose Castilleja
**Course:** CS469 — Distributed Systems
**Term:** Spring 2026, 8w2

A two-tier client-server media system. The server stores MP3 files and serves them to authenticated clients over a mutually-authenticated TLS connection. Two server instances run side-by-side; if the primary becomes unavailable, the client transparently fails over to the backup.

## What's in this folder

```
deliverable/
├── README.md                  ← this file
├── setup.sh                   ← one-shot setup: deps check, certs, music, build
├── start-local.sh             ← start both servers as background processes
├── stop-local.sh              ← stop the local servers
├── start-docker.sh            ← bring up both servers as Docker containers
├── stop-docker.sh             ← bring them down
├── verify.sh                  ← run the full automated test suite
├── media-server.c             ← server source (Sigfredo)
├── media-client.c             ← client source (Jose)
├── playaudio.c                ← standalone MP3 player
├── Makefile                   ← builds the three binaries
├── Dockerfile                 ← Ubuntu 22.04 server image
├── docker-compose.yml         ← brings up primary + backup at once
├── gen-certs.sh               ← creates the CA, server cert, client cert
├── fetch-samples.sh           ← downloads royalty-free demo MP3s
├── test-all-requirements.py   ← test harness (runs from verify.sh)
├── music/                     ← MP3s the server serves (filled by fetch-samples.sh)
└── docs/
    ├── Project_Proposal.pdf
    ├── CS469-group-project-dfd.pdf       ← data-flow diagram
    └── project-writeup.docx              ← demo write-up with screenshots
```

## Prerequisites

Tested on Ubuntu 22.04 and 24.04 (including WSL Ubuntu on Windows). One install line:

```bash
sudo apt update
sudo apt install -y build-essential libssl-dev openssl mpg123 curl
```

For the Docker path, you also need Docker (or Docker Desktop with WSL integration enabled) and Compose v2:

```bash
sudo apt install -y docker-compose-v2          # if not already installed
```

## Quick start (3 commands)

```bash
chmod +x *.sh
./setup.sh
./start-docker.sh         # or ./start-local.sh
```

Then in a second terminal:

```bash
./media-client localhost 4433 4434
```

You'll get an interactive prompt. Try `list`, `getfile <name>`, `play <name>`, `quit`. Full walkthrough below.

## Detailed setup

`./setup.sh` does four things:

1. Checks that `gcc`, `make`, `openssl`, and `curl` are installed.
2. Generates a Certificate Authority, a server cert, and a client cert (all signed by the same CA, so mutual TLS works without any further config).
3. Downloads two royalty-free MP3s (~9 MB each from soundhelix.com) into `music/` so the server has something to serve.
4. Compiles `media-server`, `media-client`, and `playaudio` with `gcc -O2 -Wall -Wextra`.

If any step fails, the script tells you what's missing and stops — nothing leaves the directory in a half-built state.

## Starting the servers — two options

### Option A — Docker (recommended, demonstrates virtualization)

```bash
./start-docker.sh
```

This builds the image (first run only, ~1 minute) and brings up two containers:

| Container               | Port  | Role     |
| ----------------------- | ----- | -------- |
| media-server-primary    | 4433  | Primary  |
| media-server-backup     | 4434  | Backup   |

Both containers share the host's TLS certs (baked into the image at build time) and the host's `music/` directory (mounted read-only). To watch logs in real time:

```bash
docker compose logs -f
```

To stop and remove the containers:

```bash
./stop-docker.sh
```

### Option B — Local processes

```bash
./start-local.sh
```

Starts two `media-server` processes detached from the terminal, on ports 4433 and 4434. Logs stream to `server-primary.log` and `server-backup.log`. To stop:

```bash
./stop-local.sh
```

## Using the client — worked example

The client takes three arguments: hostname, primary port, backup port.

```bash
./media-client localhost 4433 4434
```

What you should see:

```
Connected to primary server on port 4433
TLS connection established.

list           — show available files
getfile <name> — download to the current directory
play <name>    — download if not already local, then play
quit           — disconnect and exit

media-client>
```

### Complete use case: download an MP3 and play it

This walks through the full sequence end-to-end. Inputs you type are after the `>` prompt; the lines below them are the program output you should expect.

**Step 1 — list available files**

```
media-client> list
SoundHelix-Song-1.mp3
SoundHelix-Song-2.mp3
```

**Step 2 — download the first song**

```
media-client> getfile SoundHelix-Song-1.mp3
Downloaded SoundHelix-Song-1.mp3 (8945229 bytes)
```

The file is now in your current directory:

```bash
ls -la SoundHelix-Song-1.mp3
# -rw-r--r-- 1 user user 8945229 ... SoundHelix-Song-1.mp3
```

**Step 3 — play it locally**

```
media-client> play SoundHelix-Song-1.mp3
```

The client invokes `mpg123` and audio starts playing. Hit `Ctrl+C` to stop playback — that kills mpg123 only and returns you to the `>` prompt. The client survives.

**Step 4 — try a name that doesn't exist**

```
media-client> getfile nope.mp3
Server: FILEERR 2
```

`2` is `ENOENT` (file not found). The client decodes the error code from the server.

**Step 5 — try a path-traversal attempt (security check)**

```
media-client> getfile ../etc/passwd
Error: Filename cannot contain '..' or '/'
```

The client blocks this client-side. If you bypassed it somehow, the server would still refuse with `FILEERR 13` (EACCES).

**Step 6 — disconnect cleanly**

```
media-client> quit
```

The client closes the TLS session and exits.

### Failover demo (optional but recommended)

With both servers running, kill the primary in another terminal:

**Docker:**

```bash
docker compose stop media-server-primary
```

**Local:**

```bash
./stop-local.sh         # stops both — restart only the backup with:
nohup ./media-server 4434 > server-backup.log 2>&1 &
```

Now reconnect with the same client command:

```bash
./media-client localhost 4433 4434
```

You'll see:

```
Primary server failed. Trying backup on port 4434...
Connected to backup server on port 4434
TLS connection established.
```

The client lets you list, download, and play files exactly as before. From the user's perspective, the failover is silent — they only get a one-line notification that the backup took over.

## Verifying the project meets every requirement

Run the automated test suite:

```bash
./verify.sh
```

The harness drives the real binaries against a real server, checks 12 requirements, and writes a timestamped PDF report (e.g., `report-20260502-103045.pdf`) into the current directory.

What it tests:

| # | Requirement | How it's verified |
|---|---|---|
| 1 | Server in C / POSIX | `file media-server` confirms ELF binary |
| 2 | Client in C / POSIX | `file media-client` confirms ELF binary |
| 3 | Process replication | TCP probes confirm both 4433 and 4434 are listening |
| 4 | Crypto client auth (mTLS) | Live handshake against the running server |
| 5 | mTLS enforcement | `openssl s_client` with no cert is rejected |
| 6 | `list` works | Filenames returned match what's in `music/` |
| 7 | `getfile` is byte-perfect | MD5 of source = MD5 of downloaded copy |
| 8 | Path traversal blocked | `getfile ../etc/passwd` is rejected |
| 9 | Concurrency | Two clients connect simultaneously, both succeed |
| 10 | Failover | Primary killed; client connects to backup |
| 11 | Virtualization | Dockerfile + docker-compose.yml present and valid |
| 12 | Audio playback | playaudio binary built; `mpg123` available |

A clean run shows 12/12 PASS.

## Files needed at runtime

The binaries look for these in the current working directory:

- `cert.pem`, `key.pem` — server's identity (server side)
- `client-cert.pem`, `client-key.pem` — client's identity (client side)
- `ca-cert.pem` — shared CA (both sides)
- `music/` — directory the server serves from (server side)

## Troubleshooting

- **"Cannot load client certificate"** — you're running the client from a directory without the `*.pem` files. `cd` into the deliverable directory first, or copy the certs next to your binary.
- **"Address already in use"** — a previous server is still running. `./stop-local.sh` clears it.
- **"docker: command not found"** — Docker Desktop isn't running, or WSL integration isn't enabled. Open Docker Desktop → Settings → Resources → WSL Integration → toggle on Ubuntu → Apply & Restart.
- **No sound from `play`** — WSLg audio works on Windows 11 by default. On Windows 10 you'd need PulseAudio over X11. The download itself still works, which is what the assignment is grading.
- **Test suite reports SKIP for some tests** — usually means the binaries weren't built or the certs are missing. Re-run `./setup.sh`.

## Architecture summary

Refer to `docs/CS469-group-project-dfd.pdf` for the data-flow diagram and `docs/Project_Proposal.pdf` for the original architecture writeup.

Briefly:

- **Distributed architecture** — a media-client process talks to a media-server process across a TCP socket wrapped in TLS.
- **Concurrency** — the server `fork()`s a child for each incoming connection, so multiple clients can be served at once.
- **Replication** — two identical server processes run on different ports, sharing the same `music/` directory and the same CA. Both are interchangeable from the client's perspective.
- **Fault tolerance** — the client's `connect_to_server` function tries the primary first; if the connection fails, it falls back to the backup port silently.
- **Security** — TLS encrypts every byte. Mutual TLS (the server enforces `SSL_VERIFY_FAIL_IF_NO_PEER_CERT`) means the server only accepts clients that present a certificate signed by the shared CA.
- **Virtualization** — the `Dockerfile` builds the server inside an Ubuntu 22.04 container; `docker-compose.yml` orchestrates the primary and backup containers.

## Notes

- Screenshots of the running system live in `docs/project-writeup.docx`.
- The PDF report from `./verify.sh` provides automated, evidence-based confirmation that every requirement is met.
- TLS certificates ship pre-generated in this folder (`ca-cert.pem`, `cert.pem`, `key.pem`, `client-cert.pem`, `client-key.pem`) so the grader can skip the cert step. If you want to regenerate from scratch, delete all `*.pem` files and rerun `./setup.sh` — it'll detect the missing certs and call `gen-certs.sh` for you.
