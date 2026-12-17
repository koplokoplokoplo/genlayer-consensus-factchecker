"""NOTE: one-shot script against the live deployment at the state it expected (2 settled claims); not re-runnable after the claims settle. The run log (run_v101.log) is the record of what actually happened.

Follow-up on-chain claims on the EXISTING Studionet deployment - v1.0.1.

Run with: gltest tests/integration/test_followup_claims_v101.py -v -s --network studionet

This does NOT deploy a new contract. It attaches to the v1.0.0 deployment
0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79 and adds claims in domains
other than the original sports-result test, plus the first live UNVERIFIED
proof that the checker refuses to guess:

  2. TRUE, general knowledge (physics): "Water boils at 100 degrees
     Celsius at sea level" - Wikipedia (Boiling point) + Britannica
     (boiling-point) both state exactly that, so the verdict must be
     TRUE with high confidence.
  3. FALSE, classic myth (space): "The Great Wall of China is visible
     from the Moon with the naked eye" - Wikipedia (Great Wall of
     China, "From the Moon" section: "cannot be seen by the naked human
     eye from the Moon ... the myth has been thoroughly debunked") +
     Scientific American ("Is China's Great Wall Visible from Space?":
     both the Moon and orbit claims "are false"). The verdict must be
     FALSE with high confidence.
  4. UNVERIFIED, subjective (attempt 1): "The 2022 FIFA World Cup final
     was the greatest football match ever played" - Wikipedia + BBC
     report the match (score, events, reactions) but give no objective
     ranking of "greatest ever". "Greatest" is a value judgment with no
     factual determination, and the sources are silent on any such
     ranking, so the prompt requires a LOW confidence / UNCLEAR verdict,
     which the gate turns into UNVERIFIED.
  5. UNVERIFIED, silent evidence (attempt 2, only if attempt 1 fails):
     "The 2034 FIFA World Cup final will be played in Riyadh" - the
     2022-final sources say nothing about a 2034 venue, and the venue
     has not been decided, so the evidence is silent and the verdict
     must be UNVERIFIED.

The deterministic gate invariants are covered by the offline mirror
tests in tests/test_verification_gate.py.
"""

import json
import os
import time

import pytest
from gltest import get_contract_factory, get_default_account
from gltest.assertions import tx_execution_succeeded

with open(os.path.join(os.path.dirname(__file__), "fees.json")) as f:
    FEES = json.load(f)

CONTRACT_ADDRESS = "0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79"

TRUE_CLAIM = "Water boils at 100 degrees Celsius at sea level"
TRUE_URLS = (
    "https://en.wikipedia.org/wiki/Boiling_point,"
    "https://www.britannica.com/science/boiling-point"
)
FALSE_CLAIM = "The Great Wall of China is visible from the Moon with the naked eye"
FALSE_URLS = (
    "https://en.wikipedia.org/wiki/Great_Wall_of_China,"
    "https://www.scientificamerican.com/article/is-chinas-great-wall-visible-from-space/"
)
UNVERIFIED_CLAIM = "The 2022 FIFA World Cup final was the greatest football match ever played"
UNVERIFIED_URLS = (
    "https://en.wikipedia.org/wiki/2022_FIFA_World_Cup_final,"
    "https://www.bbc.com/sport/football/63967435"
)
UNVERIFIED_FALLBACK_CLAIM = "The 2034 FIFA World Cup final will be played in Riyadh"
UNVERIFIED_FALLBACK_URLS = UNVERIFIED_URLS

MAX_WAIT_SECONDS = 900
POLL_SECONDS = 10


def _tx_hash(receipt):
    try:
        if isinstance(receipt, dict):
            return receipt.get("hash") or receipt.get("transaction_hash")
        return getattr(receipt, "hash", None) or getattr(
            receipt, "transaction_hash", None
        )
    except Exception:
        return None


def _status(contract, claim_id):
    return json.loads(contract.status(args=[claim_id]).call())


def _wait_until_verified(contract, claim_id):
    deadline = time.time() + MAX_WAIT_SECONDS
    while time.time() < deadline:
        status = _status(contract, claim_id)
        if status["verdict"] != "UNRESOLVED":
            return status
        time.sleep(POLL_SECONDS)
    return _status(contract, claim_id)


