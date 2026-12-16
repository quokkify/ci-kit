"""Launch a consumer command without networking and verify the restriction first."""
import ctypes
import errno
import os
import socket
import sys


def linux():
    # Allow local IPC. Deny creation of IPv4 and IPv6 sockets across exec and child processes.
    sec = ctypes.CDLL("libseccomp.so.2")
    sec.seccomp_init.restype = ctypes.c_void_p
    ctx = ctypes.c_void_p(sec.seccomp_init(0x7FFF0000))  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("Cannot initialize offline policy")

    class Comparison(ctypes.Structure):
        _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_uint),
                    ("value", ctypes.c_uint64), ("mask", ctypes.c_uint64)]

    syscall = sec.seccomp_syscall_resolve_name(b"socket")
    for family in (socket.AF_INET, socket.AF_INET6):
        match = Comparison(0, 4, family, 0)  # SCMP_CMP_EQ
        if syscall < 0 or sec.seccomp_rule_add_array(ctx, 0x50000 | errno.EPERM, syscall, 1, ctypes.byref(match)):
            raise RuntimeError("Cannot restrict network sockets")
    if sec.seccomp_load(ctx):
        raise RuntimeError("Cannot apply offline policy")
    sec.seccomp_release(ctx)


if sys.platform == "darwin" and sys.argv[1] != "--restricted":
    os.execv("/usr/bin/sandbox-exec", [
        "sandbox-exec", "-p", "(version 1) (allow default) (deny network*)",
        sys.executable, "-I", __file__, "--restricted", *sys.argv[1:],
    ])
if sys.platform == "linux":
    linux()
elif sys.platform == "darwin":
    sys.argv.pop(1)
else:
    raise RuntimeError("Unsupported host")

try:
    with socket.socket() as probe:
        probe.connect(("127.0.0.1", 1))
except PermissionError:
    pass
else:
    raise RuntimeError("Network restriction missing")
os.execv(sys.argv[1], sys.argv[1:])
