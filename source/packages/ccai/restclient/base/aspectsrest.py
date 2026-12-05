
"""
    .. module:: aspectsrest
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: aspectsrest module.
    
    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""


__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import Callable, Optional, Tuple, Type

import logging

from enum import IntEnum

from requests import Session
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import ConnectTimeout
from urllib3.exceptions import MaxRetryError, NewConnectionError

from ccai.aspects.aspects import Aspects as AspectsBase

class ActionPattern(IntEnum):
    """
        An action pattern to use when using aspects to change the behavior of an API.
    """
    SINGLE_CALL = 0
    SINGLE_CONNECTED_CALL = 1
    DO_UNTIL_SUCCESS = 2
    DO_WHILE_SUCCESS = 3
    DO_UNTIL_CONNECTION_FAILURE = 4


class LoggingPattern:
    """
        A logging pattern to use when logging commands.
    """
    ALL_RESULTS = 0
    FAILURE_ONLY = 1
    SUCCESS_ONLY = 2


DEFAULT_COMPLETION_TIMEOUT = 600
DEFAULT_COMPLETION_INTERVAL = 10

DEFAULT_CONNECTION_TIMEOUT = 16
DEFAULT_CONNECTION_INTERVAL = 2
DEFAULT_ALLOWED_CONNECTION_EXCEPTIONS: Tuple[Type[BaseException], ...] = ()

DEFAULT_INACTIVITY_TIMEOUT = 600
DEFAULT_INACTIVITY_INTERVAL = .5

DEFAULT_MONITOR_DELAY = 30

DEFAULT_RETRY_LOGGING_INTERVAL = 5

DEFAULT_LOGGING_PATTERN = LoggingPattern.ALL_RESULTS

DEFAULT_MUST_CONNECT = False

DEFAULT_ALLOWED_ERROR_CODES: Tuple[int, ...] = ()

DEFAULT_REAUTHENTICATE = True


def is_connect_phase_failure(exc: BaseException) -> bool:
    """
        Classifies an exception raised by a ``requests`` send as a failure that happened before the
        request could have reached the server: a connect timeout, or a refused or unresolvable
        connection.  Re-sending after such a failure cannot repeat a delivered request.

        Read timeouts, connections reset after the request was written and every exception that is
        not a network condition are not connect-phase failures.

        This is the default ``connection_exception_filter`` of :class:`AspectsRest`.

        :param exc: The exception raised by the attempt.

        :returns: ``True`` when the attempt failed while connecting.
    """
    rtnval = False

    if isinstance(exc, ConnectTimeout):
        rtnval = True
    elif isinstance(exc, RequestsConnectionError) and len(exc.args) > 0:
        cause = exc.args[0]
        # NameResolutionError derives from NewConnectionError.
        if isinstance(cause, MaxRetryError) and isinstance(cause.reason, NewConnectionError):
            rtnval = True

    return rtnval


DEFAULT_CONNECTION_EXCEPTION_FILTER: Optional[Callable[[BaseException], bool]] = is_connect_phase_failure


class AspectsRest(AspectsBase):
    """
        Aspects container specialized for REST operations.

        The application layer controls flow control and persistence through these values; the call
        patterns of :class:`RestClientBase` and the polling of :class:`TaskHandle` only read them.

        Connection failures: an exception raised while sending a call counts as a connection failure
        when :meth:`allows_connection_exception` accepts it, that is when it is an instance of one of
        the ``allowed_connection_exceptions`` types or when ``connection_exception_filter`` returns
        ``True`` for it.  What a call pattern does with a connection failure depends on the pattern:

        * ``SINGLE_CONNECTED_CALL`` and ``DO_UNTIL_SUCCESS`` re-send the call until
          ``completion_timeout`` elapses.
        * ``DO_WHILE_SUCCESS`` and ``DO_UNTIL_CONNECTION_FAILURE`` stop and return the last response.
        * ``TaskHandle.wait`` treats it as a missed poll and polls again until ``completion_timeout``.

        Every other exception propagates to the caller.  ``SINGLE_CALL`` never re-sends.

        The defaults accept only connect-phase failures (:func:`is_connect_phase_failure`), so a
        request that may have been delivered, for example a POST that hit a read timeout, is never
        sent twice.  To allow re-sending after delivery (for idempotent calls), list the exception
        types, such as ``requests.exceptions.ReadTimeout``, in ``allowed_connection_exceptions`` or pass
        a ``connection_exception_filter`` of your own.  To make no exception a connection failure, pass
        ``allowed_connection_exceptions=()`` and ``connection_exception_filter=None``.
    """
    def __init__(self, *, action_pattern: ActionPattern = ActionPattern.SINGLE_CALL,
                completion_timeout: float = DEFAULT_COMPLETION_TIMEOUT,
                completion_interval: float = DEFAULT_COMPLETION_INTERVAL,
                connection_timeout: float = DEFAULT_CONNECTION_TIMEOUT,
                inactivity_timeout: float = DEFAULT_INACTIVITY_TIMEOUT,
                monitor_delay: float = DEFAULT_MONITOR_DELAY,
                logging_pattern: LoggingPattern = DEFAULT_LOGGING_PATTERN,
                retry_logging_interval: int = DEFAULT_RETRY_LOGGING_INTERVAL,
                allowed_error_codes: Tuple[int, ...] = DEFAULT_ALLOWED_ERROR_CODES,
                allowed_connection_exceptions: Tuple[Type[BaseException], ...] = DEFAULT_ALLOWED_CONNECTION_EXCEPTIONS,
                must_connect: bool = DEFAULT_MUST_CONNECT,
                logger: Optional[logging.Logger]=None,
                session: Optional[Session] = None,
                connection_exception_filter: Optional[Callable[[BaseException], bool]] = DEFAULT_CONNECTION_EXCEPTION_FILTER,
                reauthenticate: bool = DEFAULT_REAUTHENTICATE):
        """
            Initialize a set of REST call aspects.

            :param action_pattern: Default action pattern for calls.
            :param completion_timeout: Time in seconds to wait for completion.
            :param completion_interval: Polling interval when waiting.
            :param connection_timeout: Timeout for establishing connections.
            :param inactivity_timeout: Timeout for inactivity in seconds.
            :param monitor_delay: Delay before monitoring begins.
            :param logging_pattern: Pattern used for call logging.
            :param retry_logging_interval: Interval for retry log messages.
            :param allowed_error_codes: HTTP status codes considered success.
            :param allowed_connection_exceptions: Exception types that count as connection failures
                                                  (see the class description), in addition to those
                                                  accepted by ``connection_exception_filter``.
            :param must_connect: Whether a connection must be established; when ``True`` the
                                 ``DO_UNTIL_SUCCESS`` and ``DO_WHILE_SUCCESS`` patterns raise the first
                                 connection failure instead of handling it.
            :param logger: Logger to use for messages.
            :param session: Requests session to reuse.
            :param connection_exception_filter: Predicate that classifies an exception not listed in
                                                ``allowed_connection_exceptions`` as a connection
                                                failure.  The default, :func:`is_connect_phase_failure`,
                                                accepts only failures before the request was delivered.
                                                ``None`` accepts nothing beyond the listed types.
            :param reauthenticate: Whether a call that fails authentication (an answer whose status is
                                   in the client's ``AUTHENTICATION_FAILURE_STATUSES``, 401 by default,
                                   or an authentication error while sending) discards the client's
                                   session, authenticates again and re-sends the call once.  ``False``
                                   lets the authentication failure propagate at once.
        """
        object.__setattr__(self, "__frozen__", False)
        
        super().__init__(completion_interval=completion_interval, completion_timeout=completion_timeout,
                         connection_timeout=connection_timeout)

        self.action_pattern=action_pattern
        self.inactivity_timeout=inactivity_timeout
        self.monitor_delay=monitor_delay
        self.logging_pattern=logging_pattern
        self.retry_logging_interval=retry_logging_interval
        self.allowed_error_codes=tuple(allowed_error_codes)
        self.allowed_connection_exceptions=tuple(allowed_connection_exceptions)
        self.must_connect=must_connect
        self.logger=logger
        self.session = session
        self.connection_exception_filter = connection_exception_filter
        self.reauthenticate = reauthenticate

        self.freeze()
        return

    def allows_connection_exception(self, exc: BaseException) -> bool:
        """
            Decides whether an exception raised while sending a call is a connection failure the
            caller allowed, so a call pattern may handle it as described on the class.

            :param exc: The exception raised by the attempt.

            :returns: ``True`` when ``exc`` is an instance of one of the ``allowed_connection_exceptions``
                      types or ``connection_exception_filter`` accepts it.
        """
        rtnval = False

        if isinstance(exc, tuple(self.allowed_connection_exceptions)):
            rtnval = True
        elif self.connection_exception_filter is not None:
            rtnval = bool(self.connection_exception_filter(exc))

        return rtnval



DEFAULT_REST_ASPECTS = AspectsRest()
