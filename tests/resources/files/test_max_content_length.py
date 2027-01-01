# SPDX-FileCopyrightText: 2027 Saksham Tiwari
# SPDX-License-Identifier: MIT

"""Tests for the file upload max content length decorator."""

import io

import pytest
from flask import Flask, request

from invenio_records_resources.resources.files.resource import (
    set_max_content_length,
)

# A small global limit, like the MAX_CONTENT_LENGTH InvenioRDM sets.
# The decorator exists so file uploads are not bound by it.
GLOBAL_LIMIT = 10


def make_app(configured_marker, configured=None):
    """Build an app with a small global limit and upload/plain routes."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = GLOBAL_LIMIT
    if configured_marker == "set":
        app.config["FILES_REST_DEFAULT_MAX_FILE_SIZE"] = configured

    @app.route("/upload", methods=["POST"])
    @set_max_content_length
    def upload():
        return str(len(request.files["file"].read()))

    @app.route("/plain", methods=["POST"])
    def plain():
        return str(len(request.files["file"].read()))

    @app.route("/value")
    @set_max_content_length
    def value():
        return str(request.max_content_length)

    return app


def post_file(client, path, size=64):
    """Post a tiny multipart upload of the given size."""
    return client.post(
        path,
        data={"file": (io.BytesIO(b"x" * size), "x.txt")},
        content_type="multipart/form-data",
    )


@pytest.mark.parametrize(
    "configured_marker,configured,expected",
    [
        # Not configured at all.
        ("unset", None, 10**10),
        # Configured as None, which is how invenio-files-rest defines
        # the legacy setting by default. This must not fall back to
        # Flask's global MAX_CONTENT_LENGTH (see
        # invenio-rdm-records#2540).
        ("set", None, 10**10),
        # Explicit values are kept as-is, even 0.
        ("set", 12345, 12345),
        ("set", 0, 0),
    ],
)
def test_set_max_content_length(configured_marker, configured, expected):
    """None and unset both use the large upload limit."""
    app = make_app(configured_marker, configured)

    with app.test_client() as client:
        response = client.get("/value")

    assert response.status_code == 200
    assert int(response.get_data(as_text=True)) == expected


def test_upload_above_global_limit_when_none():
    """A real upload over the global limit passes on the decorated route.

    The same upload on a route without the decorator is still rejected
    by the global MAX_CONTENT_LENGTH, so the decorator is what lets
    the upload through.
    """
    client = make_app("set", None).test_client()

    response = post_file(client, "/upload")
    assert response.status_code == 200
    assert response.get_data(as_text=True) == "64"

    response = post_file(client, "/plain")
    assert response.status_code == 413


def test_upload_rejected_when_explicit_zero():
    """An explicit 0 is retained, so uploads are rejected, not unlimited."""
    client = make_app("set", 0).test_client()

    response = post_file(client, "/upload")
    assert response.status_code == 413
