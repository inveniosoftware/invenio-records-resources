# SPDX-FileCopyrightText: 2026 CERN.
# SPDX-License-Identifier: MIT

"""PIDRelation tests."""

from unittest.mock import MagicMock

import pytest
from invenio_pidstore.errors import PIDDoesNotExistError, PIDUnregistered
from sqlalchemy.orm.exc import NoResultFound

from invenio_records_resources.records.systemfields.relations import PIDRelation


def _relation_with_mocked_pid_field(side_effect):
    pid_field = MagicMock()
    pid_field.resolve.side_effect = side_effect
    relation = PIDRelation("metadata.ref", pid_field=pid_field)
    relation.inject_cache({}, "test")
    return relation


def test_resolve_returns_none_for_missing_pid():
    """A missing or soft-deleted-draft PID resolves to None."""
    relation = _relation_with_mocked_pid_field(PIDDoesNotExistError("recid", "missing"))
    assert relation.resolve("missing") is None


def test_resolve_propagates_operational_errors():
    """An unexpected failure during lookup is not mistaken for a missing PID."""
    relation = _relation_with_mocked_pid_field(RuntimeError("connection failed"))
    with pytest.raises(RuntimeError):
        relation.resolve("some-id")


def test_resolve_propagates_other_pid_state_errors():
    """Other PID-state errors (unregistered, deleted, redirected, ...) are not
    treated as "missing".
    """
    relation = _relation_with_mocked_pid_field(PIDUnregistered(pid=MagicMock()))
    with pytest.raises(PIDUnregistered):
        relation.resolve("some-id")


def test_resolve_returns_none_when_target_record_missing():
    """The PID is fine, but Record.get_record() raises a bare NoResultFound
    when the target record row is missing or soft-deleted.
    """
    relation = _relation_with_mocked_pid_field(NoResultFound())
    assert relation.resolve("some-id") is None
