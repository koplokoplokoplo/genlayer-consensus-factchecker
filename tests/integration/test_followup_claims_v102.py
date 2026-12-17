"""NOTE: one-shot script against the live deployment at the state it expected (6 settled claims); not re-runnable after claim 6 settles. The run log (run_v102.log) is the record of what actually happened.

Follow-up run 4 on the EXISTING Studionet deployment - v1.0.2.

Run with: gltest tests/integration/test_followup_claims_v102.py -v -s --network studionet

State before this run:
  claim 0: TRUE, 920/1000 (Argentina beat France, 2022 final)
  claim 1: FALSE, 900/1000 (France beat Argentina, 2022 final)
  claim 2: TRUE, 850/1000 (water boils at 100 C at sea level)
  claim 3: UNVERIFIED, 50/1000 (Great Wall visible from the Moon)
  claim 4: FALSE, 900/1000 (water boils at 50 C at sea level)
  claim 5: UNVERIFIED, 100/1000 (greatest football match ever)

This run adds one claim in a NEW domain, geography:
  6. TRUE, geography: "Mount Everest is the highest mountain on Earth
     above sea level" - Wikipedia infobox ranks its elevation 1st and
     Britannica states "Mount Everest is the highest mountain in the
     world" in its opening lines, so the deciding fact appears early
     in both sources. Recorded honestly whatever it returns.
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

EVEREST_CLAIM = "Mount Everest is the highest mountain on Earth above sea level"
EVEREST_URLS = (
    "https://en.wikipedia.org/wiki/Mount_Everest,"
    "https://www.britannica.com/place/Mount-Everest"
)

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


@pytest.mark.integration
def test_followup_run4_everest_claim():
    factory = get_contract_factory("ConsensusFactChecker")
    deployer = get_default_account()
    contract = factory.build_contract(
        contract_address=CONTRACT_ADDRESS, account=deployer
    )
    print(f"\nAttached to existing ConsensusFactChecker at {CONTRACT_ADDRESS}")

    assert contract.count(args=[]).call() == 6
    assert contract.get_verdict(args=[0]).call() == "TRUE"
    assert contract.get_verdict(args=[1]).call() == "FALSE"
    assert contract.get_verdict(args=[2]).call() == "TRUE"
    assert contract.get_verdict(args=[3]).call() == "UNVERIFIED"
    assert contract.get_verdict(args=[4]).call() == "FALSE"
    assert contract.get_verdict(args=[5]).call() == "UNVERIFIED"

    receipt = contract.submit_claim(args=[EVEREST_CLAIM, EVEREST_URLS]).transact(
        fees=FEES, wait_interval=10000, wait_retries=30
    )
    assert tx_execution_succeeded(receipt), f"submit Everest failed: {receipt}"
    claim_id = contract.count(args=[]).call() - 1
    assert claim_id == 6, f"expected claim id 6, got {claim_id}"
    print(f"submit_claim TRUE-everest (id {claim_id}) tx: {_tx_hash(receipt)}")

    receipt = contract.verify(args=[claim_id]).transact(
        fees=FEES, wait_interval=10000, wait_retries=90
    )
    assert tx_execution_succeeded(receipt), f"verify Everest failed: {receipt}"
    print(f"verify TRUE-everest (id {claim_id}) tx: {_tx_hash(receipt)}")

    status = _wait_until_verified(contract, claim_id)
    print(f"\nClaim {claim_id} settled (TRUE-everest): {json.dumps(status, indent=2)}")
    assert status["verdict"] in ("TRUE", "FALSE", "UNVERIFIED")
    assert 0 <= status["confidence_milli"] <= 1000
    assert status["dissensus_milli"] == 1000 - status["confidence_milli"]
    # Recorded honestly: the expected verdict is TRUE with high confidence,
    # but the test only asserts the invariants, not the verdict itself,
    # so a miss is reported rather than hidden.
    if status["verdict"] == "TRUE":
        assert status["confidence_milli"] >= 600
        assert contract.is_verified(args=[claim_id]).call() is True
        print("Everest claim verified TRUE on-chain.")
    else:
        print(
            f"Everest claim did NOT return TRUE: "
            f"{status['verdict']} ({status['confidence_milli']}/1000)."
        )
