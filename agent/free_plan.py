"""Account checks for local AWS trials only."""

from datetime import datetime, timedelta, timezone

from .aws_runtime import CloudDisabled


def require_free_plan(session, account):
    """Check the authenticated account before any staging service use."""
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        api = session.client(
            "freetier",
            region_name="us-east-1",
            config=Config(ignore_configured_endpoint_urls=True, connect_timeout=5, read_timeout=10),
        )
        plan = api.get_account_plan_state()
    except (ClientError, BotoCoreError) as exc:
        raise CloudDisabled(
            "Cannot verify Free plan. Check freetier:GetAccountPlanState permission."
        ) from exc
    expiry = plan.get("accountPlanExpirationDate")
    if (
        plan.get("accountId") != account
        or plan.get("accountPlanType") != "FREE"
        or plan.get("accountPlanStatus") != "ACTIVE"
        or not isinstance(expiry, datetime)
        or expiry.utcoffset() is None
        or expiry <= datetime.now(timezone.utc) + timedelta(hours=1)
    ):
        raise CloudDisabled("Active Free plan with over one hour remaining required. Stay offline.")
    return expiry.isoformat()
