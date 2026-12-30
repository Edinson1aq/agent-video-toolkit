"""tools/cloud_render.py without a provider: the plan, the limits, and what is said and deleted when things go wrong."""

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "lib/blender")]
import cloud_render as cr  # noqa: E402

INFO = dict(first=1, last=100, size=[64, 36], samples=64, engine="cycles", fps=24.0, files=[], sound=False)


def picture(path, size=(64, 36)):
    from PIL import Image
    Image.new("RGB", size, (10, 20, 30)).save(path)


class Plan(unittest.TestCase):
    def test_every_machine_can_finish_the_film_alone(self):
        for count in (1, 7, 100):
            for machines in (1, 3, 10):
                orders = cr.split(list(range(1, count + 1)), machines)
                self.assertEqual(len(orders), machines)
                for order in orders:
                    self.assertEqual(sorted(order), list(range(1, count + 1)))

    def test_own_share_first_and_the_shares_do_not_overlap(self):
        orders = cr.split(list(range(1, 101)), 4)
        self.assertEqual(sorted(f for order in orders for f in order[:25]), list(range(1, 101)))

    def test_a_broken_or_wrong_sized_picture_is_drawn_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            picture(folder / "000001.png")
            picture(folder / "000002.png", (32, 18))
            data = (folder / "000001.png").read_bytes()
            (folder / "000003.png").write_bytes(data[:len(data) // 2])
            self.assertEqual(cr.missing(folder, {**INFO, "last": 4}), [2, 3, 4])

    def test_a_changed_scene_never_reuses_old_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            scene = Path(tmp) / "a.blend"
            scene.write_bytes(b"one")
            first = cr.keep(Path(tmp), INFO, scene)
            self.assertEqual(first, cr.keep(Path(tmp), INFO, scene))
            self.assertNotEqual(first, cr.keep(Path(tmp), {**INFO, "samples": 32}, scene))
            scene.write_bytes(b"two")
            self.assertNotEqual(first, cr.keep(Path(tmp), INFO, scene))

    def test_the_provider_is_told_to_stop_at_the_end(self):
        rows = cr.stop_times(1798671600)  # 2026-12-30 23:00:00 UTC
        self.assertEqual(rows[0], {"schedule": "0 23 * * *", "replicas": 0})
        self.assertTrue(all(r["replicas"] == 0 for r in rows))
        self.assertEqual(rows[-1]["schedule"], "30 23 * * *")


class SpecKey(unittest.TestCase):
    def test_it_follows_the_files_a_spec_names_and_nothing_else(self):
        import blender_render as br
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "spec.json").write_text(json.dumps({"title": "A film. With words", "cast": [{"model": "who.json"}]}))
            (folder / "who.json").write_text(json.dumps({"model": "who.blend"}))
            (folder / "who.blend").write_bytes(b"one")
            key = br.spec_key(folder / "spec.json", "1920x1080")
            self.assertEqual(key, br.spec_key(folder / "spec.json", "1920x1080"))
            self.assertNotEqual(key, br.spec_key(folder / "spec.json", "640x360"))
            (folder / "note.txt").write_text("nothing to do with it")
            self.assertEqual(key, br.spec_key(folder / "spec.json", "1920x1080"))
            (folder / "who.blend").write_bytes(b"two")
            self.assertNotEqual(key, br.spec_key(folder / "spec.json", "1920x1080"))


class Limits(unittest.TestCase):
    def draw(self, **kw):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
            scene = Path(tmp) / "a.blend"
            scene.write_bytes(b"x")
            info = {**INFO, **kw.pop("info", {})}
            quote = dict(gpu_usd_h=0.89, disk_allowance_usd_h=0.005, stock="LOW")
            with mock.patch.object(cr, "pack", return_value=info), \
                    mock.patch.object(cr, "runpod_rate", return_value=quote), \
                    mock.patch.object(cr, "runpod", return_value={}) as rented, \
                    mock.patch.object(cr, "salad", return_value={}) as many:
                try:
                    result = cr.draw(scene, Path(tmp) / "w", **kw)
                except cr.Stop as stop:
                    result = str(stop)
            return result, out.getvalue(), rented, many

    def test_nothing_is_rented_without_rent(self):
        result, text, rented, _ = self.draw(budget=1)
        self.assertIsNone(result)
        rented.assert_not_called()
        self.assertIn("Nothing was rented", text)

    def test_a_budget_is_required_and_must_buy_something(self):
        for budget in (None, 0, -1, float("nan"), 0.01):
            result, _, rented, _ = self.draw(budget=budget, rent=True)
            self.assertIsInstance(result, str)
            rented.assert_not_called()

    def test_the_time_limit_never_costs_more_than_the_budget(self):
        _, _, rented, _ = self.draw(budget=0.5, rent=True)
        limit = rented.call_args.args[5]
        self.assertLessEqual(limit * 0.895 / 3600, 0.5)

    def test_eevee_is_refused_on_salad(self):
        result, _, _, many = self.draw(budget=1, rent=True, provider="salad", public=True, info=dict(engine="eevee"))
        self.assertIn("Eevee does not draw", result)
        many.assert_not_called()

    def test_salad_needs_the_scene_to_be_called_public(self):
        with mock.patch("blender_market.connect") as connect, mock.patch.object(cr, "salad_rate", return_value=("g", 0.347, 400)):
            connect.return_value.__enter__.return_value = SimpleNamespace()
            result, text, _, many = self.draw(budget=1, rent=True, provider="salad")
        self.assertIn("--public", result)
        self.assertIn("CAN READ YOUR FILES", text)
        many.assert_not_called()

    def test_it_stops_early_when_the_rest_will_not_fit(self):
        progress = cr.Progress(INFO, list(range(100)), 0.89, 60, 1)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(cr.Stop, "--budget-usd"):
            progress.update(8, [30.0] * 8)

    def test_it_carries_on_when_the_rest_fits(self):
        progress = cr.Progress(INFO, list(range(100)), 0.89, 600, 1)
        with contextlib.redirect_stdout(io.StringIO()):
            progress.update(8, [1.0] * 8)


class Stock(unittest.TestCase):
    def test_it_waits_for_a_card_and_then_rents_once(self):
        import blender_pod
        answers = [blender_pod.ProviderError("POST", 400), ValueError("Insufficient stock or rate above approved ceiling"), None]
        calls = mock.Mock(side_effect=[a or "done" for a in answers])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cr.wait_for_card(calls, 5, sleep=lambda s: None), "done")
        self.assertEqual(calls.call_count, 3)

    def test_an_unclear_answer_is_never_repeated(self):
        import blender_pod
        for error in (blender_pod.ProviderError("POST", 500), blender_pod.ProviderError("POST", 401), RuntimeError("lost")):
            calls = mock.Mock(side_effect=error)
            with self.assertRaises(RuntimeError):
                cr.wait_for_card(calls, 5, sleep=lambda s: None)
            calls.assert_called_once()

    def test_it_gives_up_and_says_nothing_was_rented(self):
        calls = mock.Mock(side_effect=ValueError("Insufficient stock"))
        clock = iter([0, 100, 400]).__next__
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(cr.Stop, "Nothing was rented"):
            cr.wait_for_card(calls, 5, sleep=lambda s: None, clock=clock)


