import json
import os
from pathlib import Path
import tempfile
import unittest

from godot_mcp.config import GodotSettings
from godot_mcp.skills_service import GodotSkillsService

PROJECT = "godot-project"
ASSET = "godot-asset-integration"
GAME = "godot-gameplay-implementation"
RUNTIME = "godot-runtime-evidence"
VERIFY = "verification"
EXPECTED = {PROJECT, ASSET, GAME, RUNTIME, VERIFY}


class SkillsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Tools C"
        self.service = GodotSkillsService(GodotSettings(Path(tmp.name) / "game", tools_c_root=self.root))
        self.write("docs/foundation.md", "shared contract")
        self.write("tools/mcp_runtime.py", """
def route_task(task, *, root):
    assert root.name == 'Tools C'
    return ['blender-export-validation', 'godot-runtime-evidence', 'godot-runtime-evidence']
""")
        self.catalog(EXPECTED | {"blender-export-validation", "godot-next"})

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def catalog(self, names):
        entries = []
        for name in sorted(names):
            path = f"skills/{name}/SKILL.md"
            entries.append({"id": name, "path": path})
            self.write(path, "# " + name)
        self.write("manifest.json", json.dumps({"skills": entries}))

    def test_catalog_and_read_scope(self):
        result = self.service.list_skills()
        self.assertTrue(result["verified"])
        self.assertEqual({row["name"] for row in result["skills"]}, EXPECTED | {"godot-next"})
        for name in EXPECTED:
            self.assertIn("# " + name, self.service.read_skill(name)["content"])
        for bad in ("blender-export-validation", "../verification", "godot-unknown"):
            with self.assertRaises(ValueError):
                self.service.read_skill(bad)

    def test_central_decision_and_shared_documents(self):
        self.write(f"skills/{RUNTIME}/references/procedures.md", "scenario details")
        result = self.service.context_for_task("Add a jump in Godot")
        self.assertEqual(result["skills"], [RUNTIME, PROJECT, VERIFY])
        self.assertEqual(result["content"].count("shared contract"), 1)
        self.assertEqual(result["content"].count("# verification"), 1)
        self.assertIn("scenario details", result["content"])
        self.assertNotIn("blender-export", result["content"])

    def test_missing_and_broken_router(self):
        self.write("tools/mcp_runtime.py", "raise RuntimeError('broken')")
        with self.assertRaises(RuntimeError):
            self.service.context_for_task("Test a jump in Godot")
        (self.root / "tools/mcp_runtime.py").unlink()
        self.assertFalse(self.service.list_skills()["router_available"])
        self.assertEqual(self.service.context_for_task(GAME)["skills"], [GAME, PROJECT, VERIFY])
        self.assertIn(ASSET, self.service.context_for_task("import mesh")["skills"])
        (self.root / "skills" / GAME / "SKILL.md").unlink()
        self.assertFalse(self.service.list_skills()["verified"])
        with self.assertRaises(FileNotFoundError):
            self.service.read_skill(GAME)

    def test_old_install(self):
        (self.root / "manifest.json").unlink()
        (self.root / "tools/mcp_runtime.py").unlink()
        for name in (GAME, RUNTIME):
            (self.root / "skills" / name / "SKILL.md").unlink()
        self.assertTrue(self.service.list_skills()["verified"])
        self.assertEqual(self.service.context_for_task("import mesh")["skills"], [ASSET, PROJECT, VERIFY])

    def test_bad_path_in_manifest(self):
        self.write("manifest.json", json.dumps({"skills": [{"id": "godot-test", "path": "../oops"}]}))
        with self.assertRaises(ValueError):
            self.service.list_skills()


@unittest.skipUnless(os.environ.get("TEST_TOOLS_C_ROOT"), "Set TEST_TOOLS_C_ROOT to a trusted Tools_C 4.4.5 checkout")
class CanonicalRoutingTest(unittest.TestCase):
    def test_bilingual_matrix(self):
        root = Path(os.environ["TEST_TOOLS_C_ROOT"]).resolve()
        service = GodotSkillsService(GodotSettings(Path.cwd(), tools_c_root=root))
        for task, owners in [
            ("Добавь действие прыжка в Godot и проверь сценарием.", {GAME, RUNTIME}),
            ("Implement jump in Godot and run a headless scenario.", {GAME, RUNTIME}),
            ("Wire a pickup signal in Godot.", {GAME}),
            ("Добавь прыжок", {GAME}),
            ("Capture frames of the door in Godot.", {RUNTIME}),
            ("Проверь Godot сценарием без окна.", {RUNTIME}),
            ("Import a GLB in Godot.", {ASSET}),
            ("Импортируй GLB в Godot и проверь скелет.", {ASSET}),
            ("Review the imported asset in Godot.", set()),
            (RUNTIME, {RUNTIME}),
        ]:
            with self.subTest(task=task):
                result = service.context_for_task(task)
                self.assertEqual(set(result["skills"]), owners | {PROJECT, VERIFY})
                self.assertEqual(result["router"], "Tools_C")
                for name in owners:
                    self.assertIn(f"SOURCE: skills/{name}/SKILL.md", result["content"])
