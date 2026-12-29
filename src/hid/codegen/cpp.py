"""
author:  Benedek Kupper
date:    2025
copyright:
         This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
         If a copy of the MPL was not distributed with this file, You can obtain one at
         https://mozilla.org/MPL/2.0/."""
import sys
import os
from contextlib import contextmanager

# add the current package to the path
pkg_path = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),'../..'))
sys.path.insert(0, pkg_path)

# the imports need the path above
from hid.types import HidUsageError, HidUsageRange  # noqa: E402
from hid.parser import parse_database, parse_json  # noqa: E402
from hid.codegen.common import str_to_identifier, escape_str  # noqa: E402

class CppBuilder():
    """Generate c++ header files from HID usage page database."""

    def __init__(self, dest_path):
        self.dest_path = dest_path

    def usage_value_type(self, page):
        return 'std::uint8_t' if page.max_usage < 256 else 'std::uint16_t'

    @staticmethod
    def is_numeric(page):
        """Numeric pages have no named usages, only a (possibly empty) single usage range."""
        return not page.usages or (len(page.usages) == 1 and isinstance(page.usages[0], HidUsageRange))

    def page_filename(self, page_name):
        return f'{page_name.lower()}.hpp'

    def header(self, name, includes = '#include "hid/usage.hpp"\n'):
        return ( '#pragma once\n'
                 '\n'
                f'{includes}'
                 '\n'
                 'namespace hid::page\n'
                 '{\n')

    def numeric(self, page, name):
        # the usage IDs are numbers, they need the full ID range
        value_type = 'std::uint16_t'
        if page.usages:
            usage_range = page.usages[0]
            id_min, id_max = usage_range.id_min, usage_range.id_max
            name_format = usage_range.name(None)
        else:
            # undefined range, e.g. Unicode page: all non-zero IDs are valid
            id_min, id_max = 1, 0xffff
            name_format = page.description + ' {}'
        # the format string's {} is substituted with the usage ID by the user
        name_format = escape_str(name_format)
        conditions = []
        if id_min > 0:
            conditions.append('id != 0' if id_min == 1 else f'id >= 0x{id_min:04x}')
        if id_max < 0xffff:
            conditions.append(f'id <= 0x{id_max:04x}')
        condition = ' && '.join(conditions) if conditions else 'true'
        return (f'class {name.lower()};\n'
                 'template <>\n'
                f'constexpr auto get_info<{name.lower()}>()\n'
                 '{\n'
                f'    return info(0x{page.id:04x}, 0x{id_max:04x}, "{escape_str(page.description)}",\n'
                f'                [](hid::usage_id_t id) {{ return ({condition}) ? "{name_format}" : nullptr; }});\n'
                 '}\n'
                f'class {name.lower()}\n'
                 '{\n'
                 'public:\n'
                 '    constexpr operator usage_id_t() const { return id; }\n'
                f'    explicit constexpr {name.lower()}({value_type} value)\n'
                 '        : id(value)\n'
                 '    {}\n'
                f'    {value_type} id{{}};\n'
                 '};\n')

    @staticmethod
    def enumerator_identifiers(page, table):
        """Map the usage IDs to unique C++ enumerator identifiers."""
        identifiers = {}
        owners = {}
        for uid, usage_name in table.items():
            identifier = str_to_identifier(usage_name)
            if identifier is None:
                raise HidUsageError(f'Page {page.name}: usage 0x{uid:04x} "{usage_name}" '
                                    'has no valid identifier')
            if identifier in owners:
                other = owners[identifier]
                raise HidUsageError(f'Page {page.name}: usages 0x{other:04x} "{table[other]}" and '
                                    f'0x{uid:04x} "{usage_name}" have the same identifier {identifier}')
            owners[identifier] = uid
            identifiers[uid] = identifier
        return identifiers

    def enum(self, page, name):
        table = page.usage_ids_names()
        value_type = self.usage_value_type(page)
        cases = ''.join(
                f'                    case 0x{uid:04x}: return "{escape_str(usage_name)}";\n'
                for uid, usage_name in table.items())

        enumerators = ''.join(
                f'    {identifier} = 0x{uid:04x},\n'
                for uid, identifier in self.enumerator_identifiers(page, table).items())

        return (f'enum class {name.lower()} : {value_type};\n'
                f'template <>\n'
                f'constexpr auto get_info<{name.lower()}>()\n'
                 '{\n'
                f'    return info(0x{page.id:04x}, 0x{page.max_usage:04x}, "{escape_str(page.description)}",\n'
                 '                [](hid::usage_id_t id) {\n'
                 '                    switch (id) {\n'
                f'{cases}'
                 '                    default:     return (const char*)nullptr;\n'
                 '                    }\n'
                f'                }}, 0x{page.ius_mask:04x});\n'
                 '}\n'
                f'enum class {name.lower()} : {value_type}\n'
                 '{\n'
                f'{enumerators}'
                 '};\n')

    def footer(self, name):
        return ('} // namespace hid::page\n')

    def open_page_file(self, page_name):
        filepath = os.path.join(self.dest_path, self.page_filename(page_name))
        return open(filepath, 'w', encoding='utf-8')

    def summary_path(self):
        return os.path.join(self.dest_path, self.page_filename('all'))

    def summary_matches(self, tag):
        if tag is None or not os.path.exists(self.summary_path()):
            return False
        with open(self.summary_path(), encoding='utf-8') as file:
            return file.readline() == f'// {tag}\n'

    def numeric_page(self, page):
        page_name = str_to_identifier(page.name).lower()
        with self.open_page_file(page_name) as file:
            file.write(self.header(page_name))
            file.write(self.numeric(page, page_name))
            file.write(self.footer(page_name))
            return page_name

    def enum_page(self, page):
        page_name = str_to_identifier(page.name).lower()
        with self.open_page_file(page_name) as file:
            file.write(self.header(page_name))
            file.write(self.enum(page, page_name))
            file.write(self.footer(page_name))
            return page_name

    def summary_file(self, pages, tag=None):
        name = 'all'
        headers = ''.join(
                f'#include "{page}.hpp"\n'
                for page in pages)
        cases = ''.join(
                f'    case   get_info<{page}>().page_id:\n'
                f'    return get_info<{page}>();\n'
                for page in pages)
        with self.open_page_file(name) as file:
            if tag is not None:
                file.write(f'// {tag}\n')
            file.write(self.header(name, headers))
            file.write(
                 'constexpr auto get_page_info(page_id_t page_id)\n'
                 '{\n'
                 '    switch (page_id) {\n'
                f'{cases}'
                 '    default:\n'
                 '    return get_info<hid::nullusage_t>();\n'
                 '    }\n'
                 '}\n'
            )
            file.write(self.footer(name))


