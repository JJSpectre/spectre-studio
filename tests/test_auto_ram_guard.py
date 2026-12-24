"""Proposed Automatic RAM guard behavior with fake hardware and model lifecycle."""
import ctypes
from unittest import mock

import gpu_meter
import study_chat
from test_auto_models import Case
from test_engine import model


GB = 1_000_000_000
PROTECTED = "maker/protected"
CANDIDATE = "maker/candidate"
FALLBACK = "maker/fallback"


class AutomaticRAMGuard(Case):
    def setUp(self):
        super().setUp()
        self.available_ram = 8_500_000_000
        self.gpu_age = 0
        self.free_vram_above_reserve = 20 * GB
        patches = (
            mock.patch.object(ctypes.windll.kernel32, "GlobalMemoryStatusEx", self.read_windows_memory),
            mock.patch.object(gpu_meter, "snapshot", self.read_gpu_memory),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def read_windows_memory(self, pointer):
        if self.available_ram is None:
            return 0
        pointer._obj.total = 34_248_732_672
        pointer._obj.free = self.available_ram
        return 1

    def read_gpu_memory(self):
        total = 34_342_961_152
        return {"age": self.gpu_age, "adapters": [{
            "total": total,
            "dedicated": total - 2 * GB - self.free_vram_above_reserve,
        }]}

    def configure(self, *, fallback=False, other_size=GB, candidate_size=1_646_573_056, role="chat"):
        order = [PROTECTED, CANDIDATE]
        if fallback:
            order.append(FALLBACK)
        study_chat.save_engine_settings({
            "roles": {role: "auto"},
            "keep_loaded": [PROTECTED],
            "preferred": {role: order},
        })
        self.fake = self.backend(models=(
            dict(model(PROTECTED, "Protected 4B", state="loaded"), size=6_326_918_619),
            dict(model(CANDIDATE, "Candidate 1.5B"), size=candidate_size),
            dict(model(FALLBACK, "Fallback", state="loaded" if fallback else "not-loaded"), size=other_size),
        ))

    def assert_refused(self, message, *, allowed_changes=()):
        try:
            chosen = study_chat.auto_model("chat")
        except study_chat.AppError as error:
            self.assertRegex(str(error), message)
            self.assertEqual(self.fake.changes(), list(allowed_changes))
        else:
            self.fail(f"Expected refusal, got {chosen}. Fake lifecycle calls: {self.fake.changes()}")

    def test_below_12_gb_uses_loaded_fallback_without_loading_preferred_model(self):
        self.configure(fallback=True)
        chosen = study_chat.auto_model("chat")
        self.assertEqual((chosen, self.fake.changes()), (FALLBACK, []))

    def test_below_12_gb_with_only_protected_model_loaded_refuses_switch(self):
        self.configure()
        self.assertGreater(study_chat.model_memory(), 7_973_491_675)
        self.assert_refused(r"12\s*GB")
        self.assertEqual(self.fake.find(PROTECTED)["state"], "loaded")

    def test_below_12_gb_background_warmup_waits(self):
        self.configure(role="code")
        def instances(model_id):
            return [model_id + ":1"] if self.fake.find(model_id)["state"] == "loaded" else []

        with (mock.patch.object(study_chat, "ensure_lm"),
              mock.patch.object(self.fake, "instances", side_effect=instances, create=True)):
            result = study_chat.warm_model({"for": "code"})
        self.assertEqual((result["ready"], self.fake.changes()), (None, []))
        self.assertRegex(result["note"], r"12\s*GB")

    def test_exactly_12_gb_does_not_contribute_ram_to_live_headroom(self):
        self.available_ram = 12 * GB
        self.free_vram_above_reserve = GB
        self.configure(candidate_size=GB + 1)
        self.assert_refused(r"(?i)memory|headroom|RAM")

    def test_exactly_12_gb_allows_candidate_that_fits_free_vram(self):
        self.available_ram = 12 * GB
        self.free_vram_above_reserve = GB
        self.configure(candidate_size=GB)
        self.assertEqual(study_chat.auto_model("chat"), CANDIDATE)
        self.assertEqual(self.fake.changes(), [("load", CANDIDATE)])

    def test_above_12_gb_combines_live_vram_headroom_and_ram_above_reserve(self):
        self.available_ram = 12 * GB + 100
        self.free_vram_above_reserve = GB
        self.configure(candidate_size=GB + 100)
        self.assertEqual(study_chat.auto_model("chat"), CANDIDATE)
        self.assertEqual(self.fake.changes(), [("load", CANDIDATE)])

    def test_above_12_gb_refuses_a_candidate_that_exceeds_combined_headroom(self):
        self.available_ram = 12 * GB + 100
        self.free_vram_above_reserve = GB
        self.configure(candidate_size=GB + 101)
        self.assert_refused(r"(?i)memory|headroom|RAM")

    def test_missing_windows_reading_prevents_model_changes(self):
        self.available_ram = None
        self.configure()
        self.assert_refused(r"(?i)unavailable|couldn.t read|could not read")

    def test_stale_gpu_reading_prevents_model_changes(self):
        self.available_ram = 16 * GB
        self.gpu_age = 60
        self.configure()
        self.assert_refused(r"(?i)unavailable|stale|couldn.t read|could not read")

    def test_ram_recheck_can_stop_a_planned_ejection_and_load(self):
        self.configure(fallback=True, other_size=39 * GB, candidate_size=10 * GB)
        self.available_ram = 16 * GB
        read_windows_memory = self.read_windows_memory
        readings = iter([16 * GB, 8_500_000_000])

        def falling_ram(pointer):
            self.available_ram = next(readings, 8_500_000_000)
            return read_windows_memory(pointer)

        with mock.patch.object(ctypes.windll.kernel32, "GlobalMemoryStatusEx", falling_ram):
            chosen = study_chat.auto_model("chat")
        self.assertEqual((chosen, self.fake.changes()), (FALLBACK, []))

    def test_ram_recheck_after_an_ejection_prevents_the_load(self):
        self.configure(fallback=True, other_size=39 * GB, candidate_size=10 * GB)
        self.available_ram = 16 * GB
        eject = self.fake.eject

        def eject_then_ram_falls(model_id):
            result = eject(model_id)
            self.available_ram = 8_500_000_000
            return result

        with mock.patch.object(self.fake, "eject", side_effect=eject_then_ram_falls):
            self.assert_refused(r"12\s*GB", allowed_changes=[("eject", FALLBACK)])
        self.assertEqual(self.fake.find(PROTECTED)["state"], "loaded")
