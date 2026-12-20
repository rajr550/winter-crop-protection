import json
from unittest.mock import patch

import pytest

from agent.aws_check import ACCOUNT, isolated_aws
from agent.aws_runtime import CloudDisabled
from agent.aws_trial import pilot_queues
from frontend.hybrid import connect


def test_team_session_reuses_pair_without_bedrock(tmp_path):
    from uuid import uuid4
    pilot = uuid4().hex
    info = tmp_path / "FarmSaathi-team.json"
    info.write_text(json.dumps(dict(account=ACCOUNT, pilot=pilot)))
    with isolated_aws() as session, patch('agent.aws_trial.time.sleep'):
        with pilot_queues(session, ACCOUNT, pilot) as first:
            url = first.url
        with patch('pathlib.Path.home', return_value=tmp_path), patch('boto3.Session',return_value=session), patch.object(session.get_credentials(),'method','login'), patch("frontend.hybrid.require_free_plan") as check:
            with connect(team=True) as (remote, binding):
                assert remote is None and binding.url == url
                check.assert_called_once_with(session, ACCOUNT)
            info.write_text(json.dumps(dict(account='0'*11+'1', pilot=pilot)))
            with pytest.raises(CloudDisabled), connect(team=True):
                pytest.fail('Unexpected account accepted')
