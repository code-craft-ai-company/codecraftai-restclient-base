"""
    .. module:: test_restclientbase_wire
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Wire-level tests for :meth:`RestClientBase.perform_call`
        driven through the shared :class:`FakeSession`: what the client puts
        on the wire (method, path, query, body, headers, timeouts) and how it
        maps error statuses back to ``ccai.errors`` exceptions.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""


__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import Any, Dict, List, Optional, Union

import json
import logging

from http import HTTPStatus

import requests

from requests import Response
from unittest.mock import patch

from urllib3.exceptions import MaxRetryError, NewConnectionError

from ccai import testbase

from ccai.errors.exceptions import (
    HttpForbiddenError,
    HttpNotFoundError,
    HttpOtherCodeError,
    HttpServiceUnavailableError,
    HttpTooManyRequestsError,
    HttpUnAuthorizedError,
    HttpUnprocessableContentError,
    SemanticError,
)
from ccai.errors.raising import retry_after_seconds

from ccai.restclient.base.aspectsrest import ActionPattern, AspectsRest
from ccai.restclient.base.restclientbase import RestClientBase
from ccai.restclient.base.schemafield import Field
from ccai.restclient.base.schemaobject import SchemaObject

from ccai.testshared.restclient.fakesession import FakeSession, assert_call


HOST = "api.example.test"


class _CredentialStub:
    def __init__(self, username: str = "user", password: str = "pass"):
        self.username = username
        self.password = password
        return


class _ReauthenticatingClient(RestClientBase):
    """
        Client whose ``authenticate`` installs a fresh :class:`FakeSession`
        and counts how often it was asked to do so.
    """

    def __init__(self, *args, **kwargs):
        self.auth_calls = 0
        self.replacement_session: Optional[FakeSession] = None
        super().__init__(*args, **kwargs)
        return

    def authenticate(self):
        self.auth_calls = self.auth_calls + 1
        self._session = self.replacement_session
        return


def _make_client(session: FakeSession) -> RestClientBase:
    """
        Builds a client whose session is the given :class:`FakeSession`,
        bypassing ``authenticate``.
    """
    client = RestClientBase(host=HOST, credential=_CredentialStub(), scheme="https")
    client._session = session
    return client


def _perform(client: RestClientBase, *, leaf: str, method: str = "GET",
             params: Optional[Dict[str, Any]] = None, body: Optional[Dict[str, Any]] = None,
             exp_status: Union[int, List[int]] = HTTPStatus.OK,
             headers: Optional[Dict[str, str]] = None, aspects: Optional[AspectsRest] = None) -> Response:
    """
        Calls ``perform_call`` with the keyword surface generated group
        methods use.
    """
    rtnval = client.perform_call(
        leaf=leaf,
        method=method,
        params=params,
        body=body,
        exp_status=exp_status,
        headers=headers,
        context_msg=None,
        aspects=aspects,
    )
    return rtnval


def test_perform_call_records_method_and_path():
    session = FakeSession([(200, {"id": 1}, {})])
    client = _make_client(session)

    _perform(client, leaf="/repos/octo/hello", method="GET")

    testbase.assert_equal(len(session.calls), 1)
    extracted = assert_call(
        session.last_call,
        method="GET",
        template="/repos/{owner}/{repo}",
        path_params={"owner": "octo", "repo": "hello"},
    )
    testbase.assert_equal(extracted, {"owner": "octo", "repo": "hello"})
    testbase.assert_equal(session.last_call.url, "https://api.example.test/repos/octo/hello")
    return


def test_perform_call_encodes_query_params_into_url():
    session = FakeSession([(200, [], {})])
    client = _make_client(session)

    _perform(client, leaf="/orgs/octo/repos", params={"per_page": 2, "page": 3})

    call = session.last_call
    testbase.assert_equal(call.params, {"per_page": 2, "page": 3})
    testbase.assert_equal(call.query, {"per_page": "2", "page": "3"})
    testbase.assert_equal(call.url, "https://api.example.test/orgs/octo/repos?per_page=2&page=3")
    return


def test_perform_call_sends_json_body():
    session = FakeSession([(201, {"id": 7, "name": "hello"}, {})])
    client = _make_client(session)
    body = {"name": "hello", "private": True}

    resp = _perform(client, leaf="/orgs/octo/repos", method="POST", body=body, exp_status=201)

    assert_call(session.last_call, method="POST", template="/orgs/{org}/repos", path_params={"org": "octo"}, body=body)
    testbase.assert_equal(resp.status_code, 201)
    return


def test_perform_call_passes_headers_and_timeouts():
    session = FakeSession([(200, {}, {})])
    client = _make_client(session)
    headers = {"Accept": "application/vnd.github+json"}
    aspects = AspectsRest(connection_timeout=3, inactivity_timeout=7)

    _perform(client, leaf="/rate_limit", headers=headers, aspects=aspects)

    call = session.last_call
    testbase.assert_equal(call.headers, headers)
    testbase.assert_equal(call.timeout, (3, 7))
    testbase.assert_equal(call.verify, True)
    return


def test_perform_call_returns_response_with_parsed_json():
    session = FakeSession([(200, {"id": 1, "name": "hello"}, {"X-Trace": "abc"})])
    client = _make_client(session)

    resp = _perform(client, leaf="/repos/octo/hello")

    testbase.assert_equal(resp.status_code, 200)
    testbase.assert_equal(resp.json(), {"id": 1, "name": "hello"})
    testbase.assert_equal(resp.headers["X-Trace"], "abc")
    return


def test_perform_call_accepts_any_listed_expected_status():
    session = FakeSession([(204, None, {})])
    client = _make_client(session)

    resp = _perform(client, leaf="/repos/octo/hello/topics", method="PUT", body={"names": []}, exp_status=[200, 204])

    testbase.assert_equal(resp.status_code, 204)
    testbase.assert_equal(resp.content, b"")
    return


def test_perform_call_prefers_aspects_session_over_client_session():
    client_session = FakeSession([])
    aspects_session = FakeSession([(200, {}, {})])
    client = _make_client(client_session)
    aspects = AspectsRest(session=aspects_session)

    _perform(client, leaf="/user", aspects=aspects)

    testbase.assert_equal(len(aspects_session.calls), 1)
    testbase.assert_equal(len(client_session.calls), 0)
    return


def test_perform_call_reauthenticates_once_after_forbidden_send():
    expired = FakeSession([HttpForbiddenError("token expired")])
    fresh = FakeSession([(200, {"ok": True}, {})])
    client = _ReauthenticatingClient(host=HOST, credential=_CredentialStub(), scheme="https")
    client._session = expired
    client.replacement_session = fresh

    resp = _perform(client, leaf="/user")

    testbase.assert_equal(client.auth_calls, 1)
    testbase.assert_equal(resp.json(), {"ok": True})
    testbase.assert_equal(len(expired.calls), 1)
    testbase.assert_equal(len(fresh.calls), 1)
    return


def test_perform_call_maps_404_to_not_found_with_body_on_error_not_in_message():
    session = FakeSession([(404, {"message": "Not Found", "documentation_url": "https://docs.example.test"}, {})])
    client = _make_client(session)

    error: Optional[BaseException] = None
    try:
        _perform(client, leaf="/repos/octo/missing")
    except HttpNotFoundError as nferr:
        error = nferr

    testbase.assert_equal(error is not None, True)
    message = str(error)
    testbase.assert_equal("code=404" in message, True)
    testbase.assert_equal("https://api.example.test/repos/octo/missing" in message, True)
    # D55: the body stays on error.body and out of the message.
    testbase.assert_equal("documentation_url" in message, False)
    testbase.assert_equal("docs.example.test" in message, False)
    testbase.assert_equal(json.loads(error.body)["documentation_url"], "https://docs.example.test")
    return


def test_perform_call_maps_422_to_unprocessable_content_with_validation_body():
    validation_body = {
        "message": "Validation Failed",
        "errors": [
            {"resource": "Repository", "code": "custom", "field": "name", "message": "name already exists on this account"}
        ],
    }
    session = FakeSession([(422, validation_body, {})])
    client = _make_client(session)

    error: Optional[BaseException] = None
    try:
        _perform(client, leaf="/orgs/octo/repos", method="POST", body={"name": "dup"}, exp_status=201)
    except HttpUnprocessableContentError as uperr:
        error = uperr

    testbase.assert_equal(error is not None, True)
    message = str(error)
    testbase.assert_equal("code=422" in message, True)
    # D55: the validation body stays on error.body and out of the message.
    testbase.assert_equal("Validation Failed" in message, False)
    testbase.assert_equal("name already exists on this account" in message, False)
    testbase.assert_equal(json.loads(error.body), validation_body)
    return


def test_perform_call_maps_403_rate_limit_to_forbidden():
    # A 403 is not an expired login (D36): it is mapped at once, the client
    # does not re-authenticate and the call is sent exactly once.
    rate_limit_body = {"message": "API rate limit exceeded for 203.0.113.7."}
    rate_limit_headers = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000000"}
    session = FakeSession([(403, rate_limit_body, rate_limit_headers)])
    fresh = FakeSession([(200, {"ok": True}, {})])
    client = _ReauthenticatingClient(host=HOST, credential=_CredentialStub(), scheme="https")
    client._session = session
    client.replacement_session = fresh

    error: Optional[BaseException] = None
    try:
        _perform(client, leaf="/repos/octo/hello")
    except HttpForbiddenError as fberr:
        error = fberr

    testbase.assert_equal(error is not None, True)
    # D55: the body stays on error.body and out of the message.
    testbase.assert_equal("API rate limit exceeded" in str(error), False)
    testbase.assert_equal("API rate limit exceeded" in error.body, True)
    testbase.assert_equal(client.auth_calls, 0)
    testbase.assert_equal(len(session.calls), 1)
    testbase.assert_equal(len(fresh.calls), 0)
    return


def _fast_aspects(**kwargs) -> AspectsRest:
    """
        Aspects with tiny intervals so retry loops finish quickly.
    """
    values = dict(completion_interval=0, completion_timeout=2)
    values.update(kwargs)
    rtnval = AspectsRest(**values)
    return rtnval


# -------------------------------------------------------------------------
# MYT-436 / D36: a 401 *response* re-authenticates once and re-sends the
# call; a 403 does so only for a subclass that lists it
# -------------------------------------------------------------------------

class _ForbiddenMeansExpiredClient(_ReauthenticatingClient):
    """
        Client for a service that answers 403 for an expired session, so it
        widens the statuses that re-authenticate.
    """

    AUTHENTICATION_FAILURE_STATUSES = (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN)


def _reauth_on_status(status: int, aspects: Optional[AspectsRest] = None, client_type: type = _ReauthenticatingClient):
    expired = FakeSession([(status, {"message": "session expired"}, {})])
    fresh = FakeSession([(200, {"ok": True}, {})])
    client = client_type(host=HOST, credential=_CredentialStub(), scheme="https")
    client._session = expired
    client.replacement_session = fresh

    resp = _perform(client, leaf="/user", aspects=aspects)

    testbase.assert_equal(client.auth_calls, 1)
    testbase.assert_equal(resp.json(), {"ok": True})
    testbase.assert_equal(len(expired.calls), 1)
    testbase.assert_equal(len(fresh.calls), 1)
    return


def test_myt436_single_call_reauthenticates_after_403_response():
    # D36: 403 is no longer in the default statuses; a subclass that widens
    # AUTHENTICATION_FAILURE_STATUSES keeps the re-authentication.
    _reauth_on_status(HTTPStatus.FORBIDDEN, client_type=_ForbiddenMeansExpiredClient)
    return


def test_myt436_single_call_reauthenticates_after_401_response():
    _reauth_on_status(HTTPStatus.UNAUTHORIZED)
    return


def test_d36_default_authentication_failure_statuses_is_401_only():
    testbase.assert_equal(tuple(RestClientBase.AUTHENTICATION_FAILURE_STATUSES), (HTTPStatus.UNAUTHORIZED,))
    return


def test_d36_403_response_is_not_reauthenticated_or_resent_in_any_pattern():
    # A POST answered 403 must reach the service exactly once, whichever
    # status-checking pattern the caller's aspects select.
    patterns = (
        ActionPattern.SINGLE_CALL,
        ActionPattern.SINGLE_CONNECTED_CALL,
        ActionPattern.DO_UNTIL_SUCCESS,
        ActionPattern.DO_WHILE_SUCCESS,
    )
    for pattern in patterns:
        session = FakeSession([(403, {"message": "forbidden"}, {}), (201, {"id": 2}, {})])
        fresh = FakeSession([(201, {"id": 1}, {})])
        client = _ReauthenticatingClient(host=HOST, credential=_CredentialStub(), scheme="https")
        client._session = session
        client.replacement_session = fresh
        aspects = _fast_aspects(action_pattern=pattern)

        with testbase.raises(HttpForbiddenError):
            _perform(client, leaf="/items", method="POST", body={"name": "x"}, exp_status=201, aspects=aspects)

        testbase.assert_equal(client.auth_calls, 0)
        testbase.assert_equal(len(session.calls), 1)
        testbase.assert_equal(len(fresh.calls), 0)
    return


def test_myt436_every_status_checking_pattern_reauthenticates():
    # DO_WHILE_SUCCESS returns the last response, which is the allowed 500 that ends the loop.
    expected_last_status = {
        ActionPattern.SINGLE_CONNECTED_CALL: 200,
        ActionPattern.DO_UNTIL_SUCCESS: 200,
        ActionPattern.DO_WHILE_SUCCESS: 500,
    }
    for pattern, last_status in expected_last_status.items():
        expired = FakeSession([(401, {"message": "session expired"}, {})])
        fresh = FakeSession([(200, {"ok": True}, {}), (500, {"message": "stop"}, {})])
        client = _ReauthenticatingClient(host=HOST, credential=_CredentialStub(), scheme="https")
        client._session = expired
        client.replacement_session = fresh
        aspects = _fast_aspects(action_pattern=pattern, allowed_error_codes=(500,))

        resp = _perform(client, leaf="/user", aspects=aspects)

        testbase.assert_equal(client.auth_calls, 1)
        testbase.assert_equal(len(expired.calls), 1)
        testbase.assert_equal(fresh.calls[0].path, "/user")
        testbase.assert_equal(resp.status_code, last_status)
    return


def test_myt436_reauthenticates_only_once():
    expired = FakeSession([(401, {"message": "session expired"}, {})])
    fresh = FakeSession([(401, {"message": "bad credential"}, {})])
    client = _ReauthenticatingClient(host=HOST, credential=_CredentialStub(), scheme="https")
    client._session = expired
    client.replacement_session = fresh

    with testbase.raises(HttpUnAuthorizedError):
        _perform(client, leaf="/user")

    testbase.assert_equal(client.auth_calls, 1)
    return


def test_myt436_no_reauthentication_for_an_aspects_session_or_an_expected_status():
    # The status is 401 (the one status that re-authenticates by default, D36)
    # so that these cases stay guarded by the aspects session / expected status.
    # The session supplied through the aspects is the caller's: it is never replaced.
    aspects_session = FakeSession([(401, {"message": "unauthorized"}, {})])
    client = _ReauthenticatingClient(host=HOST, credential=_CredentialStub(), scheme="https")
    with testbase.raises(HttpUnAuthorizedError):
        _perform(client, leaf="/user", aspects=AspectsRest(session=aspects_session))
    testbase.assert_equal(client.auth_calls, 0)

    # A 401 the caller expects is a result, not an expired session.
    session = FakeSession([(401, {"message": "unauthorized"}, {})])
    client = _ReauthenticatingClient(host=HOST, credential=_CredentialStub(), scheme="https")
    client._session = session
    resp = _perform(client, leaf="/user", exp_status=[200, 401])
    testbase.assert_equal(resp.status_code, 401)
    testbase.assert_equal(client.auth_calls, 0)
    return


# -------------------------------------------------------------------------
# MYT-437 / D31: the caller's aspects decide which send failures are retried;
# the default aspects allow only connect-phase failures
# -------------------------------------------------------------------------

_RETRYING_PATTERNS = (ActionPattern.SINGLE_CONNECTED_CALL, ActionPattern.DO_UNTIL_SUCCESS)


def _refused() -> requests.exceptions.ConnectionError:
    rtnval = requests.exceptions.ConnectionError(
        MaxRetryError(None, "/items", NewConnectionError(None, "Connection refused")))
    return rtnval


def test_myt437_default_aspects_do_not_resend_post_after_read_timeout():
    for pattern in _RETRYING_PATTERNS:
        session = FakeSession([
            requests.exceptions.ReadTimeout("read timed out"),
            (201, {"id": 1}, {}),
            (201, {"id": 2}, {}),
        ])
        client = _make_client(session)
        aspects = _fast_aspects(action_pattern=pattern)

        with testbase.raises(requests.exceptions.ReadTimeout):
            _perform(client, leaf="/items", method="POST", body={"name": "x"}, exp_status=201, aspects=aspects)

        testbase.assert_equal(len(session.calls), 1)
    return


def test_myt437_default_aspects_do_not_resend_after_connection_reset():
    for pattern in _RETRYING_PATTERNS:
        reset = requests.exceptions.ConnectionError(ConnectionResetError(104, "Connection reset by peer"))
        session = FakeSession([reset, (201, {"id": 1}, {})])
        client = _make_client(session)
        aspects = _fast_aspects(action_pattern=pattern)

        with testbase.raises(requests.exceptions.ConnectionError):
            _perform(client, leaf="/items", method="POST", body={"name": "x"}, exp_status=201, aspects=aspects)

        testbase.assert_equal(len(session.calls), 1)
    return


def test_myt437_default_aspects_do_not_retry_programming_errors():
    for pattern in _RETRYING_PATTERNS:
        session = FakeSession([(200, {}, {})])
        client = _make_client(session)
        aspects = _fast_aspects(action_pattern=pattern, completion_timeout=0.2, completion_interval=0.01)

        # A set is not JSON serialisable: requests raises TypeError in prepare.
        with testbase.raises(TypeError):
            _perform(client, leaf="/items", method="POST", body={"tags": {"a"}}, aspects=aspects)
    return


def test_myt437_default_aspects_retry_connect_phase_failures():
    for pattern in _RETRYING_PATTERNS:
        session = FakeSession([
            requests.exceptions.ConnectTimeout("connect timed out"),
            _refused(),
            (200, {"ok": True}, {}),
        ])
        client = _make_client(session)
        aspects = _fast_aspects(action_pattern=pattern)

        resp = _perform(client, leaf="/items", aspects=aspects)

        testbase.assert_equal(resp.json(), {"ok": True})
        testbase.assert_equal(len(session.calls), 3)
    return


def test_myt437_caller_aspects_widen_the_retry_set():
    class _TransportDown(Exception):
        pass

    for pattern in _RETRYING_PATTERNS:
        # By exception type: an idempotent caller allows re-sending after a read timeout.
        session = FakeSession([
            requests.exceptions.ReadTimeout("read timed out"),
            _TransportDown("transport down"),
            (200, {"ok": True}, {}),
        ])
        client = _make_client(session)
        aspects = _fast_aspects(action_pattern=pattern,
                                allowed_connection_exceptions=(requests.exceptions.ReadTimeout, _TransportDown))

        resp = _perform(client, leaf="/items", aspects=aspects)

        testbase.assert_equal(resp.json(), {"ok": True})
        testbase.assert_equal(len(session.calls), 3)

        # By predicate: a caller-supplied filter replaces the connect-phase default.
        session = FakeSession([RuntimeError("flaky proxy"), (200, {"ok": True}, {})])
        client = _make_client(session)
        aspects = _fast_aspects(action_pattern=pattern,
                                connection_exception_filter=lambda exc: "flaky" in str(exc))

        resp = _perform(client, leaf="/items", aspects=aspects)

        testbase.assert_equal(resp.json(), {"ok": True})
        testbase.assert_equal(len(session.calls), 2)
    return


def test_myt437_caller_aspects_narrow_the_retry_set():
    for pattern in _RETRYING_PATTERNS:
        session = FakeSession([requests.exceptions.ConnectTimeout("connect timed out"), (200, {"ok": True}, {})])
        client = _make_client(session)
        aspects = _fast_aspects(action_pattern=pattern, allowed_connection_exceptions=(),
                                connection_exception_filter=None)

        with testbase.raises(requests.exceptions.ConnectTimeout):
            _perform(client, leaf="/items", aspects=aspects)

        testbase.assert_equal(len(session.calls), 1)
    return


def test_d31_stopping_patterns_end_only_on_allowed_connection_failures():
    for pattern in (ActionPattern.DO_WHILE_SUCCESS, ActionPattern.DO_UNTIL_CONNECTION_FAILURE):
        # An allowed connection failure ends the loop and the last response is returned.
        session = FakeSession([(200, {"n": 1}, {}), _refused()])
        client = _make_client(session)
        resp = _perform(client, leaf="/items", aspects=_fast_aspects(action_pattern=pattern))
        testbase.assert_equal(resp.json(), {"n": 1})

        # Any other exception propagates instead of being taken for the end of the loop.
        session = FakeSession([(200, {"n": 1}, {}), requests.exceptions.ReadTimeout("read timed out")])
        client = _make_client(session)
        with testbase.raises(requests.exceptions.ReadTimeout):
            _perform(client, leaf="/items", aspects=_fast_aspects(action_pattern=pattern))
    return


def test_d31_until_success_does_not_keep_resending_after_a_failed_reauthentication():
    class _ForbiddenSession(FakeSession):
        def send(self, prepared_request, **kwargs):
            super().send(prepared_request, **kwargs)
            raise HttpForbiddenError("credential rejected")

    first = _ForbiddenSession([(200, {}, {})])
    second = _ForbiddenSession([(200, {}, {})])
    client = _ReauthenticatingClient(host=HOST, credential=_CredentialStub(), scheme="https")
    client._session = first
    client.replacement_session = second

    with testbase.raises(HttpForbiddenError):
        _perform(client, leaf="/user", aspects=_fast_aspects(action_pattern=ActionPattern.DO_UNTIL_SUCCESS))

    testbase.assert_equal(client.auth_calls, 1)
    testbase.assert_equal(len(second.calls), 1)
    return


def test_d31_reauthentication_is_controlled_by_aspects():
    session = FakeSession([(401, {"message": "session expired"}, {})])
    client = _ReauthenticatingClient(host=HOST, credential=_CredentialStub(), scheme="https")
    client._session = session

    with testbase.raises(HttpUnAuthorizedError):
        _perform(client, leaf="/user", aspects=AspectsRest(reauthenticate=False))

    testbase.assert_equal(client.auth_calls, 0)
    return


# -------------------------------------------------------------------------
# MYT-775: a status outside exp_status but below 300 is not a success
# -------------------------------------------------------------------------

def test_myt775_unexpected_2xx_status_raises():
    session = FakeSession([(204, None, {})])
    client = _make_client(session)

    with testbase.raises(HttpOtherCodeError):
        _perform(client, leaf="/items/1", exp_status=[200])
    return


def test_myt775_unexpected_2xx_status_raises_for_until_success():
    session = FakeSession([(204, None, {})])
    client = _make_client(session)
    aspects = _fast_aspects(action_pattern=ActionPattern.DO_UNTIL_SUCCESS)

    with testbase.raises(HttpOtherCodeError):
        _perform(client, leaf="/items/1", exp_status=[200], aspects=aspects)

    testbase.assert_equal(len(session.calls), 1)
    return


# -------------------------------------------------------------------------
# MYT-784: the error carries the response status, headers and body
# -------------------------------------------------------------------------

class _RecordingHandler(logging.Handler):
    """
        Log handler that keeps every formatted record.
    """

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines: List[str] = []
        return

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())
        return


def _recording_logger(name: str):
    handler = _RecordingHandler()
    logger = logging.getLogger(name)
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    logger.handlers = [handler]
    return logger, handler


class _CountingRaw:
    """
        Stand-in for an unread streamed body (``Response.raw``) that counts how
        often it was read to its end.
    """

    def __init__(self, content: bytes):
        self._content = content
        self._offset = 0
        self.end_reads = 0
        return

    def read(self, amt: Optional[int] = None, **kwargs) -> bytes:
        if self._offset >= len(self._content):
            self.end_reads = self.end_reads + 1
            return b""
        if amt is None:
            amt = len(self._content) - self._offset
        chunk = self._content[self._offset:self._offset + amt]
        self._offset = self._offset + len(chunk)
        return chunk


def test_myt784_unexpected_status_error_carries_status_headers_and_body():
    rate_body = {"message": "You have exceeded a secondary rate limit"}
    rate_headers = {"Retry-After": "30", "X-RateLimit-Remaining": "0"}
    session = FakeSession([(429, rate_body, rate_headers)])
    client = _make_client(session)

    error: Optional[BaseException] = None
    try:
        _perform(client, leaf="/repos/octo/hello")
    except HttpTooManyRequestsError as tmerr:
        error = tmerr

    testbase.assert_equal(error is not None, True)
    testbase.assert_equal(error.status_code, 429)
    testbase.assert_equal(error.headers["retry-after"], "30")
    testbase.assert_equal(error.headers["X-RateLimit-Remaining"], "0")
    testbase.assert_equal(json.loads(error.body), rate_body)
    testbase.assert_equal(retry_after_seconds(error), 30.0)
    # D31: exposing the data changes no retry policy; the call was sent once.
    testbase.assert_equal(len(session.calls), 1)
    return


def test_myt784_unexpected_2xx_error_carries_the_response():
    session = FakeSession([(202, {"queued": True}, {"Retry-After": "5"})])
    client = _make_client(session)

    error: Optional[BaseException] = None
    try:
        _perform(client, leaf="/items/1", exp_status=[200])
    except HttpOtherCodeError as ocerr:
        error = ocerr

    testbase.assert_equal(error is not None, True)
    testbase.assert_equal(error.status_code, 202)
    testbase.assert_equal(json.loads(error.body), {"queued": True})
    testbase.assert_equal("queued" in str(error), False)
    testbase.assert_equal(retry_after_seconds(error), 5.0)
    return


def test_myt784_headers_and_body_stay_out_of_the_log_line():
    header_token = "ghs_headertoken0123456789"
    body_token = "ghp_bodytoken0123456789"
    session = FakeSession([(401, {"message": "Bad credentials", "token": body_token},
                            {"X-Echo-Authorization": "token " + header_token})])
    client = _make_client(session)
    logger, handler = _recording_logger("test_myt784_headers_and_body_stay_out_of_the_log_line")
    aspects = AspectsRest(logger=logger, reauthenticate=False)

    error: Optional[BaseException] = None
    try:
        _perform(client, leaf="/user", aspects=aspects)
    except HttpUnAuthorizedError as uaerr:
        error = uaerr

    testbase.assert_equal(error is not None, True)
    testbase.assert_equal(error.headers["X-Echo-Authorization"], "token " + header_token)
    testbase.assert_equal(body_token in error.body, True)

    log_text = "\n".join(handler.lines)
    testbase.assert_equal("code=401" in log_text, True)
    testbase.assert_equal("https://api.example.test/user" in log_text, True)
    testbase.assert_equal(header_token in log_text, False)
    testbase.assert_equal(body_token in log_text, False)
    # Headers and body are never part of the message or repr (D55).
    testbase.assert_equal(header_token in str(error), False)
    testbase.assert_equal(header_token in repr(error), False)
    testbase.assert_equal(body_token in str(error), False)
    testbase.assert_equal(body_token in repr(error), False)
    return


def test_myt784_streamed_error_body_is_read_once():
    raw = _CountingRaw(b'{"message": "Service Unavailable"}')
    streamed = Response()
    streamed.status_code = 503
    streamed.reason = "Service Unavailable"
    streamed.headers["Retry-After"] = "120"
    streamed.headers["Content-Type"] = "application/json"
    streamed.encoding = "utf-8"
    streamed.raw = raw
    session = FakeSession([streamed])
    client = _make_client(session)

    error: Optional[BaseException] = None
    try:
        client.perform_call(leaf="/runs/1/events", method="GET", params=None, body=None, exp_status=200,
                            aspects=None, stream=True)
    except HttpServiceUnavailableError as suerr:
        error = suerr

    testbase.assert_equal(error is not None, True)
    testbase.assert_equal(error.body, '{"message": "Service Unavailable"}')
    testbase.assert_equal(retry_after_seconds(error), 120.0)
    testbase.assert_equal(raw.end_reads, 1)
    return


def test_d55_failed_authentication_keeps_the_body_out_of_the_message():
    auth_session = FakeSession([(401, {"message": "Bad credentials", "hint": "secret-auth-body"}, {})])
    client = RestClientBase(host=HOST, credential=_CredentialStub(), scheme="https")

    error: Optional[BaseException] = None
    with patch("ccai.restclient.base.restclientbase.Session", lambda: auth_session):
        try:
            client.authenticate()
        except HttpForbiddenError as fberr:
            error = fberr

    testbase.assert_equal(error is not None, True)
    testbase.assert_equal("STATUS: 401" in str(error), True)
    testbase.assert_equal("secret-auth-body" in str(error), False)
    testbase.assert_equal("secret-auth-body" in error.body, True)
    testbase.assert_equal(error.status_code, 401)
    testbase.assert_equal(len(auth_session.calls), 1)
    return


# -------------------------------------------------------------------------
# MYT-776: retry_logging_interval=0 means "do not log retries"
# -------------------------------------------------------------------------

def test_myt776_retry_logging_interval_zero_does_not_crash_retry():
    session = FakeSession([
        requests.exceptions.ConnectTimeout("connect timed out"),
        (200, {"ok": True}, {}),
    ])
    client = _make_client(session)
    aspects = _fast_aspects(action_pattern=ActionPattern.SINGLE_CONNECTED_CALL, retry_logging_interval=0)

    resp = _perform(client, leaf="/items", aspects=aspects)

    testbase.assert_equal(resp.json(), {"ok": True})
    return


# -------------------------------------------------------------------------
# perform_call request options used by generated methods (D14)
# -------------------------------------------------------------------------

class _Labels(SchemaObject):
    names = Field(List[str], required=True)


def test_perform_call_serialises_a_schemaobject_body():
    session = FakeSession([(200, {}, {})])
    client = _make_client(session)

    _perform(client, leaf="/labels", method="PUT", body=_Labels(names=["bug"]))

    testbase.assert_equal(session.last_call.body, {"names": ["bug"]})
    return


def test_perform_call_sends_a_raw_data_body():
    session = FakeSession([(201, {"id": 1}, {})])
    client = _make_client(session)

    client.perform_call(leaf="/assets", method="POST", params=None, body=None, exp_status=201,
                        headers={"Content-Type": "application/octet-stream"}, context_msg=None, aspects=None,
                        data=b"\x00\x01asset")

    call = session.last_call
    testbase.assert_equal(call.body, b"\x00\x01asset")
    testbase.assert_equal(call.headers["Content-Type"], "application/octet-stream")
    return


def test_perform_call_rejects_both_a_json_and_a_raw_body():
    client = _make_client(FakeSession([]))

    with testbase.raises(SemanticError):
        client.perform_call(leaf="/assets", method="POST", params=None, body={"a": 1}, exp_status=201,
                            context_msg=None, aspects=None, data=b"x")
    return


def test_perform_call_can_return_a_redirect_instead_of_following_it():
    location = "https://codeload.example.test/octo/hello/zip/main"
    session = FakeSession([(302, None, {"Location": location})])
    client = _make_client(session)

    resp = client.perform_call(leaf="/repos/octo/hello/zipball/main", method="GET", params=None, body=None,
                               exp_status=[200, 302], context_msg=None, aspects=None, allow_redirects=False)

    testbase.assert_equal(resp.headers["Location"], location)
    testbase.assert_equal(session.last_call.extra, {"allow_redirects": False})
    return


def test_perform_call_passes_stream_and_keeps_default_send_options_implicit():
    session = FakeSession([(200, b"event: x\ndata: 1\n\n", {"Content-Type": "text/event-stream"}),
                           (200, {}, {})])
    client = _make_client(session)

    client.perform_call(leaf="/events", method="GET", params=None, body=None, exp_status=200,
                        context_msg=None, aspects=None, stream=True)
    testbase.assert_equal(session.last_call.extra, {"stream": True})

    _perform(client, leaf="/plain")
    testbase.assert_equal(session.last_call.extra, {})
    return


def test_perform_call_inserts_base_path_and_passes_absolute_leaves_through():
    class _VersionedClient(RestClientBase):
        BASE_PATH = "/api/v1"

    session = FakeSession([(200, {}, {}), (201, {}, {})])
    client = _VersionedClient(host=HOST, credential=_CredentialStub(), scheme="https")
    client._session = session

    _perform(client, leaf="/runs/run-1")
    testbase.assert_equal(session.last_call.url, "https://api.example.test/api/v1/runs/run-1")

    _perform(client, leaf="https://uploads.example.test/assets", method="POST", exp_status=201)
    testbase.assert_equal(session.last_call.url, "https://uploads.example.test/assets")
    return
