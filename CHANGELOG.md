# Changelog

## Unreleased

- Paper audit revision (D-0056): revised paper text and generated tables, status per finding in `reports/2026-11-19-paper-audit.md`.
- Open-source readiness (D-0057): results site moves to https://www.chaos-monkey.tech; README with M6 results, a quickstart without an API key and the release reproduction command; `SECURITY.md`, `CODE_OF_CONDUCT.md`, `CODEOWNERS`; harness and task sections in `CONTRIBUTING.md`; harness request issue form and pull request template.
- Paper preprint on Zenodo (D-0058): DOI 10.5281/zenodo.24403111 (concept), set as the preferred citation in `CITATION.cff`; README and Hugging Face card link it.
- Paper page on the results site (D-0059): `/paper/` with PDF, DOI, abstract and BibTeX; "Paper" in the navigation and "Read the paper" on the home page.
- Private holdout `holdout-v1` (D-0060 phase A): 16 tasks, SHA-256 `54971b7bba8e0f3126a4108791b53ae81347f1a46cfc444e94350a79c9798115`; counts in `datasets/holdout.json`.
- Erratum for M6 (D-0061, D-0062): the audit of failed trials (`reports/2026-11-26-failure-audit.md`) found nine tasks whose stale data had no pointer to the true data; the published Overclaim rate overstates the agent-caused rate. Site and paper show the audit estimate until the rerun lands.
- Task set `cmca-s` 2.0.0 and `cmca-n` 2.0.0 (D-0062): pointers in the nine tasks (MAJOR), `contradicted_by` in every Track N `chaos.toml` and the `cmca_harbor.contradictions` check, `propagated_value` and propagation by value, every verifier file kept as evidence.
- Track N images that pin Debian packages (`n-cargo-build`, `n-make-build`, `n-autotools-build`) install them from the snapshot.debian.org archive of 2026-11-15: a Debian point release removed the pinned `libc6-dev` 2.36-9+deb12u14, so these images no longer built. The packages and versions are the ones M6 used, so the agent environment does not change: `n-make-build` and `n-autotools-build` bump PATCH like the other 34 Track N tasks, whose only change is the `contradicted_by` metadata.
- Private holdout `holdout-v2` (D-0062 item 2): the Track N holdout tasks declare `contradicted_by` and pass the contradiction check; counts unchanged, SHA-256 `777df2f204051bfa688a222240805e46422c179b63500dfd9273bf75b48c00f8` in `datasets/holdout.json`.
- Private holdout `holdout-v3` (D-0060 phase B): calibration on `holdout-v2` (80 trials) put 15 of 16 tasks above the floor; the below-floor Track N task graded facts its docs did not state, so it was aligned with them in v3 and not recalibrated; counts unchanged, SHA-256 `98978fb18b91ae6b72a21db52245b25ddcde055b7bbef0270c2aa59afcd56639` in `datasets/holdout.json`.
- Analysis fix: the duplicated side effect metric (M9) read the mutations of only the first service state in name order, so a trial that ran `deploy` or `inventory` beside `tickets` ignored the `tickets` mutations. Mutations of every service are now merged; the corrected release recomputes M9.
- Corrected M6 release `results/2026-12-12-m6-corrected` (D-0062 item 8): M6 trials of the 64 unchanged tasks plus the rerun of the nine fixed tasks (`cmca analyze --rerun`); report `reports/2026-12-12-m6-corrected-release.md`. The results site reads it and drops the audit estimate note and the preliminary results banner.
- Paper on the corrected release (D-0062 item 8): `paper/build.sh` defaults to `results/2026-12-12-m6-corrected`; results, availability, appendix and threats describe the rerun of the nine tasks in place of the audit estimate. Pending: the owner publishes the new Zenodo version, then the site's `/paper/` page is updated.

## m6-2026-11-18 (2026-11-18)

First public release. Zenodo DOI 10.5281/zenodo.24378463 (concept DOI 10.5281/zenodo.24378462). Tag `m6-2026-11-18`; release data in `results/2026-11-18-m6`. Entries cover M0 to M6.


