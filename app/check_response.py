"""Read-only assertions over an existing health response. No scripts or custom URLs."""
import html
import json
import re
import time


def profiles(root):
    path = root / 'checks.json'
    try:
        if not path.exists() and not path.is_symlink():
            return {}
        if path.resolve() == path and path.is_file() and path.stat().st_size <= 256_000:
            value = json.loads(path.read_bytes())
            if isinstance(value, dict):
                return value
    except (OSError, RuntimeError, ValueError, RecursionError):
        pass
    return None


def valid(rule):
    """One HTML title substring or top-level JSON fields. No regex or expression language."""
    def text(value):
        return isinstance(value, str) and bool(value.strip()) and len(value) <= 180

    if not isinstance(rule, dict) or not rule:
        return False
    if 'title' in rule:
        return len(rule) == 1 and text(rule['title'])
    keys, equals = rule.get('keys', []), rule.get('equals', {})
    return (set(rule) <= {'keys', 'equals'} and isinstance(keys, list) and isinstance(equals, dict)
            and 0 < len(keys) + len(equals) <= 32 and all(text(key) for key in [*keys, *equals])
            and all(type(v) is bool or text(v) for v in equals.values()))


def _json(body, rule):
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return 'review', 'Expected a valid JSON health response.'
    if not isinstance(data, dict):
        return 'review', 'Expected a JSON object.'
    signals = [data[k] for k in ('ok', 'ready', 'healthy', 'runtime_ready') if k in data]
    status = str(data.get('status', '')).lower()
    if False in signals or status in ('degraded', 'error', 'unhealthy', 'failed', 'down', 'unavailable'):
        return 'review', 'The service reported a problem.'
    if rule:
        if any(key not in data for key in rule.get('keys', [])):
            return 'review', 'Required JSON fields are missing.'
        for key, expected in rule.get('equals', {}).items():
            if type(data.get(key)) is not type(expected) or data.get(key) != expected:
                return 'review', 'A required JSON value did not match.'
        return 'pass', 'Expected JSON fields and values verified.'
    if any(signal is True for signal in signals) or status in ('healthy', 'ready', 'ok', 'up'):
        return 'pass', 'Service reports ready.'
    return 'unknown', 'JSON returned. Add the expected fields in Project Media/checks.json.'


def verify(response, rule, name):
    """Keep response bodies and expectation values out of the report and history."""
    if not rule and response.status == 204:
        return 'pass', 'Health endpoint returned no content.'
    if (response.getheader('Content-Encoding') or 'identity').lower() != 'identity':
        return 'unknown', 'Content encoding prevented verification.'
    want_title = rule and 'title' in rule
    json_body = (bool(rule and not want_title) or
                 (not rule and 'json' in (response.getheader('Content-Type') or '').lower()))
    limit = 4 * 1024 * 1024 if json_body else 256 * 1024
    body = bytearray()
    deadline = time.monotonic() + 1.5
    while len(body) <= limit:
        chunk = response.read1(min(65536, limit + 1 - len(body)))
        if not chunk:
            break
        body.extend(chunk)
        if not json_body and b'</title>' in body[-len(chunk)-8:].lower():
            break
        if time.monotonic() > deadline:
            return 'unknown', 'Content verification timed out.'
    if len(body) > limit:
        return 'unknown', 'Response exceeded the verification limit.'
    if json_body:
        return _json(body, rule)
    if not body:
        return 'review', 'Empty page returned.'
    match = re.search(r'<title\b[^>]*>([^<]*)</title\s*>', body.decode('utf-8', 'replace'), re.I)
    if match:
        title = ' '.join(html.unescape(match[1]).casefold().split())
        expected = ' '.join((rule['title'] if rule else name).casefold().split())
        if expected and expected in title:
            return 'pass', 'Expected page title verified.'
    if rule:
        return 'review', 'Expected page title missing. Check the app and port.'
    return 'unknown', 'Page returned. Add the expected title in Project Media/checks.json.'
