"""Offline mirror tests for the deterministic verification gate in
contracts/consensus_factchecker.py.

These do NOT run the contract on GenLayer - they mirror the deterministic
gate and registry rules in plain Python so the refusal logic can be
checked without a node. The non-deterministic part (web fetch + LLM
judgment) is deliberately out of scope here; what is tested is everything
downstream of the agreed-upon (verdict, confidence_milli) pair:

  * the abstain gate (low confidence / UNCLEAR -> UNVERIFIED)
  * the boundary: confidence exactly at the threshold verifies
  * dissensus = 1000 - confidence, and the contested band
  * is_verified is TRUE only for definite TRUE/FALSE verdicts
  * registration rules: claim non-empty, 2 to 8 DISTINCT evidence URLs
    (trimmed URLs are deduplicated before the minimum is enforced)
  * a claim verifies exactly once (second verify is rejected)

Run: python3 tests/test_verification_gate.py
"""

TRUE, FALSE, UNVERIFIED, UNRESOLVED, UNCLEAR = (
    "TRUE",
    "FALSE",
    "UNVERIFIED",
    "UNRESOLVED",
    "UNCLEAR",
)
DEFAULT_THRESHOLD = 600
DEFAULT_TOLERANCE = 250


def verify_gate(judged, conf_milli, threshold=DEFAULT_THRESHOLD):
    """Mirror of the deterministic gate in contract.py verify()."""
    if judged in (TRUE, FALSE) and conf_milli >= threshold:
        return judged
    return UNVERIFIED


def dissensus(conf_milli):
    return 1000 - conf_milli


def is_contested(conf_milli, threshold=DEFAULT_THRESHOLD):
    """Mirror of is_contested(): settled, confidence close to the line."""
    return conf_milli < threshold + 200


def is_verified(verdict):
    return verdict in (TRUE, FALSE)


def dedup_urls(urls):
    """Mirror of the trimmed-URL dedup in submit_claim(): trim each URL,
    drop empties, keep first-seen order, drop exact duplicates."""
    out = []
    for u in (urls or "").split(","):
        t = u.strip()
        if t and t not in out:
            out.append(t)
    return out


def registration_ok(claim, urls):
    """Mirror of submit_claim() validation."""
    c = (claim or "").strip()
    url_list = dedup_urls(urls)
    return len(c) > 0 and 2 <= len(url_list) <= 8


def stored_urls(urls):
    """Mirror of what submit_claim() stores: the deduplicated list."""
    return ",".join(dedup_urls(urls))


def test_high_confidence_true_verifies_true():
    assert verify_gate(TRUE, 900) == TRUE


def test_high_confidence_false_verifies_false():
    assert verify_gate(FALSE, 950) == FALSE


def test_confidence_exactly_at_threshold_verifies():
    # Boundary: 600 clears a 600 threshold.
    assert verify_gate(TRUE, 600) == TRUE
    assert verify_gate(FALSE, 600) == FALSE


def test_confidence_one_below_threshold_collapses_to_unverified():
    assert verify_gate(TRUE, 599) == UNVERIFIED
    assert verify_gate(FALSE, 400) == UNVERIFIED


def test_unclear_always_unverified_even_at_full_confidence():
    assert verify_gate(UNCLEAR, 1000) == UNVERIFIED


def test_dissensus_is_1000_minus_confidence():
    assert dissensus(970) == 30
    assert dissensus(600) == 400
    assert dissensus(0) == 1000


def test_contested_band_near_the_abstain_line():
    # Below threshold + 200 is contested; at/above it is not.
    assert is_contested(599) is True
    assert is_contested(750) is True
    assert is_contested(799) is True
    assert is_contested(800) is False
    assert is_contested(970) is False


def test_is_verified_only_for_definite_verdicts():
    assert is_verified(TRUE) is True
    assert is_verified(FALSE) is True
    assert is_verified(UNVERIFIED) is False
    assert is_verified(UNRESOLVED) is False


def test_registration_needs_two_to_eight_urls():
    assert registration_ok("Some claim", "https://a.example,https://b.example") is True
    assert registration_ok("Some claim", "https://a.example") is False
    assert registration_ok("Some claim", ",".join(f"https://x{i}.example" for i in range(9))) is False
    assert registration_ok("Some claim", ",".join(f"https://x{i}.example" for i in range(8))) is True


def test_registration_rejects_empty_claim():
    assert registration_ok("", "https://a.example,https://b.example") is False
    assert registration_ok("   ", "https://a.example,https://b.example") is False


def test_registration_rejects_same_url_twice():
    # Steward rejection (Dec 19, 2026): the same page registered twice
    # used to satisfy the two-source minimum, so one page alone could
    # decide a claim. After the dedup fix it must be rejected.
    assert registration_ok("Some claim", "https://a.example,https://a.example") is False
    assert dedup_urls("https://a.example,https://a.example") == ["https://a.example"]
    assert stored_urls("https://a.example,https://a.example") == "https://a.example"


def test_registration_rejects_same_url_twice_with_whitespace():
    # Same URL, second copy with different surrounding whitespace: the
    # trimmed form is identical, so it is the same duplicate.
    assert (
        registration_ok("Some claim", "https://a.example,  https://a.example  ")
        is False
    )
    assert dedup_urls("https://a.example,  https://a.example  ") == [
        "https://a.example"
    ]


def test_registration_accepts_two_distinct_urls():
    assert registration_ok("Some claim", "https://a.example,https://b.example") is True
    assert dedup_urls("https://a.example,https://b.example") == [
        "https://a.example",
        "https://b.example",
    ]


def test_registration_three_urls_with_one_duplicate_counts_as_two():
    # Three entries, one duplicate: accepted, and only the 2 distinct
    # URLs are stored, in first-seen order.
    urls = "https://a.example,https://b.example,https://a.example"
    assert registration_ok("Some claim", urls) is True
    assert dedup_urls(urls) == ["https://a.example", "https://b.example"]
    assert stored_urls(urls) == "https://a.example,https://b.example"


def test_registration_single_url_still_rejected():
    assert registration_ok("Some claim", "https://a.example") is False
    assert registration_ok("Some claim", "https://a.example,https://a.example") is False


def test_verify_exactly_once():
    # Mirror of the verify() guard: a settled claim cannot be re-verified.
    settled = {0: TRUE}

    def verify_once(claim_id):
        if claim_id in settled:
            raise ValueError("claim already verified")
        settled[claim_id] = TRUE
        return TRUE

    assert verify_once(1) == TRUE
    try:
        verify_once(0)
    except ValueError as e:
        assert str(e) == "claim already verified"
    else:
        raise AssertionError("re-verify of a settled claim must fail")


def test_gate_recheck_matches_consensus():
    # Mirror of the post-consensus re-check: the recorded verdict must
    # equal the gate applied to the consensus (verdict, confidence).
    for judged, conf in [(TRUE, 900), (FALSE, 620), (TRUE, 100), (UNCLEAR, 900)]:
        final = verify_gate(judged, conf)
        expected = judged if judged in (TRUE, FALSE) and conf >= DEFAULT_THRESHOLD else UNVERIFIED
        assert final == expected


if __name__ == "__main__":
    import sys

    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"OK: {len(tests)} verification-gate tests passed")
    sys.exit(0)