class FakeSalad:
    """Remembers what exists. `keeps` machines cannot be deleted."""

    def __init__(self, confirm=True, keeps=()):
        self.there, self.confirm, self.keeps, self.bodies = {}, confirm, keeps, []
        self.session, self.args = None, ()

    def find(self, name):
        return (name, True, None) if name in self.there else None

    def _call(self, method, path, body=None, **kw):
        if method == "POST":
            self.there[body["name"]] = body
            self.bodies.append(body)
        elif method == "GET":
            data = dict(self.there[path[1:]])
            if not self.confirm:
                data["scheduled-scaling-enabled"], data["scaling-actions"] = False, []
            return data
        elif method == "DELETE" and path[1:] not in self.keeps:
            self.there.pop(path[1:], None)
        return {}


class FakeStore:
    class exceptions:
        class NoSuchKey(Exception):
            pass

    def __init__(self):
        self.files = {}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return "https://example.invalid/" + Params["Key"]

    def put_object(self, Bucket, Key, Body):
        self.files[Key] = Body

    def upload_file(self, path, bucket, key):
        self.files[key] = Path(path).read_bytes()

    def get_object(self, Bucket, Key):
        if Key not in self.files:
            raise self.exceptions.NoSuchKey()
        return {"Body": io.BytesIO(self.files[Key])}

    def download_file(self, bucket, key, path):
        Path(path).write_bytes(self.files[key])

    def delete_object(self, Bucket, Key):
        self.files.pop(Key, None)

    def get_paginator(self, _):
        return SimpleNamespace(paginate=lambda Bucket, Prefix: [
            {"Contents": [{"Key": k} for k in list(self.files) if k.startswith(Prefix)]}])


