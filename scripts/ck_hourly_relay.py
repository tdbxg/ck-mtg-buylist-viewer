"""Forward one fixed-repository clock request using an ephemeral Actions token."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import re
from urllib.request import Request, build_opener, HTTPRedirectHandler

from ck_hourly_gate import REPOSITORY, WORKFLOW, timestamp, validate_slot

API = 'https://api.github.com/repos/' + REPOSITORY


def request_id(slot):
    return hashlib.sha256((REPOSITORY + '|' + slot).encode()).hexdigest()[:24]


def validate_request(value, now):
    if (value.get('schemaVersion') != 1 or value.get('repository') != REPOSITORY
            or value.get('workflow') != WORKFLOW or value.get('source') != 'ecs-ck-hourly'):
        raise ValueError('Unexpected request identity')
    validate_slot(value.get('slot', ''), now)
    requested = timestamp(value.get('requestedAt'))
    if requested > now + timedelta(minutes=2) or now - requested > timedelta(hours=2):
        raise ValueError('Invalid request age')
    if value.get('requestId') != request_id(value['slot']):
        raise ValueError('Request ID mismatch')


def dispatch_decision(runs, request):
    title = 'CK hourly ' + request['slot']
    if any(run.get('display_title') == title for run in runs):
        return 'already_requested'
    if any(run.get('status') != 'completed' for run in runs):
        return 'active_capture'
    return 'dispatch'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api(path, token, value=None):
    body = json.dumps(value).encode() if value is not None else None
    request = Request(API + path, data=body, headers={
        'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
        'Content-Type': 'application/json', 'User-Agent': 'CK-Hourly-Relay/1.0',
    })
    with build_opener(NoRedirect()).open(request, timeout=30) as response:
        raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError('GitHub response too large')
        return json.loads(raw) if raw else {}


def main():
    token = os.environ['GH_TOKEN']
    sha = os.environ['CK_REQUEST_SHA']
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('Invalid fixed request commit')
    content = api('/contents/ck-hourly/request.json?ref=' + sha, token)
    request = json.loads(base64.b64decode(content['content']))
    validate_request(request, datetime.now(timezone.utc))
    runs = api('/actions/workflows/' + WORKFLOW + '/runs?per_page=50', token)['workflow_runs']
    decision = dispatch_decision(runs, request)
    if decision != 'dispatch':
        print(json.dumps({'marker': 'CK_HOURLY_REQUEST_SKIPPED', 'reason': decision, 'slot': request['slot']}))
        return
    result = api('/actions/workflows/' + WORKFLOW + '/dispatches', token,
                 {'ref': 'main', 'inputs': {'hourly_slot': request['slot']}})
    print(json.dumps({'marker': 'CK_HOURLY_DISPATCH_ACCEPTED', 'slot': request['slot'],
                      'runId': result.get('workflow_run_id')}))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Authentication material and HTTP response bodies are never logged.
        raise SystemExit('CK_HOURLY_RELAY_FAILED: ' + type(error).__name__)
