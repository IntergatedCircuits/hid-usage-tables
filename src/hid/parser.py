"""
author:  Benedek Kupper
date:    2021
copyright:
         This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
         If a copy of the MPL was not distributed with this file, You can obtain one at
         https://mozilla.org/MPL/2.0/."""
import re
import os
import json
try:
    import tomllib
except ImportError:
    import tomli as tomllib
from hid.types import HidUsageError, HidUsageType, HidUsage, HidUsageRange, HidPage

class HidParserError(HidUsageError):
    """Failed to parse a line in file"""
    def __init__(self, page : HidPage, filepath : str = None, line : int = None, reason : str = None):
        msg = 'HID usage parsing error'
        if page is not None:
            msg += f' on page {page.name}'
        if filepath is not None:
            msg += f', in file {filepath}'
            if line is not None:
                msg += f':{line}'
        if reason is not None:
            msg += f': {reason}'
        super().__init__(msg)

_CANONICAL_USAGE_KEY = re.compile(r'^0x(?:0[1-9a-f]|[1-9a-f][0-9a-f]{1,3})$')
_HUT_KINDS = {'LC', 'OOC', 'MC', 'OSC', 'RTC', 'Sel', 'SV', 'SF', 'DV', 'DF',
              'NAry', 'CA', 'CL', 'CP', 'US', 'UM', 'BB'}


def _key_error(filepath, page, key, reason):
    raise HidParserError(page, filepath, reason=f'key {key}: {reason}')


def _check_id_value(value, filepath, page, key, field='ID'):
    if type(value) is not int or not 1 <= value <= 0xffff:
        _key_error(filepath, page, key, f'{field} must be in 0x0001–0xffff')
    return value


def _parse_kinds(value, filepath, page, key):
    if type(value) is str:
        if value not in _HUT_KINDS:
            _key_error(filepath, page, key, f'invalid kind "{value}"')
        return [HidUsageType(value)]
    if type(value) is list:
        if len(value) < 2:
            _key_error(filepath, page, key, 'a kind array must contain at least two entries')
        if any(type(kind) is not str or kind not in _HUT_KINDS for kind in value):
            _key_error(filepath, page, key, 'invalid HUT kind')
        if len(set(value)) != len(value):
            _key_error(filepath, page, key, 'kind array entries must be distinct')
        return [HidUsageType(kind) for kind in value]
    _key_error(filepath, page, key, 'kinds must be a string or array')


