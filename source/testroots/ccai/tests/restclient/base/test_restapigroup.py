import gc

from ccai import testbase

from ccai.errors.exceptions import SemanticError

from ccai.restclient.base.pagedlist import PagedList
from ccai.restclient.base.restapigroup import RestApiGroup
from ccai.restclient.base.restclientbase import RestClientBase

from ccai.testshared.restclient.fakesession import FakeSession, build_response


class _ClientStub:
    pass


class _WithFromDict:
    def __init__(self):
        raise RuntimeError("init should not be called")

    @classmethod
    def from_dict(cls, data):
        return {"parsed": data}


class _WithoutFromDict:
    def __init__(self, **kwargs):
        self.data = kwargs
        return


class _FromDictRaises:
    @classmethod
    def from_dict(cls, data):
        raise ValueError("bad data")


def test_restapigroup_client_returns_client():
    client = _ClientStub()
    group = RestApiGroup(client)
    testbase.assert_equal(group.client is client, True)
    return


def test_restapigroup_parse_item_uses_from_dict():
    group = RestApiGroup(_ClientStub())
    result = group._parse_item({"alpha": 1}, _WithFromDict)
    testbase.assert_equal(result, {"parsed": {"alpha": 1}})
    return


def test_restapigroup_parse_item_constructs_type_without_from_dict():
    group = RestApiGroup(_ClientStub())
    result = group._parse_item({"alpha": 1}, _WithoutFromDict)
    testbase.assert_equal(isinstance(result, _WithoutFromDict), True)
    testbase.assert_equal(result.data, {"alpha": 1})
    return


def test_restapigroup_parse_item_returns_raw_dict_on_failure():
    group = RestApiGroup(_ClientStub())
    payload = {"alpha": 1}
    result = group._parse_item(payload, _FromDictRaises)
    testbase.assert_equal(result, payload)
    return


class _CredentialStub:
    def __init__(self, username: str = "user", password: str = "pass"):
        self.username = username
        self.password = password
        return


class _Repo:
    def __init__(self, **kwargs):
        self.name = kwargs["name"]
        return


def _make_client(session: FakeSession) -> RestClientBase:
    client = RestClientBase(host="api.example.test", credential=_CredentialStub(), scheme="https")
    client._session = session
    return client


# -------------------------------------------------------------------------
# MYT-786: a group outliving its client gives a descriptive error
# -------------------------------------------------------------------------

def test_myt786_group_outliving_client_raises_semantic_error():
    client = _ClientStub()
    group = RestApiGroup(client)
    del client
    gc.collect()

    with testbase.raises(SemanticError, match="garbage collected"):
        group.client
    return


# -------------------------------------------------------------------------
# format_leaf (MYT-438 / MYT-230 / MYT-237)
# -------------------------------------------------------------------------

def test_format_leaf_keeps_each_value_inside_its_segment():
    group = RestApiGroup(_ClientStub())

    found = group.format_leaf("/repos/{owner}/{repo}/labels/{name}",
                              path_params={"owner": "octo", "repo": "hello", "name": "bug?#1 ../x"})

    testbase.assert_equal(found, "/repos/octo/hello/labels/bug%3F%231%20..%2Fx")
    return


def test_format_leaf_rejects_values_that_are_not_a_segment():
    group = RestApiGroup(_ClientStub())

    for bad_value in ("", ".", ".."):
        with testbase.raises(ValueError):
            group.format_leaf("/repos/{owner}/{repo}/labels/{name}",
                              path_params={"owner": "octo", "repo": "hello", "name": bad_value})
    return


def test_format_leaf_encodes_multi_segment_values_per_segment():
    group = RestApiGroup(_ClientStub())

    found = group.format_leaf("/repos/{owner}/{repo}/contents/{path}",
                              path_params={"owner": "octo", "repo": "hello", "path": "docs/C#/intro 1.md", "unused": 1},
                              multi_segment=["path"])
    testbase.assert_equal(found, "/repos/octo/hello/contents/docs/C%23/intro%201.md")

    with testbase.raises(ValueError):
        group.format_leaf("/runs/{run_id}/artifacts/{artifact_path}",
                          path_params={"run_id": "run-1", "artifact_path": "../../../secrets/prod"},
                          multi_segment=["artifact_path"])
    return


def test_format_leaf_renders_non_string_values_like_str_format():
    group = RestApiGroup(_ClientStub())

    found = group.format_leaf("/releases/{release_id}", path_params={"release_id": 42})

    testbase.assert_equal(found, "/releases/42")
    return


# -------------------------------------------------------------------------
# Raw (non-JSON) response bodies (MYT-095)
# -------------------------------------------------------------------------

def test_raw_response_detection_and_reading():
    group = RestApiGroup(_ClientStub())

    json_resp = build_response(200, {"a": 1})
    vendor_json_resp = build_response(200, b"{}", headers={"Content-Type": "application/vnd.github+json"})
    untyped_resp = build_response(200, b"{}")
    text_resp = build_response(200, "Keep it logically awesome.", headers={"Content-Type": "text/plain; charset=utf-8"})
    diff_resp = build_response(200, "diff --git", headers={"Content-Type": "application/vnd.github.diff; charset=utf-8"})
    zip_resp = build_response(200, b"PK\x03\x04", headers={"Content-Type": "application/zip"})

    testbase.assert_equal(group._is_raw_response(json_resp), False)
    testbase.assert_equal(group._is_raw_response(vendor_json_resp), False)
    testbase.assert_equal(group._is_raw_response(untyped_resp), False)
    testbase.assert_equal(group._is_raw_response(text_resp), True)
    testbase.assert_equal(group._read_raw_body(text_resp), "Keep it logically awesome.")
    testbase.assert_equal(group._read_raw_body(diff_resp), "diff --git")
    testbase.assert_equal(group._read_raw_body(zip_resp), b"PK\x03\x04")
    return


# -------------------------------------------------------------------------
# fetch_page_by_url (MYT-870)
# -------------------------------------------------------------------------

def test_fetch_page_by_url_returns_the_next_page():
    next_url = "https://api.example.test/repositories/1/git/matching-refs/tags/v?page=2"
    link = '<https://api.example.test/repositories/1/git/matching-refs/tags/v?page=3>; rel="next"'
    session = FakeSession([(200, [{"name": "v2"}], {"Link": link})])
    client = _make_client(session)
    group = RestApiGroup(client)

    page = group.fetch_page_by_url(next_url, item_type=_Repo)

    testbase.assert_equal(isinstance(page, PagedList), True)
    testbase.assert_equal([item.name for item in page], ["v2"])
    testbase.assert_equal(page.next_page, 3)
    testbase.assert_equal(session.last_call.url, next_url)
    return


def test_fetch_page_by_url_refuses_another_origin():
    session = FakeSession([])
    client = _make_client(session)
    group = RestApiGroup(client)

    for foreign_url in ("https://evil.example.test/items?page=2", "https://api.example.test.evil.example/items"):
        with testbase.raises(ValueError):
            group.fetch_page_by_url(foreign_url)

    testbase.assert_equal(len(session.calls), 0)
    return
