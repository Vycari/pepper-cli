"""Tests for ``ApiClient.download_takeout``.

Uses ``httpx.MockTransport`` like the rest of the client tests. The
interesting behavior here is streaming to disk (not buffering the whole
body), validating the staged archive before it replaces the destination
(#534), fsyncing file then directory around the rename (#535), and picking
a sensible output filename when the caller doesn't supply one.
"""

from __future__ import annotations

import io
import os
import struct
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from pepper_cli import api_client
from pepper_cli.secret import SecretStr


def _mock(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _zip_bytes(entry_text: str = "hello takeout") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", '{"account": "alice"}')
        archive.writestr("data.txt", entry_text)
    return buffer.getvalue()


_ZIP_BYTES = _zip_bytes()
_EMPTY_ZIP_BYTES = b"PK\x05\x06" + b"\x00" * 18  # bare end-of-central-directory record, no entries


def test_download_takeout_writes_bytes_and_sends_bearer_header(tmp_path) -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["method"] = request.method
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(
            200,
            content=_ZIP_BYTES,
            headers={
                "content-type": "application/zip",
                "content-disposition": 'attachment; filename="pepper-takeout-alice-x.zip"',
            },
        )

    out_path = tmp_path / "out.zip"
    with api_client.ApiClient(
        server_url="http://example.com",
        token=SecretStr("pep_pat_abc"),
        client=_mock(handler),
    ) as api:
        result = api.download_takeout(out_path=str(out_path))

    assert result == str(out_path)
    assert out_path.read_bytes() == _ZIP_BYTES
    assert seen["method"] == "GET"
    assert seen["url"] == "http://example.com/api/v1/takeout"
    assert seen["auth"] == "Bearer pep_pat_abc"


def test_download_takeout_sends_no_query_params(tmp_path) -> None:
    """There is no credential opt-in to send — the server never exports
    them, so the client has no flag to forward."""
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["query"] = str(request.url.params)
        return httpx.Response(200, content=_ZIP_BYTES)

    out_path = tmp_path / "out.zip"
    with api_client.ApiClient(
        server_url="http://example.com",
        token=SecretStr("pep_pat_abc"),
        client=_mock(handler),
    ) as api:
        api.download_takeout(out_path=str(out_path))

    assert seen["query"] == ""


def test_download_takeout_uses_content_disposition_filename_when_out_omitted(tmp_path) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_ZIP_BYTES,
            headers={"content-disposition": 'attachment; filename="pepper-takeout-bob-y.zip"'},
        )

    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        _chdir(tmp_path),
    ):
        result = api.download_takeout()

    assert result == "pepper-takeout-bob-y.zip"
    assert (tmp_path / "pepper-takeout-bob-y.zip").read_bytes() == _ZIP_BYTES


@pytest.mark.parametrize(
    "hostile",
    [
        "../../evil.zip",
        "/etc/evil.zip",
        "..\\..\\evil.zip",
        "..",
    ],
)
def test_download_takeout_sanitizes_hostile_content_disposition_filename(tmp_path, hostile) -> None:
    """A malicious server's filename= can't steer the write outside the
    working directory — traversal collapses to a basename, and a bare
    ``..`` falls back to the default name."""

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_ZIP_BYTES,
            headers={"content-disposition": f'attachment; filename="{hostile}"'},
        )

    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        _chdir(tmp_path),
    ):
        result = api.download_takeout()

    expected = "evil.zip" if "evil" in hostile else api_client.DEFAULT_TAKEOUT_FILENAME
    assert result == expected
    assert (tmp_path / expected).read_bytes() == _ZIP_BYTES
    # Nothing escaped tmp_path: the only entry is the sanitized file.
    assert [p.name for p in tmp_path.iterdir()] == [expected]


def test_download_takeout_falls_back_to_default_filename(tmp_path) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_ZIP_BYTES)  # no content-disposition at all

    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        _chdir(tmp_path),
    ):
        result = api.download_takeout()

    assert result == api_client.DEFAULT_TAKEOUT_FILENAME
    assert (tmp_path / api_client.DEFAULT_TAKEOUT_FILENAME).read_bytes() == _ZIP_BYTES


