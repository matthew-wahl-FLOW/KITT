"""Check the Pi login password for the KITT throttle (docs/throttle-design.md).

The password is the one the terminal and ``sudo`` ask for: this asks PAM (the Pi's own login
system, service "login") to authenticate the user running the throttle. pam_unix checks the user's
own password through its setuid helper, so nothing is installed and KITT stores no password.
libpam is reached through ctypes from the standard library.

The password is held only for the PAM call, never logged, printed or written anywhere. After
MAX_FAILURES wrong passwords the check locks for LOCKOUT_S.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import getpass
import grp
import pwd
import time
from typing import Callable, Optional, Tuple

SERVICE = "login"
MAX_FAILURES = 3
LOCKOUT_S = 60.0
PAM_SUCCESS = 0
PAM_PROMPT_ECHO_OFF = 1
PAM_PROMPT_ECHO_ON = 2


class _Message(ctypes.Structure):
    _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]


class _Response(ctypes.Structure):
    _fields_ = [("resp", ctypes.c_char_p), ("resp_retcode", ctypes.c_int)]


_CONV_FUNC = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(_Message)),
                              ctypes.POINTER(ctypes.POINTER(_Response)), ctypes.c_void_p)


class _Conv(ctypes.Structure):
    _fields_ = [("conv", _CONV_FUNC), ("appdata_ptr", ctypes.c_void_p)]


def _load():
    name = ctypes.util.find_library("pam")
    if not name:
        return None, None
    try:
        pam = ctypes.CDLL(name)
        libc = ctypes.CDLL(ctypes.util.find_library("c"))
    except OSError:
        return None, None
    pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(_Conv), ctypes.POINTER(ctypes.c_void_p)]
    pam.pam_authenticate.argtypes = [ctypes.c_void_p, ctypes.c_int]
    pam.pam_end.argtypes = [ctypes.c_void_p, ctypes.c_int]
    libc.calloc.restype = ctypes.c_void_p
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.strdup.restype = ctypes.c_void_p
    libc.strdup.argtypes = [ctypes.c_char_p]
    return pam, libc


def pam_check(user: str, password: str, service: str = SERVICE) -> bool:
    """True if PAM service ``service`` accepts ``password`` for ``user``.

    The throttle uses the default service, "login"; KITT LINK's admin mode uses "sudo"
    (kitt_admin.py). The password is never stored or logged."""
    pam, libc = _load()
    if pam is None:
        raise OSError("libpam is not available")
    secret = password.encode("utf-8")

    def conversation(count, messages, responses, _data):
        # PAM frees the replies, so they are allocated with the C library.
        replies = libc.calloc(count, ctypes.sizeof(_Response))
        if not replies:
            return 5  # PAM_BUF_ERR
        responses[0] = ctypes.cast(replies, ctypes.POINTER(_Response))
        for i in range(count):
            if messages[i].contents.msg_style in (PAM_PROMPT_ECHO_OFF, PAM_PROMPT_ECHO_ON):
                responses[0][i].resp = ctypes.cast(libc.strdup(secret), ctypes.c_char_p)
                responses[0][i].resp_retcode = 0
        return PAM_SUCCESS

    conv = _Conv(_CONV_FUNC(conversation), None)
    handle = ctypes.c_void_p()
    code = pam.pam_start(service.encode(), user.encode(), ctypes.byref(conv), ctypes.byref(handle))
    if code != PAM_SUCCESS:
        return False
    try:
        return pam.pam_authenticate(handle, 0) == PAM_SUCCESS
    finally:
        pam.pam_end(handle, 0)


def available() -> bool:
    return _load()[0] is not None


def in_group(user: str, group: str) -> bool:
    """True if ``user`` is a member of the Pi's ``group``, as a listed member or as the primary group.

    This is the same membership the ``sudo`` command checks for the "sudo" group. Unknown group or
    unknown user: False."""
    try:
        entry = grp.getgrnam(group)
    except KeyError:
        return False
    if user in entry.gr_mem:
        return True
    try:
        return pwd.getpwnam(user).pw_gid == entry.gr_gid
    except KeyError:
        return False


class Gate:
    """Counts failures and locks the check after MAX_FAILURES for LOCKOUT_S."""

    def __init__(self, check: Callable[[str, str], bool] = pam_check, clock: Callable[[], float] = time.monotonic,
                 user: Optional[str] = None) -> None:
        self._check = check
        self._clock = clock
        self.user = user or getpass.getuser()
        self.failures = 0
        self.locked_until = 0.0

    def try_password(self, password: str) -> Tuple[bool, str]:
        """(accepted, message for the window)."""
        now = self._clock()
        if now < self.locked_until:
            return False, f"Locked after {MAX_FAILURES} wrong passwords: try again in {self.locked_until - now:.0f} s."
        try:
            ok = self._check(self.user, password)
        except OSError as exc:
            return False, f"The password check is not available: {exc}"
        if ok:
            self.failures = 0
            return True, f"Unlocked for {self.user}."
        self.failures += 1
        if self.failures >= MAX_FAILURES:
            self.failures = 0
            self.locked_until = now + LOCKOUT_S
            return False, f"Wrong password. Locked for {LOCKOUT_S:.0f} s."
        return False, f"Wrong password ({MAX_FAILURES - self.failures} more tries before a {LOCKOUT_S:.0f} s lock)."
