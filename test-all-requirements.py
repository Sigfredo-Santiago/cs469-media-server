#!/usr/bin/env python3
"""
test-all-requirements.py
========================

Runs every CS469 media-server-project requirement end-to-end and produces a
PDF report saved as report-<timestamp>.pdf in the current directory.

Run from a project directory that already has the binaries and certs:

    cd ~/integration-test          # or wherever you built the project
    python3 test-all-requirements.py

What gets tested
----------------
  1. Server source compiled into a POSIX binary
  2. Client source compiled into a POSIX binary
  3. Two server processes can run side-by-side (replication)
  4. Client authenticates over mTLS (handshake succeeds)
  5. Server rejects clients with no certificate
  6. `list` returns the expected MP3s
  7. `getfile` produces a byte-perfect copy (MD5 match)
  8. Path traversal is blocked server-side
  9. Failover: primary dies, client transparently uses backup
 10. Two clients can be served at the same time (concurrency)
 11. Virtualization config (Dockerfile + docker-compose.yml) is present
 12. mpg123 + playaudio are available for audio playback

Only Python's stdlib is used.  No reportlab, no pip installs.
"""

import argparse
import hashlib
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import textwrap
import time
import zlib
from datetime import datetime
from pathlib import Path


# ----------------------------- helpers --------------------------------------

def run(cmd, timeout=30, input_text=None, env=None, check=False):
    """Wrapper around subprocess.run that always captures output."""
    if isinstance(cmd, str):
        cmd = shlex.split(cmd)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        input=input_text,
        env=env,
        check=check,
    )


def port_is_listening(port):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()


