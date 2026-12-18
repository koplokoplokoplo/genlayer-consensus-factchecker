# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
from genlayer import *
import json
from dataclasses import dataclass
"""
ConsensusFactChecker - a web-evidence oracle that refuses to guess
====================================================================

Purpose
-------
A reusable GenLayer Intelligent Contract that checks a factual claim
against real-world web evidence and records a verdict other builders can
trust or refuse. It is a pure oracle primitive: no money, no payable
methods, no stakes. Any contract, app, or agent can point at a deployed
checker, register a claim with its evidence URLs, and read back a
consensus verdict.

A fact-checker that guesses is worse than no fact-checker. So this
contract would rather say UNVERIFIED than stamp a claim TRUE or FALSE on
weak evidence: low confidence, sources that conflict with each other, or
sources that are silent on the claim all collapse to UNVERIFIED.

HOW CONSENSUS IS USED
----------------------
`verify()`'s non-deterministic block fetches every evidence URL - each
inside its own try/except, so one dead source degrades the evidence
instead of aborting verification - then asks the model to judge whether
the claim is TRUE or FALSE given what the sources actually say, AND to
report a confidence: how strongly the sources DETERMINE that verdict
(near 1.0 only when sources are clear and agree; low when they conflict,
are silent, or failed to load).

Consensus uses the COMPARATIVE principle keyed on BOTH the verdict token
and `confidence_milli` (within tolerance): validators each independently
re-fetch the same URLs (passed via stored state, identical on every node)
and re-judge, so agreement requires both that the sources point the same
way AND that the validators agree on how clearly they do.

Once consensus lands, a plain DETERMINISTIC gate decides the recorded
verdict: a TRUE/FALSE whose `confidence_milli` clears
`abstain_threshold_milli` is recorded that way; anything else - an
UNCLEAR verdict, or a genuine TRUE/FALSE whose confidence is below
threshold - collapses to UNVERIFIED. Measure the confidence, then decide
deterministically. The gate result is re-checked against the consensus
result before any state is written, so a mismatch reverts instead of
recording a verdict.

DISSENSUS (from Penumbra's DissensusOracle)
-------------------------------------------
Disagreement is treated as a measurement, not a bug. Verification records
`confidence_milli`; `dissensus_milli = 1000 - confidence_milli` is
exposed through `status()` and `get()`, and `is_contested()` flags
verdicts that landed close to the abstain line. Downstream contracts can
refuse to act on a verdict that was too close to call, even when it
technically verified.

STATE DESIGN
------------
Claims are an append-only `DynArray[Claim]`, each carrying the claim
text, its comma-separated evidence URLs, the verdict, and the recorded
confidence. There is no mutable money state and no per-claimant ledger,
so the only state transition is UNRESOLVED -> TRUE / FALSE / UNVERIFIED,
exactly once per claim, enforced by `verify()`.

Evidence rules, enforced at registration: 2 to 8 DISTINCT URLs,
comma-separated. Trimmed URLs are deduplicated before the minimum is
enforced, so registering the same page twice cannot satisfy the
two-source minimum: one page can never decide a claim alone. At least
two independent sources are required so one dead link or one biased
page cannot decide a claim alone.

The non-deterministic block never touches `self` or storage; control
flow stays deterministic; outputs are canonicalized before comparison.
Floats are fine *inside* a nondet block, but state and comparisons stay
integer (milli-units) to avoid any drift.
"""


# -- helpers -----------------------------------------------------------------
try:
    _UserError = gl.vm.UserError
except Exception:
    _UserError = Exception


def require(condition: bool, message: str) -> None:
    if not condition:
        raise _UserError(message)


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def parse_json_response(text: str) -> dict:
    # Ask the model for JSON as plain text and parse it ourselves, tolerating
    # markdown code fences. (response_format="json" is unreliable combined
    # with prompt_comparative on this runner.)
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if t[:4].lower() == "json":
            t = t[4:]
        t = t.strip()
    start, end = t.find("{"), t.rfind("}")
    if start != -1 and end != -1:
        t = t[start : end + 1]
    return json.loads(t)
