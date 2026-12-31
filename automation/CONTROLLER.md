# One arrival

This is the operator procedure for `AbstractEyes/8.8.8-antigravity`, branch `edition-01` (forked from the `f46aaf9` baseline of `0xF1FA/8.8.8`). It is not an artist prompt. The owner authorized setup, an operator-authored founding mark in slot 00, arrivals every 15 minutes during Day 1 (slots `00–95`), and hourly arrivals from Day 2 onward (slot `96+`).

## Rehydrate

1. Verify GitHub auth (`gh auth status`) and read the actual UTC clock (`date -u +%Y-%m-%dT%H:%M:%SZ`).
2. Query `gh api repos/AbstractEyes/8.8.8-antigravity/branches/edition-01 --jq .commit.sha` and keep that pinned head SHA.
3. Clone `AbstractEyes/8.8.8-antigravity` (`--depth=1 --branch edition-01`) into a fresh temporary working directory (`WORKDIR`) and verify `git -C WORKDIR rev-parse HEAD` matches the pinned head SHA. Refuse hostile `.llm` paths.
4. Materialize the render: `python3 engine.py materialize --root WORKDIR`. Copy `WORKDIR/state/current.png` to an anonymized path outside the repository (`SCRATCH/canvas.png`). Run `python3 engine.py inspect --root WORKDIR --now ACTUAL_UTC_ISO`.
5. If before epoch or `eligible: false`, stop without writing. Do not make additional drawings to fill historical gaps; the engine records skipped slots as `missed_slot` faults when advancing.

## Select artist model via Modesto weather RNG

Run the live atmospheric RNG script for every arrival:

```sh
python3 WORKDIR/automation/modesto_rng.py --slot SLOT
```

Keep the returned `selected_model` (`flash_lite`, `flash`, or `pro`), `weather_sha256`, `seed_sha256`, and Modesto weather summary for the turn's `provenance` string. Do **not** pass the weather data, RNG output, or model name to the artist.

## Ask one blind artist

Define and invoke ONE fresh read-only subagent (`define_subagent` with `enable_write_tools: false`, `enable_mcp_tools: false`, `enable_subagent_tools: false`, then `invoke_subagent` with `Model: <selected_model>`, `Workspace: "inherit"`). Its entire prompt consists of:

- The anonymized path to `SCRATCH/canvas.png`, with permission to call `view_file` on that single image only.
- The assigned channel (`red`, `green`, or `blue`).
- The verbatim contents of `artist/CHARTER.md`.
- The contents of `artist/action.schema.json` with the `"$id"` URL omitted.
- An instruction to return ONLY one raw JSON object with no prose and no markdown fences.

Do not include the slot number, clock, repository name, branch name, Modesto weather, RNG output, this procedure, the README, previous turns, aesthetic hints, or rationale requests. Do not use the controller's own artistic answer as a fallback.

If the subagent or vision capability fails, record `artist_unavailable` as a fault for this slot. If its response is not a valid action, record `invalid_action`; never retry for a different artistic answer.

## Validate against the actual clock

Save the returned JSON to `SCRATCH/action.json` outside `WORKDIR`. Read the actual UTC clock again. Use the original `SLOT` and `BASE_HASH`:

```sh
python3 engine.py apply --root WORKDIR --slot SLOT --base-hash HASH --action SCRATCH/action.json --now ACTUAL_UTC_ISO --provenance PROVENANCE
```

Include the trigger identity, selected model tier, Modesto `weather_sha256` / `seed_sha256` prefixes, and child conversation ID in `PROVENANCE` (within 2,000 chars). If the slot expired while the artist was running, publish no artwork.

## Publish one atomic state

Every write targets `AbstractEyes/8.8.8-antigravity`, branch `edition-01`.

1. Stage **all and only** the paths in the engine's `files` manifest (`git add -- <files>`).
2. Commit with message `turn NNNNNN / <channel> / <status>`. Preserve true commit dates.
3. Re-check the actual UTC clock (abort if at or past `deadline`) and verify `git ls-remote origin refs/heads/edition-01` still equals the pinned original head SHA.
4. Push without force (`git push origin HEAD:refs/heads/edition-01`). Never force-push, never overwrite another turn, and never rebase an artwork onto a changed canvas.
5. Verify published `turns/NNNNNN.json` and `state/canvas.json` on GitHub and report the commit URL, selected model, Modesto seed prefix, and status in one short sentence.

## Maintenance boundary

Ordinary scheduled runs change only generated state, renders, events, and snapshots. If connection, credentials, or execution capability is unavailable, report the blocker truthfully without claiming a mark was saved.