@contextmanager
def output_lock(out_path):
    os.makedirs(out_path, exist_ok=True)
    if os.name == 'nt':
        import ctypes
        import hashlib
        from ctypes import wintypes

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
        kernel.ReleaseMutex.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        path = os.path.normcase(os.path.realpath(out_path))
        name = 'Global\\hid-codegen-' + hashlib.sha256(os.fsencode(path)).hexdigest()
        handle = kernel.CreateMutexW(None, False, name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            result = kernel.WaitForSingleObject(handle, 0xffffffff)
            if result not in (0, 0x80):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                yield
            finally:
                kernel.ReleaseMutex(handle)
        finally:
            kernel.CloseHandle(handle)
    else:
        import fcntl

        directory = os.open(out_path, os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(directory, fcntl.LOCK_UN)
        finally:
            os.close(directory)


def clean_output(out_path):
    """Prepare the output directory: remove the previously generated files.
    Refuses to remove headers if the directory contains unexpected files."""
    if not os.path.exists(out_path):
        os.makedirs(out_path)
        return
    entries = list(os.scandir(out_path))
    foreign = [e.name for e in entries if not (e.is_file() and e.name.endswith('.hpp'))]
    if foreign:
        raise HidUsageError(f'Output path "{out_path}" contains other than generated files: '
                            f'{", ".join(sorted(foreign))}')
    for entry in entries:
        os.remove(entry.path)


def main():
    import argparse
    arg_parser = argparse.ArgumentParser(description='Generate C++ headers from the HID usage tables.')
    arg_parser.add_argument('output_path', help='the output directory, '
                            'it may only contain previously generated headers')
    arg_parser.add_argument('tag', nargs='?', default=None,
                            help='version tag, generation is skipped if the output has the same tag')
    arg_parser.add_argument('--json', metavar='JSON_PATH', default=None,
                            help='use the official JSON attachment of the HUT document as input '
                            'instead of the local database (the output is not API compatible)')
    args = arg_parser.parse_args()

    out_path = os.path.abspath(args.output_path)
    builder = CppBuilder(out_path)

    try:
        with output_lock(out_path):
            previous_lock = os.path.join(out_path, '.hid-codegen.lock')
            if os.path.isfile(previous_lock):
                os.remove(previous_lock)
            if builder.summary_matches(args.tag):
                print(f'HID usages at path "{out_path}" are up to date.')
                return 0

            hid_pages = parse_json(args.json) if args.json else parse_database()

            # delete previous generation
            clean_output(out_path)

            page_names = []
            for p in hid_pages:
                if builder.is_numeric(p):
                    page_names.append(builder.numeric_page(p))
                else:
                    page_names.append(builder.enum_page(p))
            # written last, so its presence marks a complete generation
            builder.summary_file(page_names, args.tag)
    except HidUsageError as ex:
        print(f'HID usages code generation failed: {ex}', file=sys.stderr)
        return 1

    print(f'HID usages code generation to path "{out_path}" is complete.')
    return 0


# This file can be directly executed to perform code generation.
if __name__ == "__main__":
    sys.exit(main())
