"""The installed package version and the ``User-Agent`` every request sends."""

from __future__ import annotations

import re
from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import httpx
    from packaging.version import Version

#: Distribution name on PyPI (the import package is ``pepper_cli``).
DISTRIBUTION = "vycari-pepper"

#: Reported when package metadata is missing, e.g. running from a bare source tree.
UNKNOWN_VERSION = "0+unknown"

# The characters a version string is made of. The version goes into an HTTP
# header, so anything else (whitespace, a line break, non-ASCII) is refused.
_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+!_-]{0,63}")


def get_version() -> str:
    """Installed ``vycari-pepper`` version, or :data:`UNKNOWN_VERSION`.

    Also :data:`UNKNOWN_VERSION` when the metadata holds something that is not
    shaped like a version, so the value is always safe in a header.
    """
    try:
        _found = version(DISTRIBUTION)
    except PackageNotFoundError:
        return UNKNOWN_VERSION
    return _found if _VERSION_RE.fullmatch(_found) else UNKNOWN_VERSION


#: Sent as ``User-Agent`` on every HTTP request the CLI makes.
USER_AGENT = f"pepper-cli/{get_version()}"


def parse_version(v: str) -> Version:
    """Parse version string according to PEP 440."""
    from packaging.version import Version

    return Version(v)


def is_git_install() -> bool:
    """Return True if installed from an unpinned git branch/commit, False otherwise."""
    try:
        import json
        from importlib.metadata import distribution

        dist = distribution(DISTRIBUTION)
        raw = dist.read_text("direct_url.json")
        if not raw:
            return False
        data = json.loads(raw)
        if not isinstance(data, dict):
            return False
        if "dir_info" in data:
            return False
        vcs_info = data.get("vcs_info")
        if not isinstance(vcs_info, dict):
            return False
        if vcs_info.get("requested_revision"):
            return False
        return vcs_info.get("vcs") == "git"
    except Exception:
        return False


def _receipt_requirements() -> list[dict]:
    """The ``requirements`` entries of this uv tool install's receipt (``[]`` when unreadable)."""
    import sys
    import tomllib
    from pathlib import Path

    receipt = Path(sys.prefix) / "uv-receipt.toml"
    try:
        with receipt.open("rb") as fh:
            data = tomllib.load(fh)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return []
    tool = data.get("tool")
    requirements = tool.get("requirements") if isinstance(tool, dict) else None
    if not isinstance(requirements, list):
        return []
    return [e for e in requirements if isinstance(e, dict) and isinstance(e.get("name"), str)]


def _is_this_package(entry: dict) -> bool:
    from packaging.utils import canonicalize_name

    return canonicalize_name(entry["name"].split("[")[0]) == canonicalize_name(DISTRIBUTION)


def uv_tool_requirement() -> str | None:
    """The requirement ``uv tool install`` recorded for this package, pin included.

    ``None`` when this is not a uv tool install, the receipt cannot be read, or it lists no
    requirement for this distribution.
    """
    for entry in _receipt_requirements():
        if _is_this_package(entry):
            specifier = entry.get("specifier")  # singular: uv's receipt and lock serialization
            return entry["name"] + (specifier if isinstance(specifier, str) else "")
    return None


def uv_tool_with_requirements() -> list[str]:
    """The ``--with`` packages the receipt records beside this one, as requirement strings.

    A re-install with ``--force`` rewrites the receipt, so these have to be passed again or
    they are dropped. Each keeps its extras and marker. Entries with a path or git source
    cannot be rebuilt from the receipt and are left out.
    """
    out: list[str] = []
    for entry in _receipt_requirements():
        if _is_this_package(entry) or {"path", "directory", "git", "url"} & entry.keys():
            continue
        out.append(_requirement_string(entry))
    return out


def _requirement_string(entry: dict) -> str:
    """A receipt entry as a PEP 508 requirement: name, extras, specifier and marker.

    uv records extras (``extras = ["socks"]``) and an environment marker (``marker = "..."``)
    as keys beside ``name`` and ``specifier``. Dropping them would re-install the package
    without its extra's dependencies, or on a platform the marker excluded.
    """
    requirement = entry["name"]
    extras = entry.get("extras")
    if isinstance(extras, list):
        names = [e for e in extras if isinstance(e, str)]
        if names:
            requirement += "[" + ",".join(names) + "]"
    specifier = entry.get("specifier")
    if isinstance(specifier, str):
        requirement += specifier
    marker = entry.get("marker")
    if isinstance(marker, str) and marker:
        requirement += "; " + marker
    return requirement


def is_pinned(
    requirement: str, target: str | None = None, *, upgrade_required: bool = False
) -> bool:
    """Whether ``uv tool upgrade`` would stay where it is, for ``target`` when given.

    A floor (``>=0.3``) and an exclusion (``!=0.2``) both still let it move up, so neither is
    a pin on its own; anything that names a version to stay at, or a range to stay in, is.
    With ``target`` known the question is whether the requirement still admits it, so an
    exclusion that covers it (``!=0.4``, ``!=0.4.*``) is a pin.

    ``upgrade_required`` is a 426: the server refuses this client, so a no-op upgrade is the
    worst outcome. With no ``target`` to test against, any recorded specifier counts as a pin.
    """
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.version import InvalidVersion

    try:
        specifier = Requirement(requirement).specifier
    except InvalidRequirement:
        return False
    if any(spec.operator not in (">=", "!=") for spec in specifier):
        return True
    if target is None:
        return upgrade_required and len(specifier) > 0
    try:
        return not specifier.contains(target, prereleases=True)
    except InvalidVersion:
        return upgrade_required and len(specifier) > 0


