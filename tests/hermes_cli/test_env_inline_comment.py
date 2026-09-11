"""Regression tests for #IM-20260814: the custom .env loader baked inline ``#``
comments into the value, so ``OPENCODE_GO_BASE_URL=https://opencode.ai/zen/go/v1
# Override default base URL`` resolved to a URL with the comment glued on and
404-ed every request through that provider for three weeks (Aug 6-14).

It was intermittent, which is why "solved" never held: only the code paths that
rebuilt the shared client from ``.env`` (``env_credential_refresh``) saw the
polluted value, while ``switch_model`` / ``restore_primary`` / ``agent_init``
built from the clean ``config.yaml``. Last client build won.

The correctness boundary is that a ``#`` is only a comment when it is outside
quotes and either starts the value or follows whitespace. A ``#`` mid-token is
data: URL fragments, generated passwords and base64 all carry them, and blanket
stripping would silently corrupt real credentials. The tests below pin both
directions, because a fix that only covers the reported symptom would trade one
silent corruption for another.
"""

import pytest

from hermes_cli.config import _parse_env_value


@pytest.mark.parametrize(
    "raw, expected",
    [
        # The reported bug, verbatim from .env:108.
        (
            "https://opencode.ai/zen/go/v1  # Override default base URL",
            "https://opencode.ai/zen/go/v1",
        ),
        # Never polluted, must stay clean (guards against over-eager stripping).
        (
            "https://token-plan-sgp.xiaomimimo.com/v1",
            "https://token-plan-sgp.xiaomimimo.com/v1",
        ),
        # A single space is enough to open a comment.
        ("value # comment", "value"),
        # A comment can take the whole value.
        ("# only a comment", ""),
        # Tab counts as whitespace.
        ("value\t# comment", "value"),
    ],
)
def test_inline_comment_is_stripped(raw, expected):
    assert _parse_env_value(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        # No leading whitespace: the # is part of the token, not a comment.
        ("value#with-hash", "value#with-hash"),
        # URL fragment.
        ("https://example.com/page#section", "https://example.com/page#section"),
        # A generated password that happens to contain #.
        ("p4ss#w0rd#again", "p4ss#w0rd#again"),
        # Inside double quotes, a spaced # is data.
        ('"value # not a comment"', "value # not a comment"),
        # Inside single quotes likewise.
        ("'value # not a comment'", "value # not a comment"),
    ],
)
def test_mid_token_and_quoted_hash_is_preserved(raw, expected):
    assert _parse_env_value(raw) == expected


def test_comment_after_quoted_value_is_stripped():
    """The quoted span closes, so the following # is a comment again."""
    assert _parse_env_value('"quoted value"  # trailing comment') == "quoted value"


def test_escaped_quote_does_not_leak_the_quoted_span():
    r"""A \" inside a double-quoted value must not be read as the closing quote,
    which would make everything after it look unquoted and expose a later # as a
    comment marker."""
    assert _parse_env_value(r'"say \"hi\" # here"') == 'say "hi" # here'


def test_existing_quote_stripping_still_works():
    assert _parse_env_value('"plain"') == "plain"
    assert _parse_env_value("'plain'") == "plain"
    assert _parse_env_value("plain") == "plain"
