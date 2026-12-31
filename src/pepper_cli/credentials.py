"""Read / write the on-disk credentials file.

Stored at ``$XDG_CONFIG_HOME/pepper/credentials.toml`` when that variable is a
non-empty absolute path (defaulting to ``~/.config/pepper/credentials.toml`` per
the XDG Base Directory spec).
Single user-scope file holding the server URL and the bearer token from
``pepper login``.

POSIX permission rule: the file must be ``0600`` (read+write by the
owner only). On load we refuse to read a file with wider permissions
and tell the user how to tighten them — protects against a token leak
if the dotfile accidentally ends up world-readable (e.g. tarred up,
synced to a shared drive, committed to a public dotfiles repo). The
write path always creates the file with ``0600``. On Windows there are no
POSIX modes to check, so the equivalent rule is a DACL that grants access
only to the current user (owner) and SYSTEM: ``save()`` sets it on the empty
temp file before any token bytes are written, verifies it again before the
temp file replaces the previous credentials, and ``load()`` refuses the file
when that private ACL cannot be established for the current user.

The file must also be a regular file, opened without following
symlinks where the platform supports it: a symlinked, FIFO, or
directory credentials path is refused before anything is read, and
the permission check runs on the file descriptor actually opened.

We hand-write the TOML rather than depending on a third-party writer:
the on-disk shape is two scalar keys, easier to keep stable than to
import a library for. ``tomllib`` (stdlib) handles the read.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import ipaddress
import os
import re
import secrets
import stat
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pepper_cli.secret import SecretStr


class CredentialsError(Exception):
    """Raised when the credentials file is unreadable, missing, or has
    insecure permissions.

    Distinct from ``FileNotFoundError`` etc. so the CLI can surface a
    consistent "log in again" message at the call site without
    sniffing built-in exception types.
    """


class InvalidServerUrlError(CredentialsError):
    """The stored ``server_url`` is not one the token may be sent to (:func:`validate_server_url`).

    A subclass so the CLI can report it as a usage error (exit 2, like an unparseable
    ``--server``) rather than as "log in again".
    """


@dataclass(frozen=True)
class Credentials:
    """Parsed credentials file. Both fields are required to be useful.

    ``server_url`` is the API base (e.g. ``https://pepper.example.com``)
    without a trailing slash. The CLI joins ``/api/v1/...`` paths to it
    directly, so any trailing slash here would produce ``//api/v1/...``.

    ``token`` is wrapped in :class:`SecretStr` so the dataclass's
    default ``repr`` never prints the plaintext. Callers reach the
    plaintext via ``token.get_secret_value()`` — at the Authorization
    header build site and the TOML serializer, and nowhere else.
    """

    server_url: str
    token: SecretStr


#: Allowed ``--profile`` names. No path separators, so a name can never
#: traverse out of ``profiles/``; ``.`` and ``..`` match the regex and are
#: rejected separately. No leading ``-``, so an option that follows a
#: valueless ``--profile`` (``pepper --profile --help``, ``--profile --prof x``)
#: is never taken as the name.
_PROFILE_NAME = re.compile(r"(?!-)[A-Za-z0-9._-]+")

#: The active profile for this process, set once by :func:`set_profile` from
#: the CLI's leading ``--profile NAME``. ``None`` is the default login at the
#: unchanged path.
_profile: str | None = None


def validate_profile(name: str) -> str:
    """Return ``name`` if it is a legal profile name, else raise ``ValueError``."""
    if name in {".", ".."} or not _PROFILE_NAME.fullmatch(name):
        raise ValueError(
            f"Invalid profile name {name!r}: use only letters, digits, '.', '_' and '-' "
            "(not starting with '-', and not '.' or '..')."
        )
    return name


def set_profile(name: str | None) -> None:
    """Select the profile every later path lookup follows (``None`` = default).

    Raises ``ValueError`` for an illegal name, leaving the previous selection
    in place.
    """
    global _profile  # noqa: PLW0603 — process-wide CLI selection, set once in main()
    _profile = None if name is None else validate_profile(name)


def active_profile() -> str | None:
    """The selected profile name, or ``None`` for the default login."""
    return _profile


def command_prefix() -> str:
    """``pepper``, plus ``--profile NAME`` when one is selected: the start of a command the CLI
    suggests, so following it runs as the same login (an agent's is always a named profile).
    Profile names are validated by :func:`set_profile`, so the name needs no quoting."""
    return f"pepper --profile {_profile}" if _profile else "pepper"


#: Set to ``1`` to let a token travel over plain ``http`` to a host that is not this machine
#: (a self-hosted server on a trusted private network). Loopback needs no opt-in.
ALLOW_INSECURE_HTTP_ENV = "PEPPER_ALLOW_INSECURE_HTTP"


def is_loopback_host(host: str) -> bool:
    """``True`` for ``localhost``, ``*.localhost`` and loopback IP literals (``127.0.0.0/8``,
    ``::1``): the hosts a plain-``http`` token never leaves the machine to reach."""
    host = host.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def insecure_http_allowed() -> bool:
    """Whether the user opted in to plain ``http`` for a non-loopback server."""
    return os.environ.get(ALLOW_INSECURE_HTTP_ENV, "").strip().lower() in {"1", "true", "yes"}


def validate_server_url(url: str) -> str:
    """Return ``url`` as the canonical API base the bearer token may be sent to.

    The canonical form is ``scheme://host[:port][/prefix]`` with no trailing slash: every
    request joins ``/api/v1/...`` to it directly, so a server behind a reverse proxy at a path
    prefix (``https://example.com/pepper``) keeps working. Raises ``ValueError`` (with a
    message fit for the terminal, never echoing userinfo) for anything else:

    * a scheme other than ``http`` / ``https``, or no hostname;
    * userinfo (``user:password@``), a query, a fragment, a path with an empty, ``.`` or
      ``..`` segment, or a port that does not parse;
    * plain ``http`` to a host that is not loopback, unless
      :data:`ALLOW_INSECURE_HTTP_ENV` is set, because the token would cross the network in
      the clear.
    """
    if not url or any(ch.isspace() or ord(ch) < 0x20 or ch == "\x7f" for ch in url):
        raise ValueError(
            "Invalid server URL: it is empty or contains spaces or control characters."
        )
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        # The parser's own message can quote the netloc, userinfo included, so it is never
        # echoed. ``from None`` keeps it out of a traceback too.
        raise ValueError(
            "Invalid server URL: it could not be parsed (check the host name and port)."
        ) from None
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(
            "Invalid server URL: it must start with https:// (or http:// for a local server)."
        )
    host = parts.hostname
    if not host:
        raise ValueError("Invalid server URL: it has no host name.")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError("Invalid server URL: it must not carry a user name or password.")
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise ValueError("Invalid server URL: it must not have a query (?) or fragment (#).")
    prefix = parts.path.rstrip("/")
    segments = prefix.split("/")[1:]
    if any(seg in {"", ".", ".."} or "%2e" in seg.lower() for seg in segments):
        raise ValueError(
            "Invalid server URL: its path must be a plain prefix such as /pepper, "
            "with no empty, '.' or '..' parts."
        )
    if scheme == "http" and not is_loopback_host(host) and not insecure_http_allowed():
        raise ValueError(
            f"Refusing to send your token to {host} over plain http. Use https://, or set "
            f"{ALLOW_INSECURE_HTTP_ENV}=1 for a server on a network you trust."
        )
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"
    return f"{scheme}://{netloc}{prefix}"


def _config_dir() -> Path:
    """Return the directory the credentials file lives in.

    With a profile selected this is ``<config>/pepper/profiles/<name>``;
    otherwise ``<config>/pepper``, exactly as before profiles existed.

    Honors ``$XDG_CONFIG_HOME`` for users who relocate their config tree, but
    only when it is a non-empty absolute path as the XDG Base Directory spec
    requires. A relative or empty value is ignored, so a stray value cannot put
    the token under the working directory. Falls back to ``~/.config`` per XDG.
    Uses ``Path.home()`` rather than ``$HOME`` so a shell-level ``HOME`` override
    (used by tests) is picked up.
    """
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    root = base / "pepper"
    return root if _profile is None else root / "profiles" / _profile


def credentials_path() -> Path:
    """Full path to the credentials file. Useful for the CLI's
    ``logout`` output ("removed <path>") and for tests."""
    return _config_dir() / "credentials.toml"


def is_real_directory(path: Path) -> bool:
    """Whether ``path`` itself (never its symlink target) is a directory.

    ``lstat``-based so a symlink to a directory is not one (``save()``/``delete()``
    replace or remove the link itself on POSIX), and an inaccessible target or
    parent reads as "not a directory" instead of raising the following-stat
    ``PermissionError`` that ``Path.is_dir()`` propagates.
    """
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def is_blocking_directory(path: Path) -> bool:
    """Whether ``path`` is a directory ``save()`` can never replace with a file.

    A real directory anywhere, plus on Windows a directory symlink: its own
    NTFS entry carries ``FILE_ATTRIBUTE_DIRECTORY`` (visible via ``lstat``'s
    ``st_file_attributes``, whatever its target state), so ``os.replace``
    fails with WinError 5 even though ``lstat`` reports only the link. The
    target is never followed to decide this, so dangling, looping, and
    inaccessible-target directory symlinks block too, while a file symlink
    (no directory attribute on the link itself) does not. POSIX replaces the
    link itself, so there only a real directory blocks.
    """
    if is_real_directory(path):
        return True
    if not sys.platform.startswith("win"):
        return False
    try:
        attrs = os.lstat(path).st_file_attributes
    except (AttributeError, OSError):
        return False
    return bool(attrs & stat.FILE_ATTRIBUTE_DIRECTORY)


_SYSTEM_SID = "S-1-5-18"
_SE_FILE_OBJECT = 1
_OWNER_SECURITY_INFORMATION = 0x00000001
_DACL_SECURITY_INFORMATION = 0x00000004
_PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_CREATE_NEW = 1
_FILE_ATTRIBUTE_NORMAL = 0x80
_ERROR_FILE_EXISTS = 80
_ERROR_ALREADY_EXISTS = 183


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [
        ("nLength", ctypes.c_uint32),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", ctypes.c_int),
    ]


class _Acl(ctypes.Structure):
    _fields_ = [
        ("AclRevision", ctypes.c_ubyte),
        ("Sbz1", ctypes.c_ubyte),
        ("AclSize", ctypes.c_ushort),
        ("AceCount", ctypes.c_ushort),
        ("Sbz2", ctypes.c_ushort),
    ]


class _AceHeader(ctypes.Structure):
    _fields_ = [
        ("AceType", ctypes.c_ubyte),
        ("AceFlags", ctypes.c_ubyte),
        ("AceSize", ctypes.c_ushort),
    ]


def _configure_advapi32() -> Any:
    return ctypes.WinDLL("advapi32", use_last_error=True)  # ty: ignore[missing-attribute]


def _configure_kernel32() -> Any:
    return ctypes.WinDLL("kernel32", use_last_error=True)  # ty: ignore[missing-attribute]


def _last_windows_error() -> int:
    """Last Win32 error captured by a WinDLL loaded with use_last_error=True."""
    return ctypes.get_last_error()  # ty: ignore[missing-attribute]


def _acl_is_private(
    owner_sid: str, allowed_sids: list[str], expected_owner_sid: str | None = None
) -> bool:
    """Whether owner matches the current user (when given) and ALLOW ACEs are only owner+SYSTEM."""
    if expected_owner_sid is not None and owner_sid != expected_owner_sid:
        return False
    return (
        bool(allowed_sids)
        and owner_sid in allowed_sids
        and all(sid in {owner_sid, _SYSTEM_SID} for sid in allowed_sids)
    )


def _sid_string(sid_ptr: int) -> str:
    advapi32 = _configure_advapi32()
    text = ctypes.c_wchar_p()
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    advapi32.ConvertSidToStringSidW.restype = ctypes.c_int
    if not advapi32.ConvertSidToStringSidW(ctypes.c_void_p(sid_ptr), ctypes.byref(text)):
        raise OSError(_last_windows_error(), "ConvertSidToStringSidW failed")
    try:
        return text.value or ""
    finally:
        _local_free(ctypes.cast(text, ctypes.c_void_p).value or 0)


def _current_windows_user_sid() -> str:
    """Return the SID string of the current process token's user (TokenUser)."""
    kernel32 = _configure_kernel32()
    advapi32 = _configure_advapi32()
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    advapi32.OpenProcessToken.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.OpenProcessToken.restype = ctypes.c_int
    advapi32.GetTokenInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    advapi32.GetTokenInformation.restype = ctypes.c_int
    token = ctypes.c_void_p()
    # TOKEN_QUERY = 0x0008
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise OSError(_last_windows_error(), "OpenProcessToken failed")
    try:
        needed = ctypes.c_uint32()
        # TokenUser = 1; ERROR_INSUFFICIENT_BUFFER = 122.
        if not advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed)):
            err = _last_windows_error()
            if err != 122 or not needed.value:
                raise OSError(err, "GetTokenInformation failed")
        buf = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token, 1, buf, needed.value, ctypes.byref(needed)):
            raise OSError(_last_windows_error(), "GetTokenInformation failed")
        sid_ptr = ctypes.c_void_p.from_buffer(buf).value or 0
        return _sid_string(sid_ptr)
    finally:
        kernel32.CloseHandle(token)


