# Submission Draft - GenLayer Contribution Type 52: Intelligent Contracts

> Category: contribution-type/52 "Intelligent Contracts".

## Portal Notes (<=1000 chars)

ConsensusFactChecker is a reusable GenLayer oracle that checks a factual claim against 2-8 DISTINCT web sources via LLM consensus. Validators independently fetch every source and judge TRUE or FALSE with a confidence score; consensus requires agreement on both the verdict and the confidence. A deterministic gate records TRUE/FALSE only above a 600/1000 confidence threshold, otherwise UNVERIFIED, so it refuses to guess on conflicting, silent, or weak evidence. Dissensus is recorded on-chain so downstream contracts can refuse close calls. No money, no payable methods, a pure primitive other builders can reuse. v1.1.0 fixes a steward-found flaw: trimmed evidence URLs are deduplicated before the two-source minimum is enforced, so one page can no longer decide a claim. Verified live on Studionet on the new deployment: the same URL twice and a whitespace variant both revert, while two distinct sources settle a claim TRUE at 1000/1000 confidence. Repo and live contract linked in evidence.

(996 characters)

## Title

**ConsensusFactChecker - a web-evidence oracle that refuses to guess**

## One-line summary

A reusable GenLayer Intelligent Contract that checks a factual claim against real-world web evidence, and records UNVERIFIED rather than guessing when the evidence is weak, conflicting, or silent.

## Repository

https://github.com/koplokoplokoplo/genlayer-consensus-factchecker

## Live deployment (Studionet, chain 61999)

- Contract (v1.1.0): `0x81526A157C22E5131a844014d375785D991F6Cd3`
- Explorer: https://explorer-studio.genlayer.com/address/0x81526A157C22E5131a844014d375785D991F6Cd3
- Deploy tx: `0x09d7a622dd91b7d4299e6517cbe1dfa82c2858eafecfdbf7c8132a2133dd1c58` (verified live on the explorer: FINALIZED, SUCCESS, Accepted)
- Source: `contracts/consensus_factchecker.py` (v1.1.0, genlayer-py)
- Supersedes the v1.0.2 deployment `0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79` (deploy tx `0x3edd1f800b4c7dd909d2dc94150e75aed6cb4cd5c7732e917ecdb55fdedc5c09`), which cannot be patched because GenLayer contracts are immutable. Its seven settled claims are documented in the Tests section below.

## Steward rejection and the v1.1.0 fix

A steward rejected the v1.0.2 submission with this comment:

> Register the same supporting URL twice, then verify when the repeated page supports matching judgments above the threshold. One page can yield a final TRUE or FALSE verdict despite the two-source minimum. Deduplicate trimmed URLs before enforcing the minimum source count.

The flaw was real: `submit_claim()` trimmed each URL but never deduplicated, so `https://example.com/x, https://example.com/x` passed the 2-to-8 check and `verify()` could settle TRUE/FALSE from a single page. The fix, in v1.1.0, does exactly what the steward asked: `submit_claim()` deduplicates TRIMMED URLs before enforcing the minimum, preserving first-seen order, and stores the deduplicated list, with the error `need 2 to 8 distinct comma-separated evidence urls`. No extra normalization was invented, so genuinely distinct URLs are never collapsed. The fix is proven on-chain on the new deployment (see test (j) below): the exact duplicate and the whitespace variant both revert, and three URLs with one duplicate are stored as the 2 distinct URLs.

## The problem

Any app that acts on a real-world fact - a news claim, a sports result, an official tally - needs an oracle it can trust, and a fact-checker that guesses is worse than no fact-checker. A plain smart contract cannot read the web at all, so builders either trust a centralized checker or hard-code answers. A thin LLM wrapper is no better: one model, one fetch, one confident-sounding answer, with no way to tell how contested that answer was.

## What this contract does

Anyone registers a claim with the evidence that should decide it, then anyone verifies it:

