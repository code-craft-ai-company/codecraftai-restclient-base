"""
    .. module:: test_restclientgenerator
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Generator-level tests for :class:`RestClientGenerator`: a small
        OpenAPI fixture is generated into a temporary package, the generated
        client is imported and driven through the shared :class:`FakeSession`,
        and what it puts on the wire and returns is asserted.  The fixture
        carries one operation per generator-rooted defect fixed for the
        generated GitHub and Pychestrate clients (MYT-438, 777, 230, 237, 783,
        099, 095, 096, 439, 440, 441, 871, 442, 450, 451, 605, 884, 870, 787).

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""


__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import Any, Dict, Optional

import gc
import importlib
import inspect
import json
import os
import sys
import tempfile

from ccai import testbase

from ccai.errors.exceptions import SemanticError

from ccai.restclient.base.pagedlist import PagedList
from ccai.restclient.base.restclientgenerator import RestClientGenerator

from ccai.testshared.restclient.fakesession import FakeSession


HOST = "api.example.test"

FIXTURE_PACKAGE = "ccai_restclient_generator_fixture"


class _CredentialStub:
    def __init__(self, username: str = "user", password: str = "pass"):
        self.username = username
        self.password = password
        return


class _FixtureGenerator(RestClientGenerator):
    """
        Generator writing the fixture client into an importable temporary package.
    """

    SCHEMA_MODULE_ROOT = FIXTURE_PACKAGE + ".schemas"
    GROUP_MODULE_ROOT = FIXTURE_PACKAGE + ".groups"
    CLIENT_MODULE_ROOT = FIXTURE_PACKAGE

    MULTI_SEGMENT_PARAMETER_NAMES = ("ref",)


def _path_param(name: str, schema_type: str = "string", **extra) -> Dict[str, Any]:
    rtnval = {"name": name, "in": "path", "required": True, "schema": {"type": schema_type}}
    rtnval.update(extra)
    return rtnval


def _json_response(schema: Dict[str, Any], description: str = "Response") -> Dict[str, Any]:
    rtnval = {"description": description, "content": {"application/json": {"schema": schema}}}
    return rtnval


def _ref(name: str) -> Dict[str, Any]:
    rtnval = {"$ref": "#/components/schemas/" + name}
    return rtnval


FIXTURE_SPEC: Dict[str, Any] = {
    "openapi": "3.0.3",
    "info": {"title": "Fixture Service API", "version": "1"},
    "servers": [{"url": "https://{host}/api/v1", "variables": {"host": {"default": "fixture.example.test"}}}],
    "tags": [{"name": "repos", "description": "Repositories"}, {"name": "runs", "description": "Runs"}],
    "paths": {
        "/repos/{owner}/{repo}/labels/{name}": {
            "get": {
                "operationId": "repos/get-label", "tags": ["repos"],
                "parameters": [_path_param("owner"), _path_param("repo"), _path_param("name")],
                "responses": {"200": _json_response({"type": "object"})},
            },
        },
        "/repos/{owner}/{repo}/contents/{path}": {
            "get": {
                "operationId": "repos/get-content", "tags": ["repos"],
                "parameters": [_path_param("owner"), _path_param("repo"), _path_param("path", **{"x-multi-segment": True})],
                "responses": {"200": _json_response({"type": "object"})},
            },
        },
        "/repos/{owner}/{repo}/git/matching-refs/{ref}": {
            "get": {
                "operationId": "repos/list-matching-refs", "tags": ["repos"],
                "parameters": [_path_param("owner"), _path_param("repo"), _path_param("ref")],
                "responses": {
                    "200": {
                        "description": "Response",
                        "content": {"application/json": {"schema": {"type": "array", "items": _ref("git-ref")}}},
                        "headers": {"Link": {"$ref": "#/components/headers/link"}},
                    },
                },
            },
        },
        "/things/{id}": {
            "get": {
                "operationId": "repos/get-thing", "tags": ["repos"],
                "parameters": [
                    _path_param("id"),
                    {"name": "If-Match", "in": "header", "required": False, "schema": {"type": "string"}},
                ],
                "responses": {"200": _json_response({"type": "object"})},
            },
        },
        "/user/repos": {
            "get": {
                "operationId": "repos/list-for-authenticated-user", "tags": ["repos"],
                "parameters": [
                    {"name": "visibility", "in": "query", "schema": {"type": "string", "default": "all"}},
                    {"name": "type", "in": "query", "schema": {"type": "string", "default": "all"}},
                    {"name": "all", "in": "query", "schema": {"type": "boolean", "default": False}},
                    {"name": "per_page", "in": "query", "schema": {"type": "integer", "default": 30}},
                    {"name": "page", "in": "query", "schema": {"type": "integer", "default": 1}},
                ],
                "responses": {"200": _json_response({"type": "array", "items": _ref("git-ref")})},
            },
        },
        "/repos/{owner}/{repo}/issues": {
            "post": {
                "operationId": "repos/create-issue", "tags": ["repos"],
                "parameters": [_path_param("owner"), _path_param("repo")],
                "requestBody": {"required": True, "content": {"application/json": {"schema": _ref("selected-actions")}}},
                "responses": {"201": _json_response(_ref("issue"))},
            },
        },
        "/repos/{owner}/{repo}/languages": {
            "get": {
                "operationId": "repos/list-languages", "tags": ["repos"],
                "parameters": [_path_param("owner"), _path_param("repo")],
                "responses": {"200": _json_response(_ref("language"))},
            },
        },
        "/repos/{owner}/{repo}/rulesets/{ruleset_id}/version": {
            "get": {
                "operationId": "repos/get-ruleset-version", "tags": ["repos"],
                "parameters": [_path_param("owner"), _path_param("repo"), _path_param("ruleset_id", "integer")],
                "responses": {"200": _json_response(_ref("ruleset-version"))},
            },
        },
        "/repos/{owner}/{repo}/stats/contributors": {
            "get": {
                "operationId": "repos/list-contributors-stats", "tags": ["repos"],
                "parameters": [_path_param("owner"), _path_param("repo")],
                "responses": {
                    "200": _json_response({"type": "array", "items": _ref("contributor-activity")}),
                    "202": {"$ref": "#/components/responses/accepted"},
                    "204": {"description": "A header with no content is returned."},
                },
            },
        },
        "/orgs/{org}/attestations/{attestation_id}": {
            "delete": {
                "operationId": "repos/delete-attestation", "tags": ["repos"],
                "parameters": [_path_param("org"), _path_param("attestation_id", "integer")],
                "responses": {"200": {"description": "Response"}, "204": {"description": "Response"}},
            },
        },
        "/zen": {
            "get": {
                "operationId": "repos/get-zen", "tags": ["repos"],
                "responses": {"200": {"description": "Response", "content": {"text/plain": {"schema": {"type": "string"}}}}},
            },
        },
        "/repos/{owner}/{repo}/zipball/{ref}": {
            "get": {
                "operationId": "repos/download-zipball-archive", "tags": ["repos"],
                "parameters": [_path_param("owner"), _path_param("repo"), _path_param("ref")],
                "responses": {"302": {"description": "Response", "headers": {"Location": {"schema": {"type": "string"}}}}},
            },
        },
        "/repos/{owner}/{repo}/releases/{release_id}/assets": {
            "post": {
                "operationId": "repos/upload-release-asset", "tags": ["repos"],
                "servers": [{"url": "https://uploads.example.test"}],
                "parameters": [
                    _path_param("owner"), _path_param("repo"), _path_param("release_id", "integer"),
                    {"name": "name", "in": "query", "required": True, "schema": {"type": "string"}},
                    {"name": "label", "in": "query", "schema": {"type": "string"}},
                ],
                "requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}},
                "responses": {"201": _json_response(_ref("git-ref"))},
            },
        },
        "/runs/{run_id}/events": {
            "get": {
                "operationId": "runs/subscribe-events", "tags": ["runs"],
                "parameters": [_path_param("run_id")],
                "responses": {"200": {"description": "Stream", "content": {"text/event-stream": {"schema": {"type": "string"}}}}},
            },
        },
        "/repos/{owner}/{repo}/branches/{branch}": {
            "get": {
                "operationId": "repos/get-branch", "tags": ["repos"],
                "parameters": [_path_param("owner"), _path_param("repo"), _path_param("branch")],
                "responses": {"200": _json_response(_ref("branch-with-protection"))},
            },
        },
        "/runs": {
            "post": {
                "operationId": "runs/create", "tags": ["runs"],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}},
                "responses": {"200": _json_response(_ref("job")), "202": _json_response(_ref("job-queued"))},
            },
        },
    },
    "components": {
        "schemas": {
            "issue": {"type": "object", "properties": {"number": {"type": "integer"}, "title": {"type": "string"}}, "required": ["number"]},
            "selected-actions": {"type": "object", "properties": {"github_owned_allowed": {"type": "boolean"}}},
            "language": {"type": "object", "additionalProperties": {"type": "integer"}},
            "contributor-activity": {"type": "object", "properties": {"total": {"type": "integer"}}},
            "git-ref": {"type": "object", "properties": {"ref": {"type": "string"}}},
            "job": {"type": "object", "properties": {"id": {"type": "integer"}}},
            "job-queued": {"type": "object", "properties": {"queue_position": {"type": "integer"}}},
            "branch-with-protection": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "_links": {"type": "object", "additionalProperties": {"type": "string"}},
                    "usageItems": {"type": "array", "items": {"type": "string"}},
                    "from": {"type": "string"},
                    "@odata.type": {"type": "string"},
                    "2fa": {"type": "boolean"},
                    "it's": {"type": "string"},
                },
                "required": ["name", "_links"],
            },
            "ruleset-version": {"allOf": [_ref("job"), {"type": "object", "properties": {"state": {"type": "object"}}}]},
        },
        "responses": {
            "accepted": _json_response({"type": "object"}, "Accepted"),
        },
        "headers": {
            "link": {"schema": {"type": "string"}},
        },
    },
}


_GENERATED: Dict[str, Any] = {}


def _generated_client_class():
    """
        Generates the fixture client once into a temporary package, imports it
        and returns the generated client class.
    """
    if "client_class" not in _GENERATED:
        tmpdir = tempfile.TemporaryDirectory()
        spec_file = os.path.join(tmpdir.name, "spec.json")
        with open(spec_file, "w", encoding="utf-8") as sf:
            json.dump(FIXTURE_SPEC, sf)

        clients_root = os.path.join(tmpdir.name, FIXTURE_PACKAGE)
        generator = _FixtureGenerator(spec_file, clients_root, client_class_name="FixtureRestClient")
        generator.generate()

        sys.path.insert(0, tmpdir.name)
        client_module = importlib.import_module(FIXTURE_PACKAGE + ".fixturerestclient")

        _GENERATED["tmpdir"] = tmpdir
        _GENERATED["clients_root"] = clients_root
        _GENERATED["client_class"] = client_module.FixtureRestClient

    rtnval = _GENERATED["client_class"]
    return rtnval


def _make_client(responses, **kwargs):
    client_class = _generated_client_class()
    session = FakeSession(responses)
    client = client_class(HOST, _CredentialStub(), **kwargs)
    client._session = session
    return client, session


def _generated_source(relative_path: str) -> str:
    _generated_client_class()
    with open(os.path.join(_GENERATED["clients_root"], relative_path), "r", encoding="utf-8") as gf:
        rtnval = gf.read()
    return rtnval


# -------------------------------------------------------------------------
# Generated client class (MYT-783, MYT-099)
# -------------------------------------------------------------------------

def test_client_constructor_forwards_headers_and_verify_certificate():
    client, session = _make_client([(200, {}, {})], headers={"X-Api-Version": "2"}, verify_certificate=False)

    testbase.assert_equal(client._verify_certificate, False)
    testbase.assert_equal(client.headers, {"X-Api-Version": "2"})

    client.repos.get_label("octo", "hello", "bug")
    testbase.assert_equal(session.last_call.headers, {"X-Api-Version": "2"})
    testbase.assert_equal(session.last_call.verify, False)
    return


def test_client_carries_the_server_base_path_and_its_own_title():
    client, session = _make_client([(200, {}, {})])

    client.repos.get_label("octo", "hello", "bug")

    testbase.assert_equal(type(client).BASE_PATH, "/api/v1")
    testbase.assert_equal(session.last_call.url, "https://api.example.test/api/v1/repos/octo/hello/labels/bug")
    docstring = type(client).__doc__
    testbase.assert_equal("Fixture Service API" in docstring, True)
    testbase.assert_equal("GitHub" in docstring, False)
    return


# -------------------------------------------------------------------------
# Path parameters (MYT-438, MYT-230, MYT-237)
# -------------------------------------------------------------------------

def test_myt438_generated_path_parameter_is_percent_encoded():
    client, session = _make_client([(200, {}, {})])

    client.repos.get_label("octo", "hello", "bug?#1 ../x")

    call = session.last_call
    testbase.assert_equal(call.query, {})
    testbase.assert_equal(call.path, "/api/v1/repos/octo/hello/labels/bug%3F%231%20..%2Fx")
    return


def test_myt438_dot_segment_path_value_is_rejected_before_sending():
    client, session = _make_client([])

    with testbase.raises(ValueError):
        client.repos.get_label("octo", "hello", "..")

    testbase.assert_equal(len(session.calls), 0)
    return


def test_multi_segment_parameter_keeps_its_separators_but_not_its_specials():
    client, session = _make_client([(200, {}, {}), (200, [], {})])

    # x-multi-segment extension on the parameter
    client.repos.get_content("octo", "hello", "docs/C#/intro.md")
    testbase.assert_equal(session.last_call.path, "/api/v1/repos/octo/hello/contents/docs/C%23/intro.md")

    # MULTI_SEGMENT_PARAMETER_NAMES on the generator
    client.repos.list_matching_refs("octo", "hello", "tags/v")
    testbase.assert_equal(session.last_call.path, "/api/v1/repos/octo/hello/git/matching-refs/tags/v")

    with testbase.raises(ValueError):
        client.repos.get_content("octo", "hello", "../../../../orgs/acme/members/victim")
    return


# -------------------------------------------------------------------------
# Header parameters (MYT-777)
# -------------------------------------------------------------------------

def test_myt777_generated_header_parameter_does_not_leak_into_client_headers():
    client, session = _make_client([(200, {}, {}), (200, {}, {})])

    client.repos.get_thing("1", if_match="etag-abc")
    testbase.assert_equal(session.last_call.headers.get("If-Match"), "etag-abc")

    client.repos.get_thing("2")
    testbase.assert_equal("If-Match" in client.headers, False)
    testbase.assert_equal("If-Match" in session.last_call.headers, False)
    return


def test_explicit_headers_replace_the_client_defaults():
    client, session = _make_client([(200, {}, {})], headers={"Accept": "application/json", "X-Default": "1"})

    client.repos.get_thing("1", headers={"Accept": "application/vnd.custom+json"}, if_match="e")

    testbase.assert_equal(session.last_call.headers, {"Accept": "application/vnd.custom+json", "If-Match": "e"})
    testbase.assert_equal(client.headers, {"Accept": "application/json", "X-Default": "1"})
    return


# -------------------------------------------------------------------------
# Query parameters (MYT-605, MYT-884)
# -------------------------------------------------------------------------

def test_myt605_spec_defaults_are_not_sent_but_paging_defaults_are():
    client, session = _make_client([(200, [], {})])

    client.repos.list_for_authenticated_user()

    testbase.assert_equal(session.last_call.query, {"per_page": "30", "page": "1"})

    parameters = inspect.signature(client.repos.list_for_authenticated_user).parameters
    testbase.assert_equal(parameters["visibility"].default, None)
    testbase.assert_equal(parameters["type"].default, None)
    testbase.assert_equal(parameters["per_page"].default, 30)
    docstring = client.repos.list_for_authenticated_user.__doc__
    testbase.assert_equal(':param visibility: Not sent when None; the service then applies its default "all".' in docstring, True)
    return


def test_myt884_bool_query_values_are_lowercase():
    client, session = _make_client([(200, [], {}), (200, [], {})])

    client.repos.list_for_authenticated_user(all=True)
    testbase.assert_equal(session.last_call.query.get("all"), "true")

    client.repos.list_for_authenticated_user(all=False)
    testbase.assert_equal(session.last_call.query.get("all"), "false")
    return


# -------------------------------------------------------------------------
# Request bodies (MYT-439, MYT-442, MYT-450)
# -------------------------------------------------------------------------

def test_myt439_schemaobject_body_is_serialised_and_annotated_as_either_form():
    client, session = _make_client([(201, {"number": 7, "title": "x"}, {})])
    schemas = importlib.import_module(FIXTURE_PACKAGE + ".schemas.repos")

    client.repos.create_issue("octo", "hello", schemas.SelectedActions(github_owned_allowed=True))

    testbase.assert_equal(session.last_call.body, {"github_owned_allowed": True})
    source = _generated_source(os.path.join("groups", "repos.py"))
    testbase.assert_equal("body: Union[SelectedActions, Dict[str, Any]]" in source, True)
    return


def test_myt442_raw_request_body_is_sent_as_data_to_the_operation_server():
    client, session = _make_client([(201, {"ref": "a.zip"}, {})])

    parameters = inspect.signature(client.repos.upload_release_asset).parameters
    testbase.assert_equal(parameters["data"].kind, inspect.Parameter.KEYWORD_ONLY)
    testbase.assert_equal(parameters["data"].default, inspect.Parameter.empty)

    client.repos.upload_release_asset("octo", "hello", 1, "a.zip", data=b"\x00\x01asset")

    call = session.last_call
    testbase.assert_equal(call.url, "https://uploads.example.test/repos/octo/hello/releases/1/assets?name=a.zip")
    testbase.assert_equal(call.body, b"\x00\x01asset")
    testbase.assert_equal(call.headers["Content-Type"], "application/octet-stream")
    return


# -------------------------------------------------------------------------
# Response parsing (MYT-095, MYT-096, MYT-440, MYT-441, MYT-871, MYT-451, MYT-870)
# -------------------------------------------------------------------------

def test_myt440_created_resource_is_returned_as_its_model():
    client, session = _make_client([(201, {"number": 7, "title": "x"}, {})])

    created = client.repos.create_issue("octo", "hello", {"github_owned_allowed": True})

    testbase.assert_equal(type(created).__name__, "Issue")
    testbase.assert_equal(created.number, 7)
    return


def test_myt440_parser_follows_the_received_status():
    client, session = _make_client([(200, {"id": 3}, {}), (202, {"queue_position": 4}, {})])

    started = client.runs.create({})
    queued = client.runs.create({})

    testbase.assert_equal(type(started).__name__, "Job")
    testbase.assert_equal(type(queued).__name__, "JobQueued")
    testbase.assert_equal(queued.queue_position, 4)
    return


def test_myt096_non_class_reference_returns_the_decoded_json():
    client, session = _make_client([(200, {"Python": 1234}, {}), (200, {"id": 1, "state": {}}, {})])

    languages = client.repos.list_languages("octo", "hello")
    version = client.repos.get_ruleset_version("octo", "hello", 3)

    testbase.assert_equal(languages, {"Python": 1234})
    testbase.assert_equal(version, {"id": 1, "state": {}})
    source = _generated_source(os.path.join("groups", "repos.py"))
    testbase.assert_equal(".from_dict(raw_data)" in source.split("def get_ruleset_version")[1].split("def ")[0], False)
    testbase.assert_equal("-> Dict[str, Any]:" in source.split("def get_ruleset_version")[1].split("\n")[0], True)
    return


def test_myt441_list_no_content_is_empty_and_accepted_is_distinct():
    client, session = _make_client([(204, None, {}), (202, {}, {}), (200, [{"total": 2}], {})])

    no_content = client.repos.list_contributors_stats("octo", "hello")
    accepted = client.repos.list_contributors_stats("octo", "hello")
    computed = client.repos.list_contributors_stats("octo", "hello")

    testbase.assert_equal(no_content, [])
    testbase.assert_equal(accepted, None)
    testbase.assert_equal([item.total for item in computed], [2])
    return


def test_myt871_empty_success_body_returns_none():
    client, session = _make_client([(200, None, {}), (204, None, {})])

    testbase.assert_equal(client.repos.delete_attestation("octo", 1), None)
    testbase.assert_equal(client.repos.delete_attestation("octo", 1), None)
    return


def test_myt095_text_response_is_returned_as_text():
    client, session = _make_client([(200, "Keep it logically awesome.", {"Content-Type": "text/plain"})])

    found = client.repos.get_zen()

    testbase.assert_equal(found, "Keep it logically awesome.")
    return


def test_myt095_redirect_download_returns_the_body_or_the_location():
    zip_bytes = b"PK\x03\x04\x14\x00\x00\x00binary"
    location = "https://codeload.example.test/octo/hello/legacy.zip/main"
    client, session = _make_client([(200, zip_bytes, {"Content-Type": "application/zip"}),
                                    (302, None, {"Location": location})])

    downloaded = client.repos.download_zipball_archive("octo", "hello", "main")
    testbase.assert_equal(downloaded, zip_bytes)
    testbase.assert_equal(session.last_call.extra, {})

    found_location = client.repos.download_zipball_archive("octo", "hello", "main", allow_redirects=False)
    testbase.assert_equal(found_location, location)
    testbase.assert_equal(session.last_call.extra, {"allow_redirects": False})
    return


def test_myt095_custom_media_type_answer_is_not_decoded_as_json():
    client, session = _make_client([(200, "diff --git a/x b/x", {"Content-Type": "application/vnd.github.diff; charset=utf-8"})])

    found = client.repos.get_label("octo", "hello", "bug", headers={"Accept": "application/vnd.github.diff"})

    testbase.assert_equal(found, "diff --git a/x b/x")
    return


def test_myt451_event_stream_is_requested_as_a_stream_and_not_parsed():
    sse = b"event: run.state\ndata: {\"state\": \"running\"}\n\n"
    client, session = _make_client([(200, sse, {"Content-Type": "text/event-stream"})])

    found = client.runs.subscribe_events("run-1")

    call = session.last_call
    testbase.assert_equal(call.headers["Accept"], "text/event-stream")
    testbase.assert_equal(call.extra, {"stream": True})
    testbase.assert_equal(found.content, sse)
    return


def test_myt870_link_header_operation_returns_a_paged_list():
    link = '<https://api.example.test/api/v1/repositories/1/git/matching-refs/tags/v?page=2>; rel="next"'
    client, session = _make_client([(200, [{"ref": "refs/tags/v1"}], {"Link": link}),
                                    (200, [{"ref": "refs/tags/v2"}], {})])

    first = client.repos.list_matching_refs("octo", "hello", "tags/v")
    testbase.assert_equal(isinstance(first, PagedList), True)
    testbase.assert_equal(first.has_next, True)

    second = client.repos.fetch_page_by_url(first.links["next"].url, item_type=type(first[0]))
    testbase.assert_equal([item.ref for item in second], ["refs/tags/v2"])
    return


# -------------------------------------------------------------------------
# Wire names (MYT-787)
# -------------------------------------------------------------------------

def test_myt787_renamed_properties_carry_their_json_key_as_wire_name():
    source = _generated_source(os.path.join("schemas", "repos.py"))

    testbase.assert_equal("    name = Field(str, required=True)\n" in source, True)
    testbase.assert_equal("    links = Field(Dict[str, Any], required=True, wire_name='_links')\n" in source, True)
    testbase.assert_equal("    usageitems = Field(List[str], wire_name='usageItems')\n" in source, True)
    testbase.assert_equal("    op_from = Field(str, wire_name='from')\n" in source, True)
    testbase.assert_equal("    odata_type = Field(str, wire_name='@odata.type')\n" in source, True)
    testbase.assert_equal("    op_2fa = Field(bool, wire_name='2fa')\n" in source, True)
    testbase.assert_equal("    it_s = Field(str, wire_name=\"it's\")\n" in source, True)
    # A property whose key is already its Python name gets no wire_name.
    testbase.assert_equal("    ref = Field(str)\n" in source, True)
    return


def test_myt787_renamed_properties_round_trip_through_the_generated_model():
    payload = {
        "name": "main",
        "_links": {"self": "https://api.example.test/branches/main", "html": "https://example.test/main"},
        "usageItems": ["a", "b"],
        "from": "old-name",
        "@odata.type": "#branch",
        "2fa": True,
        "it's": "quoted",
    }
    client, session = _make_client([(200, payload, {})])

    branch = client.repos.get_branch("octo", "hello", "main")

    testbase.assert_equal(type(branch).__name__, "BranchWithProtection")
    testbase.assert_equal(branch.links, payload["_links"])
    testbase.assert_equal(branch.usageitems, ["a", "b"])
    testbase.assert_equal(branch.op_from, "old-name")
    testbase.assert_equal(branch.odata_type, "#branch")
    testbase.assert_equal(branch.op_2fa, True)
    testbase.assert_equal(branch.it_s, "quoted")
    testbase.assert_equal(branch.to_dict(), payload)
    return


# -------------------------------------------------------------------------
# Group lifetime (MYT-786) and generator layout
# -------------------------------------------------------------------------

def test_myt786_group_outliving_its_client_gives_a_descriptive_error():
    client, session = _make_client([(200, {}, {})])
    group = client.repos
    del client
    gc.collect()

    with testbase.raises(SemanticError):
        group.get_label("octo", "hello", "bug")
    return


def test_schemas_dirname_selects_the_schema_directory():
    class _ModelsGenerator(_FixtureGenerator):
        SCHEMAS_DIRNAME = "models"

    with tempfile.TemporaryDirectory() as tmpdir:
        spec_file = os.path.join(tmpdir, "spec.json")
        with open(spec_file, "w", encoding="utf-8") as sf:
            json.dump(FIXTURE_SPEC, sf)
        out_dir = os.path.join(tmpdir, "out")
        _ModelsGenerator(spec_file, out_dir, client_class_name="FixtureRestClient").generate()

        testbase.assert_equal(os.path.isfile(os.path.join(out_dir, "models", "repos.py")), True)
        testbase.assert_equal(os.path.exists(os.path.join(out_dir, "schemas")), False)
    return
