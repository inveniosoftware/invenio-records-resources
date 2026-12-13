# SPDX-FileCopyrightText: 2020-2024 CERN.
# SPDX-FileCopyrightText: 2026 Graz University of Technology.
# SPDX-License-Identifier: MIT

"""Records Models."""

from invenio_db import db
from invenio_files_rest.models import ObjectVersion
from sqlalchemy import inspect
from sqlalchemy.dialects import mysql
from sqlalchemy.ext.declarative import declared_attr
from sqlalchemy_utils.types import UUIDType


class FileRecordModelMixin:
    """Base class for a record file, storing its state and metadata."""

    __record_model_cls__ = None
    """Record model to be for the ``record_id`` foreign key."""

    key = db.Column(
        db.Text().with_variant(mysql.VARCHAR(255), "mysql"),
        nullable=False,
    )
    """Filename key (can be path-like also)."""

    @declared_attr
    def record_id(cls):
        """Record ID foreign key."""
        return db.Column(
            UUIDType,
            db.ForeignKey(cls.__record_model_cls__.id, ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )

    @declared_attr
    def record(cls):
        """Record the file belnogs to."""
        return db.relationship(cls.__record_model_cls__)

    @declared_attr
    def object_version_id(cls):
        """Object version ID foreign key."""
        return db.Column(
            UUIDType,
            db.ForeignKey(ObjectVersion.version_id, ondelete="RESTRICT"),
            nullable=True,
            index=True,
        )

    @declared_attr
    def object_version(cls):
        """Object version connected to the record file."""
        return db.relationship(ObjectVersion)

    @declared_attr
    def __table_args__(cls):
        """Table args."""
        return (
            # To make sure we don't have duplicate keys for record files
            db.Index(
                f"uidx_{cls.__tablename__}_record_id_key",
                "record_id",
                "key",
                unique=True,
            ),
        )


class ColumnDumpMixin:
    """Mixin for SQLAlchemy models to dump column attributes to a dictionary.

    Intended to be used alongside actual SQLAlchemy ``Model`` classes
    (e.g. ``class MyModel(db.Model, ColumnDumpMixin):``).
    """

    def dump(self):
        """Dump the model's mapped column attributes to a dictionary.

        :return: Dictionary mapping each column attribute key to its value.
        """
        return {c.key: getattr(self, c.key) for c in inspect(self).mapper.column_attrs}