1. `submit_claim(claim, evidence_urls)` registers a claim with 2–8 comma-separated DISTINCT source URLs (at least two independent sources, so one dead link or biased page cannot decide a claim alone). Trimmed URLs are deduplicated before the minimum is enforced, so the same page registered twice cannot satisfy it. It returns the claim id.
2. `verify(claim_id)` settles the claim exactly once. Validators independently fetch every source URL and judge whether the claim is **TRUE** or **FALSE**, reporting a **confidence** in how strongly the sources determine that answer.
3. A deterministic gate decides: a TRUE/FALSE whose confidence clears the abstain threshold (default 600/1000) is recorded that way. Anything else - an UNCLEAR verdict or low confidence - collapses to **UNVERIFIED**.
4. The verdict is exposed to any downstream contract or app through `get_verdict()`, `is_verified()`, `is_contested()`, `status()`, and `get()`.

No money is involved: there are no payable methods, no stakes, no payouts. This is a pure oracle primitive.

## How this differs from PredictionMarket

PredictionMarket and ConsensusFactChecker share a consensus family: both use comparative equivalence keyed on a verdict token plus confidence, a deterministic abstain gate, and a dissensus signal. They solve different problems with different state and money models. PredictionMarket is one market per deployment: it holds real stakes in YES/NO pools, enforces a betting deadline, settles to YES/NO/REFUND, and pays winners from a pull-payment ledger. ConsensusFactChecker is one registry per deployment holding many claims: it holds no money, has no payable methods, no deadline, and no payouts; each claim settles once to TRUE/FALSE/UNVERIFIED and is read back through `get_verdict()` or `is_verified()`. A market needs an oracle; this contract is the oracle, not the market.

## Using it downstream (example pattern)

Example pattern for an app or agent (not a deployed contract): a bounty that only pays on a verified fact.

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

## How consensus is used

Web pages and LLM answers are non-deterministic - two validators rarely produce byte-identical text. The verdict is therefore NOT decided by strict string equality. Instead, `gl.eq_principle.prompt_comparative` is used: each validator independently fetches the same sources and answers the same question, and an LLM judge checks whether the answers *mean the same thing*. Consensus requires agreement on **both** the verdict token and the `confidence_milli` value (within a 250-milli tolerance).

Once consensus lands, a plain deterministic gate decides the recorded verdict, and the gate result is re-checked against the consensus result before any state is written - a mismatch reverts instead of recording a verdict.

Disagreement is treated as a measurement, not a bug: verification records `confidence_milli`, and `dissensus_milli = 1000 - confidence_milli` is exposed in `status()` and `get()`, with `is_contested()` flagging verdicts that landed close to the abstain line. Downstream contracts can refuse to act on a verdict that was too close to call.

## State design

- Claims are an append-only `DynArray[Claim]` (claim text, comma-separated evidence URLs, verdict, confidence). There is no money state and no per-claimant ledger, so the only state transition is UNRESOLVED -> TRUE / FALSE / UNVERIFIED, exactly once per claim.
- **Guarded fetches** - every source URL is fetched inside try/except; a dead source counts *against* confidence instead of aborting verification.
- **Verify exactly once** - a settled claim cannot be re-verified, so a verdict can never be overwritten.
- **Non-determinism quarantined** - the nondet block never touches storage; control flow stays deterministic; outputs are canonicalized before comparison.

## Why this is a primitive, not a demo

- It names *which* equivalence principle it uses and *why that one* - the choice is the design.
- It is reusable: any market, bounty, escrow, moderation, or news contract can point at a deployed checker and settle against `get_verdict()` without re-implementing web fetching, LLM extraction, or consensus.
- It is not a thin LLM wrapper: the LLM judgment is one step inside a larger consensus + deterministic-gate + refusal design, and the contract is explicit about when it refuses to decide.

## Tests & verification

