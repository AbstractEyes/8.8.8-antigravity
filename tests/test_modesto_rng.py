import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "modesto_rng", Path(__file__).parents[1] / "automation" / "modesto_rng.py"
)
rng = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rng)

SAMPLE_WEATHER = {
    "location": "Modesto, California",
    "coordinates": {"lat": 37.6391, "lon": -120.9969},
    "fetched_at_utc": "2026-12-31T21:40:00.000000Z",
    "summary": {
        "temp_c": 12.8,
        "humidity_pct": 71.0,
        "pressure_hpa": 1019.4,
        "wind_dir_deg": 315.0,
        "wind_speed_kmh": 9.4,
        "description": "Mostly Cloudy",
    },
    "sources": {"nws_kmod": {"station": "KMOD"}, "open_meteo": {"time": "2026-12-31T21:30"}},
    "source_errors": {},
}


class ModestoRngTests(unittest.TestCase):
    def test_deterministic_with_fixed_salt_and_weather(self):
        first = rng.run_modesto_rng(weather=SAMPLE_WEATHER, slot=7, salt_hex="ab" * 32)
        second = rng.run_modesto_rng(weather=SAMPLE_WEATHER, slot=7, salt_hex="ab" * 32)
        self.assertEqual(first, second)
        self.assertEqual(len(first["weather_sha256"]), 64)
        self.assertEqual(len(first["seed_sha256"]), 64)
        self.assertIn(first["selected_model"], rng.DEFAULT_MODELS)

    def test_avalanche_on_weather_change(self):
        w2 = dict(SAMPLE_WEATHER, summary=dict(SAMPLE_WEATHER["summary"], temp_c=12.9))
        a = rng.run_modesto_rng(weather=SAMPLE_WEATHER, slot=1, salt_hex="00" * 32)
        b = rng.run_modesto_rng(weather=w2, slot=1, salt_hex="00" * 32)
        self.assertNotEqual(a["weather_sha256"], b["weather_sha256"])
        self.assertNotEqual(a["seed_sha256"], b["seed_sha256"])
        self.assertNotEqual(
            a["pipeline"]["stage_4_feistel_hmac16"]["digest_prefix"],
            b["pipeline"]["stage_4_feistel_hmac16"]["digest_prefix"],
        )

    def test_uniform_distribution_across_models(self):
        counts = {m: 0 for m in rng.DEFAULT_MODELS}
        for i in range(180):
            res = rng.run_modesto_rng(weather=SAMPLE_WEATHER, slot=i, salt_hex=f"{i:064x}")
            counts[res["selected_model"]] += 1
        # Expected 60 each; allow generous statistical margin while verifying all three appear fairly.
        for model, count in counts.items():
            self.assertGreater(count, 35, f"model {model} under-represented: {counts}")
            self.assertLess(count, 85, f"model {model} over-represented: {counts}")


if __name__ == "__main__":
    unittest.main()
