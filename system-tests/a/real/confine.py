"""Run one command confined: `python confine.py '<policy json>' command args...`.

Linux Landlock (ABI 4) and seccomp, no root and no namespaces:
- files: read and run only under `read`, write only under `write`;
- TCP: connect only to the ports in `ports`;
- sockets: only TCP over IPv4 and IPv6 (no UDP, so no DNS; no Unix sockets such as Docker's);
- other processes' /proc/*/environ and memory: refused by Landlock's ptrace rule.
Everything the command starts inherits this. It exits with 97 if the limits cannot be set.
"""

import ctypes
import json
import os
import struct
import sys

EXECUTE, WRITE_FILE, READ_FILE, READ_DIR = 1, 2, 4, 8
TRUNCATE = 1 << 14
ALL_FS = (1 << 15) - 1
FILE_ONLY = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE
CONNECT_TCP = 2
PATH_RULE, PORT_RULE = 1, 2


def confine(policy: dict) -> None:
    libc = ctypes.CDLL(None, use_errno=True)

    def call(name: str, *args) -> int:
        found = getattr(libc, name)(*args)
        if found < 0:
            raise OSError(ctypes.get_errno(), name)
        return found

    if os.uname().machine != "x86_64":
        raise OSError("written for x86_64")
    if call("syscall", 444, None, 0, 1) < 4:  # landlock_create_ruleset: the version
        raise OSError("Landlock here cannot limit the network")
    attr = struct.pack("QQ", ALL_FS, CONNECT_TCP)
    ruleset = call("syscall", 444, attr, len(attr), 0)
    for paths, allowed in ((policy["read"], EXECUTE | READ_FILE | READ_DIR), (policy["write"], ALL_FS)):
        for path in paths:
            if not os.path.exists(path):
                continue
            fd = os.open(path, os.O_PATH)
            rights = allowed if os.path.isdir(path) else allowed & FILE_ONLY
            call("syscall", 445, ruleset, PATH_RULE, struct.pack("=Qi", rights, fd), 0)
            os.close(fd)
    for port in policy["ports"]:
        call("syscall", 445, ruleset, PORT_RULE, struct.pack("QQ", CONNECT_TCP, port), 0)
    call("prctl", 38, 1, 0, 0, 0)  # no_new_privs
    call("syscall", 446, ruleset, 0)

    # seccomp: (code, jump if true, jump if false, value)
    load, equal, mask, give = 0x20, 0x15, 0x54, 0x06
    allow, refuse, no_call = 0x7FFF0000, 0x00050000 | 1, 0x00050000 | 38
    program = [
        (load, 0, 0, 4),  # architecture
        (equal, 1, 0, 0xC000003E),
        (give, 0, 0, refuse),
        (load, 0, 0, 0),  # system call number
        (equal, 0, 1, 425),  # io_uring_setup, which could make sockets unseen
        (give, 0, 0, no_call),
        (equal, 1, 0, 41),  # socket
        (give, 0, 0, allow),
        (load, 0, 0, 16),  # family
        (equal, 2, 0, 2),
        (equal, 1, 0, 10),
        (give, 0, 0, refuse),
        (load, 0, 0, 24),  # type
        (mask, 0, 0, 0xF),
        (equal, 1, 0, 1),  # stream
        (give, 0, 0, refuse),
        (give, 0, 0, allow),
    ]
    code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *line) for line in program))

    class Program(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]

    found = Program(len(program), ctypes.cast(code, ctypes.c_void_p))
    call("prctl", 22, 2, ctypes.byref(found), 0, 0)  # PR_SET_SECCOMP, filter


if __name__ == "__main__":
    try:
        confine(json.loads(sys.argv[1]))
    except Exception as exc:  # noqa: BLE001 - never run unconfined
        print(f"not confined: {exc}", file=sys.stderr)
        sys.exit(97)
    os.execv(sys.argv[2], sys.argv[2:])
