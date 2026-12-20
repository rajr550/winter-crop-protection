import json
import os
import time
from uuid import uuid4
from unittest.mock import patch

import boto3
from moto import mock_aws
from frontend import pilot_api as api


@mock_aws
def test_isolated_cloud_sessions_and_confirmation(monkeypatch):
    monkeypatch.setenv('BUCKET','farmsaathi-state-testing')
    monkeypatch.setattr(api,'cached',(time.time()+900, None))
    s3=boto3.client('s3',region_name='us-east-1')
    s3.create_bucket(Bucket=os.environ['BUCKET'])

    def call(cookie=None,body=None,origin='https://farm.test'):
        event=dict(rawPath='/action' if body else '/snapshot',
                   requestContext={'domainName':'farm.test','http':{'method':'POST' if body else 'GET'}},
                   headers={'origin':origin,'content-type':'application/json'},
                   cookies=[cookie] if cookie else [], body=json.dumps(body))
        return api.handler(event,None)

    one=call()['cookies'][0].split(';')[0]
    two=call()['cookies'][0].split(';')[0]
    assert one != two
    message=dict(action='chat',text='paani bas 1000 ltr he aur pump me dikkat he',lang='en',key=str(uuid4()))
    assert call(None,message)['statusCode']==401
    assert call(one,message,'https://foreign.test')['statusCode']==403
    doc=json.loads(call(one,message)['body'])
    assert doc['resources']['resources']['water_litres']==8000
    prompt=doc['pending']
    assert prompt['change']=={'water_litres':1000,'pump_available':False}
    accept=dict(action='confirm',id=prompt['confirmation_id'],accepted=True,key=str(uuid4()))
    assert call(two,accept)['statusCode']==400
    assert call(one,accept)['statusCode']==200
    assert call(one,accept)['statusCode']==200
    assert json.loads(call(one)['body'])['resources']['resources']['water_litres']==1000
    assert json.loads(call(two)['body'])['resources']['resources']['water_litres']==8000
    for item in s3.list_objects_v2(Bucket=os.environ['BUCKET'])['Contents']:
        assert b'paani' not in s3.get_object(Bucket=os.environ['BUCKET'],Key=item['Key'])['Body'].read()
