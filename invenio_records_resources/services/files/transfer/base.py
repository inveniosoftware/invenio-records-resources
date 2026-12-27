# SPDX-FileCopyrightText: 2021-2024 CERN.
# SPDX-FileCopyrightText: 2025 CESNET.
# SPDX-License-Identifier: MIT

"""Base transfer class."""

from abc import ABC

from flask_babel import lazy_gettext as _
from invenio_files_rest.errors import FileSizeError
from werkzeug.exceptions import ClientDisconnected

from invenio_records_resources.services.errors import TransferException

from ..schema import BaseTransferSchema


class TransferStatus:
    """Transfer status. Constants to be used as return values for get_status."""

    #  Can not be enum to be json serializable, so just a class with constants.

    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class Transfer(ABC):
    """Local transfer."""

    transfer_type: str
    """
    The transfer type for this transfer instance.
    Overriding classes must set this class attribute.
    """

    Schema = BaseTransferSchema
    """
    Schema definition for transfer metadata. Transfer providers are free to supply
    their own schema with additional fields.
    """

    def __init__(
        self,
        record,
        key,
        file_service,
        file_record=None,
        uow=None,
    ):
        """Constructor.

        :param record: The record to which the file belongs.
        :param key: The key of the file.
        :param file_service: The file service that is responsible for the file.
        :param file_record: Optional file record. If not provided,
            we are in the process of file initialization.
        """
        self.record = record
        self.key = key
        self.file_service = file_service
        self._file_record = file_record  # need to store it as it might be deleted
        self.uow = uow

    def init_file(self, record, file_metadata, **kwargs):
        """Initialize a file and return a file record."""
        # duplicate as other file service components might need the key and transfer
        md = {**file_metadata}
        return record.files.create(
            key=md.pop("key"), transfer=md.pop("transfer"), data=md, **kwargs
        )

    @property
    def file_record(self):
        """Get the file record."""
        if self._file_record:
            return self._file_record
        return self.record.files[self.key]

    @staticmethod
    def check_size_limit(bucket, size):
        """Check that a file of the given size fits in the bucket.

        :param bucket: The bucket where the file will be stored.
        :param size: The size of the file, or None if it is not known yet.
        :returns: The size limit of the bucket, or None if there is no limit.
        :raises FileSizeError: If the size is above the limit.
        """
        size_limit = bucket.size_limit
        if size and size_limit and size > size_limit:
            desc = (
                _("File size limit exceeded.")
                if isinstance(size_limit, int)
                else size_limit.reason
            )
            raise FileSizeError(description=desc)
        return size_limit

    def set_file_content(self, stream, content_length):
        """Set file content."""
        bucket = self.record.files.bucket
        size_limit = self.check_size_limit(bucket, content_length)

        try:
            obj = self.file_record.object_version
            file_instance = obj.file if obj is not None else None
            if file_instance is not None and not file_instance.readable:
                file_instance.set_contents(
                    stream,
                    size=content_length,
                    size_limit=size_limit,
                    default_location=bucket.location.uri,
                    default_storage_class=bucket.default_storage_class,
                )
                bucket.size += file_instance.size
            else:
                self.record.files.create_obj(
                    self.file_record.key,
                    stream,
                    size=content_length,
                    size_limit=size_limit,
                )
        except (ClientDisconnected, OSError):
            raise TransferException(
                f'Transfer of File with key "{self.file_record.key}" failed.'
            )

    def commit_file(self):
        """Commit a file."""
        # fetch files can be committed, its up to permissions to decide by who
        # e.g. system, since its the one downloading the file
        self.record.files.commit(self.file_record.key)

    def delete_file(self):
        """
        Delete a file.

        This method is called before a file is removed from the record.
        It can be used, for example, to do a cleanup of the file in the storage.
        """

    @property
    def status(self):
        """
        Get status of the upload of the passed file record.

        Returns TransferStatus.COMPLETED if the file is uploaded,
        TransferStatus.PENDING if the file is not uploaded yet or
        TransferStatus.FAILED if the file upload failed.
        """
        if self.file_record is not None and self.file_record.is_readable:
            return TransferStatus.COMPLETED

        return TransferStatus.PENDING

    def expand_links(self, identity, self_url):
        """Expand links."""
        return {}

    def send_file(self, *, restricted, as_attachment):
        """Send file to the client."""
        if not self.file_record.is_readable:
            raise TransferException(
                f'File with key "{self.file_record.key}" is not available.'
            )
        return self.file_record.object_version.send_file(
            restricted=restricted, as_attachment=as_attachment
        )
