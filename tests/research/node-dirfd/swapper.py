"""Attacker for one stress cell: swap paths in a tight loop until the stop file exists, then restore.

Usage: python3 -I swapper.py <A1|A2|A3> <base> <stop-file>

A1 swaps root/test-results/sub with a symlink to outside/decoy.
A2 moves root/test-results/sub to outside/decoyparent/sub and back.
A3 swaps root/test-results/top.xml with a symlink to outside/leaf.xml.
A1 and A3 use an atomic exchange (renameat2 RENAME_EXCHANGE on Linux, renamex_np RENAME_SWAP on
macOS) when the filesystem supports it, and otherwise a pair of renames.
"""

import ctypes
import json
import os
import sys
from typing import Callable, Optional

ATTACK, BASE, STOP = sys.argv[1], os.path.realpath(sys.argv[2]), sys.argv[3]
TR = os.path.join(BASE, "root", "test-results")
OUTSIDE = os.path.join(BASE, "outside")
LIBC = ctypes.CDLL(None, use_errno=True)


def exchanger(first: str, second: str) -> Optional[Callable[[], int]]:
    """Return a zero-argument atomic exchange of two paths, or None when unsupported."""
    a, b = first.encode(), second.encode()
    if sys.platform == "darwin":
        renamex_np = LIBC.renamex_np
        renamex_np.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        call = lambda: renamex_np(a, b, 0x2)  # noqa: E731  RENAME_SWAP
    elif hasattr(LIBC, "renameat2"):
        renameat2 = LIBC.renameat2
        renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        call = lambda: renameat2(-100, a, -100, b, 0x2)  # noqa: E731  AT_FDCWD, RENAME_EXCHANGE
    else:
        return None
    if call() != 0:
        return None
    if call() != 0:
        raise OSError(ctypes.get_errno(), "exchange failed to swap back")
    return call


def swap_with_symlink(target: str, decoy: str) -> tuple[str, int]:
    """Alternate target between its real entry and a symlink to decoy."""
    spare = target + ".x"
    os.symlink(decoy, spare)
    swaps = 0
    call = exchanger(target, spare)
    if call is not None:
        while not os.path.exists(STOP):
            call()
            call()
            swaps += 2
        os.unlink(spare)
        return "atomic-exchange", swaps
    hold = target + ".hold"
    while not os.path.exists(STOP):
        os.rename(target, hold)
        os.rename(spare, target)
        os.rename(target, spare)
        os.rename(hold, target)
        swaps += 2
    os.unlink(spare)
    return "rename-pair", swaps


def move_out_and_back(target: str, away: str) -> tuple[str, int]:
    """Move target outside the root and back."""
    swaps = 0
    while not os.path.exists(STOP):
        os.rename(target, away)
        os.rename(away, target)
        swaps += 2
    return "move-out-and-back", swaps


if ATTACK == "A1":
    style, swaps = swap_with_symlink(os.path.join(TR, "sub"), os.path.join(OUTSIDE, "decoy"))
elif ATTACK == "A2":
    style, swaps = move_out_and_back(os.path.join(TR, "sub"), os.path.join(OUTSIDE, "decoyparent", "sub"))
elif ATTACK == "A3":
    style, swaps = swap_with_symlink(os.path.join(TR, "top.xml"), os.path.join(OUTSIDE, "leaf.xml"))
else:
    raise SystemExit(f"unknown attack {ATTACK}")
sub = os.path.join(TR, "sub")
restored = (
    os.path.isdir(sub)
    and not os.path.islink(sub)
    and not os.path.islink(os.path.join(TR, "top.xml"))
    and sorted(os.listdir(TR)) == ["a.xml", "sub", "top.xml"]
)
print(json.dumps({"style": style, "swaps": swaps, "restored": restored}))