_DENY_ACE_TYPES = frozenset({1, 6, 10, 12})


def _dacl_principals(owner_ptr: int, dacl_ptr: int) -> tuple[str, list[str]]:
    """(owner SID, ALLOW ACE SIDs) read from raw owner/DACL pointers."""
    advapi32 = _configure_advapi32()
    advapi32.GetAce.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetAce.restype = ctypes.c_int
    if not owner_ptr:
        raise CredentialsError(
            "Windows security descriptor has no owner SID. "
            "Run 'pepper login' again to recreate it with private permissions."
        )
    if not dacl_ptr:
        # A NULL DACL grants everyone; report no allowed principals so the
        # private check refuses instead of dereferencing a null ACL.
        return _sid_string(owner_ptr), []
    acl = ctypes.cast(dacl_ptr, ctypes.POINTER(_Acl)).contents
    allowed: list[str] = []
    for index in range(acl.AceCount):
        ace_ptr = ctypes.c_void_p()
        if not advapi32.GetAce(ctypes.c_void_p(dacl_ptr), index, ctypes.byref(ace_ptr)):
            raise OSError(_last_windows_error(), "GetAce failed")
        if not ace_ptr.value:
            raise CredentialsError(
                "Unsupported Windows ACE in DACL: GetAce returned a null ACE. "
                "Run 'pepper login' again to recreate it with private permissions."
            )
        header = ctypes.cast(ace_ptr.value, ctypes.POINTER(_AceHeader)).contents
        if header.AceType in _DENY_ACE_TYPES:
            continue
        if header.AceType != 0:  # ACCESS_ALLOWED_ACE_TYPE
            # Fail closed on callback, object, compound, or unknown ACE types.
            # Types 4, 5, 9 and 11 are allow variants and must never be skipped.
            raise CredentialsError(
                f"Unsupported Windows ACE type {header.AceType} in DACL. "
                "Run 'pepper login' again to recreate it with private permissions."
            )
        # ACCESS_ALLOWED_ACE is ACE_HEADER (4 bytes) + Mask (4 bytes) + SID.
        allowed.append(_sid_string(ace_ptr.value + 8))
    return _sid_string(owner_ptr), allowed