def parse_page(filepath : str, shortname : str) -> HidPage:
    """Parse an HID usage page TOML file into HidPage."""
    filename_match = re.fullmatch(r'(?P<id>[0-9a-fA-F]{4})-(?P<name>[a-zA-Z0-9_-]*)\.toml', os.path.basename(filepath))
    if filename_match is None:
        raise HidParserError(None, filepath, reason='file name does not match <4 hex digits>-<short name>.toml')

    try:
        with open(filepath, mode='rb') as file:
            data = tomllib.load(file)
    except tomllib.TOMLDecodeError as ex:
        line = getattr(ex, 'lineno', None)
        raise HidParserError(None, filepath, line, str(ex)) from ex

    if 'page' not in data or type(data['page']) is not int:
        raise HidParserError(None, filepath, reason='key page: page ID must be an integer')
    if 'name' not in data or type(data['name']) is not str:
        raise HidParserError(None, filepath, reason='key name: page name must be a string')

    page_id = data['page']
    if not 1 <= page_id <= 0xffff:
        raise HidParserError(None, filepath, reason='key page: page ID must be in 0x0001–0xffff')
    if page_id != int(filename_match.group('id'), 16):
        raise HidParserError(None, filepath, reason=f'key page: 0x{page_id:04x} does not match file name')

    unknown = set(data) - {'page', 'name', 'usages', 'ranges', 'modifiers'}
    if unknown:
        raise HidParserError(None, filepath, reason=f'unexpected key {sorted(unknown)[0]}')

    for table_name in ('usages', 'ranges', 'modifiers'):
        if table_name in data and type(data[table_name]) is not dict:
            raise HidParserError(None, filepath, reason=f'key {table_name}: table must be a table')

    page = HidPage(page_id, shortname, data['name'])
    coverage = set()

    for key, value in data.get('usages', {}).items():
        if not _CANONICAL_USAGE_KEY.fullmatch(key):
            _key_error(filepath, page, key, 'usage key is not canonical hexadecimal')
        uid = int(key, 16)
        if type(value) is not list or len(value) not in (2, 3):
            _key_error(filepath, page, key, 'usage value must be a 2- or 3-element array')
        if type(value[1]) is not str:
            _key_error(filepath, page, key, 'usage name must be a string')
        kinds = _parse_kinds(value[0], filepath, page, key)
        details = {}
        if len(value) == 3:
            if type(value[2]) is not dict:
                _key_error(filepath, page, key, 'usage details must be a table')
            unknown_details = set(value[2]) - {'spec', 'members'}
            if unknown_details:
                _key_error(filepath, page, key, f'unknown details key {sorted(unknown_details)[0]}')
            details = value[2]
            if 'spec' in details and (type(details['spec']) is not str or details['spec'] == value[1]):
                _key_error(filepath, page, key, 'spec must be a string differing from the name')
            if 'members' in details:
                if HidUsageType.NAMED_ARRAY not in kinds:
                    _key_error(filepath, page, key, 'members is only valid for NAry usages')
        if uid in coverage:
            _key_error(filepath, page, key, 'ID overlaps another usage or range')
        coverage.add(uid)
        page.add(HidUsage(value[1], kinds, uid,
                          spec=details.get('spec'), members=details.get('members')))

    for key, value in data.get('ranges', {}).items():
        if not _CANONICAL_USAGE_KEY.fullmatch(key):
            _key_error(filepath, page, key, 'range key is not canonical hexadecimal')
        first = int(key, 16)
        if type(value) is not dict:
            _key_error(filepath, page, key, 'range value must be a table')
        allowed = {'last', 'kinds', 'name', 'start', 'step', 'spec'}
        unknown_range = set(value) - allowed
        if unknown_range:
            _key_error(filepath, page, key, f'unknown range key {sorted(unknown_range)[0]}')
        if not {'last', 'kinds', 'name'} <= set(value):
            _key_error(filepath, page, key, 'range requires last, kinds and name')
        last = _check_id_value(value['last'], filepath, page, key, 'last')
        if first > last:
            _key_error(filepath, page, key, 'range first is greater than last')
        kinds = _parse_kinds(value['kinds'], filepath, page, key)
        name = value['name']
        if type(name) is not str or name.count('{}') != 1:
            _key_error(filepath, page, key, 'range name must contain {} exactly once')
        start = value.get('start', 1)
        step = value.get('step', 1)
        if type(start) is not int or type(step) is not int:
            _key_error(filepath, page, key, 'range start and step must be integers')
        if 'spec' in value and (type(value['spec']) is not str or value['spec'] == name):
            _key_error(filepath, page, key, 'spec must be a string differing from the name')
        for uid in range(first, last + 1):
            if uid in coverage:
                _key_error(filepath, page, key, 'ID overlaps another usage or range')
            coverage.add(uid)
        page.add(HidUsageRange(name, kinds, first, last, start, step, value.get('spec')))

    if len(data.get('ranges', {})) == 1 and not data.get('usages', {}):
        first_key = next(iter(data['ranges']))
        first = int(first_key, 16)
        range_value = next(iter(data['ranges'].values()))
        start = range_value.get('start', 1)
        step = range_value.get('step', 1)
        if start != first or step != 1:
            _key_error(filepath, page, first_key, 'single-range page must number usages by ID')

    for key, name in data.get('modifiers', {}).items():
        if not _CANONICAL_USAGE_KEY.fullmatch(key):
            _key_error(filepath, page, key, 'modifier key is not canonical hexadecimal')
        uid = int(key, 16)
        if type(name) is not str:
            _key_error(filepath, page, key, 'modifier value must be a string')
        if uid in coverage:
            _key_error(filepath, page, key, 'ID overlaps another usage or range')
        coverage.add(uid)
        page.add(HidUsage(name, [HidUsageType.INLINE_USAGE_SWITCH], uid))

    for uid in data.get('modifiers', {}):
        modifier = int(uid, 16)
        if modifier & page._max_usage:
            _key_error(filepath, page, uid, 'modifier shares bits with the page highest usage ID')

    for usage in page.usages:
        if getattr(usage, 'members', None) is None:
            continue
        members = getattr(usage, 'members', None)
        if type(members) is not list:
            _key_error(filepath, page, f'0x{usage.id_range()[0]:04x}', 'members must be an array')
        for member in members:
            if type(member) is int:
                member_first = member_last = member
            elif type(member) is list and len(member) == 2:
                member_first, member_last = member
            else:
                _key_error(filepath, page, f'0x{usage.id_range()[0]:04x}', 'invalid NAry member')
            if type(member_first) is not int or type(member_last) is not int:
                _key_error(filepath, page, f'0x{usage.id_range()[0]:04x}', 'NAry member IDs must be integers')
            if member_first > member_last:
                _key_error(filepath, page, f'0x{usage.id_range()[0]:04x}', 'NAry member range is reversed')
            if member_last <= 0xffff:
                for member_id in range(member_first, member_last + 1):
                    if member_id not in coverage:
                        _key_error(filepath, page, f'0x{usage.id_range()[0]:04x}',
                                   f'NAry member 0x{member_id:04x} does not exist on this page')

    return page

