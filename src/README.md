# HID usage tables tools

The code generator can be directly run with Python on `hid/codegen` path.
The expected argument is the output path, which may only contain previously generated headers
(those are removed before the new generation, any other content makes the generation fail).
An optional version tag can follow, the generation is skipped if the output was generated with the same tag.
E.g. `python hid/codegen/cpp.py ../output`

The official JSON attachment of the HID usage tables document can be used as input instead of the local database
with `--json <path>`. Its naming differs from the local database, so the generated code isn't API compatible.

The local database uses TOML 1.0 files under `pages`. Python 3.11 or newer is required.

The database can be checked against an official HUT JSON attachment:

```sh
python hid/check_hut.py <hut.json>
```

The check reports missing or extra usages, undocumented name differences, kind differences, and
incorrect `spec` values. It exits with status 1 when differences are found. Use `--pages <path>`
to check a different TOML database directory.
