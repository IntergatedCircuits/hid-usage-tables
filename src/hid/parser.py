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

def parse_types(typestr : str) -> list:
    """Parses the types string into a list of HidUsageType"""

    # get rid of NAry value range
    typestr = typestr.partition('(')[0]

    # split into list
    typesaslist = typestr.split(',')

    # lookup in enum table
    try:
        return [HidUsageType(t) for t in typesaslist]
    except ValueError as ex:
        raise HidUsageError(f'Invalid usage type in "{typestr}"') from ex

def parse_page(filepath : str, shortname : str) -> HidPage:
    """Parses an HID usage page text file into HidPage"""
    page_regex = re.compile(r'(?P<id>[0-9a-fA-F]{4}) "(?P<name>.*)"\s*')

    single_usage_regex = re.compile(r'''
        (?P<id>[0-9a-fA-F]{2,8}?)[ ]
        (?P<types>
            [a-zA-Z,]*
            (?:NAry\(
                (?P<values>[0-9a-fA-F,:]+)?
            \))?
        )[ ]
        "(?P<name>.*)"\s*
        ''', re.VERBOSE)

    range_usage_regex = re.compile(r'''
        (?P<id_min>[0-9a-fA-F]{2,8})[:](?P<id_max>[0-9a-fA-F]{2,8})[ ]
        (?P<types>
            [a-zA-Z,]*
            (?:NAry\(
                (?P<values>[0-9a-fA-F,:]+)?
            \))?
        )[ ]
        "(?P<name>.*)"\s*
        ''', re.VERBOSE)


    page = None
    with open(filepath, mode='rt', encoding='utf-8') as file:
        # first line is the id and name of the page
        line = file.readline()
        match = page_regex.fullmatch(line)
        if match is None:
            raise HidParserError(page, filepath, 1, 'invalid page header')

        # create this page
        page = HidPage(int(match.group('id'), 16), shortname, match.group('name'))

        # read the usages by lines
        for lineno, line in enumerate(file, start=2):
            if line.isspace(): # empty lines indicate gaps in usage IDs
                continue
            try:
                if not parse_usage_line(page, line, single_usage_regex, range_usage_regex):
                    raise HidParserError(page, filepath, lineno, f'unrecognized line "{line.rstrip()}"')
            except HidParserError:
                raise
            except HidUsageError as ex:
                raise HidParserError(page, filepath, lineno, str(ex)) from ex

    return page

def parse_usage_line(page : HidPage, line : str, single_usage_regex, range_usage_regex) -> bool:
    """Parses a single usage line into the page, returns False if the line isn't recognized"""

    # try to identify as single usage
    # (inline usage switch lines, e.g. 1000 IUS "...", are also single usages)
    match = single_usage_regex.fullmatch(line)
    if match is not None:
        types = parse_types(match.group('types'))
        uid = int(match.group('id'), 16)
        if uid > 0xffff:
            # Sel values that aren't mapped to valid usage ID
            # TODO: store them in a separate container, generate separate enums
            return True

        page.add(HidUsage(match.group('name'), types, uid))
        return True

    # try to identify as range usage
    match = range_usage_regex.fullmatch(line)
    if match is not None:
        types = parse_types(match.group('types'))
        id_min = int(match.group('id_min'), 16)
        id_max = int(match.group('id_max'), 16)
        page.add(HidUsageRange(match.group('name'), types, id_min, id_max))
        return True

    return False

def local_database_path() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../pages'))

def parse_database(pages_path : str = local_database_path()):
    """Parse all HID page files on the path"""
    filename_regex = re.compile(r'(?P<id>[0-9a-fA-F]{4})\-(?P<name>[a-zA-Z0-9_\-]*)\.txt')

    hid_pages = []
    # sorted for a deterministic output
    for filename in sorted(os.listdir(pages_path)):
        match = filename_regex.fullmatch(filename)
        if (match is None):
            print(f'File "{filename}" not recognized as HID page document')
            continue
        # errors are propagated, an incomplete database shall not be used
        hid_pages.append(parse_page(os.path.join(pages_path, filename), match.group('name')))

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
            name_expr = f'{json_name(gen_obj["NamePrefix"])} {{n+{id_min}}}'
            usage = HidUsageRange(name_expr, types, id_min, id_max)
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