class Salad(unittest.TestCase):
    def go(self, api, *, frames=6, act=None, limit=600):
        store, out = FakeStore(), io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
            work = Path(tmp)
            folder = work / "frames"
            folder.mkdir()
            (work / "scene.blend").write_bytes(b"scene")
            picture(work / "p.png")

            def tick(_):
                if act:
                    act(store, (work / "p.png").read_bytes())

            connect = mock.MagicMock()
            connect.return_value.__enter__.return_value = api
            with mock.patch("blender_market.connect", connect), mock.patch("file_transfer.get_r2_client", return_value=(store, {"bucket_name": "b"})), \
                    mock.patch.object(cr, "salad_rate", return_value=("gpu", 0.347, 400)), mock.patch.object(cr.time, "sleep", tick):
                try:
                    cr.salad(INFO, work, folder, list(range(1, frames + 1)), 0.5, limit, 2, "medium")
                    result = sorted(p.name for p in folder.glob("0*.png"))
                except cr.Stop as stop:
                    result = str(stop)
        return result, out.getvalue(), store

    def test_frames_come_home_and_everything_is_deleted(self):
        def act(store, data):
            for key in [k for k in store.files if k.endswith(("plan-0", "plan-1"))]:
                for f in json.loads(store.files[key])["frames"][:3]:
                    store.files[key.rsplit("/", 1)[0] + f"/frames/{f:06d}.png"] = data
        api = FakeSalad()
        result, text, store = self.go(api, act=act)
        self.assertEqual(len(result), 6)
        self.assertEqual((api.there, store.files), ({}, {}))
        self.assertIn("confirmed by Salad", text)
        self.assertEqual(len(api.bodies), 2)

    def test_no_confirmed_stop_time_means_no_machine(self):
        api = FakeSalad(confirm=False)
        result, _, store = self.go(api)
        self.assertIn("did not confirm the stop time", result)
        self.assertEqual((len(api.bodies), api.there, store.files), (1, {}, {}))

    def test_a_machine_that_cannot_be_deleted_is_shouted_about(self):
        api = FakeSalad(confirm=False)
        api._call = (lambda real: lambda m, p, body=None, **k: {} if m == "DELETE" else real(m, p, body=body, **k))(api._call)
        _, text, _ = self.go(api)
        self.assertIn("CHECK THIS NOW", text)

    def test_all_failed_machines_end_the_job(self):
        def act(store, data):
            for key in [k for k in store.files if "/plan-" in k]:
                store.files[key.replace("plan-", "status-")] = json.dumps(dict(stage="failed", started=0, log=["no card"], times={})).encode()
        api = FakeSalad()
        result, text, _ = self.go(api, act=act)
        self.assertIn("Every machine stopped", result)
        self.assertIn("no card", text)
        self.assertEqual(api.there, {})


if __name__ == "__main__":
    unittest.main()
