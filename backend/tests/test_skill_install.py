import importlib.util
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('skill_install', ROOT / 'Skill' / 'install.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class SkillInstallTests(unittest.TestCase):
    def test_install_copies_skill_to_custom_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            installed = installer.install(Path(directory))
            content = (installed / 'SKILL.md').read_text(encoding='utf-8')
            self.assertTrue(content.startswith('---\nname: zhuzhuxia-api\n'))
            self.assertIn('ZZX_API_TOKEN', content)
            self.assertIn('/api/openapi.json', content)

    def test_existing_install_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            installed = installer.install(Path(directory))
            marker = installed / 'local.txt'
            marker.write_text('user edit', encoding='utf-8')
            with self.assertRaises(FileExistsError):
                installer.install(Path(directory))
            self.assertEqual(marker.read_text(encoding='utf-8'), 'user edit')
