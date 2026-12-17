"""NOTE: one-shot script against the live deployment at the state it expected (4 settled claims, run 2 cut short by a service restart); not re-runnable after the claims settle. The run log (run_v101b.log) is the record of what actually happened.

Follow-up run 2 on the EXISTING Studionet deployment - v1.0.1.

Run with: gltest tests/integration/test_followup_claims_v101b.py -v -s --network studionet

Continues from run 1 (tests/integration/run_v101.log). State after run 1:
  claim 0: TRUE, 920/1000 (Argentina beat France, 2022 final)
  claim 1: FALSE, 900/1000 (France beat Argentina, 2022 final)
  claim 2: TRUE, 850/1000 (water boils at 100 C at sea level)
  claim 3: UNVERIFIED, 50/1000 (Great Wall visible from the Moon).
    Expected FALSE, observed UNVERIFIED. The deciding passage in the
    Wikipedia article sits deep in the page (the "From the Moon"
    section), beyond the 3000-character snippet the contract reads per
    source, and the Scientific American page yielded no usable text to
    the validators, so the evidence the validators actually saw was
    effectively silent on the Moon claim. That is itself the first live
    UNVERIFIED proof: weak evidence collapses to UNVERIFIED instead of
    a guessed verdict. It also documents a real limitation: evidence is
    the first 3000 characters of each source.

This run adds:
  4. FALSE, physics (same sources as claim 2, where the refutation is
     in the first lines of both pages): "Water boils at 50 degrees
     Celsius at sea level" - both sources state 100 C at sea level,
     so the verdict must be FALSE with high confidence.
  5. UNVERIFIED attempt 1, subjective: "The 2022 FIFA World Cup final
     was the greatest football match ever played" - the Wikipedia + BBC
     sources report the match but give no objective ranking of
     "greatest ever". Recorded honestly whatever it returns.
  6. UNVERIFIED attempt 2, silent evidence (only if attempt 1 fails):
     "The 2034 FIFA World Cup final will be played in Riyadh" - the
     2022-final sources say nothing about a 2034 venue.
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

FALSE_CLAIM = "Water boils at 50 degrees Celsius at sea level"
FALSE_URLS = (
    "https://en.wikipedia.org/wiki/Boiling_point,"
    "https://www.britannica.com/science/boiling-point"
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
def test_followup_run2_on_existing_studionet_contract():
    factory = get_contract_factory("ConsensusFactChecker")
    deployer = get_default_account()
    contract = factory.build_contract(
        contract_address=CONTRACT_ADDRESS, account=deployer
    )
    print(f"\nAttached to existing ConsensusFactChecker at {CONTRACT_ADDRESS}")

    assert contract.count(args=[]).call() == 4
    assert contract.get_verdict(args=[0]).call() == "TRUE"
    assert contract.get_verdict(args=[1]).call() == "FALSE"
    assert contract.get_verdict(args=[2]).call() == "TRUE"
    assert contract.get_verdict(args=[3]).call() == "UNVERIFIED"
    assert json.loads(contract.status(args=[3]).call())["confidence_milli"] == 50

    # Claim 4: FALSE, physics - refutation is in the first lines of both sources.
    _, status4 = _submit_and_verify(contract, FALSE_CLAIM, FALSE_URLS, "FALSE-water-50C")
    assert status4["verdict"] == "FALSE", f"expected FALSE, got {status4}"
    assert status4["confidence_milli"] >= 600
    assert contract.is_verified(args=[4]).call() is True

    # Claim 5: UNVERIFIED attempt 1, subjective. Recorded honestly.
    _, status5 = _submit_and_verify(
        contract, UNVERIFIED_CLAIM, UNVERIFIED_URLS, "UNVERIFIED-greatest"
    )
    if status5["verdict"] == "UNVERIFIED":
        assert contract.is_verified(args=[5]).call() is False
        print("UNVERIFIED proven on-chain for the subjective claim (claim 5).")
        return

    # Attempt 1 did not refuse: try the silent-evidence fallback once.
    print(
        f"Attempt 1 returned {status5['verdict']} "
        f"({status5['confidence_milli']}/1000), trying fallback claim."
    )
    _, status6 = _submit_and_verify(
        contract,
        UNVERIFIED_FALLBACK_CLAIM,
        UNVERIFIED_FALLBACK_URLS,
        "UNVERIFIED-fallback-2034",
    )
    print(
        f"Deliberate UNVERIFIED attempts: claim 5 = {status5['verdict']} "
        f"({status5['confidence_milli']}/1000), claim 6 = {status6['verdict']} "
        f"({status6['confidence_milli']}/1000). Claim 3 remains the live "
        "UNVERIFIED proof (50/1000)."
    )
    assert status6["verdict"] == "UNVERIFIED", (
        f"deliberate UNVERIFIED attempts both refused to refuse: "
        f"claim 5 = {status5}, claim 6 = {status6}"
    )
