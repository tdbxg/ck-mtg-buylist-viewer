"""Read a gzip JSON snapshot without materializing its large items array."""
import gzip
import json


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate snapshot JSON key: ' + key)
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError('Non-JSON numeric constant: ' + value)


class _Reader:
    def __init__(self, stream, chunk_size=65536, value_limit=8 * 1024 * 1024):
        self.stream, self.chunk_size, self.value_limit = stream, chunk_size, value_limit
        self.buffer, self.pos, self.eof = '', 0, False
        self.decoder = json.JSONDecoder(object_pairs_hook=_unique_object, parse_constant=_reject_constant)

    def more(self):
        chunk = self.stream.read(self.chunk_size)
        self.buffer = self.buffer[self.pos:] + chunk
        self.pos = 0
        if len(self.buffer) > self.value_limit:
            raise ValueError('Oversized snapshot JSON value')
        if not chunk:
            self.eof = True

    def peek(self):
        while True:
            while self.pos < len(self.buffer) and self.buffer[self.pos] in ' \t\r\n':
                self.pos += 1
            if self.pos < len(self.buffer):
                return self.buffer[self.pos]
            if self.eof:
                return ''
            self.more()

    def take(self, token):
        if self.peek() != token:
            raise ValueError('Malformed snapshot JSON: expected ' + token)
        self.pos += 1

    def value(self):
        self.peek()
        while True:
            try:
                value, end = self.decoder.raw_decode(self.buffer, self.pos)
                # A number ending exactly on a chunk boundary may continue.
                if end == len(self.buffer) or self.buffer[end] not in ',]}: \t\r\n':
                    if not self.eof:
                        self.more()
                        continue
                    if end != len(self.buffer):
                        raise ValueError('Invalid snapshot value boundary')
                self.pos = end
                return value
            except json.JSONDecodeError as error:
                if self.eof:
                    raise ValueError('Invalid or truncated snapshot JSON') from error
                self.more()


def snapshot_parts(path, *, chunk_size=65536, array_field='items', compressed=True, auxiliary_arrays=()):
    """Yield metadata fields and individual ``item`` records; validate EOF.

    An ``items_count`` event distinguishes an empty array from a missing array.
    The selected array field defaults to "items"; CK snapshots use "cards".
    Consumers must exhaust this generator to validate the complete document.
    """
    if not isinstance(array_field, str) or not array_field or array_field in ('item', 'items_count'):
        raise ValueError('Invalid snapshot array field')
    auxiliary_arrays = tuple(auxiliary_arrays)
    reserved = {'item', 'items_count'}
    if any(not isinstance(name, str) or not name or name == array_field or name in reserved for name in auxiliary_arrays):
        raise ValueError('Invalid auxiliary snapshot array field')
    for name in auxiliary_arrays: reserved.update((name + '_item', name + '_count'))
    if len(set(auxiliary_arrays)) != len(auxiliary_arrays) or any(name in reserved for name in auxiliary_arrays):
        raise ValueError('Conflicting auxiliary snapshot array field')
    opener = gzip.open if compressed else open
    with opener(path, 'rt', encoding='utf-8') as stream:
        reader = _Reader(stream, chunk_size=chunk_size)
        reader.take('{')
        keys = set()
        while reader.peek() != '}':
            key = reader.value()
            if not isinstance(key, str) or key in keys or key in reserved:
                raise ValueError('Invalid or duplicate snapshot field')
            keys.add(key)
            reader.take(':')
            if key == array_field or key in auxiliary_arrays:
                reader.take('[')
                count = 0
                while reader.peek() != ']':
                    item = reader.value()
                    if not isinstance(item, dict):
                        raise ValueError('Snapshot item must be an object')
                    count += 1
                    yield 'item' if key == array_field else key + '_item', item
                    if reader.peek() == ']':
                        break
                    reader.take(',')
                    if reader.peek() == ']':
                        raise ValueError('Trailing comma in snapshot items')
                reader.take(']')
                yield 'items_count' if key == array_field else key + '_count', count
            else:
                yield key, reader.value()
            if reader.peek() == '}':
                break
            reader.take(',')
            if reader.peek() == '}':
                raise ValueError('Trailing comma in snapshot object')
        reader.take('}')
        if reader.peek():
            raise ValueError('Unexpected trailing snapshot content')
        if array_field not in keys:
            raise ValueError('Snapshot array is missing: ' + array_field)


def snapshot_header(path, *, array_field='items', auxiliary_arrays=()):
    """Validate the complete JSON and return only metadata plus row count."""
    auxiliary_arrays = tuple(auxiliary_arrays)
    ignored = {'item', *(name + '_item' for name in auxiliary_arrays)}
    header = {key: value for key, value in snapshot_parts(path, array_field=array_field, auxiliary_arrays=auxiliary_arrays) if key not in ignored}
    meta = header.get('meta')
    if isinstance(meta, dict) and meta.get('kind') == 'retail':
        for key in ('rows', 'itemCount'):
            if key in meta and (type(meta[key]) is not int or meta[key] != header['items_count']):
                raise ValueError('Retail snapshot declared row count differs from items: ' + key)
    return header