- **On-chain integration test, v1.0.0 (Studionet) - PASSED 2026-12-17:**
  `tests/integration/test_consensus_factchecker.py` (run with
  `gltest tests/integration/ -v -s --network studionet`; full log:
  `tests/integration/run_v100.log`; 2 passed in 163s). Fresh checker
  `0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79`, deploy tx
  `0x3edd1f800b4c7dd909d2dc94150e75aed6cb4cd5c7732e917ecdb55fdedc5c09`,
  evidence Wikipedia + BBC (`https://en.wikipedia.org/wiki/2022_FIFA_World_Cup_final`,
  `https://www.bbc.com/sport/football/63967435`):
  - **(a) TRUE claim verifies TRUE:** "Argentina beat France in the 2022 FIFA World Cup final", submit tx
    `0xcc338512dc38104b7f36ae3509bd029163e174e0236f24ca938b2fa803b04f3e`,
    verify tx
    `0x5835d2366e8d574dc217d4a15fd0ca428820b8988b1dec121bc5d25c31f03420`,
    settled **TRUE with confidence 920/1000 (dissensus 80)**.
  - **(b) FALSE claim verifies FALSE:** "France beat Argentina in the 2022 FIFA World Cup final", submit tx
    `0xb65a1c8db4d26391c0d3c51eefe93258b4ad10363e8b31b816d5fb560c017872`,
    verify tx
    `0x09977211b960e84716c06aec2e194b069fd99de39ed242703742c68f4b4851a5`,
    settled **FALSE with confidence 900/1000 (dissensus 100)**.
  - **(c) Re-verify fails:** a second `verify()` on the settled claim 0 reverted (GenVM result ERROR, tx
    `0x53586db9254532e0623cfe7220fa83fd1e8af06ec9bff5705faca3756ec05958`),
    verdict unchanged.
  - **(d) Registration validation (on-chain):** a deploy of a second checker
    `0xcE2D9b484E92854CC748fFD7367d1951f067F414` confirmed that
    `submit_claim` with 1 evidence URL fails and with an empty claim fails,
    with the claim count staying at 0.
- **Offline mirror tests - 17 passing:** `tests/test_verification_gate.py`
  mirrors the deterministic verification gate in plain Python (abstain
  gate, boundary at exactly the threshold, dissensus, contested band,
  registration rules including trimmed-URL deduplication,
  verify-exactly-once). Run with
  `python3 tests/test_verification_gate.py`.
- **Follow-up claims on the same deployment, v1.0.1 (Studionet) -
  PASSED 2026-12-17:** no redeploy; the existing contract
  `0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79` was extended with claims
  in non-sports domains. Tests:
  `tests/integration/test_followup_claims_v101.py` (run 1, log
  `run_v101.log`), `test_followup_claims_v101b.py` (run 2, log
  `run_v101b.log`), `test_followup_claims_v101c.py` (run 3, log
  `run_v101c.log`):
  - **(e) TRUE, general knowledge:** "Water boils at 100 degrees
    Celsius at sea level" (Wikipedia Boiling point + Britannica
    boiling-point), claim 2, submit tx
    `0x3dd0dc708d2cb2a94b2956031d93cb88750eacc62f51053cef1a1e210ccd38ef`,
    verify tx
    `0xc571ba3e64e6424a4e9d6d7239f8e64559f43734193de808fdad1c063043fa59`,
    settled **TRUE with confidence 850/1000 (dissensus 150)**.
  - **(f) UNVERIFIED, classic myth - an honest miss:** "The Great Wall
    of China is visible from the Moon with the naked eye" (Wikipedia
    Great Wall of China + Scientific American), claim 3, submit tx
    `0x27c41e24851374cc7a312e1d6f6af09afa8fef0f9ff6cc3d8e389cccc892402a`,
    verify tx
    `0x390a13a7da6eb3a3436613b6170333b5e5ee330c2998d165a472f00ca4b5c149`,
    settled **UNVERIFIED with confidence 50/1000 (dissensus 950)**
    instead of the expected FALSE. The deciding passage in the
    Wikipedia article sits deep in the page, beyond the 3000-character
    snippet the contract reads per source, and the Scientific American
    page yielded no usable text to the validators, so the evidence the
    validators actually saw was effectively silent on the Moon claim.
    That is the first live UNVERIFIED proof, and a real limitation is
    documented in the README: evidence is the first 3000 characters of
    each source.
  - **(g) FALSE, physics:** "Water boils at 50 degrees Celsius at sea
    level" (same two sources as claim 2, where the refutation is in the
    first lines of both pages), claim 4, submit tx
    `0x8efdb921348f4a50ebe43d97b92599fabf1093a5e370236080cbb96f86408059`,
    verify tx
    `0x360cd8dd12fe109b591812afc35cfe9fa8f4636dfc3cd6380d1908e53a5fab24`,
    settled **FALSE with confidence 900/1000 (dissensus 100)**.
  - **(h) UNVERIFIED, subjective:** "The 2022 FIFA World Cup final was
    the greatest football match ever played" (Wikipedia + BBC), claim 5.
    "Greatest" is a value judgment with no objective determination, and
    the sources report the match without ranking it, so the verdict
    must be UNVERIFIED. Verify tx
    `0x0d37492f7aad058f653643c6f6a24d55a6ce0110c1318cf96520f8b0d77ef93d`,
    settled **UNVERIFIED with confidence 100/1000 (dissensus 900)**;
    `is_verified(5)` is false. The submit tx for claim 5 was sent by
    the run-2 process, which outlived its session after a service
    restart, and its hash was not captured in any log; the claim itself
    was read back live from the contract (exact text, URLs, verdict,
    confidence) to confirm it.
  - Final live state, read back from the contract: 6 claims - TRUE
    920, FALSE 900, TRUE 850, UNVERIFIED 50, FALSE 900, UNVERIFIED 100.
