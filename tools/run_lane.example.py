"""Example lane runner: runs ONE agent command with a hard timeout, logs its output, kills the whole process tree.

The driver calls it through wrightcrew.config.json "runner", for example:
  python tools/run_lane.example.py --timeout 14400 --log <log> --launch <launch.txt> -- pi -p --mode json --provider local --model M --tools T

The launch text (the task, plus shell safety) is passed to the agent on stdin, as UTF-8 (a Python agent must read it so:
Windows would use the code page). Adapt the command after `--` to your agent
CLI: some take the prompt as an argument instead, which you can do with a wrapper or `@file` syntax.
Use `--mode json` for `pi` and never leave stdin open: `pi -p` with an open stdin hangs silently, and text mode loses the
partial work of a cut-off run (L-40). Here stdin is the launch file, so it reaches EOF. Summarise the log with `tools/lane_summary.py`.
Exit code = the agent's exit code, 124 on timeout (L-21: the whole tree is killed, not just the top process), or
127 when the agent command could not be started at all; the reason is written into the log as "=== RUNNER ERROR" and the
driver shows it as "runner could not start the agent". On Windows the command is resolved with shutil.which first, so an
npm-style `pi.cmd` shim starts. On Linux/macOS the agent runs in its own session; the runner turns SIGTERM/SIGHUP into a
tree kill of that session, and the driver sends SIGTERM to the runner before SIGKILL, so a STOP ends the agent too.
"""
import argparse, os, shutil, signal, subprocess, sys, time

def kill_tree(p):
    if p.poll() is not None: return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    else:
        try: os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except OSError: pass

def _on_signal(signum, frame):
    raise KeyboardInterrupt   # handled below: kill the agent's tree, then exit

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=int, required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--launch", required=True)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    if not cmd: sys.exit("no agent command after --")
    kw = {}
    if os.name != "nt":
        kw["start_new_session"] = True
        signal.signal(signal.SIGTERM, _on_signal); signal.signal(signal.SIGHUP, _on_signal)
    else: kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    with open(a.launch, "rb") as stdin, open(a.log, "ab") as log:
        log.write(f"\n=== lane start {time.strftime('%Y-%m-%d %H:%M:%S')} cmd={cmd!r}\n".encode()); log.flush()
        exe = shutil.which(cmd[0])   # B1: Windows cannot start `pi` without its .cmd extension; which() applies PATHEXT
        if exe is None:
            log.write(f"=== RUNNER ERROR: could not start the agent: command {cmd[0]!r} not found on PATH\n".encode())
            sys.exit(127)
        try:
            p = subprocess.Popen([exe] + cmd[1:], stdin=stdin, stdout=log, stderr=subprocess.STDOUT, **kw)
        except OSError as e:
            log.write(f"=== RUNNER ERROR: could not start the agent: {e}\n".encode())
            sys.exit(127)
        try:
            rc = p.wait(timeout=a.timeout)
        except subprocess.TimeoutExpired:
            kill_tree(p); p.wait(30); rc = 124
            log.write(f"\n=== TIMEOUT after {a.timeout}s: process tree killed\n".encode())
        except KeyboardInterrupt:
            kill_tree(p); rc = 130
        log.write(f"=== lane end rc={rc}\n".encode())
    sys.exit(rc)

if __name__ == "__main__":
    main()