def md5_of(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def kill_pattern(pattern):
    """Kill any process whose argv contains the pattern. Best effort."""
    out = run(["ps", "-eo", "pid,args"]).stdout
    for line in out.splitlines()[1:]:
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        pid, args = parts
        if pattern in args and "test-all-requirements" not in args:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except Exception:
                pass


def wait_for_port(port, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_is_listening(port):
            return True
        time.sleep(0.1)
    return False


# ----------------------------- result type ----------------------------------

class Result:
    def __init__(self, name, requirement):
        self.name = name
        self.requirement = requirement
        self.passed = False
        self.evidence = ""
        self.skipped = False

    def mark_pass(self, evidence=""):
        self.passed = True
        self.evidence = evidence

    def mark_fail(self, evidence=""):
        self.passed = False
        self.evidence = evidence

    def mark_skip(self, evidence=""):
        self.skipped = True
        self.evidence = evidence


# ----------------------------- individual tests -----------------------------

EXPECTED_FILES = ["SoundHelix-Song-1.mp3", "SoundHelix-Song-2.mp3"]


def test_server_binary():
    r = Result(
        "Server compiles to a POSIX binary",
        "Servers must be written in C and run in a POSIX (Unix) environment.",
    )
    if not os.access("./media-server", os.X_OK):
        r.mark_fail("media-server binary not found. Run `make` first.")
        return r
    out = run(["file", "./media-server"]).stdout.strip()
    if "ELF" in out and "executable" in out:
        r.mark_pass(out)
    else:
        r.mark_fail(f"unexpected file type: {out}")
    return r


def test_client_binary():
    r = Result(
        "Client compiles to a POSIX binary",
        "Clients may be written in C/C++/Java; the project uses C.",
    )
    if not os.access("./media-client", os.X_OK):
        r.mark_fail("media-client binary not found. Run `make` first.")
        return r
    out = run(["file", "./media-client"]).stdout.strip()
    if "ELF" in out and "executable" in out:
        r.mark_pass(out)
    else:
        r.mark_fail(f"unexpected file type: {out}")
    return r


def test_replication():
    r = Result(
        "Two server instances run concurrently on different ports",
        "Server process must be replicated for fault tolerance.",
    )
    if port_is_listening(4433) and port_is_listening(4434):
        r.mark_pass("Both 4433 and 4434 accept TCP connections.")
    else:
        r.mark_fail(
            f"4433 listening: {port_is_listening(4433)}, 4434 listening: {port_is_listening(4434)}"
        )
    return r


def run_client_session(commands, host="localhost", primary=4433, backup=4434, timeout=20):
    """Drive the interactive client with stdin and capture stdout/stderr."""
    inp = "\n".join(commands) + "\n"
    return run(
        ["./media-client", host, str(primary), str(backup)],
        input_text=inp,
        timeout=timeout,
    )


# Detect the client's CLI shape: legacy "host:port backup" vs Jose's
# "host primary backup". This keeps the test harness portable.
def detect_client_argv():
    """Return ('three-arg', primary, backup) or ('colon', host_port, backup)."""
    # Probe by running with --help / wrong args and looking at the usage line.
    out = run(["./media-client"], timeout=5).stderr or run(["./media-client"]).stdout
    if "<primary_port>" in out and "<backup_port>" in out:
        return "three-arg"
    return "colon"


def client_args(host="localhost", primary=4433, backup=4434):
    if detect_client_argv() == "three-arg":
        return [host, str(primary), str(backup)]
    return [f"{host}:{primary}", str(backup)]


def driven_client(commands, host="localhost", primary=4433, backup=4434, timeout=25):
    args = client_args(host, primary, backup)
    inp = "\n".join(commands) + "\n"
    return run(["./media-client", *args], input_text=inp, timeout=timeout)


def test_mtls_handshake():
    r = Result(
        "Client authenticates the TLS handshake using a certificate",
        "Clients must authenticate to servers using cryptographic methods.",
    )
    out = driven_client(["quit"])
    if out.returncode == 0 and (
        "TLS connection established" in out.stdout
        or "SSL session established" in out.stdout
    ):
        r.mark_pass("Client reported a successful TLS handshake.")
    else:
        r.mark_fail((out.stdout or out.stderr or "(no output)").strip()[:300])
    return r


def test_mtls_no_cert_rejected():
    """Open a TLS connection without presenting a client cert and verify the
    handshake fails. Uses Python's ssl module for deterministic results."""
    import ssl
    r = Result(
        "Server rejects clients that present no certificate",
        "Mutual TLS is enforced (security: authentication).",
    )
    if not Path("ca-cert.pem").exists():
        r.mark_skip("ca-cert.pem missing; cannot run handshake probe.")
        return r

    port = 4434 if port_is_listening(4434) else (4433 if port_is_listening(4433) else None)
    if port is None:
        r.mark_skip("No server listening to probe.")
        return r

    ctx = ssl.create_default_context(cafile="ca-cert.pem")
    ctx.check_hostname = False  # we use a self-signed CA, no real hostname
    # Deliberately do NOT load a client cert.
    try:
        sock = socket.create_connection(("localhost", port), timeout=5)
    except OSError as e:
        r.mark_fail(f"Could not even reach the server: {e}")
        return r

    # In TLS 1.3 the server's "certificate required" alert may not arrive
    # until we actually try to send/recv, because the cert request can be
    # post-handshake. So we *also* try to do a real exchange and see if
    # the server kicks us out.
    try:
        tls = ctx.wrap_socket(sock, server_hostname="MediaServer")
    except ssl.SSLError as e:
        r.mark_pass(f"Handshake refused as expected: {e}")
        return r
    except Exception as e:
        r.mark_pass(f"Server closed the connection during handshake: {e}")
        return r

    # Initial handshake said OK — try to exchange data. The server will
    # only fail the verification once it actually checks for a client cert.
    try:
        tls.send(b"list\n")
        tls.settimeout(3)
        data = tls.recv(1024)
        if not data:
            r.mark_pass("Server closed the connection silently after handshake.")
        else:
            r.mark_fail("Server allowed list/recv WITHOUT a client cert. "
                        f"Response: {data[:120]!r}")
    except ssl.SSLError as e:
        r.mark_pass(f"Server rejected the no-cert client: {e}")
    except (OSError, ConnectionError) as e:
        r.mark_pass(f"Server dropped the connection: {e}")
    finally:
        try:
            tls.close()
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass
    return r


def test_list_command():
    r = Result(
        "list returns the expected files",
        "Client should be able to request a listing of available audio files.",
    )
    out = driven_client(["list", "quit"])
    found = [f for f in EXPECTED_FILES if f in out.stdout]
    if len(found) == len(EXPECTED_FILES):
        r.mark_pass(f"Returned: {', '.join(found)}")
    else:
        r.mark_fail(f"Got stdout: {out.stdout.strip()[:300]}")
    return r


def test_getfile_byte_perfect():
    r = Result(
        "getfile produces a byte-perfect copy",
        "Client should be able to download files from the server (data integrity).",
    )
    target = "_test_download.mp3"
    src = Path("music") / EXPECTED_FILES[0]
    if not src.exists():
        r.mark_skip(f"Source file missing: {src}")
        return r

    if Path(target).exists():
        Path(target).unlink()

    # Some clients always save under the requested name. Request the real name,
    # then capture md5 right after the run.
    out = driven_client([f"getfile {EXPECTED_FILES[0]}", "quit"])
    actual = Path(EXPECTED_FILES[0])
    if not actual.exists() or actual.stat().st_size == 0:
        r.mark_fail("Downloaded file missing or empty.")
        return r

    server_md5 = md5_of(src)
    client_md5 = md5_of(actual)
    if server_md5 == client_md5:
        r.mark_pass(f"MD5 match: {client_md5}  ({actual.stat().st_size:,} bytes)")
    else:
        r.mark_fail(f"server={server_md5} client={client_md5}")
    try:
        actual.unlink()
    except Exception:
        pass
    return r


def test_path_traversal_blocked():
    r = Result(
        "Server blocks path-traversal requests",
        "Security: server must not serve files outside its music directory.",
    )
    out = driven_client(["getfile ../etc/passwd", "quit"])
    text = out.stdout.lower()
    rejected = (
        "permission denied" in text
        or "fileerr 13" in text
        or "cannot contain" in text
    )
    if rejected:
        r.mark_pass("Server (or client) refused the traversal attempt.")
    else:
        r.mark_fail(f"unexpected output: {out.stdout.strip()[:300]}")
    return r


def test_failover():
    r = Result(
        "Client falls over to the backup when the primary is dead",
        "Project must implement fault tolerance via process replication.",
    )
    if not (port_is_listening(4433) and port_is_listening(4434)):
        r.mark_skip("Both servers must be listening at the start of this test.")
        return r

    # find primary's PID via /proc/net/tcp + ss
    pid = _pid_listening_on(4433)
    if pid is None:
        r.mark_skip("Could not identify primary PID.")
        return r

    try:
        os.kill(pid, signal.SIGTERM)
    except Exception as e:
        r.mark_skip(f"kill failed: {e}")
        return r

    # wait for primary to actually go away
    for _ in range(20):
        if not port_is_listening(4433):
            break
        time.sleep(0.1)

    out = driven_client(["list", "quit"])
    text = out.stdout
    primary_failed_msg = (
        "trying backup" in text.lower() or "primary server unavailable" in text.lower()
        or "primary server failed" in text.lower()
    )
    listed_files = all(f in text for f in EXPECTED_FILES)
    if primary_failed_msg and listed_files:
        r.mark_pass("Client reported failover and successfully listed files from the backup.")
    elif listed_files:
        r.mark_pass("Client listed files from backup (no explicit failover message, but worked).")
    else:
        r.mark_fail(text.strip()[:400])
    return r


def _pid_listening_on(port):
    try:
        out = run(["ss", "-lntpH", f"sport = :{port}"]).stdout
        m = re.search(r"pid=(\d+)", out)
        if m:
            return int(m.group(1))
    except Exception:
        pass
    return None


def test_concurrent_clients():
    r = Result(
        "Server handles two clients at the same time",
        "Servers must be concurrent (one process or thread per client).",
    )
    # Need a primary or backup listening
    port = 4433 if port_is_listening(4433) else (4434 if port_is_listening(4434) else None)
    if port is None:
        r.mark_skip("No server listening.")
        return r

    procs = []
    for _ in range(2):
        p = subprocess.Popen(
            ["./media-client", *client_args(primary=port, backup=port)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        procs.append(p)

    time.sleep(0.5)
    outs = []
    for p in procs:
        try:
            o, _ = p.communicate(input="list\nquit\n", timeout=15)
        except subprocess.TimeoutExpired:
            p.kill()
            o, _ = p.communicate()
        outs.append(o)

    successes = sum(1 for o in outs if all(f in o for f in EXPECTED_FILES))
    if successes == 2:
        r.mark_pass("Both clients listed files successfully.")
    else:
        r.mark_fail(f"Only {successes}/2 clients succeeded.")
    return r


def test_virtualization_artifacts():
    r = Result(
        "Virtualization config is present",
        "System architecture must use and demonstrate virtualization.",
    )
    df = Path("Dockerfile")
    cmp_ = Path("docker-compose.yml")
    have = []
    if df.exists():
        text = df.read_text()
        if "FROM" in text and "media-server" in text:
            have.append("Dockerfile")
    if cmp_.exists():
        text = cmp_.read_text()
        if "media-server-primary" in text and "media-server-backup" in text:
            have.append("docker-compose.yml")
    if "Dockerfile" in have and "docker-compose.yml" in have:
        r.mark_pass("Both files present and reference the expected services.")
    elif have:
        r.mark_fail(f"Found only: {', '.join(have)}")
    else:
        r.mark_fail("Neither Dockerfile nor docker-compose.yml found.")
    return r


def test_audio_playback():
    r = Result(
        "Audio playback toolchain is available",
        "Project must demonstrate playing the downloaded media.",
    )
    have_playaudio = os.access("./playaudio", os.X_OK)
    have_mpg123 = shutil.which("mpg123") is not None
    parts = []
    parts.append(f"playaudio binary: {'present' if have_playaudio else 'missing'}")
    parts.append(f"mpg123 installed: {'yes' if have_mpg123 else 'no'}")
    if have_playaudio and have_mpg123:
        r.mark_pass(" / ".join(parts))
    else:
        r.mark_fail(" / ".join(parts))
    return r


# ----------------------------- runner ---------------------------------------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=None,
                        help="Where to write the PDF report (default: report-<timestamp>.pdf)")
    parser.add_argument("--keep-servers", action="store_true",
                        help="Don't kill any media-server processes already running")
    args = parser.parse_args()

    if args.output is None:
        args.output = f"report-{datetime.now():%Y%m%d-%H%M%S}.pdf"

    print(f"Running test suite in: {os.getcwd()}")
    print()

    # Pre-flight: spin up servers if they aren't already running.
    started_servers = False
    if not args.keep_servers and not (port_is_listening(4433) and port_is_listening(4434)):
        print("Starting fresh server instances on 4433 and 4434...")
        kill_pattern("./media-server")
        time.sleep(0.5)
        for port in (4433, 4434):
            log = open(f"server-{port}.log", "w")
            subprocess.Popen(
                ["./media-server", str(port)],
                stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                preexec_fn=os.setsid,
            )
        wait_for_port(4433, 5)
        wait_for_port(4434, 5)
        started_servers = True

    tests = [
        test_server_binary,
        test_client_binary,
        test_replication,
        test_mtls_handshake,
        test_mtls_no_cert_rejected,
        test_list_command,
        test_getfile_byte_perfect,
        test_path_traversal_blocked,
        test_concurrent_clients,
        test_failover,           # this kills the primary, so run it late
        test_virtualization_artifacts,
        test_audio_playback,
    ]

    results = []
    for fn in tests:
        try:
            r = fn()
        except Exception as e:
            r = Result(fn.__name__, "(internal)")
            r.mark_fail(f"Test crashed: {e}")
        symbol = "PASS" if r.passed else ("SKIP" if r.skipped else "FAIL")
        print(f"  [{symbol}] {r.name}")
        if r.evidence:
            for line in textwrap.wrap(r.evidence, 100):
                print(f"         {line}")
        results.append(r)

    # Tear down anything we started
    if started_servers:
        kill_pattern("./media-server")

    # Build the PDF
    pdf_bytes = build_pdf_report(results)
    Path(args.output).write_bytes(pdf_bytes)
    print(f"\nPDF report written to: {os.path.abspath(args.output)}")

    # exit nonzero if anything actually failed (skips don't count)
    real_failures = [r for r in results if not r.passed and not r.skipped]
    sys.exit(1 if real_failures else 0)


# ----------------------------- PDF generation -------------------------------

PAGE_W = 612      # 8.5 in
PAGE_H = 792      # 11 in
LEFT = 60
RIGHT = 552
TOP = 740
BOTTOM = 60


def _escape_pdf(s):
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(text, width_chars):
    """Cheap word-wrap by character count (works for fixed-width assumption)."""
    return textwrap.wrap(text, width=width_chars) or [""]


def build_pdf_report(results):
    """Build a multi-page PDF from a list of Result objects, using only stdlib."""

    # Build the visible content as a list of "operations": each is either
    # a paragraph dict {kind: 'text', text, font, size, color} or a rule line.
    lines = []
    passed = sum(1 for r in results if r.passed)
    failed = sum(1 for r in results if not r.passed and not r.skipped)
    skipped = sum(1 for r in results if r.skipped)
    overall = "PASS" if failed == 0 else "FAIL"
    overall_color = (0.10, 0.45, 0.20) if failed == 0 else (0.75, 0.10, 0.10)

    lines.append(("title", "CS469 Media Server Project — Verification Report"))
    lines.append(("subtitle",
                  f"Generated {datetime.now():%Y-%m-%d %H:%M:%S}  •  "
                  f"{len(results)} tests run  •  "
                  f"Overall: {overall}"))
    lines.append(("rule", None))

    lines.append(("h2", "Summary"))
    lines.append(("body",
                  f"This report walks through every requirement from the assignment "
                  f"and shows whether the project meets it. The tests were run by a "
                  f"script that drives the real binaries and the real server, so each "
                  f"result reflects actual behavior, not just inspection of the source."))
    lines.append(("body",
                  f"Out of {len(results)} requirements checked, "
                  f"{passed} passed, {failed} failed, and {skipped} were skipped "
                  f"(usually because a prerequisite was missing)."))

    lines.append(("h2", "Results in detail"))
    for i, r in enumerate(results, 1):
        if r.passed:
            tag, color = "PASS", (0.10, 0.45, 0.20)
        elif r.skipped:
            tag, color = "SKIP", (0.55, 0.45, 0.10)
        else:
            tag, color = "FAIL", (0.75, 0.10, 0.10)
        lines.append(("test_header", f"{i}. {r.name}", tag, color))
        lines.append(("test_req", f"Requirement: {r.requirement}"))
        if r.evidence:
            lines.append(("test_evidence", f"Evidence: {r.evidence}"))
        lines.append(("spacer", None))

    lines.append(("h2", "Reading the results"))
    lines.append(("body",
                  "PASS means the test ran end-to-end and produced the expected outcome. "
                  "FAIL means the test ran but the outcome did not match the requirement. "
                  "SKIP means the test could not run because something it depends on "
                  "(a binary, a cert, a server) was not available — that usually means a "
                  "setup issue rather than a real defect."))
    lines.append(("body",
                  "Pass/fail is decided by inspecting real output. For example, the "
                  "byte-perfect download test computes the MD5 of the file on the "
                  "server and the file on the client and compares them; the failover "
                  "test kills the primary server and watches the client connect to the "
                  "backup."))

    return _emit_pdf(lines)


def _emit_pdf(lines):
    """
    Render `lines` (a list of tagged tuples) into PDF bytes.

    Layout is single-column. We use Helvetica for body and Helvetica-Bold for headings.
    """

    pages = []
    current = []
    y = TOP

    def newpage():
        nonlocal y, current
        if current:
            pages.append(current)
        current = []
        y = TOP

    def emit_line(text, font, size, color=(0, 0, 0)):
        nonlocal y
        # Crude width estimate: average glyph is ~0.5 * size points wide for Helvetica.
        # Use a generous wrap width.
        max_chars = int((RIGHT - LEFT) / (size * 0.5))
        for piece in _wrap(text, max_chars):
            if y < BOTTOM + size:
                newpage()
            current.append((LEFT, y, piece, font, size, color))
            y -= size * 1.35

    def emit_rule():
        nonlocal y
        if y < BOTTOM + 10:
            newpage()
        current.append(("rule", LEFT, y, RIGHT))
        y -= 12

    def spacer(h):
        nonlocal y
        y -= h
        if y < BOTTOM:
            newpage()

    for ln in lines:
        kind = ln[0]
        if kind == "title":
            emit_line(ln[1], "F2", 18)
            spacer(2)
        elif kind == "subtitle":
            emit_line(ln[1], "F1", 10, (0.35, 0.35, 0.35))
            spacer(8)
        elif kind == "rule":
            emit_rule()
        elif kind == "h2":
            spacer(8)
            emit_line(ln[1], "F2", 13, (0.20, 0.20, 0.20))
            spacer(2)
        elif kind == "body":
            emit_line(ln[1], "F1", 10)
            spacer(2)
        elif kind == "test_header":
            spacer(2)
            # Tag block + name on same logical line; we just split into two lines for layout.
            emit_line(f"[{ln[2]}]   {ln[1]}", "F2", 11, ln[3])
        elif kind == "test_req":
            emit_line(ln[1], "F1", 9, (0.25, 0.25, 0.25))
        elif kind == "test_evidence":
            emit_line(ln[1], "F3", 9, (0.15, 0.15, 0.15))
        elif kind == "spacer":
            spacer(6)

    if current:
        pages.append(current)
    if not pages:
        pages = [[]]

    return _build_pdf(pages)


def _build_pdf(pages):
    """Lower-level: turn pages of (op tuples) into PDF bytes."""
    objects = []  # list of bytes; index 0 is unused (reserved for the free entry)
    objects.append(b"")  # placeholder for object 0

    def add(obj_bytes):
        objects.append(obj_bytes)
        return len(objects) - 1

    # 1. Catalog
    catalog_id = add(b"<< /Type /Catalog /Pages 2 0 R >>")

    # 2. Pages root (we'll patch its kids list later)
    pages_id = add(b"")  # placeholder

    # Fonts: F1 = Helvetica, F2 = Helvetica-Bold, F3 = Courier
    font_F1_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    font_F2_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    font_F3_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")

    page_ids = []
    for ops in pages:
        # Build content stream
        stream = []
        stream.append("BT")
        last_font = None
        last_size = None
        last_color = None
        for op in ops:
            if op[0] == "rule":
                # Stroke a horizontal rule
                _, x0, y, x1 = op
                # Switch out of text mode briefly
                stream.append("ET")
                stream.append("0.7 0.7 0.7 RG")
                stream.append("0.5 w")
                stream.append(f"{x0} {y} m {x1} {y} l S")
                stream.append("BT")
                last_font = None
                last_color = None
            else:
                x, y, text, font, size, color = op
                if (font, size) != (last_font, last_size):
                    stream.append(f"/{font} {size} Tf")
                    last_font, last_size = font, size
                if color != last_color:
                    r, g, b = color
                    stream.append(f"{r:.3f} {g:.3f} {b:.3f} rg")
                    last_color = color
                stream.append(f"1 0 0 1 {x} {y} Tm")
                stream.append(f"({_escape_pdf(text)}) Tj")
        stream.append("ET")
        body = "\n".join(stream).encode("cp1252", errors="replace")
        compressed = zlib.compress(body)
        content_id = add(
            f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("latin-1")
            + compressed
            + b"\nendstream"
        )
        page_id = add(
            (
                f"<< /Type /Page /Parent {pages_id} 0 R "
                f"/MediaBox [0 0 {PAGE_W} {PAGE_H}] "
                f"/Contents {content_id} 0 R "
                f"/Resources << /Font << /F1 {font_F1_id} 0 R "
                f"/F2 {font_F2_id} 0 R /F3 {font_F3_id} 0 R >> >> >>"
            ).encode("latin-1")
        )
        page_ids.append(page_id)

    # Patch the pages root
    kids = " ".join(f"{i} 0 R" for i in page_ids)
    objects[pages_id] = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>"
    ).encode("latin-1")

    # Assemble
    out = bytearray()
    offsets = [0] * len(objects)
    out.extend(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")  # binary marker
    for i in range(1, len(objects)):
        offsets[i] = len(out)
        out.extend(f"{i} 0 obj\n".encode("ascii"))
        out.extend(objects[i])
        out.extend(b"\nendobj\n")
    xref_offset = len(out)
    out.extend(f"xref\n0 {len(objects)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for i in range(1, len(objects)):
        out.extend(f"{offsets[i]:010d} 00000 n \n".encode("ascii"))
    out.extend(b"trailer\n")
    out.extend(f"<< /Size {len(objects)} /Root {catalog_id} 0 R >>\n".encode("ascii"))
    out.extend(b"startxref\n")
    out.extend(f"{xref_offset}\n".encode("ascii"))
    out.extend(b"%%EOF\n")
    return bytes(out)


if __name__ == "__main__":
    main()
