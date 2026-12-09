"""The platform seam (spec 4, 4.16, D27): file lock, atomic replace, null device,
starting / detaching / terminating a child, and host detection.

Nothing else in janus imports fcntl, msvcrt or signal, calls a process-group
function or names a device path; tests/unit/test_seam.py greps for it.
POSIX side only; the Windows side arrives with the Phase 7 port.
"""
import contextlib
import errno
import fcntl
import os
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass

NULL_DEVICE = os.devnull


class LockBusy(Exception):
    """A non-blocking lock attempt found the lock held."""


@contextlib.contextmanager
def lock(path, *, blocking=True, timeout=None):
    """Exclusive advisory lock on `path` (created if missing).

    blocking=False raises LockBusy at once; a timeout polls until it expires.
    """
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if blocking and timeout is None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:
            deadline = time.monotonic() + (timeout or 0)
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as e:
                    if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                        raise
                    if not blocking or time.monotonic() >= deadline:
                        raise LockBusy(str(path)) from None
                    time.sleep(0.01)
        yield
    finally:
        os.close(fd)  # closing releases the flock


def is_locked(path):
    """True if another holder has the lock (diagnostics and tests only)."""
    try:
        with lock(path, blocking=False):
            return False
    except LockBusy:
        return True


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_replace(src, dst):
    """Rename `src` over `dst` and make the rename durable."""
    os.replace(src, dst)
    fsync_dir(os.path.dirname(os.path.abspath(dst)) or ".")


# --- host detection ---------------------------------------------------------

def is_wsl(proc_version="/proc/version", environ=None):
    environ = os.environ if environ is None else environ
    if environ.get("WSL_DISTRO_NAME") or environ.get("WSL_INTEROP"):
        return True
    try:
        with open(proc_version, encoding="utf-8", errors="replace") as f:
            return "microsoft" in f.read().lower()
    except OSError:
        return False


def windows_drive_mount(path):
    """On WSL2, the drive letter if `path` sits on a mounted Windows drive, else None.

    Matches /mnt/<letter> and anything below it (spec 18, P1-01).
    """
    parts = os.path.normpath(path).split(os.sep)
    if len(parts) >= 3 and parts[0] == "" and parts[1] == "mnt" \
            and len(parts[2]) == 1 and parts[2].isalpha():
        return parts[2].lower()
    return None


# --- children ----------------------------------------------------------------

@dataclass
class Result:
    argv: list
    exit: int
    stdout: bytes
    stderr: bytes
    timed_out: bool
    duration_s: float


def _child_env(env):
    return dict(os.environ if env is None else env)


def spawn(argv, *, cwd=None, env=None, timeout, grace=5.0, max_output=None):
    """Run argv to completion: stdin closed, new session (no controlling terminal),
    process group stopped politely then killed after `grace` on timeout.

    Callers (gitx, checks) own the environment rules of spec 4; this only runs.
    """
    if not isinstance(argv, (list, tuple)) or not argv:
        raise TypeError("argv must be a non-empty list")
    start = time.monotonic()
    proc = subprocess.Popen(
        list(argv), cwd=cwd, env=_child_env(env), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
        close_fds=True,
    )
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        terminate(proc, grace=grace)
        out, err = proc.communicate()
    if max_output is not None:
        out, err = out[-max_output:], err[-max_output:]
    return Result(list(argv), proc.returncode, out, err, timed_out,
                  time.monotonic() - start)


def start(argv, *, cwd=None, env=None):
    """Start argv and return at once with its handle: own session, stdin, stdout and
    stderr on the null device. The caller stops it with terminate(). For a process that
    must run beside others for a while (a running instance, spec 23.5)."""
    if not isinstance(argv, (list, tuple)) or not argv:
        raise TypeError("argv must be a non-empty list")
    return subprocess.Popen(list(argv), cwd=cwd, env=_child_env(env), stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True, close_fds=True)


def detach(argv, *, env=None):
    """Start argv detached: own session, all three streams on the null device,
    no inherited descriptors (Python's are non-inheritable), so the caller
    returns at once. Returns the pid. posix_spawn leaves no Popen handle to
    warn about a child that outlives the caller."""
    if not isinstance(argv, (list, tuple)) or not argv:
        raise TypeError("argv must be a non-empty list")
    exe = argv[0] if os.sep in argv[0] else shutil.which(argv[0], path=(env or os.environ).get("PATH"))
    if not exe:
        raise FileNotFoundError(argv[0])
    env = dict(os.environ if env is None else env)
    actions = [(os.POSIX_SPAWN_OPEN, fd, NULL_DEVICE, os.O_RDWR, 0) for fd in (0, 1, 2)]
    # descriptors someone made inheritable would survive exec: close them in the child
    actions += [(os.POSIX_SPAWN_CLOSE, fd) for fd in _inheritable_fds()]
    try:
        return os.posix_spawn(exe, list(argv), env, file_actions=actions, setsid=True)
    except NotImplementedError:
        # some Python builds lack POSIX_SPAWN_SETSID (seen on a 3.11 build): fork, setsid, exec
        return _fork_detached(exe, list(argv), env)


def _open_fds():
    for d in ("/dev/fd", "/proc/self/fd"):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        out = []
        for n in names:
            try:
                fd = int(n)
                os.fstat(fd)  # the listing's own descriptor is gone by now
                out.append(fd)
            except (ValueError, OSError):
                continue
        return out
    return list(range(3, 256))


def _inheritable_fds():
    out = []
    for fd in _open_fds():
        try:
            if fd > 2 and os.get_inheritable(fd):
                out.append(fd)
        except OSError:
            continue
    return out


def _fork_detached(exe, argv, env):
    """fork, setsid, exec with every descriptor above 2 closed. An exec failure comes
    back through a close-on-exec pipe and is raised here, as posix_spawn would."""
    r, w = os.pipe()  # both close-on-exec
    # listed before the fork; closing up to SC_OPEN_MAX one by one can take a second
    # where the limit is high
    stray = [fd for fd in _open_fds() if fd > 2 and fd != w]
    pid = os.fork()
    if pid == 0:  # the child: never returns into the caller's code
        try:
            os.setsid()
            fd = os.open(NULL_DEVICE, os.O_RDWR)
            for target in (0, 1, 2):
                os.dup2(fd, target)
            for n in stray:
                try:
                    os.close(n)
                except OSError:
                    pass
            os.execve(exe, argv, env)
        except OSError as e:
            try:
                os.write(w, str(e.errno or 0).encode())
            except OSError:
                pass
        finally:
            os._exit(127)
    os.close(w)
    try:
        data = b""
        while True:
            chunk = os.read(r, 64)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(r)
    if data:
        os.waitpid(pid, 0)
        err = int(data or b"0")
        raise OSError(err, f"{os.strerror(err)}: {exe}")
    return pid


def terminate(proc, *, grace=5.0):
    """SIGTERM the child's process group, then SIGKILL after `grace` seconds."""
    _signal_group(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        _signal_group(proc.pid, signal.SIGKILL)
        proc.wait()


def _signal_group(pid, sig):
    try:
        os.killpg(pid, sig)  # pid == pgid: children start in a new session
    except ProcessLookupError:
        pass
