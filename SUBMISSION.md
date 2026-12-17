# Submission Draft - GenLayer Contribution Type 52: Intelligent Contracts

> Category: contribution-type/52 "Intelligent Contracts".

## Portal Notes (<=1000 chars)

ConsensusFactChecker is a reusable GenLayer oracle that checks a factual claim against 2-8 web sources via LLM consensus. Validators independently fetch every source and judge TRUE or FALSE with a confidence score; consensus requires agreement on both the verdict and the confidence. A deterministic gate records TRUE/FALSE only above a 600/1000 confidence threshold, otherwise UNVERIFIED, so it refuses to guess on conflicting, silent, or weak evidence. Dissensus is recorded on-chain so downstream contracts can refuse close calls. No money, no payable methods, a pure primitive other builders can reuse. Verified on Studionet: a true claim settled TRUE and a false claim settled FALSE, both with high confidence. Repo and live contract linked in evidence.

(758 characters)

## Title

**ConsensusFactChecker - a web-evidence oracle that refuses to guess**

## One-line summary

A reusable GenLayer Intelligent Contract that checks a factual claim against real-world web evidence, and records UNVERIFIED rather than guessing when the evidence is weak, conflicting, or silent.

## Repository

https://github.com/koplokoplokoplo/genlayer-consensus-factchecker

## Live deployment (Studionet, chain 61999)

- Contract: `0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79`
- Explorer: https://explorer-studio.genlayer.com/address/0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79
- Deploy tx: `0x3edd1f800b4c7dd909d2dc94150e75aed6cb4cd5c7732e917ecdb55fdedc5c09`
- Source: `contracts/consensus_factchecker.py` (v1.0.0, genlayer-py)

## The problem

Any app that acts on a real-world fact - a news claim, a sports result, an official tally - needs an oracle it can trust, and a fact-checker that guesses is worse than no fact-checker. A plain smart contract cannot read the web at all, so builders either trust a centralized checker or hard-code answers. A thin LLM wrapper is no better: one model, one fetch, one confident-sounding answer, with no way to tell how contested that answer was.

## What this contract does

Anyone registers a claim with the evidence that should decide it, then anyone verifies it:

1. `submit_claim(claim, evidence_urls)` registers a claim with 2–8 comma-separated source URLs (at least two independent sources, so one dead link or biased page cannot decide a claim alone). It returns the claim id.
2. `verify(claim_id)` settles the claim exactly once. Validators independently fetch every source URL and judge whether the claim is **TRUE** or **FALSE**, reporting a **confidence** in how strongly the sources determine that answer.
3. A deterministic gate decides: a TRUE/FALSE whose confidence clears the abstain threshold (default 600/1000) is recorded that way. Anything else - an UNCLEAR verdict or low confidence - collapses to **UNVERIFIED**.
4. The verdict is exposed to any downstream contract or app through `get_verdict()`, `is_verified()`, `is_contested()`, `status()`, and `get()`.

No money is involved: there are no payable methods, no stakes, no payouts. This is a pure oracle primitive.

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
- **Offline mirror tests - 12 passing:** `tests/test_verification_gate.py`
  mirrors the deterministic verification gate in plain Python (abstain
  gate, boundary at exactly the threshold, dissensus, contested band,
  registration rules, verify-exactly-once). Run with
  `python3 tests/test_verification_gate.py`.
- **Patterns & attribution:** the design adapts patterns from
  [Penumbra](https://github.com/luch91/penumbra) (MIT) by luch91 -
  read-only reference, not a fork: the confidence-scored abstain gate and
  guarded per-source fetch from `RealitySettledMarket`, and the
  dissensus-as-measurement idea from `DissensusOracle`. The implementation
  here is original. It also reuses the proven structure of the sibling
  contract
  [PredictionMarket](https://github.com/koplokoplokoplo/genlayer-prediction-market-resolver)
  (accepted, contribution type 52): the same pinned `py-genlayer`
  dependency, the same comparative-equivalence consensus shape keyed on
  verdict plus confidence, the same deterministic gate with a
  post-consensus re-check, and the same Studionet fee preset.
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
- [ ] Contract address `0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79` (Studionet, v1.0.0) linked
- [ ] "How consensus is used" section included (reviewers look for this)
- [ ] Test evidence linked (`tests/integration/`, on-chain run 2026-12-17, `tests/integration/run_v100.log`)
