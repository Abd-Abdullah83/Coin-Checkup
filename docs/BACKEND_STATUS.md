# Coin Checkup: backend status

Last updated for backend version 1.0.0. Everything marked "done" was run and tested; "your action" items need your accounts or machine.

## PRD coverage

| PRD feature | Tier | Backend status | Where |
|---|---|---|---|
| Coin verdict (Healthy, Declining, At risk) | MUST | Done. A random forest decides (it beat KNN in the rolling tests); the PRD's KNN is used for the similar-coins list | `POST /predict`, `src/predict_v3.py` |
| Exit-risk score 0 to 100 | MUST | Done. It is the coin's rank among all dataset coins by calibrated zombie chance (not a regression) | `POST /predict` |
| Similar coins (5 closest past coins) | MUST | Done. Always 5 different coins with what happened to them | `POST /predict` |
| Model Lab (confusion matrix, precision, recall, baseline) | MUST | Done. The confusion matrix is rebuilt from the saved precision, recall and flagged share, because notebook 05 did not save one | `GET /model-lab` |
| 3D hero coin and sliding screens | MUST | Frontend work. The API gives the verdict, score and galaxy position; the lite page is only a test page | `web/` (test page) |
| Plain-language "why" | SHOULD | Done | `POST /predict` |
| Death-pattern label | SHOULD | Done. Names are Steady fade, Dead-cat bounce and Pump then crash (not the PRD's three names; they come from the cluster numbers) | `POST /predict` |
| Chatbot "Crypto Coroner" | SHOULD | Done. Rule-based; explains verdicts, 14 glossary terms, refuses investment advice | `POST /chat` |
| 3D coin galaxy | SHOULD | Data done (3 PCA axes for every coin and every live coin). Drawing it in 3D is frontend work | `GET /galaxy` |
| Live coin lookup (CoinGecko) | SHOULD | Done, always marked experimental. Needs your API key | `GET /coins?live=true`, `POST /predict` with `cg:<id>` |
| Weekly scheduled retraining | SHOULD | Done as scripts plus a workflow. **Your action:** run it once, and push the repo so the workflow can run | `jobs/`, `.github/workflows/retrain.yml` |
| Volume history chart | SHOULD | Data done (`volume_series`); the lite page draws a basic chart | `POST /predict` |
| Compare two coins, watchlist, glossary hover tips | STRETCH | Frontend only. The API already supports them (call `/predict` twice; `/chat` has the glossary text) | |
| Outlier flag (DBSCAN) | STRETCH | Not built | |

| Definition of done | Status |
|---|---|
| Chatbot answers verdict and glossary questions, refuses advice | Done and tested |
| Live lookup works | Done with a fake CoinGecko in tests. **Your action:** run `python scripts/check_live.py` once with your key |
| Retrain job exists and has run at least once | Script reproduces the saved model exactly. **Your action:** run the GitHub workflow once from the Actions tab |
| Delivery: public repo, README, deployed link, limitations, rehearsed demo | README, Dockerfile, `render.yaml` and demo script are ready. **Your action:** push the repo, deploy, rehearse |

## Limitations to state in the report

1. **Data ends in February 2018** and covers 737 coins. Newest month with a known outcome is August 2017.
2. **Survivorship bias:** coins that vanished completely may be missing, so the dead coins we learn from may not be all of them.
3. **The zombie rule is our own definition** (volume at or under 1% of its own peak for 3 months), inspired by research on abandoned coins; it is not an official label.
4. **Modest accuracy, reported honestly:** in 2017, 42% of the riskiest 10% really became zombies (random: 10%). "At risk" warnings were right about 1 time in 3 and caught about 47% of zombies.
5. **Accuracy is misleading here:** always saying "not a zombie" is 89.9% accurate; the model is 85.6% and is useful only for precision and recall.
6. **The 2017 numbers are slightly optimistic for the final cut-offs** (0.23 and 0.13): they were fitted on 2016 and 2017 together. The cleaner check used 0.20 and 0.06.
7. **Confusion matrix is derived,** not saved by the notebook.
8. **Live results are experimental:** the model learned from 2013 to 2018, the free CoinGecko plan gives only 12 months, so peak volume is measured over that window (age uses CoinGecko's start date when available).
9. **Weekly retraining reproduces the same model** unless new labelled history is added; live data is scored but not used for training, because outcomes need 6 months and today's top coins are survivors.
10. **Free hosting sleeps** and the free CoinGecko plan has limits (we cache, throttle and limit each visitor).

## Tests

- `python -m pytest -q`: model and service logic, chatbot rules, live lookup (faked), jobs, limiter, and the full HTTP API (needs `httpx`; those tests skip if it is missing).
- `RUN_SLOW=1 python -m pytest -q tests/test_jobs.py`: retrains from the real data and compares to the saved model.
- `python scripts/check_api.py`: checks a running API against the PRD contract.
- `python scripts/check_live.py bitcoin solana`: real-internet check of the live lookup.
- `python scripts/doctor.py`: checks your folder, libraries and files.

## Security notes

- The CoinGecko key lives in `.env` (git-ignored) or a host's environment variable; it is only ever sent to CoinGecko, in a header.
- `/admin/reload` is off unless `ADMIN_TOKEN` is set.
- The chart route only serves two named images, never the model files.
- Coin ids for live lookups are validated before anything is requested.
- Live calls are limited per visitor (default 10 a minute) and globally (25 a minute) to protect the free quota.
