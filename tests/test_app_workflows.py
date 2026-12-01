"""Exercise the supplier forms with an in-memory repository, never live data."""

import ast
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = {}
for node in ast.parse((ROOT / "app.py").read_text()).body:
    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
        if node.targets[0].id in {"CONTAINER_COLUMNS", "SUPPLIER_COLUMNS", "REQUEST_COLUMNS", "LOG_COLUMNS"}:
            exec(compile(ast.Module([node], []), "schema", "exec"), SCHEMA)


def as_csv(columns, rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


class MemoryRepo:
    def __init__(self):
        legacy_columns = [column for column in SCHEMA["CONTAINER_COLUMNS"] if column != "contents_json"]
        self.legacy = dict.fromkeys(legacy_columns, "")
        self.legacy.update(container_id="test-legacy", invoice_number="DEMO-OLD", container_number="PENDING",
                           supplier="Demo Supplier", origin_port="xiamen port", destination_port="RTM",
                           departure_week="2026-W48", arrival_week="2027-W01", eta_date="2027-01-05",
                           status="Planned", notes="CLIENT 0010: Example plant, 100 pieces")
        self.files = {
            "data/containers.csv": as_csv(legacy_columns, [self.legacy]),
            "data/suppliers.csv": as_csv(SCHEMA["SUPPLIER_COLUMNS"], [{"supplier_name": "Demo Supplier", "active": "true"}]),
            "data/requests.csv": as_csv(SCHEMA["REQUEST_COLUMNS"], []),
            "data/container_logs.csv": as_csv(SCHEMA["LOG_COLUMNS"], []),
        }
        self.writes = 0
        self.pending = []

    def get_contents(self, path, ref):
        content = self.files[path]
        return SimpleNamespace(encoding="base64", content=base64.b64encode(content.encode()).decode(),
                               sha=hashlib.sha256(content.encode()).hexdigest())

    def update_file(self, path, message, content, sha, branch):
        assert sha == self.get_contents(path, branch).sha
        self.files[path] = content
        self.writes += 1
        return {"content": SimpleNamespace(sha=self.get_contents(path, branch).sha)}

    def get_git_ref(self, name):
        return SimpleNamespace(object=SimpleNamespace(sha="test-head"), edit=self.advance)

    def get_git_commit(self, head):
        return SimpleNamespace(tree="test-tree")

    def create_git_tree(self, elements, base_tree):
        self.pending = elements
        return "test-new-tree"

    def create_git_commit(self, message, tree, parents):
        return SimpleNamespace(sha="test-new-head")

    def advance(self, sha, force=False):
        assert not force
        for element in self.pending:
            self.files[element.path] = element.content
        self.writes += 1

    def rows(self):
        return list(csv.DictReader(io.StringIO(self.files["data/containers.csv"])))


class SupplierWorkflowTests(unittest.TestCase):
    def setUp(self):
        st.cache_resource.clear()
        self.repo = MemoryRepo()
        self.github_patch = patch("github.Github", lambda token: SimpleNamespace(get_repo=lambda name: self.repo))
        self.element_patch = patch("github.InputGitTreeElement", lambda path, mode, kind, content: SimpleNamespace(path=path, content=content))
        self.github_patch.start()
        self.element_patch.start()

    def tearDown(self):
        self.element_patch.stop()
        self.github_patch.stop()
        st.cache_resource.clear()

    def app(self, edit=False):
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20)
        app.secrets = {"GITHUB_TOKEN": "fake-test-only", "GITHUB_REPO": "test/repo"}
        state = dict(logged_in=True, username="demo", role="supplier", supplier_name="Demo Supplier", page="Containers")
        if edit:
            original = dict(self.repo.legacy, contents_json="")
            state.update(containers_checked_ids=("test-legacy",), containers_action=("edit", [original]))
        for key, value in state.items():
            app.session_state[key] = value
        app.run()
        self.assertFalse(app.exception, [e.message for e in app.exception])
        return app

    def add_rows(self, app, key, rows):
        app.session_state[key] = {"edited_rows": {}, "added_rows": rows, "deleted_rows": []}

    def item(self, client="0011", **changes):
        item = dict(client_number=client, article="Example plant", size="30-40 cm", quantity=120,
                    unit="Pots", cases=2, plants_per_pot=5)
        item.update(changes)
        return item

    def test_supplier_adds_multiple_clients_with_fixed_ports(self):
        app = self.app()
        ports = {box.label: list(box.options) for box in app.selectbox if "Port" in box.label}
        self.assertEqual(ports, {"Departure Port": ["Xiamen"], "Arrival Port": ["Rotterdam"]})
        self.assertFalse(app.date_input)
        items = [self.item(), self.item("0012", quantity=250, unit="Pieces", plants_per_pot=None)]
        self.add_rows(app, "new_container_contents_0", items)
        next(widget for widget in app.text_input if widget.label == "Invoice Number").set_value("DEMO-NEW")
        next(widget for widget in app.text_area if widget.label == "Notes").set_value("Handle with care")
        app.button(key="FormSubmitter:add_container_form_0-Add Container").click().run()
        self.assertFalse(app.exception, [e.message for e in app.exception])
        self.assertFalse(app.error, [e.value for e in app.error])
        rows = self.repo.rows()
        self.assertEqual(len(rows), 2)
        added = next(row for row in rows if row["invoice_number"] == "DEMO-NEW")
        self.assertEqual(json.loads(added["contents_json"]), items)
        self.assertEqual((added["origin_port"], added["destination_port"], added["eta_date"]), ("Xiamen", "Rotterdam", ""))
        self.assertEqual(added["notes"], "Handle with care")
        legacy = next(row for row in rows if row["container_id"] == "test-legacy")
        self.assertEqual({key: legacy[key] for key in self.repo.legacy}, self.repo.legacy)
        overview = app.dataframe[0].value
        self.assertNotIn("eta_date", overview.columns)
        self.assertTrue(set(overview["origin_port"]) == {"Xiamen"})
        self.assertTrue(set(overview["destination_port"]) == {"Rotterdam"})
        self.assertTrue(overview["contents"].str.contains("250 pieces").any())
        self.assertEqual(app.session_state["new_container_generation"], 1)
        self.assertTrue(app.dataframe[-1].value.empty)
        self.assertEqual(next(widget for widget in app.text_input if widget.label == "Invoice Number").value, "")

    def test_incomplete_content_row_does_not_create_container(self):
        app = self.app()
        self.add_rows(app, "new_container_contents_0", [self.item(client="")])
        app.button(key="FormSubmitter:add_container_form_0-Add Container").click().run()
        self.assertFalse(app.exception, [e.message for e in app.exception])
        self.assertTrue(any("client number" in e.value for e in app.error))
        self.assertEqual(self.repo.writes, 0)
        self.assertEqual(len(self.repo.rows()), 1)

    def test_existing_container_contents_are_saved_and_searchable(self):
        app = self.app(edit=True)
        self.assertFalse(app.date_input)
        self.add_rows(app, "containers_edit_test-legacy_contents", [self.item()])
        app.button(key="FormSubmitter:containers_edit_test-legacy-Save Changes").click().run()
        self.assertFalse(app.exception, [e.message for e in app.exception])
        self.assertFalse(app.error, [e.value for e in app.error])
        saved = self.repo.rows()[0]
        self.assertEqual(json.loads(saved["contents_json"]), [self.item()])
        self.assertEqual(saved["notes"], self.repo.legacy["notes"])
        self.assertEqual(saved["eta_date"], self.repo.legacy["eta_date"])
        app.text_input(key="containers_search").set_value("0011").run()
        self.assertFalse(app.exception, [e.message for e in app.exception])
        self.assertEqual(len(app.dataframe[0].value), 1)

    def test_concurrent_change_is_not_overwritten(self):
        app = self.app(edit=True)
        live = self.repo.rows()
        live[0]["notes"] = "Changed in another session"
        self.repo.files["data/containers.csv"] = as_csv(list(live[0]), live)
        self.add_rows(app, "containers_edit_test-legacy_contents", [self.item()])
        app.button(key="FormSubmitter:containers_edit_test-legacy-Save Changes").click().run()
        self.assertFalse(app.exception, [e.message for e in app.exception])
        self.assertTrue(any("has changed" in e.value for e in app.error))
        self.assertEqual(self.repo.writes, 0)
        self.assertEqual(self.repo.rows()[0]["notes"], "Changed in another session")

    def test_dashboard_bulk_editor_uses_fixed_ports_and_no_eta(self):
        app = self.app()
        app.button(key="nav_dashboard").click().run()
        self.assertFalse(app.exception, [e.message for e in app.exception])
        self.assertEqual(len(app.dataframe), 2)
        bulk = app.dataframe[1]
        self.assertNotIn("eta_date", bulk.value.columns)
        self.assertEqual(bulk.value.iloc[0]["origin_port"], "Xiamen")
        self.assertEqual(bulk.value.iloc[0]["destination_port"], "Rotterdam")
        config = json.loads(bulk.proto.columns)
        self.assertEqual(config["origin_port"]["type_config"]["options"], ["Xiamen"])
        self.assertEqual(config["destination_port"]["type_config"]["options"], ["Rotterdam"])


if __name__ == "__main__":
    unittest.main()
