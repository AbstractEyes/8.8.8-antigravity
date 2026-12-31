#!/usr/bin/env python3
"""Needlessly complex atmospheric RNG seeded by live weather over Modesto, CA.

Fetches live atmospheric telemetry over Modesto, California (37.6391 N, 120.9969 W,
NWS station KMOD + Open-Meteo surface grid), hashes it into a 256-bit SHA-256 seed
token, then pushes the entropy through:
  1. Dual-source Modesto weather SHA-256 seed token generation
  2. 640-step RK4 Lorenz-63 baroclinic convection attractor integration
  3. 256-cell toroidal Elementary Cellular Automaton (Rule 30) mixing
  4. 16-round balanced Feistel-HMAC-SHA256 whitening ladder
  5. Collatz hailstone stopping-time walk & Von Neumann bit debiasing extractor
  6. 7x unbiased Fisher-Yates shuffles + rejection-sampled final draw (zero modulo bias)

Pure Python standard library; zero third-party dependencies.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
import os
import struct
import sys
import time
import urllib.error
import urllib.request

MODESTO_LAT = 37.6391
MODESTO_LON = -120.9969
NWS_KMOD_URL = "https://api.weather.gov/stations/KMOD/observations/latest"
OPEN_METEO_URL = (
    "https://api.open-meteo.com/v1/forecast"
    f"?latitude={MODESTO_LAT}&longitude={MODESTO_LON}"
    "&current=temperature_2m,relative_humidity_2m,apparent_temperature,"
    "precipitation,rain,weather_code,cloud_cover,pressure_msl,"
    "surface_pressure,wind_speed_10m,wind_direction_10m,wind_gusts_10m"
)
DEFAULT_MODELS = ("flash_lite", "flash", "pro")


def fetch_json(url: str, timeout: int = 12) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "8.8.8-antigravity-modesto-rng/1.0 (+https://github.com/AbstractEyes/8.8.8-antigravity)",
            "Accept": "application/geo+json, application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def harvest_modesto_weather() -> dict:
    sources = {}
    errors = {}

    try:
        nws = fetch_json(NWS_KMOD_URL)
        props = nws.get("properties") or {}
        sources["nws_kmod"] = {
            "station": props.get("stationName") or "KMOD",
            "timestamp": props.get("timestamp"),
            "text_description": props.get("textDescription"),
            "raw_metar": props.get("rawMessage"),
            "temp_c": (props.get("temperature") or {}).get("value"),
            "dewpoint_c": (props.get("dewpoint") or {}).get("value"),
            "humidity_pct": (props.get("relativeHumidity") or {}).get("value"),
            "pressure_pa": (props.get("barometricPressure") or {}).get("value"),
            "wind_dir_deg": (props.get("windDirection") or {}).get("value"),
            "wind_speed_kmh": (props.get("windSpeed") or {}).get("value"),
            "visibility_m": (props.get("visibility") or {}).get("value"),
        }
    except Exception as exc:
        errors["nws_kmod"] = str(exc)

    try:
        om = fetch_json(OPEN_METEO_URL)
        cur = om.get("current") or {}
        sources["open_meteo"] = {
            "time": cur.get("time"),
            "generationtime_ms": om.get("generationtime_ms"),
            "elevation_m": om.get("elevation"),
            "temp_c": cur.get("temperature_2m"),
            "apparent_temp_c": cur.get("apparent_temperature"),
            "humidity_pct": cur.get("relative_humidity_2m"),
            "pressure_msl_hpa": cur.get("pressure_msl"),
            "surface_pressure_hpa": cur.get("surface_pressure"),
            "cloud_cover_pct": cur.get("cloud_cover"),
            "precipitation_mm": cur.get("precipitation"),
            "weather_code": cur.get("weather_code"),
            "wind_speed_kmh": cur.get("wind_speed_10m"),
            "wind_dir_deg": cur.get("wind_direction_10m"),
            "wind_gusts_kmh": cur.get("wind_gusts_10m"),
        }
    except Exception as exc:
        errors["open_meteo"] = str(exc)

    if not sources:
        raise RuntimeError(f"Failed to fetch live Modesto weather from all sources: {errors}")

    om = sources.get("open_meteo") or {}
    nws = sources.get("nws_kmod") or {}
    temp_c = _first_number(om.get("temp_c"), nws.get("temp_c"), 15.0)
    humidity_pct = _first_number(om.get("humidity_pct"), nws.get("humidity_pct"), 50.0)
    pressure_hpa = _first_number(
        om.get("pressure_msl_hpa"),
        (nws.get("pressure_pa") / 100.0) if isinstance(nws.get("pressure_pa"), (int, float)) else None,
        1013.25,
    )
    wind_dir_deg = _first_number(om.get("wind_dir_deg"), nws.get("wind_dir_deg"), 180.0)
    wind_speed_kmh = _first_number(om.get("wind_speed_kmh"), nws.get("wind_speed_kmh"), 5.0)

    return {
        "location": "Modesto, California",
        "coordinates": {"lat": MODESTO_LAT, "lon": MODESTO_LON},
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
        "summary": {
            "temp_c": round(float(temp_c), 3),
            "humidity_pct": round(float(humidity_pct), 3),
            "pressure_hpa": round(float(pressure_hpa), 3),
            "wind_dir_deg": round(float(wind_dir_deg), 3),
            "wind_speed_kmh": round(float(wind_speed_kmh), 3),
            "description": nws.get("text_description") or f"WMO {om.get('weather_code')}",
        },
        "sources": sources,
        "source_errors": errors,
    }


def _first_number(*values: object) -> float:
    for v in values:
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            return float(v)
    return 0.0


def lorenz63_rk4(seed_bytes: bytes, temp_c: float, pressure_hpa: float, humidity_pct: float, steps: int = 640) -> tuple[bytes, dict]:
    # Perturb the Lorenz-63 convective attractor using both Modesto telemetry and SHA-256 seed bits.
    u0, u1, u2 = struct.unpack(">III", seed_bytes[:12])
    x = (temp_c - 15.0) * 0.13 + ((u0 / 2**32) - 0.5) * 4.0 + 0.1
    y = (pressure_hpa - 1013.25) * 0.09 + ((u1 / 2**32) - 0.5) * 4.0 - 0.2
    z = 20.0 + (humidity_pct - 50.0) * 0.07 + ((u2 / 2**32) - 0.5) * 4.0

    sigma, rho, beta = 10.0, 28.0, 8.0 / 3.0
    dt = 0.01

    def deriv(px: float, py: float, pz: float) -> tuple[float, float, float]:
        return (
            sigma * (py - px),
            px * (rho - pz) - py,
            px * py - beta * pz,
        )

    energy_acc = 0.0
    for _ in range(steps):
        k1x, k1y, k1z = deriv(x, y, z)
        k2x, k2y, k2z = deriv(x + 0.5 * dt * k1x, y + 0.5 * dt * k1y, z + 0.5 * dt * k1z)
        k3x, k3y, k3z = deriv(x + 0.5 * dt * k2x, y + 0.5 * dt * k2y, z + 0.5 * dt * k2z)
        k4x, k4y, k4z = deriv(x + dt * k3x, y + dt * k3y, z + dt * k3z)
        x += (dt / 6.0) * (k1x + 2 * k2x + 2 * k3x + k4x)
        y += (dt / 6.0) * (k1y + 2 * k2y + 2 * k3y + k4y)
        z += (dt / 6.0) * (k1z + 2 * k2z + 2 * k3z + k4z)
        energy_acc += math.hypot(x, y) + abs(z)

    raw = struct.pack(">dddd", x, y, z, energy_acc)
    digest = hashlib.sha256(raw).digest()
    return digest, {
        "steps": steps,
        "final_xyz": [round(x, 6), round(y, 6), round(z, 6)],
        "digest_prefix": digest.hex()[:16],
    }


def rule30_toroid(seed_a: bytes, seed_b: bytes, generations: int) -> tuple[bytes, dict]:
    state_int = int.from_bytes(bytes(a ^ b for a, b in zip(seed_a, seed_b)), "big")
    mask = (1 << 256) - 1
    center_bits = []
    for _ in range(generations):
        left = ((state_int >> 1) | ((state_int & 1) << 255)) & mask
        right = ((state_int << 1) | (state_int >> 255)) & mask
        # Wolfram Rule 30: left XOR (center OR right)
        state_int = left ^ (state_int | right)
        center_bits.append((state_int >> 128) & 1)

    final_bytes = state_int.to_bytes(32, "big")
    col_bytes = int("".join(str(b) for b in center_bits), 2).to_bytes((len(center_bits) + 7) // 8, "big")
    digest = hashlib.sha256(final_bytes + col_bytes).digest()
    return digest, {
        "cells": 256,
        "generations": generations,
        "center_ones": sum(center_bits),
        "digest_prefix": digest.hex()[:16],
    }


def feistel_hmac_whitening(state: bytes, key: bytes, wind_vec: tuple[float, float], rounds: int = 16) -> tuple[bytes, dict]:
    left = state[:16]
    right = state[16:]
    wind_bytes = struct.pack(">dd", wind_vec[0], wind_vec[1])
    for r in range(rounds):
        f_out = hmac.new(key, struct.pack(">I", r) + right + wind_bytes, hashlib.sha256).digest()[:16]
        new_right = bytes(a ^ b for a, b in zip(left, f_out))
        left, right = right, new_right
    out = left + right
    return out, {"rounds": rounds, "digest_prefix": out.hex()[:16]}


def collatz_hailstone_walk(seed_bytes: bytes, max_steps: int = 512) -> tuple[bytes, dict]:
    n = int.from_bytes(seed_bytes[:8], "big") | 1
    start_n = n
    peak = n
    parity_bits = []
    steps = 0
    while n != 1 and steps < max_steps:
        parity_bits.append(n & 1)
        n = (3 * n + 1) if (n & 1) else (n >> 1)
        if n > peak:
            peak = n
        steps += 1
    walk_digest = hashlib.sha256(
        seed_bytes + struct.pack(">QQI", start_n, peak & ((1 << 64) - 1), steps) + bytes(parity_bits)
    ).digest()
    return walk_digest, {
        "start_n_hex": hex(start_n),
        "steps_executed": steps,
        "reached_one": n == 1,
        "odd_ratio": round(sum(parity_bits) / max(len(parity_bits), 1), 4),
    }


class VonNeumannBitStream:
    """Infinite HMAC-SHA256 DRBG filtered through a Von Neumann debiaser (01->0, 10->1)."""

    def __init__(self, key: bytes, seed: bytes):
        self.key = key
        self.state = seed
        self.counter = 0
        self.buffer: list[int] = []
        self.pairs_examined = 0
        self.bits_extracted = 0

    def _refill(self) -> None:
        self.counter += 1
        block = hmac.new(self.key, self.state + struct.pack(">Q", self.counter), hashlib.sha256).digest()
        self.state = hashlib.sha256(self.state + block).digest()
        for byte in block:
            for shift in (6, 4, 2, 0):
                pair = (byte >> shift) & 0b11
                self.pairs_examined += 1
                if pair == 0b01:
                    self.buffer.append(0)
                    self.bits_extracted += 1
                elif pair == 0b10:
                    self.buffer.append(1)
                    self.bits_extracted += 1

    def next_bit(self) -> int:
        while not self.buffer:
            self._refill()
        return self.buffer.pop(0)

    def randbelow(self, upper: int) -> int:
        if upper <= 1:
            return 0
        bits = (upper - 1).bit_length()
        while True:
            val = 0
            for _ in range(bits):
                val = (val << 1) | self.next_bit()
            if val < upper:
                return val


def run_modesto_rng(
    models: list[str] | tuple[str, ...] = DEFAULT_MODELS,
    weather: dict | None = None,
    slot: int | None = None,
    salt_hex: str | None = None,
    shuffle_passes: int = 7,
) -> dict:
    if not models:
        raise ValueError("models list must be nonempty")

    weather_data = weather if weather is not None else harvest_modesto_weather()
    canonical_weather = json.dumps(weather_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    weather_sha256 = hashlib.sha256(canonical_weather).hexdigest()

    os_salt = salt_hex if salt_hex is not None else os.urandom(32).hex()
    clock_ns = time.time_ns()
    seed_material = json.dumps(
        {
            "weather_sha256": weather_sha256,
            "slot": slot,
            "clock_ns": clock_ns if salt_hex is None else 0,
            "salt": os_salt,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    seed_bytes = hashlib.sha256(seed_material).digest()
    seed_sha256 = seed_bytes.hex()

    summary = weather_data.get("summary") or {}
    temp_c = float(summary.get("temp_c", 15.0))
    humidity_pct = float(summary.get("humidity_pct", 50.0))
    pressure_hpa = float(summary.get("pressure_hpa", 1013.25))
    wind_dir_deg = float(summary.get("wind_dir_deg", 180.0))
    wind_speed_kmh = float(summary.get("wind_speed_kmh", 5.0))

    lorenz_digest, lorenz_meta = lorenz63_rk4(seed_bytes, temp_c, pressure_hpa, humidity_pct, steps=640)
    ca_gens = 64 + (int(abs(humidity_pct)) % 37) + (int(abs(wind_dir_deg)) % 19)
    ca_digest, ca_meta = rule30_toroid(seed_bytes, lorenz_digest, generations=ca_gens)

    wind_rad = math.radians(wind_dir_deg)
    wind_vec = (wind_speed_kmh * math.cos(wind_rad), wind_speed_kmh * math.sin(wind_rad))
    feistel_bytes, feistel_meta = feistel_hmac_whitening(
        ca_digest, bytes.fromhex(weather_sha256), wind_vec, rounds=16
    )
    collatz_bytes, collatz_meta = collatz_hailstone_walk(feistel_bytes, max_steps=512)

    vn = VonNeumannBitStream(key=feistel_bytes, seed=collatz_bytes)
    wheel = list(models)
    shuffle_trace = []
    for _ in range(shuffle_passes):
        for i in range(len(wheel) - 1, 0, -1):
            j = vn.randbelow(i + 1)
            wheel[i], wheel[j] = wheel[j], wheel[i]
        shuffle_trace.append(list(wheel))

    final_index = vn.randbelow(len(wheel))
    selected_model = wheel[final_index]

    return {
        "schema": "8.8.8/modesto-rng/v1",
        "location": weather_data.get("location", "Modesto, California"),
        "weather_summary": summary,
        "weather_sources": sorted((weather_data.get("sources") or {}).keys()),
        "weather_sha256": weather_sha256,
        "seed_sha256": seed_sha256,
        "pipeline": {
            "stage_1_weather_sha256": weather_sha256,
            "stage_2_lorenz63_rk4": lorenz_meta,
            "stage_3_rule30_ca": ca_meta,
            "stage_4_feistel_hmac16": feistel_meta,
            "stage_5_collatz_walk": collatz_meta,
            "stage_6_von_neumann": {
                "pairs_examined": vn.pairs_examined,
                "bits_extracted": vn.bits_extracted,
                "shuffle_passes": shuffle_passes,
                "final_wheel": wheel,
                "final_index": final_index,
            },
        },
        "models_pool": list(models),
        "selected_model": selected_model,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slot", type=int, default=None, help="Optional slot number mixed into the arrival token")
    parser.add_argument(
        "--models",
        default=",".join(DEFAULT_MODELS),
        help="Comma-separated model list to choose from uniformly",
    )
    parser.add_argument("--weather-json", default=None, help="Optional local JSON file overriding live Modesto fetch")
    parser.add_argument("--salt-hex", default=None, help="Optional fixed hex salt for deterministic verification")
    args = parser.parse_args(argv)

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    weather = json.loads(open(args.weather_json, encoding="utf-8").read()) if args.weather_json else None
    result = run_modesto_rng(models=models, weather=weather, slot=args.slot, salt_hex=args.salt_hex)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