- **Follow-up claim, v1.0.2 (Studionet) - PASSED 2026-12-17:** no
  redeploy; the existing contract
  `0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79` was extended with one
  claim in a new domain, geography. Test:
  `tests/integration/test_followup_claims_v102.py` (log
  `run_v102.log`; 1 passed in 62s):
  - **(i) TRUE, geography:** "Mount Everest is the highest mountain
    on Earth above sea level" (Wikipedia Mount Everest + Britannica
    Mount Everest; both state the deciding fact in their opening
    lines - Wikipedia ranks its elevation 1st, Britannica calls it
    "the highest mountain in the world"), claim 6, submit tx
    `0x767aaa550b1f63266621b2ba135f4708d2f05bf38587e9786c62d3c1644dfc31`,
    verify tx
    `0xa4e753c205afbc2c751cd50d3773c5303aa41d35421cb642f7e93231c9ba7313`,
    settled **TRUE with confidence 900/1000 (dissensus 100)**;
    `is_verified(6)` is true. Tx hashes are from gltest receipts plus
    a live contract state read; the Studio Explorer page cache was
    still stale (crawled 13:18 UTC, showing only the first 6
    transactions), so the new txs could not be re-checked in the
    explorer UI.
  - Final live state, read back from the contract: 7 claims - TRUE
    920, FALSE 900, TRUE 850, UNVERIFIED 50, FALSE 900, UNVERIFIED
    100, TRUE 900.
