
"""
    .. module:: restclientutils
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: restclientutils module.
    
    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""


__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []

import dataclasses
import urllib.parse

def normalize_query_arg_value(val) -> str:
    """
        Converts values to a normalized string that can be used to fill a query
        string.

        :param val: Value to normalize for use in a query string.

        :returns: Normalized string representation of ``val``.
    """

    norm_val = None

    if isinstance(val, bool):
        # bool is a subclass of int; normalize to its textual form ("True"/"False").
        norm_val = str(val)
    elif isinstance(val, (int, float)):
        # Numbers carry no URL-special characters; render as a plain string instead
        # of passing a non-str/non-bytes value to urllib.parse.quote (TypeError).
        norm_val = str(val)
    else:
        norm_val = urllib.parse.quote(val)

    return norm_val


def convert_to_foundation_datatype(val) -> dict:
    """
        Helper function for converting a value to a dictionary.

        :param val: Value to convert.

        :returns: A dictionary or dictionary-compatible representation of ``val``.
    """

    dval = None

    if dataclasses.is_dataclass(val) and not isinstance(val, type):
        dval = dataclasses.asdict(val)
    elif hasattr(val, "as_dict"):
        dval = val.as_dict()
    elif val is None or isinstance(val, (str, bool, int, float)):
        dval = val
    elif isinstance(val, dict):
        dval = { key: convert_to_foundation_datatype(item) for key, item in val.items() }
    elif isinstance(val, list) or isinstance(val, tuple):
        dval = [ convert_to_foundation_datatype(item) for item in val ]
    else:
        errmsg = f"Unable to convert value of type='{type(val)}' to a dictionary."
        raise ValueError(errmsg)
    
    return dval