def _local_free(pointer: int) -> None:
    kernel32 = _configure_kernel32()
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.LocalFree(ctypes.c_void_p(pointer))


def _windows_acl_principals(path: Path) -> tuple[str, list[str]]:
    """(owner SID, ALLOW ACE SIDs) for ``path`` via GetNamedSecurityInfoW."""
    advapi32 = _configure_advapi32()
    advapi32.GetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = ctypes.c_uint32
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    # SE_FILE_OBJECT=1; OWNER_SECURITY_INFORMATION(1) | DACL_SECURITY_INFORMATION(4).
    error = advapi32.GetNamedSecurityInfoW(
        str(path),
        _SE_FILE_OBJECT,
        _OWNER_SECURITY_INFORMATION | _DACL_SECURITY_INFORMATION,
        ctypes.byref(owner),
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(descriptor),
    )
    if error:
        raise OSError(error, "GetNamedSecurityInfoW failed")
    try:
        return _dacl_principals(owner.value or 0, dacl.value or 0)
    finally:
        _local_free(descriptor.value or 0)


def _windows_acl_principals_for_fd(fd: int) -> tuple[str, list[str]]:
    """(owner SID, ALLOW ACE SIDs) for the open file behind ``fd``."""
    import msvcrt

    advapi32 = _configure_advapi32()
    advapi32.GetSecurityInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetSecurityInfo.restype = ctypes.c_uint32
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    error = advapi32.GetSecurityInfo(
        ctypes.c_void_p(msvcrt.get_osfhandle(fd)),  # ty: ignore[missing-attribute]
        _SE_FILE_OBJECT,
        _OWNER_SECURITY_INFORMATION | _DACL_SECURITY_INFORMATION,
        ctypes.byref(owner),
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(descriptor),
    )
    if error:
        raise OSError(error, "GetSecurityInfo failed")
    try:
        return _dacl_principals(owner.value or 0, dacl.value or 0)
    finally:
        _local_free(descriptor.value or 0)


