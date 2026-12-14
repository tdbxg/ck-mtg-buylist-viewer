"""Deduplicate CK captures after the existing shared workflow lock is held."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re

REPOSITORY = 'tdbxg/ck-mtg-buylist-viewer'
WORKFLOW = 'update-buylist.yml'
MINUTE = 47


def timestamp(value):
    if not isinstance(value, str) or not re.search(r'(Z|[+-]\d\d:\d\d)$', value):
        raise ValueError('Timezone-aware timestamp required')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return result.astimezone(timezone.utc)


def validate_slot(value, now):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:47:00Z', value):
        raise ValueError('Canonical UTC slot required')
    slot = timestamp(value)
    if slot.minute != MINUTE or slot.second or slot.microsecond:
        raise ValueError('Invalid hourly slot')
    if slot > now + timedelta(seconds=60) or now - slot > timedelta(hours=2):
        raise ValueError('Future or expired hourly slot')
    return slot


def valid_previous(meta, now):
    if not isinstance(meta, dict):
        return None
    try:
        generated = timestamp(meta['generatedAt'])
        if (type(meta.get('cards')) is not int or meta['cards'] < 100000
                or not isinstance(meta.get('cardKingdomCreatedAt'), str)
                or not meta['cardKingdomCreatedAt'] or generated > now):
            return None
        return generated
    except (KeyError, ValueError, TypeError):
        return None


def decide(meta, event, slot='', now=None):
    now = now or datetime.now(timezone.utc)
    boundary = validate_slot(slot, now) if slot else None
    previous = valid_previous(meta, now)
    if previous is None:
        return {'refresh': True, 'reason': 'previous_metadata_unusable'}
    if boundary is not None:
        covered = previous >= boundary - timedelta(minutes=5)
        return {'refresh': not covered, 'reason': 'hourly_slot_covered' if covered else 'hourly_slot_due'}
    if event == 'schedule' and now - previous < timedelta(minutes=55):
        return {'refresh': False, 'reason': 'recent_capture_covers_github_fallback'}
    return {'refresh': True, 'reason': 'manual_refresh' if event == 'workflow_dispatch' else 'capture_due'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--metadata', type=Path, default=Path('last_update.json'))
    args = parser.parse_args()
    try:
        meta = json.loads(args.metadata.read_text())
    except (OSError, ValueError):
        meta = {}
    result = decide(meta, os.environ.get('GITHUB_EVENT_NAME', ''), os.environ.get('CK_HOURLY_SLOT', ''))
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
            output.write('refresh=' + str(result['refresh']).lower() + '\n')
    print(json.dumps({'marker': 'CK_CAPTURE_GATE', **result}))


if __name__ == '__main__':
    main()
