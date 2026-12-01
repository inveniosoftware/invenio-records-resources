# SPDX-FileCopyrightText: 2025 CESNET i.a.l.e.
# SPDX-License-Identifier: MIT

"""Zip file extractor/listing using cached TOC for efficient extraction."""

import mimetypes
import os
import zipfile
from io import RawIOBase
from pathlib import PurePosixPath

from flask import current_app
from zipstream import ZIP_DEFLATED, ZipStream

from ...errors import (
    FileKeyNotFoundError,
    InvalidFileContentError,
    InvalidZipException,
)
from ..processors.zip import open_zip_checked
from .base import FileExtractor
from .reply_stream import ReplyStream


def _get_mimetype(filename):
    return (
        mimetypes.guess_type(PurePosixPath(filename).parts[-1])[0]
        or "application/octet-stream"
    )


class ZipFileProxy(RawIOBase):
    """Create a proxy around an opened ZIP member inside the zip_proxy."""

    def __init__(self, zip_file, file_info, zip_proxy, keep_open=False):
        """Create a proxy around an opened ZIP member.

        Args:
            zip_file: The file-like object returned by `zipfile.ZipFile.open()`.
            file_info: The corresponding `zipfile.ZipInfo` entry.
            zip_proxy: The owning `ZipProxy` instance to close when done.
            keep_open: Keep the owning `ZipProxy` instance open, when calling close. Set to False, when opening multiple ZIP members.
        """
        self._zip_file = zip_file
        self._file_info = file_info
        self._zip_proxy = zip_proxy
        self._keep_open = keep_open

    def readinto(self, b):
        """Read bytes from the ZIP member into buffer ``b``.

        Args:
            b: A writable, buffer-protocol object (e.g., `bytearray`).

        Returns:
            Number of bytes read.
        """
        return self._zip_file.readinto(b)

    def close(self):
        """Close both the ZIP member stream and the parent ZIP proxy.

        This ensures the ZIP container stream is released even if the caller only
        holds on to the member stream.
        """
        self._zip_file.close()
        if not self._keep_open:
            self._zip_proxy.close()
        super().close()

    @property
    def mimetype(self):
        """Best-effort MIME type inferred from the member filename."""
        return _get_mimetype(self._file_info.filename)

    @property
    def size(self):
        """Uncompressed size of this ZIP member in bytes."""
        return self._file_info.file_size

    def __enter__(self):
        """Context manager enter."""
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        """Context manager exit."""
        self.close()

    def seek(self, *args):
        """Seek within the ZIP member stream.

        Delegates to the underlying zip member file object.
        """
        return self._zip_file.seek(*args)

    def tell(self):
        """Return current position within the ZIP member stream."""
        return self._zip_file.tell()

    def readable(self):
        """Return whether the stream is readable.

        Returns:
            True, as this proxy wraps a readable ZIP member stream.
        """
        return self._zip_file.readable()

    def seekable(self):
        """Return whether the stream supports random access.

        Returns:
            True if the underlying ZIP member stream supports seeking.
        """
        return self._zip_file.seekable()

    def writable(self):
        """Return whether the stream is writable.

        Returns:
            False, as this proxy only supports reading from ZIP members.
        """
        return False