def _build_windows_security_descriptor(sddl: str) -> tuple[ctypes.c_void_p, ctypes.c_void_p]:
    """Convert ``sddl`` (SE_REVISION_1) to ``(descriptor, dacl)`` and verify a non-null DACL."""
    advapi32 = _configure_advapi32()
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    ]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = ctypes.c_int
    # GetSecurityDescriptorDacl takes (securityDescriptor, daclPresent, dacl,
    # daclDefaulted): the defaulted flag is an out parameter and must be present
    # or the call reads past the end of the argument list.
    advapi32.GetSecurityDescriptorDacl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_int),
    ]
    advapi32.GetSecurityDescriptorDacl.restype = ctypes.c_int
    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, 1, ctypes.byref(descriptor), None
    ):
        raise OSError(
            _last_windows_error(),
            "ConvertStringSecurityDescriptorToSecurityDescriptorW failed",
        )
    try:
        if not descriptor.value:
            raise OSError(
                "ConvertStringSecurityDescriptorToSecurityDescriptorW returned no descriptor"
            )
        present = ctypes.c_int()
        defaulted = ctypes.c_int()
        dacl = ctypes.c_void_p()
        if not advapi32.GetSecurityDescriptorDacl(
            descriptor,
            ctypes.byref(present),
            ctypes.byref(dacl),
            ctypes.byref(defaulted),
        ):
            raise OSError(_last_windows_error(), "GetSecurityDescriptorDacl failed")
        if not present.value or not dacl.value:
            # A null DACL would grant everyone.
            raise OSError("SDDL described no DACL")
        return descriptor, dacl
    except BaseException:
        if descriptor.value:
            _local_free(descriptor.value)
        raise


