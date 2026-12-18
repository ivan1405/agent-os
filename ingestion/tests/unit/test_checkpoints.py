from agentos_ingestion.domain.checkpoints import Checkpoint, Fingerprint, plan_read

CHECKPOINT = Checkpoint(
    generation=3,
    offset=500,
    line_no=7,
    size=520,
    mtime_ns=1_000,
    inode=11,
    device=2,
    head_digest="abc",
    head_len=520,
    state={"last_total": {"input_tokens": 9}},
)


def test_unknown_file_starts_generation_one_at_offset_zero() -> None:
    plan = plan_read(None, Fingerprint(10, 1, 11, 2), None)
    assert (plan.decision, plan.generation, plan.offset, plan.line_no, plan.state) == (
        "new",
        1,
        0,
        0,
        {},
    )


def test_grown_file_resumes_at_checkpoint_with_parser_state() -> None:
    plan = plan_read(CHECKPOINT, Fingerprint(900, 2_000, 11, 2), "abc")
    assert (plan.decision, plan.generation, plan.offset, plan.line_no) == ("resume", 3, 500, 7)
    assert plan.state == {"last_total": {"input_tokens": 9}}


def test_untouched_file_is_not_read() -> None:
    plan = plan_read(CHECKPOINT, Fingerprint(520, 1_000, 11, 2), "abc")
    assert plan.decision == "unchanged"
    assert plan.reads is False


def test_replaced_inode_is_a_new_generation() -> None:
    plan = plan_read(CHECKPOINT, Fingerprint(900, 2_000, 12, 2), "abc")
    assert (plan.decision, plan.generation, plan.offset, plan.state) == ("rotated", 4, 0, {})


def test_file_shorter_than_checkpoint_is_truncated() -> None:
    plan = plan_read(CHECKPOINT, Fingerprint(100, 2_000, 11, 2), None)
    assert (plan.decision, plan.generation, plan.offset) == ("truncated", 4, 0)


def test_rewritten_head_with_same_inode_is_a_new_generation() -> None:
    plan = plan_read(CHECKPOINT, Fingerprint(900, 2_000, 11, 2), "different")
    assert (plan.decision, plan.generation, plan.offset) == ("rotated", 4, 0)
