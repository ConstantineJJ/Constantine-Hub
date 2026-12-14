import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from godot_mcp.config import GodotSettings
from godot_mcp.skills_service import GodotSkillsService, ToolsCError

PROJECT = "godot-project"
ASSET = "godot-asset-integration"
GAME = "godot-gameplay-implementation"
RUNTIME = "godot-runtime-evidence"
VERIFY = "verification"
EXPECTED = {PROJECT, ASSET, GAME, RUNTIME, VERIFY}

# A small stand-in for Tools_C mcp_runtime.context(): same return shape, shared
# documents emitted once, budget accounting and receipt continuation. It also
# asserts that it runs in an isolated interpreter without site packages.
STUB_RUNTIME = r'''
import hashlib, sys
ROUTES = {"jump": ["godot-gameplay-implementation", "godot-runtime-evidence"],
          "export": ["blender-export-validation", "godot-asset-integration"],
          "huge": ["godot-project"]}

def route_task(task, *, root):
    for key, owners in ROUTES.items():
        if key in task.lower():
            return owners
    return [task.strip()] if task.strip().startswith(("godot-", "verification")) else []

def context(root, task, max_chars=60000, known_documents=None, requested_documents=()):
    assert sys.flags.isolated == 1 and sys.flags.no_site == 1, "router must run isolated"
    if known_documents and not all(len(v) == 64 for v in known_documents.values()):
        raise ValueError("known_documents must map canonical paths to SHA-256 receipts")
    owners = route_task(task, root=root)
    if not owners:
        return dict(ok=False, task=task, skills=[], documents=[], missing_documents=[],
                    conditional_documents=[], receipts={}, skill_usage=[],
                    routing=dict(owners=[], procedures=[], limits="none"),
                    candidates=[{"name": "godot-project", "reason": "stub"}], clarify="Which stage?",
                    error="No supported task intent; no procedure loaded")
    if "huge" in task.lower():
        # A misbehaving router that ignores its budget.
        return dict(ok=True, task=task, skills=[dict(name="godot-project", ok=True, content="x" * 1_100_000,
                    missing_documents=[], document_paths=[])], documents=[], missing_documents=[],
                    conditional_documents=[], receipts={}, routing=dict(owners=["godot-project"]), error=None)
    known = known_documents or {}
    documents, rows, remaining = {}, [], max_chars
    for name in owners:
        paths = ["docs/foundation.md", "skills/%s/SKILL.md" % name]
        if name == owners[0]:
            paths += list(requested_documents)
        parts, absent = [], []
        for path in paths:
            body = (root / path).read_text(encoding="utf-8")
            digest = hashlib.sha256(body.encode()).hexdigest()
            row = documents.setdefault(path, dict(path=path, sha256=digest, characters=len(body),
                                                  status="retained" if known.get(path) == digest else "pending"))
            if row["status"] in ("retained", "delivered"):
                continue
            block = "SOURCE: " + path + "\n\n" + body
            if len(block) <= remaining:
                parts.append(block); remaining -= len(block); row["status"] = "delivered"
            else:
                absent.append(path)
        rows.append(dict(name=name, ok=not absent, content="\n\n".join(parts), missing_documents=absent,
                         document_paths=paths))
    missing = [p for p, r in documents.items() if r["status"] == "pending"]
    for row in rows:
        row["missing_documents"] = [p for p in row["document_paths"] if documents[p]["status"] == "pending"]
        row["ok"] = not row["missing_documents"]
    return dict(ok=not missing, task=task, skills=rows, documents=list(documents.values()),
                missing_documents=missing, conditional_documents=[],
                receipts={p: r["sha256"] for p, r in documents.items() if r["status"] != "pending"},
                routing=dict(owners=owners, active_owners=owners, deferred_owners=[]),
                error=None if not missing else "budget")
'''


class SkillsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Tools C"
        self.service = GodotSkillsService(GodotSettings(Path(tmp.name) / "game", tools_c_root=self.root))
        self.write("docs/foundation.md", "shared contract")
        self.write("tools/mcp_runtime.py", STUB_RUNTIME)
        self.catalog(EXPECTED | {"blender-export-validation", "godot-next"})

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def catalog(self, names, version="4.4.5"):
        entries = []
        for name in sorted(names):
            path = f"skills/{name}/SKILL.md"
            entries.append({"id": name, "path": path})
            self.write(path, "# " + name)
        self.write("manifest.json", json.dumps({"version": version, "skills": entries}))

    # --- C2.1 completeness from the manifest -------------------------------------------------

    def test_catalog_comes_from_manifest_and_includes_future_owners(self):
        result = self.service.list_skills()
        self.assertTrue(result["verified"], result["problems"])
        self.assertEqual(result["catalog_source"], "manifest")
        self.assertEqual({row["name"] for row in result["skills"]}, EXPECTED | {"godot-next"})

    def test_truncated_current_manifest_is_not_verified(self):
        self.catalog({PROJECT, ASSET, VERIFY})
        result = self.service.list_skills()
        self.assertFalse(result["verified"])
        self.assertTrue(any(GAME in p and RUNTIME in p for p in result["problems"]), result["problems"])

    def test_older_manifest_needs_only_its_own_owners(self):
        self.catalog({PROJECT, ASSET, VERIFY}, version="4.4.0")
        self.assertTrue(self.service.list_skills()["verified"])

    def test_missing_skill_file_is_reported(self):
        (self.root / "skills" / GAME / "SKILL.md").unlink()
        result = self.service.list_skills()
        self.assertFalse(result["verified"])
        self.assertIn(GAME, " ".join(result["problems"]))
        with self.assertRaises(FileNotFoundError):
            self.service.read_skill(GAME)

    # --- C2.2 legacy is explicit; a broken current install is an error ------------------------

    def test_legacy_install_is_explicit_and_unverified(self):
        (self.root / "manifest.json").unlink()
        (self.root / "tools/mcp_runtime.py").unlink()
        result = self.service.list_skills()
        self.assertEqual(result["catalog_source"], "legacy")
        self.assertFalse(result["verified"])
        context = self.service.context_for_task("import mesh")
        self.assertEqual((context["router"], context["status"]), ("legacy", "LEGACY"))
        self.assertIn(ASSET, context["skills"])

    def test_corrupt_manifest_is_a_diagnosable_error(self):
        self.write("manifest.json", "{not json")
        with self.assertRaises(ToolsCError):
            self.service.list_skills()
        with self.assertRaises(ToolsCError):
            self.service.context_for_task("jump in Godot")

    def test_missing_router_of_a_manifest_install_never_falls_back_to_legacy(self):
        (self.root / "tools/mcp_runtime.py").unlink()
        listed = self.service.list_skills()
        self.assertFalse(listed["verified"])
        self.assertFalse(listed["router_available"])
        with self.assertRaises(ToolsCError):
            self.service.context_for_task("jump in Godot")
        with self.assertRaises(ToolsCError):
            self.service.read_skill(GAME)

    def test_broken_router_is_an_error(self):
        self.write("tools/mcp_runtime.py", "raise RuntimeError('broken')")
        with self.assertRaises(ToolsCError):
            self.service.context_for_task("Test a jump in Godot")

    def test_bad_path_in_manifest(self):
        self.write("manifest.json", json.dumps({"version": "4.4.5",
                                                "skills": [{"id": "godot-test", "path": "../oops"}]}))
        with self.assertRaises(ToolsCError):
            self.service.list_skills()

    # --- C2.3 central context, no unconditional owners -----------------------------------------

    def test_central_context_without_unconditional_owners(self):
        result = self.service.context_for_task("Add a jump in Godot")
        self.assertEqual(result["status"], "COMPLETE")
        self.assertTrue(result["ok"])
        self.assertEqual(result["skills"], [GAME, RUNTIME])
        self.assertNotIn(PROJECT, result["skills"])
        self.assertEqual(result["content"].count("shared contract"), 1)
        for name in (GAME, RUNTIME):
            self.assertIn(f"SOURCE: skills/{name}/SKILL.md", result["content"])
        self.assertEqual(result["router"], "Tools_C")

    def test_engine_scope_prefix_keeps_negations_and_ids(self):
        result = self.service.context_for_task("Добавь прыжок. Не экспортируй GLB.")
        self.assertEqual(result["routed_task"], "Godot Добавь прыжок. Не экспортируй GLB.")
        self.assertEqual(self.service.context_for_task(RUNTIME)["routed_task"], RUNTIME)
        self.assertEqual(self.service.context_for_task("jump in godot")["routed_task"], "jump in godot")

    def test_mixed_route_reports_handoff_without_claiming_it(self):
        result = self.service.context_for_task("export the car in Godot")
        self.assertEqual(result["handoff_owners"], ["blender-export-validation"])
        self.assertEqual(result["godot_scope"], [ASSET])
        self.assertIn("handoff_note", result)
        self.assertIn("SOURCE: skills/blender-export-validation/SKILL.md", result["content"])

    def test_no_route_keeps_ok_false_and_labels_reference(self):
        result = self.service.context_for_task("something unrelated")
        self.assertEqual(result["status"], "NO_ROUTE")
        self.assertFalse(result["ok"])
        self.assertEqual(result["skills"], [])
        self.assertEqual(result["fallback_reference"], [PROJECT])
        self.assertEqual(result["candidates"][0]["name"], PROJECT)
        self.assertEqual(result["clarify"], "Which stage?")

    def test_small_budget_then_continuation_with_receipts(self):
        first = self.service.context_for_task("jump in Godot", max_chars=60)
        self.assertEqual(first["status"], "INCOMPLETE")
        self.assertFalse(first["ok"])
        self.assertTrue(first["missing_documents"])
        second = self.service.context_for_task("jump in Godot", known_documents=first["receipts"])
        self.assertTrue(second["ok"])
        self.assertNotIn("shared contract", second["content"])
        delivered = {d["path"] for d in first["documents"] + second["documents"] if d["status"] == "delivered"}
        self.assertIn(f"skills/{RUNTIME}/SKILL.md", delivered)

    def test_invalid_receipts_are_a_request_error_not_a_crash(self):
        with self.assertRaises(ValueError):
            self.service.context_for_task("jump in Godot", known_documents={"docs/foundation.md": "short"})

    def test_result_above_one_mebibyte_is_refused(self):
        with self.assertRaises(ToolsCError):
            self.service.context_for_task("huge in Godot", max_chars=200_000)

    def test_read_scope_and_verification_companion(self):
        for name in EXPECTED:
            self.assertIn("# " + name, self.service.read_skill(name)["content"])
        self.assertIn("SOURCE: skills/verification/SKILL.md", self.service.read_skill(PROJECT)["content"])
        for bad in ("blender-export-validation", "../verification", "godot-unknown"):
            with self.assertRaises(ValueError):
                self.service.read_skill(bad)