def test_download_takeout_leaves_no_partial_file_when_stream_fails(tmp_path) -> None:
    """A connection dropped mid-body must not leave a truncated archive
    (or its .part staging file) behind — a half-written zip at the final
    path could later pass for a complete backup."""

    def _bomb():
        yield b"PK\x05\x06"
        raise RuntimeError("connection dropped mid-stream")

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_bomb())

    out_path = tmp_path / "out.zip"
    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        pytest.raises(RuntimeError),
    ):
        api.download_takeout(out_path=str(out_path))

    assert list(tmp_path.iterdir()) == []


def test_download_takeout_keeps_the_previous_archive_when_the_stream_fails(tmp_path) -> None:
    out_path = tmp_path / "out.zip"
    out_path.write_bytes(b"previous complete archive")

    def _bomb():
        yield b"PK\x05\x06"
        raise RuntimeError("connection dropped mid-stream")

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_bomb())

    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        pytest.raises(RuntimeError),
    ):
        api.download_takeout(out_path=str(out_path))

    assert out_path.read_bytes() == b"previous complete archive"
    assert [p.name for p in tmp_path.iterdir()] == ["out.zip"]


def test_download_takeout_leaves_a_sibling_part_file_alone(tmp_path) -> None:
    out_path = tmp_path / "out.zip"
    sibling = tmp_path / "out.zip.part"
    sibling.write_bytes(b"someone else's partial download")

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_ZIP_BYTES)

    with api_client.ApiClient(
        server_url="http://example.com",
        token=SecretStr("pep_pat_abc"),
        client=_mock(handler),
    ) as api:
        api.download_takeout(out_path=str(out_path))

    assert out_path.read_bytes() == _ZIP_BYTES
    assert sibling.read_bytes() == b"someone else's partial download"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.zip", "out.zip.part"]


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="the pytest temp path plus a 250-byte name can exceed MAX_PATH",
)
def test_download_takeout_stages_a_name_near_the_filename_limit(tmp_path) -> None:
    """A 250-byte destination fits beside the old five-byte ``.part`` suffix.
    The staging name must not add the full destination name."""
    out_name = "a" * 246 + ".zip"
    out_path = tmp_path / out_name

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_ZIP_BYTES)

    with api_client.ApiClient(
        server_url="http://example.com",
        token=SecretStr("pep_pat_abc"),
        client=_mock(handler),
    ) as api:
        result = api.download_takeout(out_path=str(out_path))

    assert result == str(out_path)
    assert out_path.read_bytes() == _ZIP_BYTES
    assert [p.name for p in tmp_path.iterdir()] == [out_name]


def test_concurrent_downloads_use_separate_staging_files(tmp_path) -> None:
    out_path = tmp_path / "out.zip"
    second_started = threading.Event()
    first_done = threading.Event()
    first_body = _zip_bytes("first-half-second-half")
    second_body = _zip_bytes("other-half-tail-half")

    def first_stream():
        yield first_body[:10]
        assert second_started.wait(5)
        yield first_body[10:]

    def second_stream():
        yield second_body[:10]
        second_started.set()
        assert first_done.wait(5)
        yield second_body[10:]

    def download(stream):
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=stream())

        with api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api:
            return api.download_takeout(out_path=str(out_path))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(download, first_stream)
        second = pool.submit(download, second_stream)
        try:
            first_result = first.result(timeout=10)
        finally:
            first_done.set()
        second_result = second.result(timeout=10)

    assert first_result == second_result == str(out_path)
    assert out_path.read_bytes() == second_body
    assert [p.name for p in tmp_path.iterdir()] == ["out.zip"]


def test_download_takeout_rejects_redirect_without_writing_file(tmp_path) -> None:
    """Httpx doesn't follow redirects by default — a 302's body must
    raise, not get written to disk as a fake archive."""

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"location": "http://elsewhere.example.com/"},
            content=b"<html>moved</html>",
        )

    out_path = tmp_path / "out.zip"
    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        pytest.raises(api_client.ApiError) as ei,
    ):
        api.download_takeout(out_path=str(out_path))

    assert ei.value.status == 302
    assert list(tmp_path.iterdir()) == []


