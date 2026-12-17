# GenLayer ConsensusFactChecker

A reusable **GenLayer Intelligent Contract**: a web-evidence oracle that checks a factual claim against real-world sources and records a consensus verdict - and would rather say UNVERIFIED than stamp a claim TRUE or FALSE on weak evidence.

Built for GenLayer contribution type 52 - *Intelligent Contracts*: standalone contracts that are useful, reusable, or educational for other builders.

> Use a testnet / burner wallet only - never use a main wallet for experiments.

## What it does

Register a claim with the evidence that should decide it, then verify it:

1. Anyone calls `submit_claim(claim, evidence_urls)` with a claim and 2–8 comma-separated source URLs (at least two independent sources, so one dead link or biased page cannot decide a claim alone). It returns the claim id.
2. Anyone calls `verify(claim_id)` once. Validators independently fetch every source URL and judge whether the claim is **TRUE** or **FALSE**, reporting a **confidence** in how strongly the sources determine that answer.
3. Consensus (comparative equivalence) requires agreement on **both** the verdict and the confidence within tolerance.
4. A deterministic gate decides: a TRUE/FALSE whose confidence clears the abstain threshold (default 600/1000) is recorded that way; anything else - an UNCLEAR verdict or low confidence - collapses to **UNVERIFIED**.
5. The verdict is recorded exactly once. `get_verdict()`, `is_verified()`, `is_contested()`, `status()`, and `get()` expose it to any downstream contract or app.

No money is involved: there are no payable methods, no stakes, no payouts. This is a pure oracle primitive.

## Why it needs GenLayer consensus

Web pages and LLM answers are non-deterministic - two validators rarely produce byte-identical text. The verdict is therefore **not** decided by strict string equality. Instead, `gl.eq_principle.prompt_comparative` is used: each validator independently fetches the same sources and answers the same question, and an LLM judge checks whether the answers *mean the same thing*. Agreement on the verdict category and on the confidence level is what matters; wording drift is tolerated, a different verdict is not.

## Dissensus as a signal

Disagreement is treated as a measurement, not a bug. Verification records `confidence_milli`; `dissensus_milli = 1000 - confidence_milli` is exposed in `status()` and `get()`, and `is_contested()` flags verdicts that landed close to the abstain line. Downstream contracts can refuse to act on a verdict that was too close to call.

## Refusal design

- **Abstain gate** - confidence below the threshold (default 600/1000) records UNVERIFIED, even for a genuine TRUE/FALSE judgment.
- **Guarded fetches** - every source URL is fetched inside try/except; a dead source counts *against* confidence instead of aborting verification.
- **Conflicting or silent sources** - the prompt requires a LOW confidence and an UNCLEAR verdict when sources conflict or say nothing about the claim, which the gate turns into UNVERIFIED.
- **Verify exactly once** - a settled claim cannot be re-verified, so a verdict can never be overwritten.
- **Non-determinism quarantined** - the nondet block never touches storage; control flow stays deterministic; outputs are canonicalized before comparison.

## Contract

`contracts/consensus_factchecker.py` - `ConsensusFactChecker` (genlayer-py).