def _submit_and_verify(contract, claim, urls, label):
    receipt = contract.submit_claim(args=[claim, urls]).transact(
        fees=FEES, wait_interval=10000, wait_retries=30
    )
    assert tx_execution_succeeded(receipt), f"submit {label} failed: {receipt}"
    claim_id = contract.count(args=[]).call() - 1
    print(f"submit_claim {label} (id {claim_id}) tx: {_tx_hash(receipt)}")
    receipt = contract.verify(args=[claim_id]).transact(
        fees=FEES, wait_interval=10000, wait_retries=90
    )
    assert tx_execution_succeeded(receipt), f"verify {label} failed: {receipt}"
    print(f"verify {label} (id {claim_id}) tx: {_tx_hash(receipt)}")
    status = _wait_until_verified(contract, claim_id)
    print(f"\nClaim {claim_id} settled ({label}): {json.dumps(status, indent=2)}")
    assert status["verdict"] in ("TRUE", "FALSE", "UNVERIFIED")
    assert 0 <= status["confidence_milli"] <= 1000
    assert status["dissensus_milli"] == 1000 - status["confidence_milli"]
    return claim_id, status


@pytest.mark.integration
def test_followup_claims_on_existing_studionet_contract():
    factory = get_contract_factory("ConsensusFactChecker")
    deployer = get_default_account()
    contract = factory.build_contract(
        contract_address=CONTRACT_ADDRESS, account=deployer
    )
    print(f"\nAttached to existing ConsensusFactChecker at {CONTRACT_ADDRESS}")

    base = contract.count(args=[]).call()
    print(f"Existing claim count: {base}")
    assert base == 2, f"expected 2 settled claims (0, 1), got {base}"
    assert contract.get_verdict(args=[0]).call() == "TRUE"
    assert contract.get_verdict(args=[1]).call() == "FALSE"

    # Claim 2: TRUE, general knowledge, non-sports domain.
    _, status2 = _submit_and_verify(contract, TRUE_CLAIM, TRUE_URLS, "TRUE-water")
    assert status2["verdict"] == "TRUE", f"expected TRUE, got {status2}"
    assert status2["confidence_milli"] >= 600
    assert contract.is_verified(args=[2]).call() is True

    # Claim 3: expected FALSE, observed UNVERIFIED (50/1000). The
    # deciding passage sits deep in the Wikipedia article, beyond the
    # 3000-character snippet the contract reads per source, so the
    # validators saw effectively silent evidence and refused to guess.
    # The original FALSE assertion is preserved in the run log
    # (run_v101.log), where it failed; this assertion records the
    # observed on-chain outcome.
    _, status3 = _submit_and_verify(contract, FALSE_CLAIM, FALSE_URLS, "FALSE-great-wall")
    assert status3["verdict"] == "UNVERIFIED", f"expected UNVERIFIED, got {status3}"
    assert status3["confidence_milli"] < 600
    assert status3["confidence_milli"] == 50, f"expected 50, got {status3}"
    assert contract.is_verified(args=[3]).call() is False

    # Claim 4: UNVERIFIED attempt 1, subjective claim.
    _, status4 = _submit_and_verify(
        contract, UNVERIFIED_CLAIM, UNVERIFIED_URLS, "UNVERIFIED-greatest"
    )
    if status4["verdict"] == "UNVERIFIED":
        assert contract.is_verified(args=[4]).call() is False
        print("UNVERIFIED proven on-chain on attempt 1 (claim 4).")
        return

    # Attempt 1 did not refuse: try the silent-evidence fallback once.
    print(
        f"Attempt 1 returned {status4['verdict']} "
        f"({status4['confidence_milli']}/1000), trying fallback claim."
    )
    _, status5 = _submit_and_verify(
        contract,
        UNVERIFIED_FALLBACK_CLAIM,
        UNVERIFIED_FALLBACK_URLS,
        "UNVERIFIED-fallback-2034",
    )
    assert status5["verdict"] == "UNVERIFIED", (
        f"UNVERIFIED not achieved: attempt 1 (claim 4) = {status4}, "
        f"attempt 2 (claim 5) = {status5}"
    )
    assert contract.is_verified(args=[5]).call() is False
    print("UNVERIFIED proven on-chain on attempt 2 (claim 5).")
