import logging

import requests

from urllib3.exceptions import MaxRetryError, NameResolutionError, NewConnectionError

from ccai import testbase

from ccai.restclient.base.aspectsrest import (
    ActionPattern,
    AspectsRest,
    DEFAULT_ALLOWED_CONNECTION_EXCEPTIONS,
    DEFAULT_ALLOWED_ERROR_CODES,
    DEFAULT_COMPLETION_INTERVAL,
    DEFAULT_COMPLETION_TIMEOUT,
    DEFAULT_CONNECTION_TIMEOUT,
    DEFAULT_INACTIVITY_TIMEOUT,
    DEFAULT_LOGGING_PATTERN,
    DEFAULT_MONITOR_DELAY,
    DEFAULT_MUST_CONNECT,
    DEFAULT_RETRY_LOGGING_INTERVAL,
    is_connect_phase_failure,
)


def test_aspectsrest_defaults_match_constants():
    aspects = AspectsRest()

    testbase.assert_equal(aspects.action_pattern, ActionPattern.SINGLE_CALL)
    testbase.assert_equal(aspects.completion_timeout, DEFAULT_COMPLETION_TIMEOUT)
    testbase.assert_equal(aspects.completion_interval, DEFAULT_COMPLETION_INTERVAL)
    testbase.assert_equal(aspects.connection_timeout, DEFAULT_CONNECTION_TIMEOUT)
    testbase.assert_equal(aspects.inactivity_timeout, DEFAULT_INACTIVITY_TIMEOUT)
    testbase.assert_equal(aspects.monitor_delay, DEFAULT_MONITOR_DELAY)
    testbase.assert_equal(aspects.logging_pattern, DEFAULT_LOGGING_PATTERN)
    testbase.assert_equal(aspects.retry_logging_interval, DEFAULT_RETRY_LOGGING_INTERVAL)
    testbase.assert_equal(aspects.allowed_error_codes, DEFAULT_ALLOWED_ERROR_CODES)
    testbase.assert_equal(aspects.allowed_connection_exceptions, DEFAULT_ALLOWED_CONNECTION_EXCEPTIONS)
    testbase.assert_equal(aspects.must_connect, DEFAULT_MUST_CONNECT)
    testbase.assert_equal(aspects.logger, None)
    testbase.assert_equal(aspects.session, None)
    return


def test_aspectsrest_converts_allowed_values_to_tuples():
    logger = logging.getLogger("test")
    aspects = AspectsRest(
        allowed_error_codes=[401, 403],
        allowed_connection_exceptions=[TimeoutError],
        logger=logger,
    )

    testbase.assert_equal(aspects.allowed_error_codes, (401, 403))
    testbase.assert_equal(aspects.allowed_connection_exceptions, (TimeoutError,))
    testbase.assert_equal(aspects.logger, logger)
    return


def test_aspectsrest_disallows_attribute_changes():
    aspects = AspectsRest()

    error = None
    try:
        aspects.connection_timeout = 5
    except AttributeError as err:
        error = err

    testbase.assert_equal(error is not None, True)
    return


# -------------------------------------------------------------------------
# D31: the aspects decide which send failures are connection failures
# -------------------------------------------------------------------------

def _wrapped(reason: Exception) -> requests.exceptions.ConnectionError:
    rtnval = requests.exceptions.ConnectionError(MaxRetryError(None, "/items", reason))
    return rtnval


def test_is_connect_phase_failure_accepts_only_failures_before_delivery():
    testbase.assert_equal(is_connect_phase_failure(requests.exceptions.ConnectTimeout("connect timed out")), True)
    testbase.assert_equal(is_connect_phase_failure(_wrapped(NewConnectionError(None, "refused"))), True)
    testbase.assert_equal(is_connect_phase_failure(_wrapped(NameResolutionError("h", None, "no such host"))), True)

    testbase.assert_equal(is_connect_phase_failure(requests.exceptions.ReadTimeout("read timed out")), False)
    testbase.assert_equal(is_connect_phase_failure(
        requests.exceptions.ConnectionError(ConnectionResetError(104, "reset"))), False)
    testbase.assert_equal(is_connect_phase_failure(RuntimeError("boom")), False)
    return


def test_default_aspects_allow_only_connect_phase_failures():
    aspects = AspectsRest()

    testbase.assert_equal(aspects.connection_exception_filter is is_connect_phase_failure, True)
    testbase.assert_equal(aspects.reauthenticate, True)
    testbase.assert_equal(aspects.allows_connection_exception(requests.exceptions.ConnectTimeout("c")), True)
    testbase.assert_equal(aspects.allows_connection_exception(requests.exceptions.ReadTimeout("r")), False)
    testbase.assert_equal(aspects.allows_connection_exception(RuntimeError("boom")), False)
    return


def test_aspects_allow_listed_types_and_a_caller_filter():
    listed = AspectsRest(allowed_connection_exceptions=(RuntimeError,))
    testbase.assert_equal(listed.allows_connection_exception(RuntimeError("boom")), True)
    testbase.assert_equal(listed.allows_connection_exception(requests.exceptions.ConnectTimeout("c")), True)

    nothing = AspectsRest(connection_exception_filter=None)
    testbase.assert_equal(nothing.allows_connection_exception(requests.exceptions.ConnectTimeout("c")), False)

    custom = AspectsRest(connection_exception_filter=lambda exc: isinstance(exc, KeyError))
    testbase.assert_equal(custom.allows_connection_exception(KeyError("k")), True)
    testbase.assert_equal(custom.allows_connection_exception(requests.exceptions.ConnectTimeout("c")), False)
    return