- **Dedup fix, v1.1.0 (Studionet) - PASSED 2026-12-19:** a FRESH
  deployment, because the v1.0.2 contract is immutable. Test:
  `tests/integration/test_v110_dedup.py` (run with
  `gltest tests/integration/test_v110_dedup.py -v -s --network studionet`;
  full log: `tests/integration/run_v110.log`; 1 passed in 101s).
  Fresh checker `0x81526A157C22E5131a844014d375785D991F6Cd3`, deploy tx
  `0x09d7a622dd91b7d4299e6517cbe1dfa82c2858eafecfdbf7c8132a2133dd1c58`
  (verified live on the explorer: FINALIZED, SUCCESS, Accepted).
  The steward's attack was reproduced on the new contract with the
  Wikipedia Mount Everest page:
  - **(j1) Exact duplicate REVERTS:** `submit_claim` with
    `https://en.wikipedia.org/wiki/Mount_Everest` twice, tx
    `0x7127a363a03d0e768775670e4b958a7a611109e5aaec0cd327e0a99219a6fefe`,
    GenVM result ERROR on the explorer, claim count stayed at 0.
  - **(j2) Whitespace-variant duplicate REVERTS:** the same URL twice,
    second copy with leading/trailing spaces, tx
    `0x2e362ae73cc66b4f2e8609e69f415666fc82f9ab8133506c73725699448e67d7`,
    GenVM result ERROR on the explorer, claim count stayed at 0.
  - **(j3) Two DISTINCT URLs still work:** "Mount Everest is the
    highest mountain on Earth above sea level" (Wikipedia Mount
    Everest + Britannica Mount Everest), claim 0, submit tx
    `0x66e791676f6091cb1d261c02d96458586471b73bdbdeff0b6c93203f39596f74`,
    verify tx
    `0xa3338c8e92ff335098b7acdef23b84148fc1496d6bbe093e2f015d8b03ed5b29`,
    settled **TRUE with confidence 1000/1000 (dissensus 0)**;
    `is_verified(0)` is true. Both txs show SUCCESS on the explorer.
  - **(j4) Three URLs with one duplicate are stored as 2 distinct:**
    claim 1, submit tx
    `0xb3788de0405f8a88aaac0c02a411118434fa4bfb278f68ecf260759710fbf75e`
    (SUCCESS on the explorer), stored `evidence_urls` read back live
    as exactly
    `https://en.wikipedia.org/wiki/Mount_Everest,https://www.britannica.com/place/Mount-Everest`.
- **Patterns & attribution:** the design adapts patterns from
  [Penumbra](https://github.com/luch91/penumbra) (MIT) by luch91 -
  read-only reference, not a fork: the confidence-scored abstain gate and
  guarded per-source fetch from `RealitySettledMarket`, and the
  dissensus-as-measurement idea from `DissensusOracle`. The implementation
  here is original. It uses the same pinned `py-genlayer` dependency and
  the same comparative-equivalence principle family as other GenLayer
  contracts, including the sibling
  [PredictionMarket](https://github.com/koplokoplokoplo/genlayer-prediction-market-resolver)
  (accepted, contribution type 52); the code, state design, and money
  model are original to this contract - see "How this differs from
  PredictionMarket" above.
- **Known lesson documented in the repo:** any `#` comment line between
  the `Depends` header and `from genlayer import *` makes GenVM reject the
  contract as `invalid_contract runner malformed` - documentation lives in
  a module docstring after the imports. Studionet deploys also need an
  explicit fee preset (~0.1 GEN/tx, `tests/integration/fees.json`) or they
  revert with `FeesDistributionMissing`.

## How to use it (for builders)

```python
checker = ConsensusFactChecker()  # defaults: threshold 600, tolerance 250
claim_id = checker.submit_claim(
    "Argentina beat France in the 2022 FIFA World Cup final",
    "https://en.wikipedia.org/wiki/2022_FIFA_World_Cup_final,https://www.bbc.com/sport/football/63967435",
)
verdict = checker.verify(claim_id)  # -> "TRUE" / "FALSE" / "UNVERIFIED"
checker.is_verified(claim_id)      # True only for a definite TRUE/FALSE
```

Deploy with [GenLayer Studio](https://studio.genlayer.com) (paste
`contracts/consensus_factchecker.py` as a new Intelligent Contract) or the
GenLayer CLI.

## Checklist for the submitter

- [ ] Title, summary, and repo link above pasted into the Portal form
- [ ] Portal Notes (<=1000 chars) above pasted into Notes/Description
- [ ] Contract address `0x81526A157C22E5131a844014d375785D991F6Cd3` (Studionet, v1.1.0) linked
- [ ] "How consensus is used" section included (reviewers look for this)
- [ ] Test evidence linked (`tests/integration/`, on-chain runs 2026-12-17 and 2026-12-19, `tests/integration/run_v100.log`, `run_v101.log`, `run_v101b.log`, `run_v101c.log`, `run_v102.log`, `run_v110.log`)
