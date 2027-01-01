# SPDX-FileCopyrightText: 2027 Saksham Tiwari
# SPDX-License-Identifier: MIT

"""Tests for the file upload max content length decorator."""

import pytest
from flask import Flask, request

from invenio_records_resources.resources.files.resource import (
    set_max_content_length,
)


@pytest.mark.parametrize(
    "configured,expected",
    [
        # Not configured at all.
        (None, 10**10),
        # Configured as None, which is how invenio-files-rest defines
        # the legacy setting by default. This must not fall back to
        # Flask's global MAX_CONTENT_LENGTH (see
        # invenio-rdm-records#2540).
        ("none", 10**10),
        (12345, 12345),
        (0, 0),
    ],
)
def test_set_max_content_length(configured, expected):
    """None and unset both use the large upload limit."""
    app = Flask(__name__)
    if configured == "none":
        app.config["FILES_REST_DEFAULT_MAX_FILE_SIZE"] = None
    elif configured is not None:
        app.config["FILES_REST_DEFAULT_MAX_FILE_SIZE"] = configured

    @set_max_content_length
    def view():
        return request.max_content_length

    with app.test_request_context("/"):
        assert view() == expected
