"""On-chain integration tests - require GenLayer Studionet.

Run with: gltest tests/integration/ -v -s --network studionet

These exercise the full consensus pipeline on the hosted Studionet: a real
deploy, real claims, a real outbound fetch of the evidence sources, a
real LLM judgment, and equivalence-principle agreement across validators.

Two claims, both settled historical facts with the same two sources
(Wikipedia + BBC), so the expected verdicts are known in advance:
  1. TRUE claim: "Argentina beat France in the 2022 FIFA World Cup
     final" - the sources say exactly that, so the verdict must be TRUE
     with high confidence.
  2. FALSE claim: "France beat Argentina in the 2022 FIFA World Cup
     final" - the same sources contradict it, so the verdict must be
     FALSE with high confidence.

The test asserts the *mechanism* as well as the verdicts: each claim
must reach a terminal verdict (TRUE / FALSE / UNVERIFIED), the recorded
confidence must be consistent with the dissensus signal, a verified
claim cannot be verified twice, and the constructor / registration
validation rejects bad input. The deterministic gate invariants are
covered exhaustively by the fast offline mirror tests in
tests/test_verification_gate.py, which don't need a network.
"""

import json
import os
import time

import pytest
from gltest import get_contract_factory, get_default_account
from gltest.assertions import tx_execution_succeeded

# Studionet requires an explicit fee preset: a bare write reverts with
# FeesDistributionMissing. The preset below was estimated with genlayer-js
# estimateTransactionFees({numOfInitialValidators: 3}) against Studionet
# (feeValue 100000000000010352, ~0.1 GEN per tx).
with open(os.path.join(os.path.dirname(__file__), "fees.json")) as f:
    FEES = json.load(f)

TRUE_CLAIM = "Argentina beat France in the 2022 FIFA World Cup final"
FALSE_CLAIM = "France beat Argentina in the 2022 FIFA World Cup final"
EVIDENCE_URLS = (
    "https://en.wikipedia.org/wiki/2022_FIFA_World_Cup_final,"
    "https://www.bbc.com/sport/football/63967435"
)
MAX_WAIT_SECONDS = 900
POLL_SECONDS = 10


def _tx_hash(receipt):
    """Best-effort extraction of a tx hash from a gltest receipt."""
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
def test_verify_true_and_false_claims_on_studionet():
    factory = get_contract_factory("ConsensusFactChecker")
    deployer = get_default_account()

    contract = factory.deploy(
        args=[],
        account=deployer,
        fees=FEES,
    )
    address = contract.address
    print(f"\nDeployed ConsensusFactChecker v1.0.0 at {address} on Studionet")

    assert contract.count(args=[]).call() == 0

    # Register the TRUE claim.
    receipt = contract.submit_claim(args=[TRUE_CLAIM, EVIDENCE_URLS]).transact(
        fees=FEES, wait_interval=10000, wait_retries=30
    )
    assert tx_execution_succeeded(receipt)
    print(f"submit_claim TRUE tx: {_tx_hash(receipt)}")
    assert contract.count(args=[]).call() == 1
    assert contract.get_verdict(args=[0]).call() == "UNRESOLVED"

    # Register the FALSE claim.
    receipt = contract.submit_claim(args=[FALSE_CLAIM, EVIDENCE_URLS]).transact(
        fees=FEES, wait_interval=10000, wait_retries=30
    )
    assert tx_execution_succeeded(receipt)
    print(f"submit_claim FALSE tx: {_tx_hash(receipt)}")
    assert contract.count(args=[]).call() == 2

    # Verify claim 0: the sources say Argentina won, so TRUE.
    receipt = contract.verify(args=[0]).transact(
        fees=FEES, wait_interval=10000, wait_retries=90
    )
    assert tx_execution_succeeded(receipt)
    print(f"verify TRUE-claim tx: {_tx_hash(receipt)}")
    status0 = _wait_until_verified(contract, 0)
    print(f"\nClaim 0 settled: {json.dumps(status0, indent=2)}")
    assert status0["verdict"] in ("TRUE", "FALSE", "UNVERIFIED")
    assert 0 <= status0["confidence_milli"] <= 1000
    assert status0["dissensus_milli"] == 1000 - status0["confidence_milli"]
    assert status0["verdict"] == "TRUE", f"expected TRUE, got {status0}"
    assert status0["confidence_milli"] >= 600
    assert contract.is_verified(args=[0]).call() is True

    # A settled claim cannot be verified twice.
    reverify_failed = False
    try:
        receipt = contract.verify(args=[0]).transact(
            fees=FEES, wait_interval=10000, wait_retries=30
        )
        reverify_failed = not tx_execution_succeeded(receipt)
    except Exception as e:
        reverify_failed = True
        print(f"Re-verify raised as expected: {str(e)[:300]}")
    assert reverify_failed, "verify() on a settled claim must fail"

    # Verify claim 1: the same sources contradict it, so FALSE.
    receipt = contract.verify(args=[1]).transact(
        fees=FEES, wait_interval=10000, wait_retries=90
    )
    assert tx_execution_succeeded(receipt)
    print(f"verify FALSE-claim tx: {_tx_hash(receipt)}")
    status1 = _wait_until_verified(contract, 1)
    print(f"\nClaim 1 settled: {json.dumps(status1, indent=2)}")
    assert status1["verdict"] in ("TRUE", "FALSE", "UNVERIFIED")
    assert 0 <= status1["confidence_milli"] <= 1000
    assert status1["dissensus_milli"] == 1000 - status1["confidence_milli"]
    assert status1["verdict"] == "FALSE", f"expected FALSE, got {status1}"
    assert status1["confidence_milli"] >= 600
    assert contract.is_verified(args=[1]).call() is True


@pytest.mark.integration
def test_registration_rejects_bad_input():
    factory = get_contract_factory("ConsensusFactChecker")
    deployer = get_default_account()
    contract = factory.deploy(
        args=[],
        account=deployer,
        fees=FEES,
    )
    print(f"\nDeployed second ConsensusFactChecker at {contract.address} on Studionet")

    # One evidence URL is not enough: at least two independent sources.
    one_url_failed = False
    try:
        receipt = contract.submit_claim(
            args=["Some claim", "https://en.wikipedia.org/wiki/2022_FIFA_World_Cup_final"]
        ).transact(fees=FEES, wait_interval=10000, wait_retries=30)
        one_url_failed = not tx_execution_succeeded(receipt)
    except Exception as e:
        one_url_failed = True
        print(f"One-URL submit failed as expected: {str(e)[:300]}")
    assert one_url_failed, "submit_claim with 1 URL must fail"
    assert contract.count(args=[]).call() == 0

    # An empty claim is rejected.
    empty_failed = False
    try:
        receipt = contract.submit_claim(args=["", EVIDENCE_URLS]).transact(
            fees=FEES, wait_interval=10000, wait_retries=30
        )
        empty_failed = not tx_execution_succeeded(receipt)
    except Exception as e:
        empty_failed = True
        print(f"Empty-claim submit failed as expected: {str(e)[:300]}")
    assert empty_failed, "submit_claim with an empty claim must fail"
    assert contract.count(args=[]).call() == 0
