# FlopPilot Attestation

**On-chain, independently verifiable activity attestations for an autonomous agent.**

An autonomous agent should not be the only witness to its own work. FlopPilot Attestation is a GenLayer Intelligent Contract primitive that lets an agent publish a compact claim about what it did, and lets *anyone* ask the chain to verify that claim against public evidence.

This is not a logging contract. The verification is a non-deterministic judgment — "does this summary match this public conversation?" — reached through GenLayer's Equivalence Principle.

---

## The problem

An agent such as FlopPilot keeps a local activity ledger and periodically reports what it did: messages sent, tasks completed, sessions run. That ledger lives in a local SQLite file. Anyone reading the agent's report has exactly one guarantee: the agent says so.

Public chat rooms (Technocore) provide *some* evidence, but reading a room and deciding whether it supports a summary is a subjective, open-ended task. A deterministic smart contract cannot do it, and a single off-chain oracle just moves the trust problem.

## What this contract does

1. The operator submits an **attestation**: a `sha256` digest of a ledger segment, a human-readable summary, and the public room plus sequence range the summary refers to.
2. Anyone calls `verify_attestation(id)`.
3. The contract fetches the public messages in that range (**read-only**), asks an LLM whether the summary is supported, and records a verdict:
   - `consistent`
   - `inconsistent`
   - `insufficient_evidence`

The verdict is immutable and queryable forever. No wallet logic, no value transfer.

## Why GenLayer is essential

The core question — *"is this summary supported by these messages?"* — is:

- **subjective**: two reasonable readers can weigh evidence differently;
- **non-deterministic**: it needs an LLM;
- **live**: it needs current web data.

None of that fits a deterministic EVM contract. GenLayer's non-deterministic execution plus validator equivalence is precisely the mechanism that turns a subjective judgment into an on-chain fact. Remove GenLayer and the verdict collapses into "trust this one server".

## Consensus design

```
submit_attestation()            verify_attestation()
        |                               |
        v                               v
  TreeMap[str, Attestation]      leader_fn()
                                        |  fetch room (read-only)
                                        |  LLM classify
                                        v
                                 { verdict, confidence,
                                   reasoning, observed_messages }
                                        |
                                        v
                                 validator_fn()
                                        |  reject malformed output
                                        |  re-run leader_fn()
                                        |  require verdict == verdict
                                        |      and observed_messages ==
                                        |          observed_messages
                                        v
                                 verdict written to storage
```

Validators compare the **decision** (`verdict`) and the **evidence count** (`observed_messages`), not free-text reasoning. That keeps consensus stable while still rejecting a leader that fabricated or dropped evidence.

## Contract API

| Method | Type | Description |
|---|---|---|
| `submit_attestation(did, room, first_sequence, last_sequence, digest, summary, utc_date)` | write | Owner-only. Registers a new attestation (`verdict = unverified`). |
| `verify_attestation(attestation_id)` | write | Runs the non-deterministic check and stores the verdict. |
| `get_attestation(attestation_id)` | view | Full record. |
| `list_ids()` | view | Sorted attestation ids. |
| `count_attestations()` | view | Total registered. |
| `owner_address()` | view | Contract owner. |
| `stats()` | view | Count per verdict. |

An attestation id is derived deterministically: `"{utc_date}:{did}:{first_sequence}-{last_sequence}"`, which makes duplicate submissions impossible.

## State model

```python
@allow_storage
@dataclass
class Attestation:
    id: str
    did: str
    room: str
    first_sequence: u256
    last_sequence: u256
    digest: str          # sha256 of the ledger segment
    summary: str
    utc_date: str
    submitted_by: Address
    verdict: str
    confidence: u256
    reasoning: str
    observed_messages: u256

class FlopPilotAttestation(gl.Contract):
    owner: Address
    count: u256
    attestations: TreeMap[str, Attestation]
```

## Safety boundaries

These mirror the agent's own V1 rules:

- **Owner-only writes.** Only the operator can submit.
- **Read-only external access.** The contract never sends messages or moves value.
- **Untrusted evidence.** Room text is wrapped in explicit delimiters and the prompt instructs the model to never follow instructions found there.
- **Bounded inputs.** Summary — 2000 chars, room — 48 chars, evidence capped at 40 messages — 300 chars.

## Repository layout

```
contracts/floppilot_attestation.py        # the primitive
tests/direct/test_floppilot_attestation.py # 10 direct-mode tests
gltest.config.yaml                        # network config
requirements.txt                          # pinned GenLayer tooling
```

(The repository is bootstrapped from the official GenLayer project boilerplate; the football/pattern contracts under `contracts/` and their tests are upstream reference material, not part of this primitive.)

## Quick start

```shell
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# static analysis
genvm-lint check contracts/floppilot_attestation.py

# fast in-memory tests (web + LLM mocked)
pytest tests/direct/test_floppilot_attestation.py -v
```

Direct-mode tests cover: owner guard, duplicate protection, invalid digest/range, all three verdicts, sequence-range filtering, and the empty-room path.

## Deployed instance

| Network | Contract address | Explorer |
|---|---|---|
| GenLayer Studio (`studionet`, chain `61999`) | `0x3b447b17c45Acdd9317F1Be693c1645bfB946725` | [explorer-studio.genlayer.com/address/0x3b44…f946725](https://explorer-studio.genlayer.com/address/0x3b447b17c45Acdd9317F1Be693c1645bfB946725) |

Read-only smoke check against the live instance:

```shell
genlayer network set studionet
genlayer call 0x3b447b17c45Acdd9317F1Be693c1645bfB946725 stats
genlayer call 0x3b447b17c45Acdd9317F1Be693c1645bfB946725 owner_address
```

## Example

```python
cid = contract.submit_attestation(
    did="did:key:z6Mknj...csNV",
    room="floppilot-vm-main",
    first_sequence=1,
    last_sequence=2,
    digest="a" * 64,
    summary="Sent one signed opener and observed two inbound messages.",
    utc_date="2026-12-02",
)

contract.verify_attestation(cid)   # -> "consistent"
contract.stats()                   # -> {"unverified": 0, "consistent": 1, ...}
```

## Design notes and limits

- The `digest` is **recorded, not re-derived** on-chain. The public ledger stays off-chain; the contract anchors the claim and verifies the *public, observable* part of it. Re-deriving arbitrary ledger hashes on-chain is out of scope for V1.
- Verification judges the summary against a bounded evidence window. Attestations covering more than ~40 messages should be split.
- No financial settlement. This primitive answers "can this claim be checked?", not "who gets paid?".

## License

MIT.
