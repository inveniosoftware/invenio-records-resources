# SPDX-FileCopyrightText: 2020 CERN.
# SPDX-FileCopyrightText: 2020 Northwestern University.
# SPDX-License-Identifier: MIT

"""Schemas for parameter parsing."""

from flask import current_app
from flask_resources.parsers import MultiDictSchema
from marshmallow import ValidationError, fields, post_load, validate, validates


class SearchRequestArgsSchema(MultiDictSchema):
    """Request URL query string arguments."""

    q = fields.String()
    suggest = fields.String()
    sort = fields.String()
    page = fields.Int(validate=validate.Range(min=1))
    size = fields.Int(validate=validate.Range(min=1))

    max_page_size = None
    """Max page size of this endpoint.

    Sub-classes can set it to override ``RECORDS_RESOURCES_SEARCH_MAX_PAGE_SIZE``.
    """

    @post_load(pass_original=True)
    def facets(self, data, original_data=None, **kwargs):
        """Collect all unknown values into a facets key."""
        data["facets"] = {}
        for k in set(original_data.keys()) - set(data.keys()):
            data["facets"][k] = original_data.getlist(k)
        return data

    @validates("size")
    def validate_max_page_size(self, value):
        """Validate maximum page size."""
        max_page_size = self.max_page_size or current_app.config.get(
            "RECORDS_RESOURCES_SEARCH_MAX_PAGE_SIZE"
        )
        if max_page_size and value > max_page_size:
            raise ValidationError(f"Page size cannot be greater than {max_page_size}.")