def _set_windows_dacl(path: Path, sddl: str, owner_sid: str | None = None) -> None:
    """Replace ``path``'s DACL with ``sddl`` (SE_REVISION_1) and optionally its owner."""
    advapi32 = _configure_advapi32()
    advapi32.ConvertStringSidToSidW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.ConvertStringSidToSidW.restype = ctypes.c_int
    advapi32.SetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.SetNamedSecurityInfoW.restype = ctypes.c_uint32
    descriptor, dacl = _build_windows_security_descriptor(sddl)
    owner_ptr = ctypes.c_void_p()
    try:
        info = _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION
        if owner_sid is not None:
            if not advapi32.ConvertStringSidToSidW(owner_sid, ctypes.byref(owner_ptr)):
                raise OSError(_last_windows_error(), "ConvertStringSidToSidW failed")
            if not owner_ptr.value:
                raise OSError("ConvertStringSidToSidW returned no SID")
            info |= _OWNER_SECURITY_INFORMATION
        # PROTECTED_DACL_SECURITY_INFORMATION blocks inherited parent ACEs;
        # without it SetNamedSecurityInfoW ignores D:P and re-inherits them.
        error = advapi32.SetNamedSecurityInfoW(
            str(path),
            _SE_FILE_OBJECT,
            info,
            owner_ptr if owner_sid is not None else None,
            None,
            dacl,
            None,
        )
        if error:
            raise OSError(error, "SetNamedSecurityInfoW failed")
    finally:
        if owner_ptr.value:
            _local_free(owner_ptr.value)
        _local_free(descriptor.value or 0)


def _open_osfhandle(handle: int) -> int:
    """Wrap a Win32 file ``HANDLE`` in a C runtime file descriptor."""
    import msvcrt

    flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
    return msvcrt.open_osfhandle(handle, flags)  # ty: ignore[missing-attribute]