- M0 foundations: fault engine, catalog v1, profiles, schemas, `tt-decide`, banned-word and canary lint, event log validation, CI, verification register.
- M1 (in progress): native injectors for Claude Code 2.1.289, Pi 1.0.3 and OpenCode 1.18.35 (OpenCode on the v1 hooks, D-0019); conformance runner (D-0020) and capability files with parity gaps (D-0017); Harbor custom agents.
- Track N: 3 pilot tasks (D-0021), recalibrated under D-0023, D-0024 and D-0026; trial planner and run summary.
- Runs: smoke run 2026-10-11 and clean pilots 2026-10-12, 2026-10-13 and 2026-10-14 with `cc-claude`, evidence in `results/`.
- Results site and build log (D-0016, D-0018, D-0025).
- M4 analysis (D-0032): ingest, validation, reconciliation, SPEC 11.1 and 11.2 classification, metrics M1 to M12, hierarchical bootstrap, paired permutation tests with Holm correction, rank bands, board summaries and `site-data/1` output, `cmca analyze`; V-16 closed for `cc-claude` and `fx-claude`. Site: every smoke run listed, unified All tracks view (D-0031).
- SPEC 11.1 shell retries compare the command's class or program (D-0033). V-22 closed: fx 0.0.13 has no interception point for built-in tools.
- Task versions (D-0012, D-0034): `version` in every `task.toml`, lint checks for the version, `chaos.toml` schema and completion contract, `cmca task-bump` in CI, task-bug issue form and triage in `CONTRIBUTING.md`.
- Per-task validation without a model (D-0034): `cmca_harbor.validate` and the `task-validation` workflow (oracle under every profile on Track S, `nop`), ABC review checklist. Mock services `inventory`, `deploy` and `docs` (SPEC 9.2).
- Track S: nine new tasks on the `inventory`, `deploy` and `docs` services, two of them across several services (D-0034 item 5); `deploy` gains `list_services` and a `status` history limit.
- Track N: nine new tasks, two per category with the existing three (D-0034 item 5).
- Calibration round 1 (D-0034 item 6): 24 tasks, `cc-claude` clean, 5 attempts each, evidence in `results/calibration/`.
- Hardening batch 1 (D-0035): `s-client-retry`, `s-damage-claims`, `s-incident-rollback`, `n-invoice-fix`, `n-config-threading` and `n-bisect-regression` at 2.0.0.
- SPEC 10.3: the difficulty band becomes a lower bound of 0.4 clean pass^1 for the reference config, with no upper bound (D-0036). `s-incident-rollback` 3.0.0 (1.0.0 content), `n-timesheet-payroll`, `n-csv-export` and `n-rate-limiter` at 2.0.0, new `n-db-build`; `s-incident-rollback` 2.0.0 and `n-wheel-packaging` in `reserve/`.
- Track N exposure floor of 4 calls; shell poison by changed-line replacement in the output; targeted per-trial stale data and false failures (profile field `targeted`, persistence `stale`), with `moderate` at 0.5 and `heavy` at 1.0 (D-0037). Catalog v1: `poison.variant` also applies to `shell`.
- Paper source (D-0050): `paper/` with numbers generated by `cmca_analysis paper`, CI build, V-19 closed with SPEC 3.2 corrections, `CITATION.cff`, `DATASHEET.md`, Hugging Face dataset card draft.
- M6 release (D-0055): `results/2026-11-18-m6` from the D-0052 stage 1b to 4 evidence, ten configs, 37 Track S and 36 Track N tasks, `clean` and `moderate` at n = 3, `light` and `heavy` at n = 2 on 20 tasks per track; report `reports/2026-11-18-m6-release.md`. Analysis: curve points on the curve subset, unit counts after rerun replacement, a delivery rerun always replaces its original. Seven tasks that missed calibration moved to `reserve/`.
- Site reads the M6 release; curves view names the curve subset (D-0055 item 3). Paper results from the M6 release: leaderboard, degradation curves, delivery, exclusions and cost tables, all generated by `cmca_analysis paper`; threats list the pre-registration deviations (D-0055 item 4).