# ------------------------------------------------------------------------------


TRUE = "TRUE"
FALSE = "FALSE"
UNVERIFIED = "UNVERIFIED"
UNRESOLVED = "UNRESOLVED"

# A scale factor keeps confidences exact on-chain.
_MILLI = 1000


@allow_storage
@dataclass
class Claim:
    claim: str
    evidence_urls: str  # comma-separated; identical on every validator
    verdict: str  # UNRESOLVED / TRUE / FALSE / UNVERIFIED
    confidence_milli: u256


class ConsensusFactChecker(gl.Contract):
    claims: DynArray[Claim]
    abstain_threshold_milli: u256  # confidence below this -> UNVERIFIED
    tolerance_milli: u256  # allowed gap between validators on confidence

    def __init__(
        self,
        abstain_threshold_milli: int = 600,
        tolerance_milli: int = 250,
    ):
        require(0 < abstain_threshold_milli <= 1000, "abstain_threshold out of range")
        require(0 < tolerance_milli <= 500, "tolerance out of range")
        self.abstain_threshold_milli = u256(abstain_threshold_milli)
        self.tolerance_milli = u256(tolerance_milli)

    # -- registry ------------------------------------------------------------
    @gl.public.write
    def submit_claim(self, claim: str, evidence_urls: str) -> int:
        c = (claim if isinstance(claim, str) else "").strip()
        raw_urls = evidence_urls if isinstance(evidence_urls, str) else ""
        # Deduplicate TRIMMED URLs before enforcing the minimum, preserving
        # first-seen order. Without this, the same page registered twice
        # satisfies a 2-source minimum and one page alone can decide a
        # claim. Only exact trimmed-string equality is deduplicated, so
        # genuinely distinct URLs are never collapsed.
        url_list = []
        for u in raw_urls.split(","):
            t = u.strip()
            if t and t not in url_list:
                url_list.append(t)
        require(len(c) > 0, "empty claim")
        require(
            2 <= len(url_list) <= 8,
            "need 2 to 8 distinct comma-separated evidence urls",
        )
        self.claims.append(
            Claim(
                claim=c,
                evidence_urls=",".join(url_list),
                verdict=UNRESOLVED,
                confidence_milli=u256(0),
            )
        )
        return len(self.claims) - 1

    # -- verification --------------------------------------------------------
    @gl.public.write
    def verify(self, claim_id: int) -> str:
        require(0 <= claim_id < len(self.claims), "no such claim")
        stored = self.claims[claim_id]
        require(stored.verdict == UNRESOLVED, "claim already verified")

        # Pull everything the nondet block needs into locals; it may not
        # touch self/storage.
        claim_text = stored.claim
        url_list = [u for u in stored.evidence_urls.split(",") if u]
        total_sources = len(url_list)
        tol = int(self.tolerance_milli)
        threshold = int(self.abstain_threshold_milli)

        def judge() -> str:
            source_parts = []
            for i, u in enumerate(url_list):
                # A fetch failure raises rather than returning content, so
                # it is caught and rendered as a failed source that counts
                # AGAINST a confident verdict, never aborting verification.
                try:
                    content = gl.nondet.web.render(u, mode="text")
                    snippet = content[:3000] if content else "[EMPTY PAGE]"
                except Exception as e:
                    snippet = f"[FETCH FAILED: {e}]"[:200]
                source_parts.append(f"SOURCE {i + 1} ({u}):\n---\n{snippet}\n---")
            sources_block = "\n\n".join(source_parts)

            prompt = f"""You are fact-checking a claim from primary sources.

CLAIM (is it TRUE or FALSE?): {claim_text}

There are {total_sources} sources below. A source that failed to fetch or is
empty determines NOTHING and must lower your confidence, not be ignored.

{sources_block}

Decide whether the sources show the claim is TRUE or FALSE, and how strongly
they DETERMINE that answer. If the sources conflict with each other, are
silent on the claim, or are too weak to decide it, say so with a LOW
confidence and verdict "UNCLEAR" -- do not guess a side to seem decisive.

Return ONLY strict JSON, no prose, no markdown:
{{
  "verdict": "TRUE" | "FALSE" | "UNCLEAR",
  "confidence": <float 0..1 = how strongly the sources determine the verdict>
}}"""
            raw = gl.nondet.exec_prompt(prompt)
            data = parse_json_response(raw)
            out = str(data["verdict"]).strip().upper()
            if out not in (TRUE, FALSE):
                out = "UNCLEAR"
            conf = float(data["confidence"])
            conf = max(0.0, min(1.0, conf))
            confidence_milli = int(round(conf * _MILLI))
            settlement = (
                out
                if out in (TRUE, FALSE) and confidence_milli >= threshold
                else UNVERIFIED
            )
            return canonical(
                {
                    "verdict": out,
                    "confidence_milli": confidence_milli,
                    "settlement": settlement,
                }
            )

        principle = (
            "Both results fact-check the same claim from the same fixed set "
            "of sources. They are EQUIVALENT if and only if: (1) the 'verdict' "
            "fields are the identical token (TRUE, FALSE, or UNCLEAR), and (2) the "
            f"'confidence_milli' values differ by at most {tol}, and the "
            "'settlement' fields must be identical. If the verdicts differ, the "
            "confidences are far apart, or the settlement action differs, they are "
            "NOT equivalent."
        )
        agreed = gl.eq_principle.prompt_comparative(judge, principle)
        parsed = json.loads(agreed)
        judged = str(parsed["verdict"]).strip().upper()
        conf_milli = int(parsed["confidence_milli"])
        final = str(parsed["settlement"]).strip().upper()
        require(final in (TRUE, FALSE, UNVERIFIED), "invalid settlement")
        expected_final = (
            judged
            if judged in (TRUE, FALSE) and conf_milli >= threshold
            else UNVERIFIED
        )
        require(final == expected_final, "settlement does not match consensus result")

        self.claims[claim_id].verdict = final
        self.claims[claim_id].confidence_milli = u256(conf_milli)
        return final

    # -- reads ---------------------------------------------------------------
    @gl.public.view
    def count(self) -> int:
        return len(self.claims)

    @gl.public.view
    def get(self, claim_id: int) -> str:
        require(0 <= claim_id < len(self.claims), "no such claim")
        c = self.claims[claim_id]
        return canonical(
            {
                "claim": c.claim,
                "evidence_urls": c.evidence_urls,
                "verdict": c.verdict,
                "confidence_milli": int(c.confidence_milli),
                "dissensus_milli": 1000 - int(c.confidence_milli),
            }
        )

    @gl.public.view
    def get_verdict(self, claim_id: int) -> str:
        require(0 <= claim_id < len(self.claims), "no such claim")
        return self.claims[claim_id].verdict

    @gl.public.view
    def is_verified(self, claim_id: int) -> bool:
        # Verified = settled to a definite verdict (TRUE or FALSE), not
        # UNVERIFIED and not still UNRESOLVED.
        require(0 <= claim_id < len(self.claims), "no such claim")
        return self.claims[claim_id].verdict in (TRUE, FALSE)

    @gl.public.view
    def is_contested(self, claim_id: int) -> bool:
        # Contested = settled, but confidence was close to the abstain line.
        # Downstream contracts can refuse to act on such a verdict.
        require(0 <= claim_id < len(self.claims), "no such claim")
        require(self.claims[claim_id].verdict != UNRESOLVED, "not verified yet")
        return int(self.claims[claim_id].confidence_milli) < int(
            self.abstain_threshold_milli
        ) + 200

    @gl.public.view
    def status(self, claim_id: int) -> str:
        require(0 <= claim_id < len(self.claims), "no such claim")
        c = self.claims[claim_id]
        return canonical(
            {
                "claim": c.claim,
                "evidence_urls": c.evidence_urls,
                "verdict": c.verdict,
                "confidence_milli": int(c.confidence_milli),
                "dissensus_milli": 1000 - int(c.confidence_milli),
                "claims": len(self.claims),
            }
        )