class ZipProxy:
    """Open and manage a ZIP archive stream with optional TOC-aware optimization.

    `ZipProxy` is responsible for:
      - Opening the underlying stored file (the ZIP container)
      - Optionally wrapping it in `ReplyStream` so reads of the ZIP central directory
        (table of contents / TOC) come from memory, reducing I/O and enabling
        efficient listing/opening
      - Creating a `zipfile.ZipFile` and caching its `infolist()` for quick lookups

    The proxy is a context manager and should be closed to release file handles.
    """

    def __init__(self, file_record):
        """Create a ZIP proxy for a stored file record.

        Args:
            file_record: Storage-backed record holding a ZIP file and metadata.
                Expected to provide:
                - `file_record.file.storage().open("rb")` to open the bytes
                - `file_record.metadata` for optional TOC offset (zip_toc_position)
                - `file_record.file.file.size` for total byte size (used for bounds)

        Notes:
            If `zip_toc_position` is present and passes a safety check, the code
            caches the region from that position to EOF using `ReplyStream`.
            This defends against malicious offsets that would otherwise cause
            excessive memory allocation.
        """
        f = file_record.file.storage().open("rb")
        try:
            metadata = file_record.metadata or {}
            toc_position = metadata.get("zip_toc_position", None)
            file_size = file_record.file.file.size
            # Make sure that malicious toc position doesn't exhaust memory.
            if (
                toc_position
                and file_size - toc_position
                < current_app.config["RECORDS_RESOURCES_ZIP_MAX_HEADER_SIZE"]
            ):
                reply_stream = ReplyStream(
                    f, buffer_pos=toc_position, buffer_size=file_record.file.file.size
                )
            else:
                reply_stream = f

            self.reply_stream = reply_stream
            self.zip_file = open_zip_checked(reply_stream)
            self.infolist = list(self.zip_file.infolist())
        except InvalidZipException as e:
            f.close()
            raise InvalidFileContentError(file_record.key, str(e)) from e
        except BaseException:
            f.close()
            raise

    def close(self):
        """Close the underlying reply stream.

        Note:
            Closing `reply_stream` should release the underlying file handle.
            (The `zipfile.ZipFile` object does not always close the underlying
            file-like object unless you call `ZipFile.close()` explicitly.)
        """
        self.reply_stream.close()

    def open(self, path, keep_open=False):
        """Open a member file inside the ZIP by its path/name.

        Args:
            path: Member filename as stored in the ZIP (exact match).
            keep_open: Close this `ZipProxy` when closing the `ZipFileProxy`.

        Returns:
            A `ZipFileProxy` stream for the requested member. Closing the returned
            stream will also close this `ZipProxy`.
        """
        open_zip_file = self.zip_file.open(path)
        file_info = next(
            i for i in self.infolist if i.filename == path and not i.is_dir()
        )
        return ZipFileProxy(open_zip_file, file_info, self, keep_open=keep_open)

    def __enter__(self):
        """Context manager enter."""
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        """Context manager exit."""
        self.close()


class GeneratorReader(RawIOBase):
    """Reader for a generator streaming zip file."""

    def __init__(self, gen, name):
        """Create a zip reader for a generator streaming zip file."""
        self.gen = iter(gen)
        self.name = name

    def readable(self):
        """Return whether the stream is readable."""
        return True

    def read(self, size=-1):
        """Return next item from the generator."""
        try:
            return next(self.gen)
        except StopIteration:
            return b""

    @property
    def iterable(self):
        """Return whether the stream is iterable."""
        return self.gen


def make_generator(zip_ref, path):
    """Generator for an entry of a zip-file. Returns chunks of 64k byte blocks."""

    def generator():
        with zip_ref.open(path, keep_open=True) as f:
            chunk_size = 64 * 1024
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                yield chunk

    return generator()