def test_download_takeout_raises_api_error_on_404_without_writing_file(tmp_path) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "not found"})

    out_path = tmp_path / "out.zip"
    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        pytest.raises(api_client.ApiError) as ei,
    ):
        api.download_takeout(out_path=str(out_path))

    assert ei.value.status == 404
    assert ei.value.detail == "not found"
    assert not out_path.exists()


# ---------------------------------------------------------------------------
# Archive validation (#534): a 2xx body that is not a readable ZIP must
# never replace a previously valid backup.


def test_download_takeout_valid_zip_replaces_the_previous_archive(tmp_path) -> None:
    out_path = tmp_path / "out.zip"
    out_path.write_bytes(b"previous complete archive")

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_ZIP_BYTES)

    with api_client.ApiClient(
        server_url="http://example.com",
        token=SecretStr("pep_pat_abc"),
        client=_mock(handler),
    ) as api:
        result = api.download_takeout(out_path=str(out_path))

    assert result == str(out_path)
    assert out_path.read_bytes() == _ZIP_BYTES
    assert [p.name for p in tmp_path.iterdir()] == ["out.zip"]


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not a zip archive",
        _ZIP_BYTES[: len(_ZIP_BYTES) // 2],
        _EMPTY_ZIP_BYTES,
    ],
    ids=["empty-body", "non-zip-200", "truncated-zip", "zero-entry-zip"],
)
def test_download_takeout_refuses_an_unreadable_archive_and_keeps_the_previous_one(
    tmp_path, body
) -> None:
    out_path = tmp_path / "out.zip"
    out_path.write_bytes(b"previous complete archive")

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        pytest.raises(api_client.InvalidTakeoutArchiveError) as ei,
    ):
        api.download_takeout(out_path=str(out_path))

    # Structured like every other server failure: an ApiError the CLI's
    # generic handler reports, carrying the 2xx status actually received.
    assert isinstance(ei.value, api_client.ApiError)
    assert ei.value.status == 200
    assert "not a readable ZIP archive" in (ei.value.detail or "")
    assert out_path.read_bytes() == b"previous complete archive"
    # The staging file is removed, not left beside the destination.
    assert [p.name for p in tmp_path.iterdir()] == ["out.zip"]


