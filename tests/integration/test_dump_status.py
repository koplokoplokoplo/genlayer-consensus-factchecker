"""Read-only status dump of the live contract (no writes)."""

import json

from gltest import get_contract_factory, get_default_account

CONTRACT_ADDRESS = "0x4cB0fD4bf404D920BBD880e7dF57b01CF76D4b79"


def test_dump_live_status():
    factory = get_contract_factory("ConsensusFactChecker")
    contract = factory.build_contract(
        contract_address=CONTRACT_ADDRESS, account=get_default_account()
    )
    count = contract.count(args=[]).call()
    print(f"\ncount: {count}")
    for i in range(count):
        print(f"claim {i}: {contract.status(args=[i]).call()}")
