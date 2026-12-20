"""HTTPS pilot for a sample farm. No shared profiles, credentials or test token issuer."""
import base64
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
import urllib.request
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from uuid import uuid4

import boto3
from botocore.exceptions import ClientError
from frontend.understand import FarmRouter, resource_focus

cached = (0, None)


def weather():
    global cached
    if time.time() > cached[0]:
        try:
            url = ("https://api.open-meteo.com/v1/forecast?latitude=26.9124&longitude=75.7873"
                   "&current=temperature_2m&timezone=GMT")
            with urllib.request.urlopen(url, timeout=3) as r:
                raw = json.load(r)
            current = raw['current']
            now = time.time()
            observed = datetime.fromisoformat(current['time']).replace(tzinfo=timezone.utc)
            if not -300 <= now-observed.timestamp() <= 7200 or raw['current_units']['temperature_2m'] != '°C':
                raise ValueError()
            cached = now+900, dict(temperature_c=float(current['temperature_2m']),
                                   updated_at=observed.isoformat(), stale=False)
        except (OSError, ValueError, KeyError, TypeError):
            cached = time.time()+60, None
    return cached[1]


def new_state():
    return dict(hosted=True, farm=dict(location=dict(district='Jaipur', state='Rajasthan'),
                plots=[dict(plot_id=str(i), crop=crop, area_acres=1, growth_stage='—')
                       for i, crop in enumerate(['Tomato', 'Wheat'])]),
                resources=dict(resources=dict(pump_available=True, workers=2, water_litres=8000,
                               protective_cover_acres=1, electricity_hours=4, budget_inr=2000)),
                messages=[], notices=[], latest={}, pending=None, risk={}, plan=None, seen=[])


def update(state, body):
    key = body['key']
    if not re.fullmatch('[0-9a-f-]{36}', key):
        raise ValueError()
    if key in state['seen']:
        return
    pending = state['pending']
    stock = state['resources']['resources']
    if body['action'] == 'chat' and not pending:
        text, lang = body['text'].strip(), body['lang']
        if not 0 < len(text) <= 600 or lang not in ('en', 'hi', 'mr'):
            raise ValueError()
        router = FarmRouter()
        router.last = state['latest'].get('intent','plan')
        decision = router.route(text, state['messages'], lang)
        intent = decision.intent
        if intent == 'clarify':
            for topic, pattern in [('weather',r'weather|temperature|mausam|मौसम|हवामान'),
                                   ('risk',r'frost|pala|पाला|दव'),('resources',r'available|supplies')]:
                if re.search(pattern, text, re.I):
                    intent = topic
                    break
        if intent == 'change':
            changes = decision.change.model_dump(exclude_none=True, mode='json')
            if decision.workers_delta:
                changes['workers'] = stock['workers'] + decision.workers_delta
                if not 0 <= changes['workers'] <= 10000:
                    raise ValueError()
            if not changes or not changes.keys() <= stock.keys():
                raise ValueError()
            state['pending'] = dict(change=changes, confirmation_id=str(uuid4()))
        state['latest'] = dict(intent=intent, focus=resource_focus(text), message_id=key)
        state['messages'] = [dict(type='USER_MESSAGE',content=text,language=lang)]
    elif body['action'] == 'confirm' and pending and body['id'] == pending['confirmation_id']:
        if type(body['accepted']) is not bool:
            raise ValueError()
        if body['accepted']:
            stock.update(pending['change'])
        state['pending'] = None
        state['latest'] = dict(intent='confirmation',accepted=body['accepted'])
    else:
        raise ValueError()
    state['seen'] = (state['seen']+[key])[-32:]


def reply(status, data, cookie=None):
    result = dict(statusCode=status, headers={'Content-Type':'application/json',
                  'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'},
                  body=json.dumps(data, allow_nan=False))
    if cookie:
        result['cookies']=['__Host-farm='+cookie+'; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=86400']
    return result


ASSETS = {'index.html':'text/html; charset=utf-8','app.js':'text/javascript','style.css':'text/css',
          'farm.bundle.js':'text/javascript','sw.js':'text/javascript','farm.webp':'image/webp',
          'manifest.webmanifest':'application/manifest+json','192.png':'image/png','512.png':'image/png',
          'sources.json':'application/json'}


def handler(event, context):
    path = event['rawPath']
    method = event['requestContext']['http']['method']
    headers = event['headers']
    asset = 'index.html' if path == '/' else path[1:]
    if method in ('GET','HEAD') and asset in ASSETS:
        raw = (Path(__file__).parent/'web'/asset).read_bytes()
        return dict(statusCode=200, isBase64Encoded=True,
                    headers={'Content-Type':ASSETS[asset], 'X-Content-Type-Options':'nosniff',
                             'Referrer-Policy':'no-referrer','X-Frame-Options':'DENY',
                             'Cache-Control':'no-cache' if asset in ('index.html','sw.js') else 'public,max-age=900'},
                    body=base64.b64encode(raw).decode() if method == 'GET' else '')
    write = (method, path) == ('POST','/action')
    if not write and (method,path) != ('GET','/snapshot'):
        return reply(404,{})
    if write and (headers.get('origin') != 'https://'+event['requestContext']['domainName'] or
                  headers.get('content-type','').split(';')[0] != 'application/json'):
        return reply(403,{})
    jar = SimpleCookie()
    jar.load('; '.join(event.get('cookies') or []))
    token = jar['__Host-farm'].value if '__Host-farm' in jar else ''
    valid = bool(re.fullmatch('[0-9a-f]{64}',token))
    bucket = os.environ['BUCKET']
    s3 = boto3.client('s3')
    def loc(t):
        return dict(Bucket=bucket, Key='sessions/'+hashlib.sha256(t.encode()).hexdigest()+'.json')
    state = None
    if valid:
        try:
            obj = s3.get_object(**loc(token))
            state = json.loads(obj['Body'].read())
            if state['expires'] <= time.time():
                state = None
        except ClientError as exc:
            if exc.response['Error']['Code'] not in ('NoSuchKey','AccessDenied'):
                raise
    fresh = state is None
    if fresh:
        if write:
            return reply(401,{})
        token = secrets.token_hex(32)
        state = new_state()
        state['expires'] = int(time.time()) + 86400
        s3.put_object(**loc(token),Body=json.dumps(state).encode(),IfNoneMatch='*')
    if write:
        try:
            raw = event['body']
            if len(raw)>8192:
                return reply(413,{})
            update(state,json.loads(base64.b64decode(raw) if event.get('isBase64Encoded') else raw))
            s3.put_object(**loc(token),Body=json.dumps(dict(state,messages=[])).encode(),IfMatch=obj['ETag'])
        except (ValueError,KeyError,TypeError,AttributeError):
            return reply(400,{})
        except ClientError as exc:
            if exc.response['ResponseMetadata']['HTTPStatusCode'] in (409,412):
                return reply(409,{})
            raise
    state.pop('seen')
    state['dash'] = dict(weather=weather(),frost=None)
    return reply(200,state,token if fresh else None)