**Live deployment (Studionet, chain 61999) - v1.0.2:** `0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79` ([explorer](https://explorer-studio.genlayer.com/address/0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79)), deploy tx `0x3edd1f800b4c7dd909d2dc94150e75aed6cb4cd5c7732e917ecdb55fdedc5c09`. Verified on-chain 2026-12-17 across seven claims in four domains: claim 0 "Argentina beat France in the 2022 FIFA World Cup final" settled **TRUE, confidence 920/1000**; claim 1 "France beat Argentina in the 2022 FIFA World Cup final" settled **FALSE, confidence 900/1000**; claim 2 "Water boils at 100 degrees Celsius at sea level" settled **TRUE, confidence 850/1000**; claim 3 "The Great Wall of China is visible from the Moon with the naked eye" settled **UNVERIFIED, confidence 50/1000**; claim 4 "Water boils at 50 degrees Celsius at sea level" settled **FALSE, confidence 900/1000**; claim 5 "The 2022 FIFA World Cup final was the greatest football match ever played" settled **UNVERIFIED, confidence 100/1000**; claim 6 "Mount Everest is the highest mountain on Earth above sea level" settled **TRUE, confidence 900/1000**. See SUBMISSION.md for the tx hashes.

## How this differs from PredictionMarket

PredictionMarket and ConsensusFactChecker share a consensus family: both use comparative equivalence keyed on a verdict token plus confidence, a deterministic abstain gate, and a dissensus signal. They solve different problems with different state and money models. PredictionMarket is one market per deployment: it holds real stakes in YES/NO pools, enforces a betting deadline, settles to YES/NO/REFUND, and pays winners from a pull-payment ledger. ConsensusFactChecker is one registry per deployment holding many claims: it holds no money, has no payable methods, no deadline, and no payouts; each claim settles once to TRUE/FALSE/UNVERIFIED and is read back through `get_verdict()` or `is_verified()`. A market needs an oracle; this contract is the oracle, not the market.

## Using it downstream (example pattern)

The checker is a primitive, so the point is what other builders gate on it. Example pattern for an app or agent (not a deployed contract): a bounty that only pays on a verified fact.

```python
checker = ConsensusFactChecker()  # already deployed, address above
claim_id = checker.submit_claim(
    "The vendor delivered the 100-page report by 1 December 2026",
    "https://example.com/delivery-receipt,https://example.com/report-index",
)
verdict = checker.verify(claim_id)
if verdict == "TRUE" and not checker.is_contested(claim_id):
    pay_bounty(vendor)   # evidence supports the claim
elif verdict == "UNVERIFIED":
    hold_funds()         # refuse to decide: escalate to a human
else:
    refund_client()      # FALSE: delivery did not happen
```

The same shape works for escrow release, moderation queues, and news apps: act on TRUE/FALSE, refuse on UNVERIFIED or contested, never pay out on a guess.

| Method | Type | Description |
|---|---|---|
| `__init__(abstain_threshold_milli=600, tolerance_milli=250)` | constructor | Confidence below the abstain threshold records UNVERIFIED; tolerance is the allowed gap between validators on confidence. |
| `submit_claim(claim, evidence_urls)` | write | Register a claim with 2–8 comma-separated evidence URLs. Returns the claim id. |
| `verify(claim_id)` | write | Settle a claim once via LLM consensus + deterministic gate. Returns `TRUE`, `FALSE`, or `UNVERIFIED`. |
| `get_verdict(claim_id)` / `is_verified(claim_id)` | view | `UNRESOLVED` until verified, then `TRUE`, `FALSE`, or `UNVERIFIED`; `is_verified` is true only for a definite TRUE/FALSE. |
| `is_contested(claim_id)` | view | Whether confidence was close to the abstain line. Requires a settled claim. |
| `count()` / `get(i)` / `status(i)` | view | Claim count and full claim status (incl. `confidence_milli` and `dissensus_milli`). |

## Tests

`tests/test_verification_gate.py` - offline mirror tests for the deterministic verification gate (abstain gate, boundary at exactly the threshold, dissensus, contested band, registration rules, verify-exactly-once). They mirror the on-chain logic in plain Python; the non-deterministic part (web fetch + LLM judgment) is out of scope for offline tests.

```bash
python3 tests/test_verification_gate.py   # 12 tests
```

`tests/integration/test_consensus_factchecker.py` - on-chain tests on Studionet (`gltest tests/integration/ -v -s --network studionet`). Follow-up claims on the same live deployment are in `tests/integration/test_followup_claims_v101.py` (run 1), `test_followup_claims_v101b.py` (run 2), `test_followup_claims_v101c.py` (run 3), and `test_followup_claims_v102.py` (run 4), with logs `run_v101.log`, `run_v101b.log`, `run_v101c.log`, `run_v102.log`. See SUBMISSION.md for the tx hashes and observed verdicts. One honest miss is recorded there: claim 3 was expected FALSE but settled UNVERIFIED at 50/1000, because the deciding passage sits deep in the Wikipedia article, beyond the 3000-character snippet the contract reads per source.

## Known limitation

Evidence is the first 3000 characters of each source. A claim whose deciding passage sits deep in a long article can go UNVERIFIED even when the full page would settle it. That is the refusal design working as intended, but builders should pick sources where the deciding fact appears early, or split a long source into a focused page.

## Example

```python
checker = ConsensusFactChecker()  # defaults: threshold 600, tolerance 250
claim_id = checker.submit_claim(
    "Argentina beat France in the 2022 FIFA World Cup final",
    "https://en.wikipedia.org/wiki/2022_FIFA_World_Cup_final,https://www.bbc.com/sport/football/63967435",
)
verdict = checker.verify(claim_id)  # -> "TRUE" / "FALSE" / "UNVERIFIED"
checker.is_verified(claim_id)      # True only for a definite TRUE/FALSE
```

## Deploy

Deploy with [GenLayer Studio](https://studio.genlayer.com) (paste `contracts/consensus_factchecker.py` as a new Intelligent Contract) or the GenLayer CLI.

## Patterns & attribution

The design adapts patterns from [Penumbra](https://github.com/luch91/penumbra) (MIT) by luch91 - read-only reference, not a fork: the confidence-scored abstain gate and guarded per-source fetch from `RealitySettledMarket`, and the dissensus-as-measurement idea from `DissensusOracle`. The implementation here is original; Penumbra's contracts are a catalog of 20 primitives worth reading in full. It uses the same pinned `py-genlayer` dependency and the same comparative-equivalence principle family as other GenLayer contracts, including the sibling [PredictionMarket](https://github.com/koplokoplokoplo/genlayer-prediction-market-resolver) (a self-settling binary market, accepted for contribution type 52); the code, state design, and money model are original to this contract - see "How this differs from PredictionMarket" above.

## Changelog

- **v1.0.2** - one more follow-up claim on the same deployment (no redeploy): geography TRUE (Mount Everest is the highest mountain on Earth above sea level, 900/1000), bringing the live total to seven claims in four domains.
- **v1.0.1** - follow-up claims on the same deployment (no redeploy): general-knowledge TRUE (water boils at 100 C, 850/1000), classic-myth claim settled UNVERIFIED at 50/1000 (Great Wall from the Moon; expected FALSE, see the honest miss above), physics FALSE (water boils at 50 C, 900/1000), subjective claim settled UNVERIFIED at 100/1000 (greatest match ever); added the PredictionMarket comparison, a downstream-consumer example, and the 3000-character evidence limitation.
- **v1.0.0** - initial release: claim registry, consensus verification with abstain gate, dissensus signal, verify-exactly-once, offline gate tests, Studionet integration tests.

## License

MIT
