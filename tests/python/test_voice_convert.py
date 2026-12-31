"""voice_convert.py: what it refuses before a model loads, and the record it keeps. No model needed."""
import importlib.util
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("voice_convert", ROOT / "tools/voice_convert.py")
vc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vc)


def tone(path, length):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(8000)
        f.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 6))) for i in range(int(8000 * length))))
    return path


@unittest.skipUnless(shutil.which("ffprobe"), "needs ffprobe")
class Plan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.line, self.target = tone(self.d / "in/line.wav", 1), tone(self.d / "driver.wav", 8)

    def test_good_files_pass_without_a_note(self):
        jobs, notes = vc.plan([self.line], self.target, self.d / "out")
        self.assertEqual(jobs, [(self.line, self.d / "out/line.wav")])
        self.assertEqual(notes, [])

    def test_says_when_the_end_of_the_target_is_ignored(self):
        _, notes = vc.plan([self.line], tone(self.d / "long.wav", 20), self.d / "out")
        self.assertIn("first 10 s", notes[0])

    def test_says_when_the_target_is_short(self):
        _, notes = vc.plan([self.line], tone(self.d / "short.wav", 2), self.d / "out")
        self.assertIn("2.0 s", notes[0])

    def test_never_writes_over_an_input(self):
        with self.assertRaisesRegex(ValueError, "overwrite"):
            vc.plan([self.line], self.target, self.d / "in")
        with self.assertRaisesRegex(ValueError, "overwrite"):
            vc.plan([tone(self.d / "in/driver.wav", 1)], self.target, self.d)

    def test_a_recorder_that_writes_capital_WAV(self):
        source = tone(self.d / "caps/LINE.WAV", 1)
        before = source.read_bytes()
        try:
            jobs, _ = vc.plan([source], self.target, self.d / "caps", overwrite=True)
            self.assertFalse(jobs[0][1].exists())  # Linux: two different files
        except ValueError as error:
            self.assertIn("overwrite an input", str(error))
        self.assertEqual(source.read_bytes(), before)

    def test_names_that_differ_only_in_case(self):
        with self.assertRaisesRegex(ValueError, "Two recordings"):
            vc.plan([self.line, tone(self.d / "b/LINE.wav", 1)], self.target, self.d / "out")

    def test_keeps_an_earlier_take_unless_told(self):
        tone(self.d / "out/line.wav", 1)
        with self.assertRaisesRegex(ValueError, "--overwrite"):
            vc.plan([self.line], self.target, self.d / "out")
        self.assertEqual(len(vc.plan([self.line], self.target, self.d / "out", overwrite=True)[0]), 1)

    def test_a_broken_record_stops_it_before_any_work(self):
        (self.d / "out").mkdir()
        for bad in ("{", "[]", "{}"):
            (self.d / "out" / vc.RECORD).write_text(bad)
            with self.assertRaisesRegex(ValueError, vc.RECORD):
                vc.plan([self.line], self.target, self.d / "out")

    def test_a_star_the_shell_left_alone(self):
        self.assertEqual(vc.expand([self.d / "in/*.wav"]), [self.line])

    def test_the_wrong_python_gets_help_and_json(self):
        if importlib.util.find_spec("chatterbox"):
            self.skipTest("Chatterbox is installed here")
        r = subprocess.run([sys.executable, str(ROOT / "tools/voice_convert.py"), str(self.line), "--target",
                            str(self.target), "--out-dir", str(self.d / "out"), "--json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("docs/voiceover.md", json.loads(r.stdout)["error"])

    def test_two_lines_with_one_name(self):
        with self.assertRaisesRegex(ValueError, "Two recordings"):
            vc.plan([self.line, tone(self.d / "b/line.wav", 1)], self.target, self.d / "out")

    def test_missing_and_unreadable(self):
        (self.d / "words.wav").write_text("not sound")
        for bad in ("gone.wav", "words.wav"):
            with self.assertRaises(ValueError):
                vc.plan([self.d / bad], self.target, self.d / "out")

    def test_check_prints_clean_json_and_makes_nothing(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools/voice_convert.py"), "--check", str(self.line), "--target",
                            str(self.target), "--out-dir", str(self.d / "out"), "--json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["checked_only"])
        self.assertFalse((self.d / "out").exists())


class Record(unittest.TestCase):
    def test_a_second_run_keeps_the_first(self):
        with tempfile.TemporaryDirectory() as d:
            vc.write_record(Path(d), {"a.wav": {"seed": 1}})
            vc.write_record(Path(d), {"b.wav": {"seed": 2}})
            self.assertEqual(set(json.loads((Path(d) / vc.RECORD).read_text())["files"]), {"a.wav", "b.wav"})


if __name__ == "__main__":
    unittest.main()
