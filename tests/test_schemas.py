from aws_ops_daemon.schemas import MissingDataEnvelope, MissingDataState


def test_missing_data_envelope_usable_states() -> None:
    available = MissingDataEnvelope(state=MissingDataState.AVAILABLE)
    partial = MissingDataEnvelope(state=MissingDataState.PARTIAL, reason="sampled source")
    missing = MissingDataEnvelope(state=MissingDataState.MISSING, reason="collector not implemented")

    assert available.is_usable is True
    assert partial.is_usable is True
    assert missing.is_usable is False
