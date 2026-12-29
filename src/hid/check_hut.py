"""Check the local TOML database against a HUT JSON attachment."""

import argparse
import json
import os
import sys

pkg_path = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, pkg_path)

from hid.parser import HidParserError, parse_database, parse_json  # noqa: E402


def _primitive_kinds(primitive):
    return tuple(kind.value for kind in primitive.types)


def _local_usage_info(page):
    names = {}
    kinds = {}
    specs = {}

    for primitive in page.usages:
        spec = getattr(primitive, 'spec', None)
        for uid in primitive.id_range():
            names[uid] = primitive.name(uid)
            kinds[uid] = _primitive_kinds(primitive)
            specs[uid] = spec

    return names, kinds, specs


def check_database(json_path, pages_path=None):
    local_pages = parse_database(pages_path) if pages_path else parse_database()
    hut_pages = parse_json(json_path)

    local_by_id = {page.id: page for page in local_pages}
    hut_by_id = {page.id: page for page in hut_pages}
    differences = []

    for page_id in sorted(set(local_by_id) | set(hut_by_id)):
        local = local_by_id.get(page_id)
        hut = hut_by_id.get(page_id)

        if local is None:
            differences.append(f'page 0x{page_id:04x}: present in HUT JSON but missing locally')
            continue
        if hut is None:
            differences.append(f'page 0x{page_id:04x}: present locally but missing in HUT JSON')
            continue

        local_names, local_kinds, local_specs = _local_usage_info(local)
        hut_names, hut_kinds, _ = _local_usage_info(hut)

        for uid in sorted(set(local_names) | set(hut_names)):
            key = f'page 0x{page_id:04x} usage 0x{uid:04x}'
            if uid not in hut_names:
                differences.append(f'{key}: present locally but missing in HUT JSON')
                continue
            if uid not in local_names:
                differences.append(f'{key}: present in HUT JSON but missing locally')
                continue

            hut_name = hut_names[uid]
            local_name = local_names[uid]
            local_spec = local_specs[uid]

            if local_name != hut_name:
                if local_spec == hut_name:
                    continue
                if local_spec is None:
                    differences.append(
                        f'{key}: name {local_name!r} differs from HUT {hut_name!r}, no spec')
                else:
                    differences.append(
                        f'{key}: name {local_name!r} differs from HUT {hut_name!r}; '
                        f'spec is {local_spec!r}')

            local_kind = local_kinds[uid]
            hut_kind = hut_kinds[uid]
            if local_kind != hut_kind:
                differences.append(
                    f'{key}: kinds {list(local_kind)!r} differ from HUT {list(hut_kind)!r}')

    return differences


def main():
    parser = argparse.ArgumentParser(
        description='Check the local TOML HID database against a HUT JSON attachment.')
    parser.add_argument('json_path', help='path to the HUT JSON attachment')
    parser.add_argument('--pages', metavar='PAGES_PATH', default=None,
                        help='local TOML pages directory (defaults to the bundled pages directory)')
    args = parser.parse_args()

    try:
        differences = check_database(args.json_path,
                                     os.path.abspath(args.pages) if args.pages else None)
    except (OSError, json.JSONDecodeError, HidParserError) as ex:
        print(f'HUT database check failed: {ex}', file=sys.stderr)
        return 1

    if differences:
        for difference in differences:
            print(difference)
        return 1

    print('Local TOML database matches the HUT JSON.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
