"""No vendor process is launched. Exercise private backups, merge, rollback and stdio discovery."""
import importlib.util
import io
import json
import os
import stat
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.home)))
        source = Path(__file__).resolve().parents[1] / "scripts/configure-partner-mcp.py"
        spec = importlib.util.spec_from_file_location("mcp_config", source)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.configs = self.mod.CONFIGS
        self.assertTrue(all(p.is_relative_to(self.home) for p in self.configs.values()))
        for name, p in self.configs.items():
            p.parent.mkdir(parents=True)
            p.write_text('# 保留\nmodel = "sample"\n[mcp_servers.demo]\ncommand = "program"\n' if name == "codex"
                         else '{"mcpServers": {"demo":{"command":"program"}}, "other": [3, 4]}')
        self.before = {k: p.read_bytes() for k, p in self.configs.items()}

    def test_antigravity_prefers_existing_config_and_previews_one_target(self):
        official = self.home / ".gemini/config/mcp_config.json"
        alternate = self.home / ".gemini/antigravity/mcp_config.json"
        self.assertEqual(self.configs["antigravity"], official)
        alternate.parent.mkdir()
        official.rename(alternate)
        alternate.chmod(0o640)
        with redirect_stdout(io.StringIO()) as output:
            self.mod.run(["antigravity"])
        self.assertIn(".gemini/antigravity/mcp_config.json", output.getvalue())
        self.assertFalse(official.exists())
        self.assertFalse(self.mod.BASE.exists())
        self.assertEqual(alternate.read_bytes(), self.before["antigravity"])

        backup = self.mod.run(["antigravity"], True)
        self.assertEqual((backup / alternate.name).read_bytes(), self.before["antigravity"])
        self.assertEqual(stat.S_IMODE(alternate.stat().st_mode), 0o640)
        self.assertEqual(json.loads(alternate.read_bytes())["mcpServers"]["personal_os"],
                         self.mod.entry("antigravity"))
        self.assertIsNone(self.mod.run(["antigravity"], True))
        self.mod.run(["antigravity"], True, True)
        self.assertEqual(json.loads(alternate.read_bytes()), json.loads(self.before["antigravity"]))
        self.assertFalse(official.exists())

        original = alternate.read_bytes()
        official.write_text("{}")
        self.mod.run(["antigravity"], True)
        self.assertIn("personal_os", json.loads(official.read_bytes())["mcpServers"])
        self.assertEqual(alternate.read_bytes(), original)

    def test_antigravity_clean_install_uses_official_config(self):
        path = self.configs["antigravity"]
        path.unlink()
        (self.home / "Applications/Antigravity.app").mkdir(parents=True)
        (self.home / ".gemini/antigravity").mkdir()
        with redirect_stdout(io.StringIO()) as output:
            self.mod.run(["antigravity"])
        self.assertIn(".gemini/config/mcp_config.json", output.getvalue())
        self.assertFalse(path.exists())
        self.mod.run(["antigravity"], True)
        self.assertIn("personal_os", json.loads(path.read_bytes())["mcpServers"])
        self.assertFalse((self.home / ".gemini/antigravity/mcp_config.json").exists())

    def test_antigravity_alternate_config_rolls_back_and_rejects_links(self):
        official = self.configs["antigravity"]
        alternate = self.home / ".gemini/antigravity/mcp_config.json"
        alternate.parent.mkdir()
        official.rename(alternate)
        with patch.object(self.mod, "probe", side_effect=[None, ValueError("failed handshake")]):
            with self.assertRaisesRegex(ValueError, "failed handshake"):
                self.mod.run(["antigravity"], True)
        self.assertEqual(alternate.read_bytes(), self.before["antigravity"])
        self.assertFalse(official.exists())
        self.assertFalse(self.mod.ENDPOINT.exists())
        official.symlink_to(self.home / "missing")
        with self.assertRaises(ValueError):
            self.mod.run(["antigravity"], True)
        self.assertEqual(alternate.read_bytes(), self.before["antigravity"])
        official.unlink()
        alternate.rename(self.home / "original")
        alternate.symlink_to(self.home / "original")
        with self.assertRaises(ValueError):
            self.mod.run(["antigravity"], True)
        self.assertFalse(official.exists())

    def test_preview_apply_idempotence_and_remove_preserve_unmanaged_data(self):
        self.mod.run(list(self.configs))
        self.assertFalse(self.mod.BASE.exists())
        self.assertEqual(self.before, {k: p.read_bytes() for k, p in self.configs.items()})
        original_modes = [stat.S_IMODE(p.stat().st_mode) for p in self.configs.values()]
        backup = self.mod.run(list(self.configs), True)
        self.assertTrue(self.mod.ENDPOINT.exists())
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o700)
        for client, path in self.configs.items():
            archived = backup / path.name
            self.assertEqual(archived.read_bytes(), self.before[client])
            self.assertEqual(stat.S_IMODE(archived.stat().st_mode), 0o600)
            data = self.mod.parse(client, path.read_text())
            key = "mcp_servers" if client == "codex" else "mcpServers"
            self.assertEqual(data[key]["personal_os"], self.mod.entry(client))
            self.assertEqual(data[key]["demo"], {"command": "program"})
        self.assertEqual(original_modes, [stat.S_IMODE(p.stat().st_mode) for p in self.configs.values()])
        self.assertIsNone(self.mod.run(list(self.configs), True))
        codex = self.configs["codex"]
        codex.write_text(codex.read_text() + '\n[after]\nadded="later"\n')
        self.mod.run(list(self.configs), True, True)
        self.assertTrue(codex.read_text().startswith(self.before["codex"].decode()))
        self.assertEqual(tomllib.loads(codex.read_text())["after"]["added"], "later")
        for k in ("cursor", "antigravity"):
            self.assertEqual(json.loads(self.configs[k].read_bytes()), json.loads(self.before[k]))

    def test_malformed_collision_and_symlink_reject_before_changes(self):
        path = self.configs["antigravity"]
        for text in ('{"mcpServers":{"personal_os":{"command":"different"}}}', '{"x":1,"x":2}', '[1]', '{bad'):
            path.write_text(text)
            with self.assertRaises(ValueError):
                self.mod.run(list(self.configs), True)
            self.assertFalse(self.mod.ENDPOINT.exists())
            self.assertEqual(self.before["codex"], self.configs["codex"].read_bytes())
        path.rename(self.home / "link-test")
        path.symlink_to(self.home / "link-test")
        with self.assertRaises(ValueError):
            self.mod.run(list(self.configs), True)
        self.assertEqual((self.home / "link-test").read_text(), "{bad")

    def test_rollback_after_failed_final_check(self):
        with patch.object(self.mod, "probe", side_effect=[None, ValueError("failed handshake")]):
            with self.assertRaises(ValueError):
                self.mod.run(list(self.configs), True)
        self.assertFalse(self.mod.ENDPOINT.exists())
        self.assertEqual(self.before, {k: p.read_bytes() for k, p in self.configs.items()})
