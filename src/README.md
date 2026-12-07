# HID usage tables tools

The code generator can be directly run with Python on `hid/codegen` path.
The expected argument is the output path, which may only contain previously generated headers
(those are removed before the new generation, any other content makes the generation fail).
An optional version tag can follow, the generation is skipped if the output was generated with the same tag.
E.g. `python hid/codegen/cpp.py ../output`

The official JSON attachment of the HID usage tables document can be used as input instead of the local database
with `--json <path>`. Its naming differs from the local database, so the generated code isn't API compatible.
