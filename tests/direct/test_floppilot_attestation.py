"""Direct-mode tests for the FlopPilotAttestation contract."""

import json

CONTRACT = "contracts/floppilot_attestation.py"
ROOM = "floppilot-vm-main"
DID = "did:key:z6Mknjnxk4S3SgfQYVTadBQFk2FfF8WWWNK87xqRidkqcsNV"
DIGEST = "a" * 64
ATTESTATION_ID = f"2026-12-02:{DID}:1-2"


def _room_body(messages):
    return json.dumps(
        {
            "room": ROOM,
            "count": len(messages),
            "last_seq": messages[-1]["seq"] if messages else 0,
            "messages": messages,
        }
    )


def _submit(contract, **overrides):
    payload = {
        "did": DID,
        "room": ROOM,
        "first_sequence": 1,
        "last_sequence": 2,
        "digest": DIGEST,
        "summary": "Sent one signed opener to the room and observed two inbound messages.",
        "utc_date": "2026-12-02",
    }
    payload.update(overrides)
    return contract.submit_attestation(**payload)


def test_submit_and_read(direct_vm, direct_deploy):
    contract = direct_deploy(CONTRACT)
    attestation_id = _submit(contract)

    assert attestation_id == ATTESTATION_ID
    record = contract.get_attestation(attestation_id)
    assert record["verdict"] == "unverified"
    assert record["confidence"] == 0
    assert record["observed_messages"] == 0
    assert record["digest"] == DIGEST
    assert record["first_sequence"] == 1
    assert record["last_sequence"] == 2

    assert contract.count_attestations() == 1
    assert contract.list_ids() == [attestation_id]
    assert contract.stats() == {
        "unverified": 1,
        "consistent": 0,
        "inconsistent": 0,
        "insufficient_evidence": 0,
        "total": 1,
    }


def test_submit_requires_owner(direct_vm, direct_deploy, direct_bob):
    contract = direct_deploy(CONTRACT)
    with direct_vm.prank(direct_bob):
        with direct_vm.expect_revert("only owner can submit attestations"):
            _submit(contract)


def test_duplicate_submission_rejected(direct_vm, direct_deploy):
    contract = direct_deploy(CONTRACT)
    _submit(contract)
    with direct_vm.expect_revert("already exists"):
        _submit(contract)


def test_invalid_digest_rejected(direct_vm, direct_deploy):
    contract = direct_deploy(CONTRACT)
    with direct_vm.expect_revert("sha256"):
        _submit(contract, digest="tooshort")


def test_invalid_range_rejected(direct_vm, direct_deploy):
    contract = direct_deploy(CONTRACT)
    with direct_vm.expect_revert("invalid sequence range"):
        _submit(contract, first_sequence=9, last_sequence=3)


def test_verify_unknown_attestation(direct_vm, direct_deploy):
    contract = direct_deploy(CONTRACT)
    with direct_vm.expect_revert("unknown attestation"):
        contract.verify_attestation("does-not-exist")


def test_verify_consistent(direct_vm, direct_deploy):
    contract = direct_deploy(CONTRACT)
    aid = _submit(contract)

    direct_vm.mock_web(
        r".*technocore\.chat/r/.*",
        {
            "status": 200,
            "body": _room_body(
                [
                    {"seq": 1, "ts": "2026-12-02T00:00:00Z", "from": "floppilot", "text": "hello room"},
                    {"seq": 2, "ts": "2026-12-02T00:01:00Z", "from": "alice", "text": "ack"},
                ]
            ),
        },
    )
    direct_vm.mock_llm(
        r"auditing an activity attestation",
        json.dumps({"verdict": "consistent", "confidence": 91, "reasoning": "Messages match the summary."}),
    )

    assert contract.verify_attestation(aid) == "consistent"

    record = contract.get_attestation(aid)
    assert record["verdict"] == "consistent"
    assert record["confidence"] == 91
    assert record["observed_messages"] == 2
    assert record["reasoning"] == "Messages match the summary."


def test_verify_inconsistent(direct_vm, direct_deploy):
    contract = direct_deploy(CONTRACT)
    aid = _submit(contract)

    direct_vm.mock_web(
        r".*technocore\.chat/r/.*",
        {"status": 200, "body": _room_body([{"seq": 1, "ts": "t", "from": "x", "text": "nothing happened yet"}])},
    )
    direct_vm.mock_llm(
        r"auditing an activity attestation",
        json.dumps({"verdict": "inconsistent", "confidence": 77, "reasoning": "No work is evidenced."}),
    )

    assert contract.verify_attestation(aid) == "inconsistent"
    assert contract.stats()["inconsistent"] == 1


def test_verify_insufficient_when_room_empty(direct_vm, direct_deploy):
    contract = direct_deploy(CONTRACT)
    aid = _submit(contract)

    direct_vm.mock_web(r".*technocore\.chat/r/.*", {"status": 200, "body": _room_body([])})

    assert contract.verify_attestation(aid) == "insufficient_evidence"
    record = contract.get_attestation(aid)
    assert record["observed_messages"] == 0
    assert record["verdict"] == "insufficient_evidence"


def test_verify_filters_by_sequence_range(direct_vm, direct_deploy):
    contract = direct_deploy(CONTRACT)
    aid = _submit(contract, first_sequence=2, last_sequence=3)

    direct_vm.mock_web(
        r".*technocore\.chat/r/.*",
        {
            "status": 200,
            "body": _room_body(
                [
                    {"seq": 1, "ts": "t", "from": "x", "text": "outside range"},
                    {"seq": 2, "ts": "t", "from": "x", "text": "inside range"},
                    {"seq": 3, "ts": "t", "from": "x", "text": "inside range too"},
                    {"seq": 4, "ts": "t", "from": "x", "text": "outside range again"},
                ]
            ),
        },
    )
    direct_vm.mock_llm(
        r"auditing an activity attestation",
        json.dumps({"verdict": "consistent", "confidence": 80, "reasoning": "ok"}),
    )

    contract.verify_attestation(aid)
    assert contract.get_attestation(aid)["observed_messages"] == 2
