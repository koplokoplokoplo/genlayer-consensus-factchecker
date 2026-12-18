"""On-chain integration test for v1.1.0 - the steward dedup fix.

Run with: gltest tests/integration/test_v110_dedup.py -v -s --network studionet

Steward rejection (Dec 19, 2026): registering the same supporting URL
twice used to satisfy the two-source minimum, so one page alone could
yield a final TRUE or FALSE verdict. Fix: submit_claim() deduplicates
TRIMMED URLs before enforcing the minimum (2 to 8 DISTINCT urls).

This test deploys a FRESH v1.1.0 checker on Studionet (contracts are
immutable, the v1.0.2 deployment cannot be patched) and proves:
  (a) exact-duplicate registration REVERTS, claim count stays 0;
  (b) whitespace-variant duplicate registration REVERTS, count stays 0;
  (c) two DISTINCT URLs still work: a proven TRUE claim (Mount Everest,
      Wikipedia + Britannica) settles TRUE with high confidence;
  (d) three URLs with one duplicate are accepted and stored as the 2
      distinct URLs, in first-seen order.

Recorded honestly whatever happens: a duplicate that does NOT revert is
a failed test, not a pass.
"""

import json
import os
import time

import pytest
from gltest import get_contract_factory, get_default_account
from gltest.assertions import tx_execution_succeeded

with open(os.path.join(os.path.dirname(__file__), "fees.json")) as f:
    FEES = json.load(f)

EVEREST_CLAIM = "Mount Everest is the highest mountain on Earth above sea level"
WIKI_EVEREST = "https://en.wikipedia.org/wiki/Mount_Everest"
BRITANNICA_EVEREST = "https://www.britannica.com/place/Mount-Everest"
DUP_URLS = f"{WIKI_EVEREST},{WIKI_EVEREST}"
DUP_WS_URLS = f"{WIKI_EVEREST},  {WIKI_EVEREST}  "
DISTINCT_URLS = f"{WIKI_EVEREST},{BRITANNICA_EVEREST}"
DUP_IN_THREE_URLS = f"{WIKI_EVEREST},{BRITANNICA_EVEREST},{WIKI_EVEREST}"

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


def _try_submit(contract, claim, urls, label):
    """Attempt a submit_claim; return (succeeded, tx_hash)."""
    try:
        receipt = contract.submit_claim(args=[claim, urls]).transact(
            fees=FEES, wait_interval=10000, wait_retries=30
        )
        succeeded = tx_execution_succeeded(receipt)
        txh = _tx_hash(receipt)
    except Exception as e:
        succeeded = False
        txh = None
        print(f"{label} raised as expected: {str(e)[:300]}")
    print(f"{label} tx: {txh} succeeded={succeeded}")
    return succeeded, txh


@pytest.mark.integration
def test_v110_duplicate_urls_rejected_and_distinct_urls_work():
    factory = get_contract_factory("ConsensusFactChecker")
    deployer = get_default_account()

    contract = factory.deploy(
        args=[],
        account=deployer,
        fees=FEES,
    )
    address = contract.address
    print(f"\nDeployed ConsensusFactChecker v1.1.0 at {address} on Studionet")
    assert contract.count(args=[]).call() == 0

    # (a) Exact duplicate: same URL twice must REVERT, count stays 0.
    succeeded, dup_tx = _try_submit(
        contract, EVEREST_CLAIM, DUP_URLS, "submit exact-duplicate"
    )
    assert not succeeded, "exact-duplicate submit must fail"
    assert contract.count(args=[]).call() == 0

    # (b) Whitespace variant: same URL, second copy with spaces, also REVERTS.
    succeeded, dup_ws_tx = _try_submit(
        contract, EVEREST_CLAIM, DUP_WS_URLS, "submit whitespace-duplicate"
    )
    assert not succeeded, "whitespace-duplicate submit must fail"
    assert contract.count(args=[]).call() == 0

    # (c) Two DISTINCT URLs still work: Everest settles TRUE.
    receipt = contract.submit_claim(args=[EVEREST_CLAIM, DISTINCT_URLS]).transact(
        fees=FEES, wait_interval=10000, wait_retries=30
    )
    assert tx_execution_succeeded(receipt), f"distinct submit failed: {receipt}"
    print(f"submit_claim TRUE-everest (id 0) tx: {_tx_hash(receipt)}")
    assert contract.count(args=[]).call() == 1
    stored = json.loads(contract.get(args=[0]).call())
    assert stored["evidence_urls"] == DISTINCT_URLS, f"stored urls: {stored}"

    receipt = contract.verify(args=[0]).transact(
        fees=FEES, wait_interval=10000, wait_retries=90
    )
    assert tx_execution_succeeded(receipt), f"verify Everest failed: {receipt}"
    print(f"verify TRUE-everest (id 0) tx: {_tx_hash(receipt)}")
    status0 = _wait_until_verified(contract, 0)
    print(f"\nClaim 0 settled (TRUE-everest): {json.dumps(status0, indent=2)}")
    assert status0["verdict"] in ("TRUE", "FALSE", "UNVERIFIED")
    assert status0["verdict"] == "TRUE", f"expected TRUE, got {status0}"
    assert status0["confidence_milli"] >= 600
    assert contract.is_verified(args=[0]).call() is True

    # (d) Three URLs with one duplicate: accepted, stored as 2 distinct.
    succeeded, _ = _try_submit(
        contract, EVEREST_CLAIM, DUP_IN_THREE_URLS, "submit dup-in-three"
    )
    assert succeeded, "three URLs with one duplicate must be accepted as 2 distinct"
    assert contract.count(args=[]).call() == 2
    stored1 = json.loads(contract.get(args=[1]).call())
    assert stored1["evidence_urls"] == DISTINCT_URLS, (
        f"stored urls for claim 1: {stored1['evidence_urls']}"
    )
    print(f"Claim 1 stored evidence_urls (deduped): {stored1['evidence_urls']}")
