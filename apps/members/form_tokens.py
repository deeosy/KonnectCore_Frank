"""Small session-backed tokens for member registration forms.

A fresh token is issued whenever an add-member form is rendered. Posting the
same token twice is rejected, so a double-click or browser retry cannot create
two members. Membership-number uniqueness remains the cross-request safety net.
"""
from __future__ import annotations

import uuid

SESSION_KEY = "member_form_submissions"
FIELD_NAME = "member_submission_key"
MAX_REMEMBERED = 20


def new_token(request) -> str:
    """Issue a fresh token for a newly rendered form.

    Issued tokens are not stored: only successfully submitted tokens are
    remembered, so a normal first POST is accepted and a replay is rejected.
    """
    return uuid.uuid4().hex


def is_used(request, token: str) -> bool:
    return bool(token) and token in set(request.session.get(SESSION_KEY, []))


def mark_used(request, token: str) -> None:
    if not token:
        return
    used = set(request.session.get(SESSION_KEY, []))
    used.add(token)
    request.session[SESSION_KEY] = list(used)[:MAX_REMEMBERED]
