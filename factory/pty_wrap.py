#!/usr/bin/env python3
"""
pty_wrap.py — Run a command inside a PTY, proxying stdin/stdout through pipes.

Usage: python3 pty_wrap.py <cols> <rows> <executable> [args...]

Resize protocol (from stdin): a 5-byte binary message
  byte 0:   0x00  (sentinel)
  bytes 1-2: cols as uint16 little-endian
  bytes 3-4: rows as uint16 little-endian
All other stdin data is forwarded raw to the PTY.
"""
import fcntl
import os
import pty
import select
import struct
import sys
import termios
import threading
import time


def set_winsize(fd, cols, rows):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))


def load_dotenv(path: str) -> None:
    """Load key=value pairs from a .env file into os.environ (no-override)."""
    try:
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, _, val = line.partition('=')
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except OSError:
        pass


def main():
    if len(sys.argv) < 4:
        print("Usage: pty_wrap.py <cols> <rows> <executable> [args...]", file=sys.stderr)
        sys.exit(1)

    cols = int(sys.argv[1])
    rows = int(sys.argv[2])
    command = sys.argv[3:]

    # Load .env from the same directory as this script
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

    master, slave = pty.openpty()
    set_winsize(slave, cols, rows)

    pid = os.fork()
    if pid == 0:
        os.close(master)
        os.setsid()
        try:
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
        except OSError:
            pass
        os.dup2(slave, 0)
        os.dup2(slave, 1)
        os.dup2(slave, 2)
        os.close(slave)
        os.execvp(command[0], command)
        os._exit(1)

    os.close(slave)
    stdin_fd = sys.stdin.fileno()
    stdout_fd = sys.stdout.fileno()

    # Write a role banner immediately so the user sees who they're talking to
    # before PI finishes initializing.
    greeting = os.environ.get("PI_GREETING", "")
    if greeting:
        banner = ("\r\n\x1b[36m" + greeting + "\x1b[0m\r\n\r\n").encode()
        os.write(stdout_fd, banner)

    # After PI has had time to start, inject an opening prompt so it
    # introduces itself in-role rather than waiting silently for user input.
    initial_prompt = os.environ.get("PI_INITIAL_PROMPT", "")
    if initial_prompt:
        def _inject():
            time.sleep(4)
            # Disable PTY echo so the injected text isn't shown to the user
            try:
                attrs = termios.tcgetattr(master)
                attrs[3] &= ~termios.ECHO
                termios.tcsetattr(master, termios.TCSANOW, attrs)
                os.write(master, (initial_prompt + "\n").encode())
                time.sleep(0.1)
                attrs[3] |= termios.ECHO
                termios.tcsetattr(master, termios.TCSANOW, attrs)
            except OSError:
                pass
        threading.Thread(target=_inject, daemon=True).start()

    try:
        while True:
            try:
                rlist, _, _ = select.select([master, stdin_fd], [], [], 1.0)
            except (OSError, select.error):
                break

            if master in rlist:
                try:
                    data = os.read(master, 4096)
                except OSError:
                    break
                if not data:
                    break
                view = memoryview(data)
                written = 0
                try:
                    while written < len(view):
                        written += os.write(stdout_fd, view[written:])
                except OSError:
                    break

            if stdin_fd in rlist:
                try:
                    data = os.read(stdin_fd, 4096)
                    if not data:
                        break
                    # Resize protocol: 5-byte message starting with 0x00
                    if len(data) == 5 and data[0] == 0:
                        new_cols = struct.unpack_from('<H', data, 1)[0]
                        new_rows = struct.unpack_from('<H', data, 3)[0]
                        set_winsize(master, new_cols, new_rows)
                    else:
                        os.write(master, data)
                except OSError:
                    break
    finally:
        os.close(master)
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass


if __name__ == "__main__":
    main()
