import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path("scripts/generate_from_collection.py")


def _load_generator():
    spec = importlib.util.spec_from_file_location("gen", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_parse_variable_decls_simple():
    gen = _load_generator()
    sig = "($after: String, $first: Int, $incidentFilter: IncidentFilter)"
    decls = gen.parse_variable_decls(sig)
    assert decls == [
        ("after", "String", False),
        ("first", "Int", False),
        ("incidentFilter", "IncidentFilter", False),
    ]


def test_parse_variable_decls_required_and_list():
    gen = _load_generator()
    decls = gen.parse_variable_decls("($input: IncidentAcknowledgementInput!, $ids: [ID!]!)")
    assert decls == [
        ("input", "IncidentAcknowledgementInput!", True),
        ("ids", "[ID!]!", True),
    ]


def test_python_annotation_mapping():
    gen = _load_generator()
    assert gen.py_annotation("String") == "str | None"
    assert gen.py_annotation("Int") == "int | None"
    assert gen.py_annotation("Boolean") == "bool | None"
    assert gen.py_annotation("ID!") == "str"
    assert gen.py_annotation("IncidentFilter") == "Any | None"
    assert gen.py_annotation("[ID!]!") == "list"


def test_tool_name_snake_case():
    gen = _load_generator()
    assert gen.tool_name("acknowledgeIncident") == "acknowledge_incident"
    assert gen.tool_name("incidents") == "incidents"
    assert gen.tool_name("runPlaybook") == "run_playbook"
    assert gen.tool_name("upsertCustomerPlaybook") == "upsert_customer_playbook"


def test_generate_writes_modules(tmp_path):
    gen = _load_generator()
    out_dir = tmp_path / "_generated"
    docs = tmp_path / "ENDPOINTS.md"
    gen.generate(
        collection_path=Path("tests/fixtures/mini_collection.json"),
        out_dir=out_dir,
        endpoints_doc=docs,
    )
    incidents = (out_dir / "incidents.py").read_text()
    assert "def register(mcp" in incidents
    assert 'name="incidents"' in incidents
    assert 'name="acknowledge_incident"' in incidents
    assert "if not read_only:" in incidents
    init = (out_dir / "__init__.py").read_text()
    assert "GENERATED_MODULES" in init
    assert "incidents" in init
    assert docs.read_text().count("acknowledge_incident") >= 1


def test_generated_module_imports_and_registers(tmp_path):
    gen = _load_generator()
    out_dir = tmp_path / "_generated"
    gen.generate(
        collection_path=Path("tests/fixtures/mini_collection.json"),
        out_dir=out_dir,
        endpoints_doc=tmp_path / "ENDPOINTS.md",
    )
    for py in out_dir.glob("*.py"):
        compile(py.read_text(), str(py), "exec")


def test_module_name_robustness():
    gen = _load_generator()
    assert gen.module_name("API Keys") == "api_keys"
    assert gen.module_name("DRP Alerts") == "drp_alerts"
    assert gen.module_name("Discover-Tasks") == "discover_tasks"
    name = gen.module_name("123 Weird")
    assert name.isidentifier() and not name[0].isdigit()


def test_duplicate_operation_raises(tmp_path):
    gen = _load_generator()
    collection = {
        "info": {"name": "Dup"},
        "item": [
            {
                "name": "Things",
                "item": [
                    {
                        "name": "Queries",
                        "item": [
                            {
                                "name": "thing",
                                "request": {
                                    "method": "POST",
                                    "body": {
                                        "mode": "graphql",
                                        "graphql": {"query": "query thing { a }", "variables": ""},
                                    },
                                },
                            },
                            {
                                "name": "thing2",
                                "request": {
                                    "method": "POST",
                                    "body": {
                                        "mode": "graphql",
                                        "graphql": {"query": "query thing { b }", "variables": ""},
                                    },
                                },
                            },
                        ],
                    },
                ],
            },
        ],
    }
    col = tmp_path / "dup.json"
    col.write_text(json.dumps(collection), encoding="utf-8")
    with pytest.raises(ValueError):
        gen.generate(collection_path=col, out_dir=tmp_path / "_g", endpoints_doc=tmp_path / "E.md")


def test_strip_field_selection_removes_block():
    gen = _load_generator()
    q = "query x { a node { discoverExposure { id name } keep } }"
    out = gen._strip_field_selection(q, "discoverExposure")
    assert "discoverExposure" not in out
    assert "keep" in out and "node" in out


def test_strip_field_selection_removes_scalar():
    gen = _load_generator()
    q = "query x { a supportedTechnologies type b }"
    out = gen._strip_field_selection(q, "supportedTechnologies")
    assert "supportedTechnologies" not in out
    assert " a " in out and " b " in out


def test_strip_field_selection_whole_identifier_only():
    gen = _load_generator()
    q = "query x { discoverExposureSummary { id } other }"
    out = gen._strip_field_selection(q, "discoverExposure")
    # must NOT remove the longer identifier that merely starts with the name
    assert "discoverExposureSummary" in out


def test_prune_unused_variables_removes_orphans():
    gen = _load_generator()
    q = "query x ($a: String, $b: Int) { thing(first: $a) { id } }"  # $b unused
    out = gen._prune_unused_variables(q)
    assert "$b" not in out
    assert "$a: String" in out


def test_prune_unused_variables_drops_empty_signature():
    gen = _load_generator()
    q = "query x ($a: String) { thing { id } }"  # $a unused -> signature emptied
    out = gen._prune_unused_variables(q)
    assert "$a" not in out
    assert gen.parse_variable_decls(gen.parse_operation(out)[2]) == []


def test_prune_keeps_all_when_all_used():
    gen = _load_generator()
    q = "query x ($a: String) { thing(first: $a) { id } }"
    assert gen._prune_unused_variables(q) == q


def test_set_mutation_selection_replaces_block():
    gen = _load_generator()
    q = "mutation retainIncident ($id: ID!) { retainIncident(id: $id) { incident { allArtifacts { field } id } success } }"
    out = gen._set_mutation_selection(q, "retainIncident", "{ incident { id retained } success }")
    assert "allArtifacts" not in out
    assert "{ incident { id retained } success }" in out
    # operation name occurrence (first) must be untouched as a name
    assert out.startswith("mutation retainIncident (")
    # the root FIELD invocation (with its args) must survive — only its selection set
    # is replaced, so $id stays referenced and the doc remains valid GraphQL
    assert "retainIncident(id: $id) { incident { id retained } success }" in out
    assert "$id" in out


def test_emitted_code_safe_with_special_chars(tmp_path):
    """Folder names / examples with quotes, backslashes, newlines must not break emitted code."""
    gen = _load_generator()
    collection = {
        "info": {"name": "Weird"},
        "item": [
            {
                "name": 'Weird "Folder"\\Name',
                "item": [
                    {
                        "name": "Queries",
                        "item": [
                            {
                                "name": "doThing",
                                "request": {
                                    "method": "POST",
                                    "body": {
                                        "mode": "graphql",
                                        "graphql": {
                                            "query": "query doThing($q: String) { a }",
                                            "variables": '{"q": "line1\\nline2"}',
                                        },
                                    },
                                },
                            },
                        ],
                    },
                ],
            },
        ],
    }
    col = tmp_path / "weird.json"
    col.write_text(json.dumps(collection), encoding="utf-8")
    out_dir = tmp_path / "_g"
    gen.generate(collection_path=col, out_dir=out_dir, endpoints_doc=tmp_path / "E.md")
    for py in out_dir.glob("*.py"):
        compile(py.read_text(), str(py), "exec")  # must not raise SyntaxError


def test_drop_nested_roles_order_removes_order_and_its_variable():
    # Issue #32: User.roles(order:) is typed RoleFilter in the live schema, not RoleOrder.
    # Nested roles selections can't take one order type for every parent: drop the argument.
    gen = _load_generator()
    q = (
        "query apiKeys ($first: Int, $filter2: RoleFilter, $order2: RoleOrder) {\n"
        "    apiKeys { user { roles (filter: $filter2, first: $first, order: $order2) { totalCount } } }\n}"
    )
    out = gen._prune_unused_variables(gen.drop_nested_roles_order(q))
    assert "order" not in out
    assert "roles (filter: $filter2, first: $first) { totalCount }" in out
    assert "$filter2: RoleFilter" in out


def test_drop_nested_roles_order_keeps_root_roles_query():
    gen = _load_generator()
    q = "query roles ($order: RoleOrder) {\n    roles (order: $order) { totalCount }\n}"
    assert gen.drop_nested_roles_order(q) == q


def test_drop_nested_roles_order_handles_order_first_and_alone():
    gen = _load_generator()
    q = "query x ($o: RoleOrder, $f: Int) { a { roles (order: $o, first: $f) { totalCount } b { roles (order: $o) { totalCount } } } }"
    out = gen.drop_nested_roles_order(q)
    assert "roles (first: $f)" in out
    assert "b { roles { totalCount } }" in out
    assert "order:" not in out


def test_delete_api_keys_must_name_a_user():
    fix = _load_generator().apply_type_corrections
    fixed = "mutation deleteApiKeys ($user: ID!) { deleteApiKeys (user: $user) { success } }"
    assert fix(fixed.replace("ID!", "ID")) == fixed
    assert fix(fixed) == fixed
    by_id = "mutation deleteApiKeyById ($id: ID!, $user: ID) { a }"
    assert fix(by_id) == by_id


def test_add_node_selections_fills_only_bare_connections():
    gen = _load_generator()
    q = (
        "query incident($first: Int) { incident { comments (first: $first) { edges {\n cursor\n } }"
        " activity { edges { cursor } } } }"
    )
    out = gen.add_node_selections(q, "incident")
    assert "cursor node { createdAt text type }\n }" in out
    assert "activity { edges { cursor } }" in out
    assert gen.add_node_selections(out, "incident") == out
    assert gen.add_node_selections(q, "task") == q


def test_generated_hints_follow_the_operation_kind(tmp_path):
    items = [
        {"name": "r", "request": {"body": {"mode": "graphql", "graphql": {"query": q}}}}
        for q in ("query readIt { a }", "mutation writeIt { a }")
    ]
    collection = tmp_path / "c.json"
    collection.write_text(json.dumps({"item": [{"name": "X", "item": items}]}), encoding="utf-8")
    _load_generator().generate(collection, tmp_path / "out", tmp_path / "E.md")
    lines = (tmp_path / "out" / "x.py").read_text(encoding="utf-8").splitlines()
    (read,) = [line for line in lines if '@mcp.tool(name="read_it"' in line]
    (write,) = [line for line in lines if '@mcp.tool(name="write_it"' in line]
    assert '"readOnlyHint": True' in read
    assert '"readOnlyHint": False, "destructiveHint": True' in write


def test_example_shows_only_accepted_variables_required_first():
    gen = _load_generator()
    example = json.dumps({"after": "x", "filter": "f" * 400, "id": "1", "first": 10})
    decls = [("first", "Int", False), ("filter", "Filter", False), ("id", "ID!", True)]
    assert gen._example_snippet(example, decls).startswith('{"id":"1","filter":"fff')
    assert gen._example_snippet(example, [("id", "ID!", True)]) == '{"id":"1"}'
    assert gen._example_snippet(example, []) == ""
    assert gen._example_snippet("null", decls) == gen._example_snippet("5", decls) == ""