def _create_private_windows_temp(parent: Path, *, prefix: str, suffix: str) -> tuple[int, Path]:
    """Create a unique temp file in ``parent`` with a private owner+SYSTEM DACL from birth.

    Passing the protected security descriptor in ``CreateFileW``'s ``SECURITY_ATTRIBUTES``
    with ``dwShareMode=0`` prevents any window where another user can open the file under
    inherited parent permissions and retain read access across a later DACL change.
    """
    user_sid = _current_windows_user_sid()
    sddl = f"O:{user_sid}D:P(A;;FA;;;{user_sid})(A;;FA;;;{_SYSTEM_SID})"
    descriptor, _dacl = _build_windows_security_descriptor(sddl)
    kernel32 = _configure_kernel32()
    kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    kernel32.CreateFileW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    invalid_handle = ctypes.c_void_p(-1).value
    sa = _SecurityAttributes(
        nLength=ctypes.sizeof(_SecurityAttributes),
        lpSecurityDescriptor=descriptor.value,
        bInheritHandle=0,
    )
    try:
        for _ in range(100):
            candidate = parent / f"{prefix}{secrets.token_hex(8)}{suffix}"
            handle = kernel32.CreateFileW(
                str(candidate),
                _GENERIC_READ | _GENERIC_WRITE,
                0,
                ctypes.byref(sa),
                _CREATE_NEW,
                _FILE_ATTRIBUTE_NORMAL,
                None,
            )
            if not handle or handle == invalid_handle:
                err = _last_windows_error()
                if err in (_ERROR_FILE_EXISTS, _ERROR_ALREADY_EXISTS):
                    continue
                raise OSError(err, f"CreateFileW failed for {candidate}")
            try:
                fd = _open_osfhandle(handle)
            except BaseException:
                kernel32.CloseHandle(handle)
                with contextlib.suppress(OSError):
                    candidate.unlink(missing_ok=True)
                raise
            return fd, candidate
        raise FileExistsError("Could not create a unique temporary credentials file")
    finally:
        if descriptor.value:
            _local_free(descriptor.value)


def _set_private_windows_acl(path: Path) -> None:
    """Set ``path``'s owner to the current user and its DACL to owner+SYSTEM, then verify."""
    user_sid = _current_windows_user_sid()
    _set_windows_dacl(path, f"D:P(A;;FA;;;{user_sid})(A;;FA;;;{_SYSTEM_SID})", owner_sid=user_sid)
    _require_private_windows_acl(path)


def _require_private_windows_acl(path: Path, fd: int | None = None) -> None:
    """Refuse unless the file is owned by the current user and DACL grants only owner and SYSTEM.

    Fails closed: any error reading the ACL, a non-current-user owner (such as
    a group SID), or any ALLOW principal beyond the owner and SYSTEM is a
    refusal with a recovery instruction.
    """
    try:
        user_sid = _current_windows_user_sid()
        owner_sid, allowed = (
            _windows_acl_principals_for_fd(fd) if fd is not None else _windows_acl_principals(path)
        )
    except CredentialsError:
        raise
    except Exception as exc:
        raise CredentialsError(
            f"Refusing to read {path}: could not verify its Windows access control "
            f"list ({exc}). Run 'pepper login' again to recreate it with private permissions."
        ) from exc
    if not _acl_is_private(owner_sid, allowed, expected_owner_sid=user_sid):
        raise CredentialsError(
            f"Refusing to read {path}: its Windows access control list lets other "
            "users read it. Run 'pepper login' again to recreate it with private "
            "permissions."
        )


def _check_mode(mode: int, path: Path, fd: int | None = None) -> None:
    """Raise :class:`CredentialsError` if the opened file is wider than owner-only.

    POSIX: world/group bits in ``mode`` (from the opened file's ``fstat``).
    Windows: the DACL must grant only the owner and SYSTEM, checked on the
    opened handle when ``fd`` is given (see :func:`_require_private_windows_acl`).
    """
    if sys.platform.startswith("win"):
        _require_private_windows_acl(path, fd)
        return
    mode &= 0o777
    # Anything with the group / world read or write bits set is too
    # permissive. 0o077 == "group + world rwx mask"; non-zero AND
    # means *some* permission bit outside owner-only is set.
    if mode & 0o077:
        raise CredentialsError(
            f"Refusing to read {path}: permissions are {oct(mode)} but must be 0600. "
            f"Run: chmod 600 {path}"
        )


