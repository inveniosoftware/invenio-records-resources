# SPDX-FileCopyrightText: 2026 Université Côte d'Azur.
# SPDX-License-Identifier: MIT

"""Search request arguments tests."""

import pytest
from marshmallow import ValidationError
from werkzeug.datastructures import ImmutableMultiDict

from invenio_records_resources.resources import SearchRequestArgsSchema


def load(schema_cls, **args):
    return schema_cls().load(ImmutableMultiDict(args))


def test_max_page_size_from_config(app, monkeypatch):
    monkeypatch.setitem(app.config, "RECORDS_RESOURCES_SEARCH_MAX_PAGE_SIZE", 10)
    assert load(SearchRequestArgsSchema, size="10")["size"] == 10
    with pytest.raises(ValidationError):
        load(SearchRequestArgsSchema, size="11")


def test_max_page_size_disabled_by_default(app):
    assert app.config["RECORDS_RESOURCES_SEARCH_MAX_PAGE_SIZE"] is None
    assert load(SearchRequestArgsSchema, size="100000")["size"] == 100000


def test_max_page_size_of_subclass_overrides_config(app, monkeypatch):
    class LargePagesArgsSchema(SearchRequestArgsSchema):
        max_page_size = 50

    monkeypatch.setitem(app.config, "RECORDS_RESOURCES_SEARCH_MAX_PAGE_SIZE", 10)
    assert load(LargePagesArgsSchema, size="50")["size"] == 50
    with pytest.raises(ValidationError):
        load(LargePagesArgsSchema, size="51")