def local_database_path() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../pages'))

def parse_database(pages_path : str = local_database_path()):
    """Parse all HID page TOML files on the path"""
    filename_regex = re.compile(r'(?P<id>[0-9a-fA-F]{4})\-(?P<name>[a-zA-Z0-9_\-]*)\.toml')

    hid_pages = []
    # sorted for a deterministic output
    for filename in sorted(os.listdir(pages_path)):
        match = filename_regex.fullmatch(filename)
        if (match is None):
            print(f'File "{filename}" not recognized as HID page document')
            continue
        # errors are propagated, an incomplete database shall not be used
        hid_pages.append(parse_page(os.path.join(pages_path, filename), match.group('name')))

    page_ids = {page.id for page in hid_pages}
    for page in hid_pages:
        for usage in page.usages:
            members = getattr(usage, 'members', None)
            if usage.types == [HidUsageType.INLINE_USAGE_SWITCH] or members is None:
                continue
            if type(members) is not list:
                continue
            for member in members:
                pair = member if type(member) is list else [member, member]
                if type(pair) is not list or len(pair) != 2:
                    continue
                member_first, member_last = pair
                if type(member_first) is not int or type(member_last) is not int:
                    continue
                if member_last > 0xffff:
                    first_page = member_first >> 16
                    last_page = member_last >> 16
                    if first_page != last_page or first_page not in page_ids:
                        raise HidParserError(page, None, reason=(
                            f'key 0x{usage.id:04x}: extended NAry member points outside the database'))

    return hid_pages

def parse_json_page(page_obj : dict) -> HidPage:
    """Parse an HID usage page from USB.org/HID document JSON format usage page object."""

    # create this page
    name = page_obj['Name']
    page = HidPage(page_obj['Id'], name, name)

    try:
        if page_obj['Kind'] == 'Defined':
            # single IDs
            for usage_obj in page_obj['UsageIds']:
                types = [HidUsageType(t) for t in usage_obj['Kinds']]
                uid = usage_obj['Id']
                usage = HidUsage(json_name(usage_obj['Name']), types, uid)
                page.add(usage)
        elif page_obj['Kind'] == 'Generated':
            # full range, the name is the prefix followed by the usage ID
            gen_obj = page_obj['UsageIdGenerator']
            types = [HidUsageType(t) for t in gen_obj['Kinds']]
            id_min = gen_obj['StartUsageId']
            id_max = gen_obj['EndUsageId']
            name_expr = f'{json_name(gen_obj["NamePrefix"])} {{}}'
            usage = HidUsageRange(name_expr, types, id_min, id_max, id_min, 1)
            page.add(usage)
        else:
            raise HidParserError(page, reason=f'unknown page kind "{page_obj["Kind"]}"')
    except HidParserError:
        raise
    except (ValueError, HidUsageError) as ex:
        raise HidParserError(page, reason=str(ex)) from ex

    return page

def json_name(name : str) -> str:
    """The JSON contains some LaTeX escape sequences in names (e.g. VT\\_NULL)"""
    return name.replace('\\_', '_')

def parse_json(json_path : str) -> list:
    """Parse HID usages from USB.org/HID document JSON attachment."""

    hid_pages = []

    with open(json_path, mode='rt', encoding='utf-8') as file:
        data = json.load(file)

        # sorted for a deterministic output
        for usage_page in sorted(data['UsagePages'], key=lambda p: p['Id']):
            # errors are propagated, an incomplete database shall not be used
            hid_pages.append(parse_json_page(usage_page))

    return hid_pages