if os.environ.get("REQUIRE_TOOLS_C") and not os.environ.get("TEST_TOOLS_C_ROOT"):
    raise RuntimeError("REQUIRE_TOOLS_C is set but TEST_TOOLS_C_ROOT is missing; integration tests must not be skipped")


@unittest.skipUnless(os.environ.get("TEST_TOOLS_C_ROOT"), "Set TEST_TOOLS_C_ROOT to a trusted Tools_C checkout")
class CanonicalRoutingTest(unittest.TestCase):
    """Runs the real Tools_C router. Required owners must be present; nothing is stubbed."""

    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["TEST_TOOLS_C_ROOT"]).resolve()
        cls.service = GodotSkillsService(GodotSettings(Path.cwd(), tools_c_root=cls.root))
        cls.version = json.loads((cls.root / "manifest.json").read_text(encoding="utf-8-sig"))["version"]

    def test_catalog_is_complete(self):
        result = self.service.list_skills()
        self.assertTrue(result["verified"], result["problems"])
        self.assertLessEqual(EXPECTED, {row["name"] for row in result["skills"]})

    def test_bilingual_matrix(self):
        for task, required in [
            ("Добавь действие прыжка в Godot и проверь сценарием.", {GAME, RUNTIME}),
            ("Implement jump in Godot and run a headless scenario.", {GAME, RUNTIME}),
            ("Wire a pickup signal in Godot.", {GAME}),
            ("Добавь прыжок", {GAME}),
            ("Capture frames of the door in Godot.", {RUNTIME}),
            ("Проверь Godot сценарием без окна.", {RUNTIME}),
            ("Import a GLB in Godot.", {ASSET}),
            ("Импортируй GLB в Godot и проверь скелет.", {ASSET}),
            (RUNTIME, {RUNTIME}),
        ]:
            with self.subTest(task=task):
                result = self.service.context_for_task(task, max_chars=200_000)
                self.assertTrue(result["ok"], result.get("error"))
                self.assertLessEqual(required, set(result["skills"]))
                for name in required:
                    self.assertIn(f"SOURCE: skills/{name}/SKILL.md", result["content"])

    def test_live_acceptance_prompt_delivers_both_profile_documents(self):
        result = self.service.context_for_task("Добавь действие прыжка в Godot и проверь сценарием")
        for name in (GAME, RUNTIME):
            self.assertIn(f"SOURCE: skills/{name}/SKILL.md", result["content"])

    def test_continuation_against_real_tools_c(self):
        first = self.service.context_for_task("Implement jump in Godot and run a headless scenario.", max_chars=4000)
        self.assertFalse(first["ok"])
        second = self.service.context_for_task("Implement jump in Godot and run a headless scenario.",
                                               known_documents=first["receipts"], max_chars=200_000)
        self.assertTrue(second["ok"], second.get("error"))

    def test_read_new_owners_directly(self):
        for name in (GAME, RUNTIME):
            self.assertIn(f"SOURCE: skills/{name}/SKILL.md", self.service.read_skill(name)["content"])

    def test_negated_export_keeps_gameplay(self):
        version = tuple(int(x) for x in self.version.split("."))
        if version < (4, 5, 0):
            self.skipTest(f"Tools_C {self.version}: negation routing is fixed in 4.5.0 (R2)")
        result = self.service.context_for_task("Добавь прыжок в Godot. Не экспортируй GLB.")
        self.assertIn(GAME, result["skills"])
        self.assertNotIn("blender-export-validation", result["skills"])


if __name__ == "__main__":
    unittest.main()
