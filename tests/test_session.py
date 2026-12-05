from datetime import UTC, datetime, timedelta

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AwsAccountConfig


def test_session_factory_assumes_role(monkeypatch) -> None:
    calls: dict[str, object] = {}
    expiration = datetime.now(UTC) + timedelta(hours=1)

    class FakeStsClient:
        def assume_role(self, **kwargs):
            calls["assume_role"] = kwargs
            return {
                "Credentials": {
                    "AccessKeyId": "ASIAEXAMPLE",
                    "SecretAccessKey": "secret",
                    "SessionToken": "token",
                    "Expiration": expiration,
                },
                "AssumedRoleUser": {
                    "Arn": "arn:aws:sts::111122223333:assumed-role/aws-ops-daemon-readonly/session",
                },
            }

    class FakeSession:
        def __init__(self, **kwargs):
            calls.setdefault("sessions", []).append(kwargs)

        def client(self, service_name: str, config):
            calls["client"] = {"service_name": service_name, "config": config}
            return FakeStsClient()

    monkeypatch.setattr("aws_ops_daemon.aws.session.boto3.Session", FakeSession)

    target = SessionTarget(
        account=AwsAccountConfig(
            name="shared-services",
            account_id="111122223333",
            role_arn="arn:aws:iam::111122223333:role/aws-ops-daemon-readonly",
            external_id="external-123",
            regions=["us-east-1"],
            enabled=True,
        ),
        region="us-east-1",
    )

    session, credentials = AwsSessionFactory().create_target_session_with_metadata(target)

    assert isinstance(session, FakeSession)
    assert credentials.access_key_id == "ASIAEXAMPLE"
    assert credentials.expiration == expiration
    assert calls["client"]["service_name"] == "sts"
    assert calls["assume_role"] == {
        "RoleArn": "arn:aws:iam::111122223333:role/aws-ops-daemon-readonly",
        "RoleSessionName": "aws-ops-daemon-shared-services-us-east-1",
        "ExternalId": "external-123",
    }