def pinned_below(latest: str) -> str | None:
    """The recorded requirement that keeps this install off ``latest``, or ``None``.

    A specifier that admits ``latest`` can take it with ``uv tool upgrade``; one that excludes
    it makes the offer a loop, because the upgrade keeps the pin from the receipt (#127).
    """
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.version import InvalidVersion

    requirement = uv_tool_requirement()
    if requirement is None:
        return None
    try:
        return (
            None
            if Requirement(requirement).specifier.contains(latest, prereleases=True)
            else requirement
        )
    except (InvalidRequirement, InvalidVersion):
        return None


def _cache_path() -> Path:
    import os
    from pathlib import Path

    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "pepper" / "update-check.json"


def _read_cached_version(*, cache_ttl: float) -> tuple[bool, str | None]:
    """Read cached latest version if within TTL.

    Returns (hit, version) where hit is True if within TTL, False if missing/expired.
    """
    import json
    import time

    cache_file = _cache_path()
    try:
        if cache_file.is_file():
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            last_checked = float(data.get("last_checked", 0))
            if 0 <= time.time() - last_checked < cache_ttl:
                ver = data.get("latest_version")
                return True, (str(ver) if ver else None)
    except Exception:
        return False, None
    return False, None


def _write_cached_version(version: str) -> None:
    """Write check timestamp and detected version to cache."""
    import contextlib
    import json
    import time

    with contextlib.suppress(Exception):
        cache_file = _cache_path()
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"last_checked": time.time(), "latest_version": version})
        cache_file.write_text(payload, encoding="utf-8")


def _http_get(url: str, timeout: float) -> httpx.Response:
    """GET ``url`` through the shared, proxy-synchronized client factory (#419).

    Imported lazily: ``api_client`` imports this module for ``USER_AGENT`` /
    ``get_version``, so the factory cannot be imported at module load without a
    cycle. A bare ``httpx.get`` here would construct a client straight from the
    proxy environment, racing the NO_PROXY probe's temporary environment swap
    on the update-check thread.
    """
    from pepper_cli import api_client

    with api_client.make_http_client(timeout=timeout, headers={"User-Agent": USER_AGENT}) as client:
        return client.get(url)


def check_latest_version(
    *,
    timeout: float = 3.0,
    cache_ttl: float = 86400.0,
    should_stop: Callable[[], bool] | None = None,
) -> str | None:
    """Check PyPI or GitHub for the latest release of ``vycari-pepper``.

    Returns the latest version string if newer than current, else ``None``.
    Never raises: network failures, timeouts, and unexpected responses return ``None``.
    ``should_stop`` abandons the check between requests when the caller is closing.
    """
    import os

    if should_stop is not None and should_stop():
        return None
    if os.environ.get("PEPPER_NO_UPDATE_CHECK", "").strip().lower() in ("1", "true", "yes"):
        return None
    current = get_version()
    if current == UNKNOWN_VERSION:
        return None

    if cache_ttl > 0:
        hit, cached = _read_cached_version(cache_ttl=cache_ttl)
        if hit:
            if (
                cached is not None
                and _VERSION_RE.fullmatch(cached)
                and parse_version(cached) > parse_version(current)
            ):
                return cached
            return None

    try:
        import contextlib

        latest: str | None = None
        if is_git_install():
            if should_stop is not None and should_stop():
                return None
            resp = _http_get(
                "https://api.github.com/repos/Vycari/pepper-cli/releases/latest", timeout
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict):
                    name = str(data.get("tag_name") or "").lstrip("v")
                    if _VERSION_RE.fullmatch(name):
                        latest = name
            if not latest:
                if should_stop is not None and should_stop():
                    return None
                resp = _http_get("https://api.github.com/repos/Vycari/pepper-cli/tags", timeout)
                if resp.status_code == 200:
                    tags = resp.json()
                    if isinstance(tags, list):
                        best_ver = None
                        best_str = None
                        for t in tags:
                            name = str(t.get("name", "")).lstrip("v")
                            if _VERSION_RE.fullmatch(name):
                                with contextlib.suppress(Exception):
                                    v_obj = parse_version(name)
                                    if best_ver is None or v_obj > best_ver:
                                        best_ver = v_obj
                                        best_str = name
                        latest = best_str
            if not latest:
                if should_stop is not None and should_stop():
                    return None
                resp = _http_get(f"https://pypi.org/pypi/{DISTRIBUTION}/json", timeout)
                if resp.status_code == 200:
                    data = resp.json()
                    latest = str(data.get("info", {}).get("version") or "")
        else:
            if should_stop is not None and should_stop():
                return None
            resp = _http_get(f"https://pypi.org/pypi/{DISTRIBUTION}/json", timeout)
            if resp.status_code == 200:
                data = resp.json()
                latest = str(data.get("info", {}).get("version") or "")

        if should_stop is not None and should_stop():
            return None
        if latest and _VERSION_RE.fullmatch(latest):
            if cache_ttl > 0:
                _write_cached_version(latest)
            if parse_version(latest) > parse_version(current):
                return latest
            return None
    except Exception:
        return None
    return None
