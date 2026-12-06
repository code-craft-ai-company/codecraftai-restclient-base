
"""
    .. module:: restclientbase
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: restclientbase module.
    
    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""


__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import Any, Dict, List, Optional, Union

import logging
import os
import time



from base64 import b64encode
from http import HTTPStatus

from requests import Session, Response, Request

from ccai.errors.exceptions import HttpForbiddenError, HttpOtherCodeError, HttpUnAuthorizedError, SemanticError
from ccai.errors.raising import format_http_error_message, raise_for_http_status

from ccai.credentials.basecredential import BaseCredential
from ccai.credentials.basiccredential import BasicCredential

from ccai.interfaces.schemaobject import SchemaObject

from ccai.restclient.base.aspectsrest import (
    ActionPattern, AspectsRest, LoggingPattern, DEFAULT_REST_ASPECTS
)


class RestClientBase:
    """
        The :class:`RestClientBase` object is a generic REST client base object that can be inherited from
        in order to implement a REST client that utilizes 'aspects' based APIs
    """

    AUTH_LEAF = ""

    # Path prefix inserted between the host URL and every relative call leaf, for services whose
    # OpenAPI 'servers' entry carries a path (for example '/api/v1').  Absolute leaves are not prefixed.
    BASE_PATH = ""

    # This code is for use with REST clients that can be used in both a production and test environment.
    # we must be able to make calls with SSL certificate verification turned off as some test environments
    # utilized self signed certificates.  Allowing the client to make calls with verify turned off is not a bug
    # its a feature.
    VERIFY_CERTIFICATE = True

    AUTHENTICATION_FAILURES = (HttpForbiddenError, HttpUnAuthorizedError)

    # Response status codes that cause the client to discard its session, re-authenticate once and
    # re-send the call.  The default is 401 only: a 403 says the credential is known but not permitted
    # (or, on some services, rate limited), which a fresh login does not change, so a 403 is raised
    # without re-authenticating and the call is not sent twice.  A subclass MAY widen this (for example
    # to (401, 403)) when its service answers 403 for an expired session.
    AUTHENTICATION_FAILURE_STATUSES = (HTTPStatus.UNAUTHORIZED,)

    def __init__(self, host: str, credential: BaseCredential, port: Optional[int] = None, scheme: Optional[str] = "https", headers: Optional[Dict[str, str]] = None, verify_certificate: Optional[bool] = None, aspects: AspectsRest = DEFAULT_REST_ASPECTS):
        """
            Initialize the REST client base.

            :param host: Hostname for the REST service.
            :param credential: Credential used for authentication.
            :param port: Optional port for the service.
            :param scheme: URL scheme, default is ``https``.
            :param verify_certificate: Optional flag to enable or disable TLS verification.
            :param aspects: Default REST aspects.

            :returns: None
        """

        self._host = host
        self._credential = credential
        self._headers = headers
        if self._headers is None:
            self._headers = {}
        if verify_certificate is None:
            self._verify_certificate = self.VERIFY_CERTIFICATE
        else:
            self._verify_certificate = verify_certificate
        self._aspects = aspects

        self._host_url = f"{scheme}://{self._host}"
        if port is not None:
            self._host_url = f"{self._host_url}:{port}"

        self._session: Session = None
        self._logger = logging.getLogger(__name__)
        return
    
    @property
    def aspects(self):
        """
            Default REST aspects for this client.

            :returns: The AspectsRest instance supplied at construction time.
        """
        return self._aspects
    
    @property
    def credential(self):
        """
            Credential object used for authentication with the REST service.

            :returns: The credential instance supplied at construction time.
        """
        return self._credential

    @property
    def headers(self):
        """
            Return the client level default headers that are passed for each API call.
        """
        return self._headers

    @property
    def host(self):
        """
            Hostname assigned to this REST client.

            :returns: The host string passed to the constructor.
        """
        return self._host
    

    def authenticate(self):
        """
            The `authenticate` method can be overloaded in order to modify the method of authentication
            for the rest client.  The current method of authentication is `Basic` authentication.
        """

        credential: BasicCredential = self._credential

        username = credential.username
        password = credential.password

        authbytes = f"{username}:{password}".encode("utf-8")
        passwd_encoded = b64encode(authbytes).decode("utf-8")

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Basic {passwd_encoded}"
        }

        auth_leaf = self.AUTH_LEAF.rstrip("/")
        auth_url = f"{self._host_url}/{auth_leaf}"

        session = Session()
        session.verify = self._verify_certificate

        auth_timeouts = (self._aspects.connection_timeout, self._aspects.inactivity_timeout)
        resp: Response = session.post(url=auth_url, headers=headers, verify=self._verify_certificate, timeout=auth_timeouts)
        if resp.status_code != HTTPStatus.OK:
            # The response body can hold tokens: it stays on the error's body attribute, not in the message (D55).
            errmsg_lines = [
                f"Error attempting to authenticate on url={auth_url}.",
                f"STATUS: {resp.status_code} {self._status_reason(resp)}".rstrip()
            ]
            errmsg = os.linesep.join(errmsg_lines)
            auth_error = HttpForbiddenError(errmsg)
            auth_error.status_code = resp.status_code
            auth_error.headers = resp.headers
            auth_error.body = resp.text
            raise auth_error

        self._session = session

        return

    def perform_call(self, *, leaf: str, method: str, params: Union[Dict[str, str], None], body: Union[Dict[str, str], SchemaObject, None],
                     exp_status: Union[int, List[int]], headers: Optional[Dict[str, str]] = None,
                     context_msg: Optional[str] = None, aspects: Union[AspectsRest, None],
                     data: Optional[Any] = None, allow_redirects: bool = True, stream: bool = False) -> Response:
        """
            Perform a REST call using the specified execution aspects.

            :param leaf: API leaf path, or an absolute ``http(s)://`` URL for an operation served
                         from another origin (for example an upload host).
            :param method: HTTP method name.
            :param params: Optional query parameters.
            :param body: Optional JSON request body.  A :class:`SchemaObject` is converted with
                         ``to_dict()`` before it is sent.
            :param exp_status: Expected HTTP status codes.
            :param headers: Optional request headers.
            :param context_msg: Optional context message for logging.
            :param aspects: Aspects controlling call behavior.
            :param data: Optional raw (non-JSON) request body such as ``bytes``, ``str`` or a binary
                         file object, sent as-is.  Set the ``Content-Type`` through ``headers``.
                         Mutually exclusive with ``body``.
            :param allow_redirects: When ``False`` a redirect response (for example a 302 whose
                                    ``Location`` is the download URL) is returned instead of followed.
            :param stream: When ``True`` the response body is not read up front, so the caller can
                           iterate it (for example a ``text/event-stream``).

            :returns: The :class:`Response` object for the call.
            :raises: SemanticError when both ``body`` and ``data`` are given.
        """
        
        if aspects is None:
            aspects = self._aspects

        if body is not None and data is not None:
            errmsg = "RestClientBase.perform_call accepts a JSON 'body' or a raw 'data' payload, not both."
            raise SemanticError(errmsg)

        if isinstance(body, SchemaObject):
            body = body.to_dict()

        # Only the non-default send options are forwarded, so a subclass that overrides one of the
        # _perform_* patterns with the original signature keeps working for ordinary JSON calls.
        send_options = {}
        if data is not None:
            send_options["data"] = data
        if not allow_redirects:
            send_options["allow_redirects"] = False
        if stream:
            send_options["stream"] = True

        response: Response = None

        action_pattern = aspects.action_pattern

        if action_pattern == ActionPattern.SINGLE_CALL:
            response = self._perform_single_call(leaf, method, params, body, exp_status, headers, context_msg, aspects, **send_options)
        elif action_pattern == ActionPattern.SINGLE_CONNECTED_CALL:
            response = self._perform_single_connected_call(leaf, method, params, body, exp_status, headers, context_msg, aspects, **send_options)
        elif action_pattern == ActionPattern.DO_UNTIL_CONNECTION_FAILURE:
            response = self._perform_call_until_connection_failure(leaf, method, params, body, exp_status, headers, context_msg, aspects, **send_options)
        elif action_pattern == ActionPattern.DO_UNTIL_SUCCESS:
            response = self._perform_call_until_success(leaf, method, params, body, exp_status, headers, context_msg, aspects, **send_options)
        elif action_pattern == ActionPattern.DO_WHILE_SUCCESS:
            response = self._perform_call_while_success(leaf, method, params, body, exp_status, headers, context_msg, aspects, **send_options)
        else:
            errmsg = f"Unsupported action pattern '{action_pattern}'"
            raise RuntimeError(errmsg)

        return response


    def _format_call_url(self, leaf) -> str:
        """
            Compose the full request URL for an API leaf.

            :param leaf: API path segment to append to the host URL (after :data:`BASE_PATH`), or an
                         absolute ``http(s)://`` URL, which is used unchanged.

            :returns: Fully qualified URL for the call.
        """

        if leaf.startswith("https://") or leaf.startswith("http://"):
            call_url = leaf
        else:
            call_url = f"{self._host_url}{self.BASE_PATH}{leaf}"

        return call_url


    def _get_session(self, aspects: AspectsRest) -> Session:
        """
            Retrieve or create the requests session for the given aspects.

            :param aspects: Execution aspects that may supply a pre-created session.

            :returns: :class:`Session` object for REST calls.
        """

        session = None

        if aspects.session is not None:
            session = aspects.session
        else:
            if self._session is None:
                self.authenticate()

            session = self._session

        return session


    def _is_connection_failure(self, exc: BaseException, aspects: AspectsRest) -> bool:
        """
            Decides whether an exception raised while sending a call is a connection failure that the
            caller's aspects allow the call pattern to handle (see :meth:`AspectsRest.allows_connection_exception`).
            The decision belongs to the aspects; the default aspects accept only failures before the
            request was delivered, so a delivered request is never re-sent by default.

            :param exc: The exception raised by the attempt.
            :param aspects: The aspects of the call.

            :returns: ``True`` when the aspects accept ``exc`` as a connection failure.
        """
        rtnval = aspects.allows_connection_exception(exc)
        return rtnval


    def _may_reauthenticate(self, aspects: AspectsRest, auth_retry: bool) -> bool:
        """
            Decides whether an authentication failure may be answered by discarding the session,
            authenticating again and re-sending the call: the aspects allow it (``aspects.reauthenticate``)
            and the call has not been re-sent for that reason already.

            :param aspects: The aspects of the call.
            :param auth_retry: Whether the call has already been re-sent after re-authenticating.

            :returns: ``True`` when the call may be re-sent after re-authenticating.
        """
        rtnval = bool(aspects.reauthenticate) and not auth_retry
        return rtnval


    def _raise_for_unexpected_status(self, resp: Response, call_url: str, context_msg: Union[str, None],
                                     logger: logging.Logger):
        """
            Logs and raises the error for a response whose status is not one of the expected codes.

            The raised error carries the response on ``status_code``, ``headers`` (the response
            headers) and ``body`` (the response text), so a caller can read them, for example with
            ``ccai.errors.raising.retry_after_seconds(error)``.  Whether and when to send again stays
            the caller's decision (D31): nothing here waits or re-sends.

            Headers and body can hold tokens: the log line and the error message carry only the status,
            the reason phrase, the URL and the context (D55).  Read the body from ``error.body``.

            :param resp: The response with the unexpected status.
            :param call_url: The URL of the call.
            :param context_msg: Context message for error reporting.
            :param logger: The logger to report the error on.

            :raises: The typed HTTP error for a status of 300 or above, otherwise
                     :class:`HttpOtherCodeError` (an unexpected status below 300 is never a success).
        """
        found_status = resp.status_code

        # resp.text reads the body once; requests keeps it, so a stream is never read a second time.
        resp_headers = resp.headers
        resp_body = resp.text

        # Neither the log line nor the error message carries the headers or the body (D55).
        status_reason = self._status_reason(resp)
        errmsg = format_http_error_message(found_status, status_reason, call_url, context=context_msg)
        logger.error(errmsg)

        raise_for_http_status(found_status, status_reason, call_url, context=context_msg,
                              headers=resp_headers, body=resp_body)

        # raise_for_http_status only raises for codes of 300 and above.
        other_error = HttpOtherCodeError(errmsg)
        other_error.status_code = found_status
        other_error.headers = resp_headers
        other_error.body = resp_body
        raise other_error


    def _status_reason(self, resp: Response) -> str:
        """
            Returns the reason phrase for the status of a response, for log lines that must not carry
            the response headers or body.

            :param resp: The response.

            :returns: The reason phrase the server sent, else the standard phrase for the status code,
                      else an empty string.
        """
        rtnval = resp.reason or ""
        if not rtnval:
            try:
                rtnval = HTTPStatus(resp.status_code).phrase
            except ValueError:
                rtnval = ""
        return rtnval


    def _send_call(self, session: Session, *, method: str, call_url: str, params: Union[Dict[str, str], None],
                   body: Union[Dict[str, str], None], headers: Union[Dict[str, str], None], send_timeouts: tuple,
                   data: Optional[Any] = None, allow_redirects: bool = True, stream: bool = False) -> Response:
        """
            Prepares a request on the session and sends it.

            :param session: The session to send on.
            :param method: HTTP method to invoke.
            :param call_url: The fully qualified URL.
            :param params: Query parameters for the request.
            :param body: JSON request body.
            :param headers: Optional HTTP headers.
            :param send_timeouts: The ``(connect, read)`` timeouts.
            :param data: Raw request body.
            :param allow_redirects: Whether redirects are followed.
            :param stream: Whether the response body is streamed.

            :returns: The :class:`Response` object from the request.
        """
        req = Request(method=method, url=call_url, headers=headers, params=params, json=body, data=data)
        prepared_req = session.prepare_request(req)

        # Only pass the non-default send options so transports with a narrower send() keep working.
        send_kwargs = {
            "timeout": send_timeouts,
            "verify": self._verify_certificate,
        }
        if not allow_redirects:
            send_kwargs["allow_redirects"] = False
        if stream:
            send_kwargs["stream"] = True

        rtnval: Response = session.send(prepared_req, **send_kwargs)
        return rtnval


    def _should_reauthenticate(self, resp: Response, exp_list: List[int], aspects: AspectsRest, auth_retry: bool) -> bool:
        """
            Decides whether a response means the client's session has expired, so that the session is
            discarded and the call is re-sent once after re-authenticating.  Only a status listed in
            :data:`AUTHENTICATION_FAILURE_STATUSES` (401 by default; a 403 is not) counts.

            :param resp: The response received.
            :param exp_list: The expected status codes; an expected status never triggers re-authentication.
            :param aspects: The aspects of the call; ``aspects.reauthenticate`` must allow it, and a
                            session supplied through the aspects is not the client's to replace.
            :param auth_retry: Whether the call has already been re-sent after re-authenticating.

            :returns: ``True`` when the session should be discarded and the call re-sent.
        """
        rtnval = False

        if self._may_reauthenticate(aspects, auth_retry) and aspects.session is None:
            found_status = resp.status_code
            if found_status in self.AUTHENTICATION_FAILURE_STATUSES and found_status not in exp_list:
                rtnval = True

        return rtnval


    def _perform_single_call(self, leaf: str, method: str, params: Union[Dict[str, str], None], body: Union[Dict[str, str], None],
                             exp_status: Union[int, List[int]], headers: Union[Dict[str, str], None],
                             context_msg: Union[str, None], aspects: AspectsRest, *, data: Optional[Any] = None,
                             allow_redirects: bool = True, stream: bool = False) -> Response:
        """
            Performs a REST call using a newly authenticated session. Only a single attempt to make the call and provide
            the calling code with the result is made.  If the call does not succeed due to authentication failure (an
            authentication error while sending, or a response status in :data:`AUTHENTICATION_FAILURE_STATUSES`) this
            could be due to a credential timeout.  Make a single attempt to reauthenticate and then remake the call,
            when ``aspects.reauthenticate`` allows it.  Any exception raised while sending propagates.

            :param leaf: API leaf path for the request.
            :param method: HTTP method to invoke.
            :param params: Query parameters for the request.
            :param body: Request body payload.
            :param exp_status: Expected HTTP status code(s).
            :param headers: Optional HTTP headers.
            :param context_msg: Context message for error reporting.
            :param aspects: Aspects controlling execution behaviour.
            :param data: Raw request body.
            :param allow_redirects: Whether redirects are followed.
            :param stream: Whether the response body is streamed.

            :returns: The :class:`Response` object from the request.
        """

        # We need expected status in the form of a collection for our comparison
        if isinstance(exp_status, int):
            exp_status = [exp_status]

        call_url = self._format_call_url(leaf)

        logger = self._logger
        if aspects.logger is not None:
            logger = aspects.logger

        send_timeouts = (aspects.connection_timeout, aspects.inactivity_timeout)
        allowed_error_codes: List[int] = aspects.allowed_error_codes
        allowed_connection_exceptions: List[BaseException] = aspects.allowed_connection_exceptions

        auth_retry = False
        while True:

            try:
                session: Session = self._get_session(aspects)

                resp: Response = self._send_call(session, method=method, call_url=call_url, params=params, body=body,
                                                 headers=headers, send_timeouts=send_timeouts, data=data,
                                                 allow_redirects=allow_redirects, stream=stream)

            except self.AUTHENTICATION_FAILURES:
                if self._may_reauthenticate(aspects, auth_retry):
                    auth_retry = True
                    self._session = None
                    continue
                raise # we only make a single attempt to authenticate, bubble any additional failures

            else:
                if self._should_reauthenticate(resp, exp_status, aspects, auth_retry):
                    auth_retry = True
                    self._session = None
                    continue
                break

        found_status = resp.status_code
        if found_status not in exp_status:
            self._raise_for_unexpected_status(resp, call_url, context_msg, logger)

        return resp
    

    def _perform_single_connected_call(self, leaf: str, method: str, params: Union[Dict[str, str], None], body: Union[Dict[str, str], None],
                                       exp_status: Union[int, List[int]], headers: Union[Dict[str, str], None],
                                       context_msg: Union[str, None], aspects: AspectsRest, *, data: Optional[Any] = None,
                                       allow_redirects: bool = True, stream: bool = False) -> Response:
        """
            Perform a single call using an existing connection.  This call will utilize aspect parameter such as connection timeout in its attempt
            to connect and only gives up if a constraint is exceeded.  Once it make a connection it makes a single attempt to perform the call on
            the API and if the call fails, it does not retry.

            Only the connection failures the caller's aspects allow are retried (see
            :meth:`AspectsRest.allows_connection_exception`); every other exception propagates.  The default
            aspects allow only failures before the request was delivered, so by default a read timeout or a
            connection reset after sending propagates and a delivered request (for example a POST) is never
            sent twice.

            :param leaf: API leaf path to call.
            :param method: HTTP method to use.
            :param params: Query parameters for the call.
            :param body: Body payload for the call.
            :param exp_status: Expected HTTP status code(s).
            :param headers: Optional HTTP headers.
            :param context_msg: Context message for error reporting.
            :param aspects: REST aspects controlling the call.
            :param data: Raw request body.
            :param allow_redirects: Whether redirects are followed.
            :param stream: Whether the response body is streamed.

            :returns: Response returned from the request.
        """

        call_url = self._format_call_url(leaf)

        logger = self._logger
        if aspects.logger is not None:
            logger = aspects.logger

        send_timeouts = (aspects.connection_timeout, aspects.inactivity_timeout)
        completion_timeout: float = aspects.completion_timeout
        completion_interval: float = aspects.completion_interval
        monitor_delay: float = aspects.monitor_delay
        logging_pattern: LoggingPattern = aspects.logging_pattern
        retry_logging_interval: int = aspects.retry_logging_interval
        allowed_error_codes: List[int] = aspects.allowed_error_codes
        allowed_connection_exceptions: List[BaseException] = aspects.allowed_connection_exceptions
        must_connect: bool = aspects.must_connect

        if isinstance(exp_status, int):
            exp_list = [exp_status]
        else:
            exp_list = exp_status

        # Attempt to establish a connection and make a single call.  We will
        # retry connecting until either a connection is made or the completion
        # timeout is exceeded.  Once connected, the call is executed only once.
        start_time = time.time()
        attempt = 0
        auth_retry = False
        while True:

            try:
                session: Session = self._get_session(aspects)

                resp: Response = self._send_call(session, method=method, call_url=call_url, params=params, body=body,
                                                 headers=headers, send_timeouts=send_timeouts, data=data,
                                                 allow_redirects=allow_redirects, stream=stream)

            except Exception as exc:
                if isinstance(exc, self.AUTHENTICATION_FAILURES) and self._may_reauthenticate(aspects, auth_retry):
                    auth_retry = True
                    self._session = None
                    continue

                if not self._is_connection_failure(exc, aspects):
                    # The caller's aspects do not allow re-sending after this failure: let it bubble.
                    raise

                if retry_logging_interval > 0 and attempt % retry_logging_interval == 0:
                    dbg_msg = (
                        f"Connection attempt {attempt + 1} failed: {exc}"
                    )
                    logger.debug(dbg_msg)

                if time.time() - start_time >= completion_timeout:
                    raise TimeoutError(
                        f"Timeout attempting call on url={call_url}"
                    ) from exc

                time.sleep(completion_interval)
                attempt += 1
                continue

            else:
                if self._should_reauthenticate(resp, exp_list, aspects, auth_retry):
                    auth_retry = True
                    self._session = None
                    continue
                break

        found_status = resp.status_code
        if found_status not in exp_list:
            self._raise_for_unexpected_status(resp, call_url, context_msg, logger)

        return resp
    

    def _perform_call_until_connection_failure(self, leaf: str, method: str, params: Union[Dict[str, str], None], body: Union[Dict[str, str], None],
                                               exp_status: Union[int, List[int]], headers: Union[Dict[str, str], None],
                                               context_msg: Union[str, None], aspects: AspectsRest, *, data: Optional[Any] = None,
                                               allow_redirects: bool = True, stream: bool = False) -> Response:
        """
            Perform repeated calls until the connection fails by exceeding a constraint or until a completion timeout is reached.  If there is no connection
            failure prior to the completion timeout.  It will raise a TimeoutError

            A connection failure is an exception the caller's aspects accept (see
            :meth:`AspectsRest.allows_connection_exception`); every other exception propagates.

            :returns: The last response obtained before failure.
        """

        call_url = self._format_call_url(leaf)

        logger = self._logger
        if aspects.logger is not None:
            logger = aspects.logger

        send_timeouts = (aspects.connection_timeout, aspects.inactivity_timeout)
        completion_timeout: float = aspects.completion_timeout
        completion_interval: float = aspects.completion_interval
        monitor_delay: float = aspects.monitor_delay
        logging_pattern: LoggingPattern = aspects.logging_pattern
        retry_logging_interval: int = aspects.retry_logging_interval
        allowed_error_codes: List[int] = aspects.allowed_error_codes
        allowed_connection_exceptions: List[BaseException] = aspects.allowed_connection_exceptions
        must_connect: bool = aspects.must_connect

        # Repeatedly perform the call until we hit a connection failure or the
        # completion timeout expires.
        start_time = time.time()
        attempt = 0
        last_resp: Response = None
        auth_retry = False

        while True:
            try:
                session: Session = self._get_session(aspects)

                resp: Response = self._send_call(session, method=method, call_url=call_url, params=params, body=body,
                                                 headers=headers, send_timeouts=send_timeouts, data=data,
                                                 allow_redirects=allow_redirects, stream=stream)
                last_resp = resp

            except Exception as exc:
                if isinstance(exc, self.AUTHENTICATION_FAILURES) and self._may_reauthenticate(aspects, auth_retry):
                    auth_retry = True
                    self._session = None
                    continue

                if not self._is_connection_failure(exc, aspects):
                    # Only the connection failures the caller's aspects allow end the loop quietly.
                    raise

                if retry_logging_interval > 0 and attempt % retry_logging_interval == 0:
                    dbg_msg = (
                        f"Connection failure after {attempt + 1} attempts: {exc}"
                    )
                    logger.debug(dbg_msg)
                break

            if time.time() - start_time >= completion_timeout:
                raise TimeoutError(
                    f"Timeout waiting for connection failure on url={call_url}"
                )

            time.sleep(completion_interval)
            attempt += 1

        return last_resp
    

    def _perform_call_until_success(self, leaf: str, method: str, params: Union[Dict[str, str], None], body: Union[Dict[str, str], None],
                                    exp_status: Union[int, List[int]], headers: Union[Dict[str, str], None],
                                    context_msg: Union[str, None], aspects: AspectsRest, *, data: Optional[Any] = None,
                                    allow_redirects: bool = True, stream: bool = False) -> Response:
        """
            Perform repeated calls until one succeeds.

            A call is re-sent after a status listed in ``aspects.allowed_error_codes`` or after a connection
            failure the caller's aspects accept (see :meth:`AspectsRest.allows_connection_exception`), until
            ``aspects.completion_timeout`` elapses.  With ``aspects.must_connect`` a connection failure is
            raised instead.  Every other exception propagates.

            :returns: The successful response object.
        """

        call_url = self._format_call_url(leaf)

        logger = self._logger
        if aspects.logger is not None:
            logger = aspects.logger

        send_timeouts = (aspects.connection_timeout, aspects.inactivity_timeout)
        completion_timeout: float = aspects.completion_timeout
        completion_interval: float = aspects.completion_interval
        monitor_delay: float = aspects.monitor_delay
        logging_pattern: LoggingPattern = aspects.logging_pattern
        retry_logging_interval: int = aspects.retry_logging_interval
        allowed_error_codes: List[int] = aspects.allowed_error_codes
        allowed_connection_exceptions: List[BaseException] = aspects.allowed_connection_exceptions
        must_connect: bool = aspects.must_connect

        # Loop until we obtain a successful response or a timeout occurs.
        start_time = time.time()
        attempt = 0
        auth_retry = False

        while True:
            try:
                session: Session = self._get_session(aspects)

                resp: Response = self._send_call(session, method=method, call_url=call_url, params=params, body=body,
                                                 headers=headers, send_timeouts=send_timeouts, data=data,
                                                 allow_redirects=allow_redirects, stream=stream)

            except Exception as exc:
                if isinstance(exc, self.AUTHENTICATION_FAILURES) and self._may_reauthenticate(aspects, auth_retry):
                    auth_retry = True
                    self._session = None
                    continue

                if must_connect or not self._is_connection_failure(exc, aspects):
                    # Only the connection failures the caller's aspects allow are re-sent.
                    raise

                resp = None
                if retry_logging_interval > 0 and attempt % retry_logging_interval == 0:
                    logger.debug(
                        f"Call attempt {attempt + 1} failed: {exc}"
                    )

            else:
                found_status = resp.status_code
                if isinstance(exp_status, int):
                    exp_list = [exp_status]
                else:
                    exp_list = exp_status

                if found_status in exp_list:
                    return resp

                if self._should_reauthenticate(resp, exp_list, aspects, auth_retry):
                    auth_retry = True
                    self._session = None
                    continue

                if allowed_error_codes and found_status in allowed_error_codes:
                    resp = None
                else:
                    self._raise_for_unexpected_status(resp, call_url, context_msg, logger)

            if time.time() - start_time >= completion_timeout:
                raise TimeoutError(
                    f"Timeout waiting for successful call on url={call_url}"
                )

            time.sleep(completion_interval)
            attempt += 1

    

    def _perform_call_while_success(self, leaf: str, method: str, params: Union[Dict[str, str], None], body: Union[Dict[str, str], None],
                                    exp_status: Union[int, List[int]], headers: Union[Dict[str, str], None],
                                    context_msg: Union[str, None], aspects: AspectsRest, *, data: Optional[Any] = None,
                                    allow_redirects: bool = True, stream: bool = False) -> Response:
        """
            Continue performing calls while each one succeeds.

            The loop ends quietly on a status listed in ``aspects.allowed_error_codes`` or on a connection
            failure the caller's aspects accept (see :meth:`AspectsRest.allows_connection_exception`).  With
            ``aspects.must_connect`` a connection failure is raised instead.  Every other exception propagates.

            :returns: The last response object received.
        """

        call_url = self._format_call_url(leaf)

        logger = self._logger
        if aspects.logger is not None:
            logger = aspects.logger

        send_timeouts = (aspects.connection_timeout, aspects.inactivity_timeout)
        completion_timeout: float = aspects.completion_timeout
        completion_interval: float = aspects.completion_interval
        monitor_delay: float = aspects.monitor_delay
        logging_pattern: LoggingPattern = aspects.logging_pattern
        retry_logging_interval: int = aspects.retry_logging_interval
        allowed_error_codes: List[int] = aspects.allowed_error_codes
        allowed_connection_exceptions: List[BaseException] = aspects.allowed_connection_exceptions
        must_connect: bool = aspects.must_connect

        # Continue making calls while each call succeeds.  Stop when a call
        # fails or when the completion timeout is reached.
        start_time = time.time()
        attempt = 0
        last_resp: Response = None
        auth_retry = False

        while True:
            try:
                session: Session = self._get_session(aspects)

                resp: Response = self._send_call(session, method=method, call_url=call_url, params=params, body=body,
                                                 headers=headers, send_timeouts=send_timeouts, data=data,
                                                 allow_redirects=allow_redirects, stream=stream)

            except Exception as exc:
                if isinstance(exc, self.AUTHENTICATION_FAILURES) and self._may_reauthenticate(aspects, auth_retry):
                    auth_retry = True
                    self._session = None
                    continue

                if must_connect or not self._is_connection_failure(exc, aspects):
                    # Only the connection failures the caller's aspects allow end the loop quietly.
                    raise

                if retry_logging_interval > 0 and attempt % retry_logging_interval == 0:
                    logger.debug(
                        f"Call failed after {attempt + 1} attempts: {exc}"
                    )
                break
            else:
                found_status = resp.status_code
                if isinstance(exp_status, int):
                    exp_list = [exp_status]
                else:
                    exp_list = exp_status

                if self._should_reauthenticate(resp, exp_list, aspects, auth_retry):
                    auth_retry = True
                    self._session = None
                    continue

                last_resp = resp

                if found_status not in exp_list:
                    if allowed_error_codes and found_status in allowed_error_codes:
                        break
                    self._raise_for_unexpected_status(resp, call_url, context_msg, logger)

            if time.time() - start_time >= completion_timeout:
                raise TimeoutError(
                    f"Timeout waiting for call failure on url={call_url}"
                )

            time.sleep(completion_interval)
            attempt += 1

        return last_resp