def test_download_takeout_refuses_an_empty_body_without_writing_a_file(tmp_path) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"")

    out_path = tmp_path / "out.zip"
    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        pytest.raises(api_client.InvalidTakeoutArchiveError),
    ):
        api.download_takeout(out_path=str(out_path))

    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Archive validation error translation (#540): failures zipfile raises for
# a malformed archive while opening it or reading an entry in testzip (a
# corrupt entry name, a damaged compressed stream, or a compression method
# it does not support) must become InvalidTakeoutArchiveError too, not
# tracebacks. Each payload below is first checked against zipfile directly
# so the download assertion really exercises the new translation, then
# served as a 200 body.


def _assert_reading_archive_raises(body: bytes, error_type) -> None:
    with pytest.raises(error_type), zipfile.ZipFile(io.BytesIO(body)) as archive:
        archive.testzip()


def _assert_download_refuses_body(tmp_path, body: bytes) -> None:
    out_path = tmp_path / "out.zip"
    out_path.write_bytes(b"previous complete archive")

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    with (
        api_client.ApiClient(
            server_url="http://example.com",
            token=SecretStr("pep_pat_abc"),
            client=_mock(handler),
        ) as api,
        pytest.raises(api_client.InvalidTakeoutArchiveError) as ei,
    ):
        api.download_takeout(out_path=str(out_path))

    assert isinstance(ei.value, api_client.ApiError)
    assert ei.value.status == 200
    assert "not a readable ZIP archive" in (ei.value.detail or "")
    assert out_path.read_bytes() == b"previous complete archive"
    # The staging file is removed, not left beside the destination.
    assert [p.name for p in tmp_path.iterdir()] == ["out.zip"]


def _corrupt_utf8_filename_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("caf\u00e9.txt", "hello takeout")
    data = bytearray(buffer.getvalue())
    name = "caf\u00e9.txt".encode()
    # The name appears in the local header and the central directory. Break
    # its UTF-8 decoding in both by replacing the first byte of the
    # two-byte encoding of the accented character with 0xFF.
    search_from = 0
    while True:
        position = data.find(name, search_from)
        if position < 0:
            break
        data[position + 3] = 0xFF
        search_from = position + 1
    return bytes(data)


def _damaged_compressed_zip(compression: int) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        archive.writestr("data.txt", "A" * 10000)
    data = bytearray(buffer.getvalue())
    filename_len, extra_len = struct.unpack_from("<HH", data, 26)
    data_start = 30 + filename_len + extra_len
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as archive:
        compressed_size = archive.infolist()[0].compress_size
    data[data_start + compressed_size // 2] ^= 0xFF
    return bytes(data)


def _unsupported_compression_method_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.txt", "hello takeout")
    data = bytearray(buffer.getvalue())
    unsupported_method = 99
    # Local header compression method, and the central directory copy of it
    # that zipfile dispatches on when the entry is opened.
    struct.pack_into("<H", data, 8, unsupported_method)
    central_offset = data.find(b"PK\x01\x02")
    assert central_offset >= 0
    struct.pack_into("<H", data, central_offset + 10, unsupported_method)
    return bytes(data)


def test_download_takeout_refuses_a_zip_with_a_corrupt_utf8_filename(tmp_path) -> None:
    body = _corrupt_utf8_filename_zip()
    _assert_reading_archive_raises(body, UnicodeDecodeError)
    _assert_download_refuses_body(tmp_path, body)


def test_download_takeout_refuses_a_zip_with_damaged_lzma_data(tmp_path) -> None:
    lzma = pytest.importorskip("lzma", reason="lzma is not available on this Python")
    if not hasattr(zipfile, "ZIP_LZMA"):
        pytest.skip("zipfile has no LZMA support on this Python")
    body = _damaged_compressed_zip(zipfile.ZIP_LZMA)
    _assert_reading_archive_raises(body, lzma.LZMAError)
    _assert_download_refuses_body(tmp_path, body)


def test_download_takeout_refuses_a_zip_with_an_unsupported_compression_method(tmp_path) -> None:
    body = _unsupported_compression_method_zip()
    _assert_reading_archive_raises(body, NotImplementedError)
    _assert_download_refuses_body(tmp_path, body)


def _duplicate_name_zip_with_corrupt_first_entry() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.txt", "hello world " * 20)
        archive.writestr("data.txt", "hello world " * 20)
    data = bytearray(buffer.getvalue())
    # Corrupt the first copy's compressed data. testzip() reopens by name and
    # resolves duplicates to the last (valid) copy, so it reports no error;
    # only opening each ZipInfo directly reaches the corrupt first entry.
    first_offset = 0
    filename_len, extra_len = struct.unpack_from("<HH", data, first_offset + 26)
    data_start = first_offset + 30 + filename_len + extra_len
    data[data_start] ^= 0xFF
    data[data_start + 1] ^= 0xFF
    return bytes(data)


def test_download_takeout_refuses_a_zip_with_a_corrupt_duplicate_entry(tmp_path) -> None:
    body = _duplicate_name_zip_with_corrupt_first_entry()
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        assert len(archive.infolist()) == 2
        assert archive.testzip() is None  # by-name check misses the first copy
    _assert_download_refuses_body(tmp_path, body)


def test_download_takeout_refuses_a_zip_with_damaged_zstd_data(tmp_path) -> None:
    zstd = pytest.importorskip(
        "compression.zstd", reason="compression.zstd is not available before Python 3.14"
    )
    compression_method = getattr(zipfile, "ZIP_ZSTANDARD", None)
    if compression_method is None:
        pytest.skip("zipfile has no Zstandard support on this Python")
    body = _damaged_compressed_zip(compression_method)
    _assert_reading_archive_raises(body, zstd.ZstdError)
    _assert_download_refuses_body(tmp_path, body)


# ---------------------------------------------------------------------------
# Durability (#535): stream, fsync the file, replace, then fsync the
# directory. Recorded with monkeypatched os.fsync / os.replace wrappers
# that delegate to the real calls, so the download really happens.


def test_download_takeout_fsync_ordering_around_the_replace(tmp_path, monkeypatch) -> None:
    events: list[str] = []
    fsync_calls: list[str] = []

    def body_stream():
        yield _ZIP_BYTES[:10]
        yield _ZIP_BYTES[10:]
        events.append("stream_exhausted")

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body_stream())

    real_fsync = os.fsync
    real_replace = os.replace

    def recording_fsync(fd: int) -> None:
        label = "fsync_file" if not fsync_calls else "fsync_directory"
        fsync_calls.append(label)
        events.append(label)
        real_fsync(fd)

    def recording_replace(src, dst) -> None:
        events.append("replace")
        real_replace(src, dst)

    monkeypatch.setattr(api_client.os, "fsync", recording_fsync)
    monkeypatch.setattr(api_client.os, "replace", recording_replace)

    out_path = tmp_path / "out.zip"
    with api_client.ApiClient(
        server_url="http://example.com",
        token=SecretStr("pep_pat_abc"),
        client=_mock(handler),
    ) as api:
        api.download_takeout(out_path=str(out_path))

    assert out_path.read_bytes() == _ZIP_BYTES
    assert events.index("stream_exhausted") < events.index("fsync_file")
    assert events.index("fsync_file") < events.index("replace")
    assert fsync_calls.count("fsync_file") == 1
    if sys.platform == "win32":
        # Opening a directory to fsync it is refused on Windows, so no
        # directory fsync is attempted there; the file fsync above still ran.
        assert "fsync_directory" not in events
    else:
        assert events.index("replace") < events.index("fsync_directory")
        assert fsync_calls.count("fsync_directory") == 1


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows refuses to open a directory for fsync before os.fsync is reached",
)
def test_download_takeout_still_succeeds_when_the_directory_fsync_is_refused(
    tmp_path, monkeypatch
) -> None:
    """A platform that refuses the directory sync must not fail a download
    whose rename already happened; the refusal is suppressed (#535)."""
    real_fsync = os.fsync
    attempts = 0

    def refusing_fsync(fd: int) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 2:  # the directory fsync, after the file fsync
            raise OSError("directory fsync unsupported")
        real_fsync(fd)

    monkeypatch.setattr(api_client.os, "fsync", refusing_fsync)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_ZIP_BYTES)

    out_path = tmp_path / "out.zip"
    with api_client.ApiClient(
        server_url="http://example.com",
        token=SecretStr("pep_pat_abc"),
        client=_mock(handler),
    ) as api:
        result = api.download_takeout(out_path=str(out_path))

    assert result == str(out_path)
    assert out_path.read_bytes() == _ZIP_BYTES
    assert attempts == 2


