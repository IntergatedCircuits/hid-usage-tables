import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

from hid.codegen.cpp import output_lock  # noqa: E402


class OutputLockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / 'output'

    def generate(self, tag='v1', output=None):
        return subprocess.run(
            [sys.executable, str(SRC / 'hid' / 'codegen' / 'cpp.py'),
             str(output or self.output), tag],
            capture_output=True, text=True, check=False)

    def test_competing_generator_and_matching_tag(self):
        result = self.generate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.output / '.hid-codegen.lock').exists())
        summary = (self.output / 'all.hpp').read_bytes()

        with output_lock(str(self.output)):
            waiting = subprocess.Popen(
                [sys.executable, str(SRC / 'hid' / 'codegen' / 'cpp.py'),
                 str(self.output), 'v1'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertIsNone(waiting.poll())
            other = self.generate(output=Path(self.temp.name) / 'other')
            self.assertEqual(other.returncode, 0, other.stderr)

        waiting_stdout, waiting_stderr = waiting.communicate(timeout=5)
        self.assertEqual(waiting.returncode, 0, waiting_stderr)
        self.assertIn('up to date', waiting_stdout)
        self.assertEqual((self.output / 'all.hpp').read_bytes(), summary)

        previous_lock = self.output / '.hid-codegen.lock'
        previous_lock.write_bytes(b'')
        result = self.generate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('up to date', result.stdout)
        self.assertFalse(previous_lock.exists())
        result = self.generate('v2')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.output / '.hid-codegen.lock').exists())
        self.assertTrue((self.output / 'all.hpp').read_text().startswith('// v2\n'))

    def test_lock_released_when_process_exits(self):
        env = os.environ.copy()
        env['PYTHONPATH'] = str(SRC)
        process = subprocess.Popen(
            [sys.executable, '-c',
             'import sys; from hid.codegen.cpp import output_lock\n'
             'with output_lock(sys.argv[1]):\n'
             ' print("locked", flush=True)\n'
             ' sys.stdin.read()\n', str(self.output)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        waiting = None
        try:
            self.assertEqual(process.stdout.readline().strip(), 'locked')
            waiting = subprocess.Popen(
                [sys.executable, str(SRC / 'hid' / 'codegen' / 'cpp.py'),
                 str(self.output), 'v1'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertIsNone(waiting.poll())
        finally:
            process.kill()
            process.communicate()

        waiting_stdout, waiting_stderr = waiting.communicate(timeout=5)
        self.assertEqual(waiting.returncode, 0, waiting_stderr)
        self.assertTrue((self.output / 'all.hpp').exists())

    def test_foreign_file_preserves_existing_headers(self):
        self.output.mkdir()
        header = self.output / 'previous.hpp'
        header.write_text('existing')
        (self.output / 'foreign.txt').write_text('foreign')

        result = self.generate()
        self.assertEqual(result.returncode, 1)
        self.assertIn('foreign.txt', result.stderr)
        self.assertEqual(header.read_text(), 'existing')
        self.assertFalse((self.output / '.hid-codegen.lock').exists())

    @unittest.skipIf(os.name == 'nt', 'creating directory symlinks may require Windows privileges')
    def test_symlink_alias_uses_same_lock(self):
        self.output.mkdir()
        alias = Path(self.temp.name) / 'alias'
        alias.symlink_to(self.output, target_is_directory=True)

        with output_lock(str(self.output)):
            waiting = subprocess.Popen(
                [sys.executable, str(SRC / 'hid' / 'codegen' / 'cpp.py'),
                 str(alias), 'v1'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertIsNone(waiting.poll())

        waiting_stdout, waiting_stderr = waiting.communicate(timeout=5)
        self.assertEqual(waiting.returncode, 0, waiting_stderr)

        result = self.generate(output=alias)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.output / '.hid-codegen.lock').exists())


if __name__ == '__main__':
    unittest.main()