class ZipExtractor(FileExtractor):
    """
    Extractor for ZIP files that uses the cached position of table of contents for efficient extraction.

    This extractor leverages the cached TOC position created by ZipProcessor to:
    - Quickly locate files without scanning the entire ZIP
    - Stream individual files without loading them fully into memory
    - Create directory ZIPs on-the-fly without buffering in memory
    """

    def _require_zip_correct(self, file_record):
        """Raise an exception if a zip file does not have the correct content."""
        metadata = file_record.metadata or {}
        error = metadata.get("error", None)
        if error is not None:
            raise InvalidFileContentError(file_record.key, error)

    def can_process(self, file_record):
        """Determine if this extractor can process a given file record."""
        return (
            os.path.splitext(file_record.key)[-1].lower()
            in current_app.config["RECORDS_RESOURCES_ZIP_FORMATS"]
        )

    def _open_zip(self, file_record):
        """Open the underlying ZIP stream and build a `zipfile.ZipFile`.

        Args:
            file_record: Storage-backed record holding a ZIP file and metadata.

        Returns:
            A tuple of `(reply_stream, zipfile_obj)` where:
              - `reply_stream` is either the raw storage stream or a `ReplyStream`
                wrapper if a TOC position is available.
              - `zipfile_obj` is an instance of `zipfile.ZipFile` opened for reading.
        """
        self._require_zip_correct(file_record)
        zip_proxy = ZipProxy(file_record)
        return zip_proxy.reply_stream, zip_proxy.zip_file

    def list(self, file_record):
        """Return the cached table of contents for the ZIP file.

        Returns:
            A dictionary with structure like this
            {
                "entries": [
                    {
                      'key': 'directory1/txtfile.txt',
                      'size': 27,
                      'compressed_size': 27,
                      'mimetype': 'text/plain',
                      'crc': 1408633285
                    },
                ],
                "truncated": False,
                "total": 1,
                "directories": [
                    {
                      'key': 'directory1'
                    }
                ],
            }


        """
        self._require_zip_correct(file_record)
        truncated = False
        entries = []
        directories = []
        max_entries = current_app.config["RECORDS_RESOURCES_ZIP_MAX_LISTING_ENTRIES"]
        total_uncompressed = 0
        with ZipProxy(file_record) as zip_file:
            # Iterate through all entries in the ZIP's central directory
            # Recording Stream will capture byte range accessed
            for info in zip_file.infolist:
                # flag the listing as truncated only if there are more entries
                if max_entries and len(entries) + len(directories) >= max_entries:
                    truncated = True
                    break
                file_key = str(PurePosixPath(info.filename))
                if info.is_dir():
                    directories.append({"key": file_key})
                else:
                    entries.append(
                        {
                            "key": file_key,
                            "size": info.file_size,
                            "compressed_size": info.compress_size,
                            "mimetype": _get_mimetype(info.filename),
                            "crc": info.CRC,
                        }
                    )
        return {
            "entries": entries,
            "truncated": truncated,
            "total": len(entries),
            "directories": directories,
        }

    def open(self, file_record, path):
        """Open a specific member file from the ZIP as a stream.

        `path` can point to a file or directory.

        Args:
            file_record: Record describing the stored ZIP file.
            path: Path of file or directory as stored in the ZIP (exact match).

        Returns:
            A readable stream (`ZipFileProxy`) that remains open until the caller closes it.

        Notes:
            The returned stream owns the underlying ZIP resources; closing it will
            also close the associated `ZipProxy`.
        """
        self._require_zip_correct(file_record)
        zip_proxy = ZipProxy(file_record)
        try:
            found_item = next(
                (
                    item
                    for item in zip_proxy.infolist
                    if item.filename.rstrip("/") == path
                ),
                None,
            )
            if not found_item:
                raise FileKeyNotFoundError(file_record.record["id"], path)
            if not found_item.is_dir():
                return zip_proxy.open(path)
            else:
                return self._zip_directory(zip_proxy, found_item.filename)
        except BaseException:
            # the returned stream owns the proxy, close it if nothing is returned
            zip_proxy.close()
            raise

    def _zip_directory(self, zip_proxy, container_directory_key):
        """
        Stream an entire directory as a newly created ZIP file.

        This method creates a new ZIP file on-the-fly containing all files from
        the requested directory. It uses zipstream-ng library to avoid buffering the
        entire ZIP in memory.

        Args:
            zip_proxy: ZipProxy instance with file_record containing the requested directory.
            container_directory_key: name of the directory, for which the ZIP should be created.

        Returns:
            A readable stream (`GeneratorReader`) with the generated ZIP file.

        Notes:
             The returned stream is passed to `ServiceItemResult`, which expects the stream to be readable and iterable.
        """
        directory_prefix = PurePosixPath(container_directory_key)

        def generate_zip():
            zs = ZipStream(compress_type=ZIP_DEFLATED)
            # Iterate through all entries in the ZIP's central directory
            # Recording Stream will capture byte range accessed
            for info in zip_proxy.infolist:
                file_key = PurePosixPath(info.filename)
                if (
                    file_key.is_relative_to(directory_prefix)
                    and file_key != directory_prefix
                ):
                    relative_file_key = str(file_key.relative_to(directory_prefix))
                    if info.is_dir():
                        zs.mkdir(relative_file_key)
                    else:
                        zs.add(
                            data=make_generator(zip_proxy, info.filename),
                            arcname=relative_file_key,  # under which name it will be stored in the zip
                        )
            # Stream the generated ZIP file
            yield from zs
            zip_proxy.close()

        return GeneratorReader(generate_zip(), f"{directory_prefix.name}.zip")