class _chdir:
    """Minimal context manager to run a block inside ``path`` and
    restore the original cwd on exit — avoids pulling in a fixture just
    for the two tests that rely on the client's relative-path default.
    """

    def __init__(self, path) -> None:
        self._path = path
        self._prev: str | None = None

    def __enter__(self) -> None:
        import os

        self._prev = os.getcwd()
        os.chdir(self._path)

    def __exit__(self, *exc_info) -> None:
        import os

        if self._prev is not None:
            os.chdir(self._prev)


# ---------------------------------------------------------------------------
# Private permissions (#301): the archive is the account's data.


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
@pytest.mark.parametrize("existing", [False, True])
def test_download_takeout_writes_an_owner_only_archive(tmp_path, existing: bool) -> None:
    import os

    out_path = tmp_path / "out.zip"
    if existing:
        out_path.write_bytes(b"previous archive")
        out_path.chmod(0o644)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_ZIP_BYTES)

    old = os.umask(0)
    try:
        with api_client.ApiClient(
            server_url="http://example.com", token=SecretStr("pep_pat_abc"), client=_mock(handler)
        ) as api:
            api.download_takeout(out_path=str(out_path))
    finally:
        os.umask(old)

    assert out_path.read_bytes() == _ZIP_BYTES
    assert out_path.stat().st_mode & 0o777 == 0o600