def load() -> Credentials:
    """Read + parse the credentials file.

    Raises:
        CredentialsError: file missing, malformed, has insecure perms,
            or is missing one of the required keys.

    """
    path = credentials_path()
    # Refuse symlinks and non-regular files, checking the file actually opened.
    # lstat (never a following stat) classifies the path itself first, so a symlink
    # loop or an inaccessible target is a prompt CredentialsError rather than a
    # following stat's PermissionError or a misreported "no credentials". Then
    # O_NOFOLLOW (POSIX) makes the open itself refuse a swapped-in symlink, and
    # fstat on the returned fd proves a regular file with the mode we enforce.
    # Windows has no O_NOFOLLOW, so there the lstat check narrows the race but a
    # swap between check and open can still redirect the read; the fstat check
    # still applies on every platform.
    try:
        linked = os.lstat(path)
    except FileNotFoundError:
        raise CredentialsError(f"No credentials at {path}. Run 'pepper login' first.") from None
    except OSError as exc:
        raise CredentialsError(f"Could not read {path}: {exc.strerror or exc}") from exc
    if stat.S_ISLNK(linked.st_mode):
        raise CredentialsError(
            f"Refusing to read {path}: it is a symbolic link. "
            "Run 'pepper login' to recreate it as a regular file."
        )
    if stat.S_ISDIR(linked.st_mode):
        raise CredentialsError(
            f"Refusing to read {path}: it is a directory, not a regular file. "
            f"Remove it (rmdir {path}) and run 'pepper login' to recreate it."
        )
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_NONBLOCK"):
        # Without it, opening a FIFO blocks until a writer appears and never reaches
        # the fstat below; O_NONBLOCK is ignored for regular files.
        flags |= os.O_NONBLOCK
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise CredentialsError(
                f"Refusing to read {path}: it is a symbolic link. "
                "Run 'pepper login' to recreate it as a regular file."
            ) from exc
        if exc.errno == errno.ENOENT:
            raise CredentialsError(f"No credentials at {path}. Run 'pepper login' first.") from exc
        raise CredentialsError(f"Could not read {path}: {exc.strerror or exc}") from exc
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            raise CredentialsError(
                f"Refusing to read {path}: not a regular file. "
                "Run 'pepper login' to recreate it as a regular file."
            )
        _check_mode(opened.st_mode, path, fd)
    except BaseException:
        os.close(fd)
        raise
    try:
        # Builtin open owns the fd via closefd: same semantics as os.fdopen without
        # routing through the os module's fdopen attribute.
        with open(fd, "rb", closefd=True) as fh:
            data = tomllib.load(fh)
    except UnicodeDecodeError as exc:
        raise CredentialsError(f"Credentials file {path} is not valid UTF-8: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise CredentialsError(f"Credentials file {path} is not valid TOML: {exc}") from exc
    server_url = data.get("server_url")
    token = data.get("token")
    if not isinstance(server_url, str) or not isinstance(token, str):
        raise CredentialsError(
            f"Credentials file {path} is missing 'server_url' and/or 'token'. "
            f"Run 'pepper login' to recreate it."
        )
    # The file is user-editable, so its URL is checked before the token is ever sent to it.
    try:
        server_url = validate_server_url(server_url)
    except ValueError as exc:
        raise InvalidServerUrlError(
            f"Credentials file {path}: {exc} Run `pepper login --server <url>` to replace it."
        ) from exc
    return Credentials(server_url=server_url, token=SecretStr(token))


def save(server_url: str, token: SecretStr) -> Path:
    """Write the credentials file with ``0600`` permissions, replacing any old one atomically.

    The new content goes to a uniquely named temporary file in the same directory, created by
    ``mkstemp`` with mode ``0600`` (so it is never visible with wider permissions, whatever the
    umask), flushed and fsynced, and only then moved over the destination with ``os.replace``.
    On Windows the empty temp file gets its private DACL before any token bytes are written
    and is verified again before the replace. Until that rename the previous file is
    untouched, so a failed or interrupted write leaves the last good login in place; the
    temporary file is removed on any failure.

    Returns the path that was written for the caller to surface.
    """
    path = credentials_path()
    if is_blocking_directory(path):
        # os.replace cannot replace a directory with a file. Refuse before touching
        # anything (login calls this only after minting/validating a token, and a
        # directory here must fail with the recovery instruction, not EISDIR). A
        # symlink to a regular file never reaches this: os.replace replaces the
        # link itself.
        raise CredentialsError(
            f"Refusing to write {path}: it is a directory or a symlink to one. "
            f"Remove it (rmdir {path}) and run 'pepper login' again."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    # ``chmod`` the parent too — leaking the directory listing leaks
    # less than the file contents, but a public ``~/.config/pepper/``
    # still signals "this user has Pepper credentials" to anyone with
    # a directory traversal bug. Keep it private. ``OSError`` swallowed
    # because permission to chmod a parent we don't fully own is rare
    # but not impossible (NFS / setgid dirs); the file's own 0600 is
    # the load-bearing protection so a directory failure isn't fatal.
    with contextlib.suppress(OSError):
        path.parent.chmod(0o700)

    if sys.platform.startswith("win"):
        try:
            fd, tmp = _create_private_windows_temp(
                path.parent, prefix=".credentials.", suffix=".tmp"
            )
        except CredentialsError:
            raise
        except OSError as exc:
            raise CredentialsError(
                f"Refusing to write {path}: could not create temporary file with private "
                f"Windows permissions ({exc.strerror or exc}). Run 'pepper login' again."
            ) from exc
    else:
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".credentials.", suffix=".tmp")
        tmp = Path(tmp_name)
    try:
        # On Windows, verify the opened handle's private ACL before writing any token bytes.
        if sys.platform.startswith("win"):
            try:
                _require_private_windows_acl(tmp, fd)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.close(fd)
                raise
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(_serialize(server_url, token))
            fh.flush()
            os.fsync(fh.fileno())
        if sys.platform.startswith("win"):
            # Verify the private DACL and current-user owner again before the
            # atomic replace, so the destination never gets an unverified file.
            _require_private_windows_acl(tmp)
        else:
            # Defense-in-depth: ``mkstemp`` already creates 0600, independent of the umask.
            tmp.chmod(stat.S_IRUSR | stat.S_IWUSR)
        os.replace(tmp, path)
    except BaseException:
        # Best-effort cleanup; surfacing the original exception is more useful than masking
        # it with a follow-up OSError.
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    return path


def delete() -> bool:
    """Remove the credentials file. Returns ``True`` if a file existed
    and was removed, ``False`` if there was nothing to delete. Doesn't
    touch the parent directory."""
    path = credentials_path()
    try:
        linked = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise CredentialsError(f"Could not access {path}: {exc.strerror or exc}") from exc
    if stat.S_ISDIR(linked.st_mode):
        raise CredentialsError(
            f"Refusing to remove {path}: it is a directory. "
            f"Remove it (rmdir {path}) to clear the way for 'pepper login'."
        )
    # Unlink never follows the final component: a broken or looping symlink, and a
    # symlink into an inaccessible target, are removed as links, like load() refuses.
    # A failure here (read-only parent, a concurrent logout winning the race) is a
    # clean CredentialsError or a plain False, never an uncaught OSError traceback.
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise CredentialsError(f"Could not remove {path}: {exc.strerror or exc}") from exc
    return True


def _serialize(server_url: str, token: SecretStr) -> str:
    """Format the credentials TOML.

    Two scalar string keys, hand-written so we don't pull in a TOML
    writer for one tiny file. The token is unwrapped via
    ``.get_secret_value()`` only here at the I/O boundary — every
    other site holds the :class:`SecretStr`. Escapes backslashes and
    double-quotes per the TOML basic-string spec — covers the
    realistic edge cases (Windows paths in URLs are nonsense; quotes
    in tokens shouldn't happen with our base32 alphabet, but defense
    in depth).
    """
    return (
        "# pepper-cli credentials — do not share. 0600 on disk; "
        "`pepper logout` removes it.\n"
        f'server_url = "{_escape_basic(server_url)}"\n'
        f'token = "{_escape_basic(token.get_secret_value())}"\n'
    )


def _escape_basic(s: str) -> str:
    """Escape a string for a TOML basic string (double-quoted).

    Covers the subset that matters for our two fields: backslash,
    double-quote, control characters. Hand-written rather than
    pulling in ``tomli_w`` because the input space is tiny.
    """
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ord(ch) < 0x20 or ch == "\x7f":
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return "".join(out)
