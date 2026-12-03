import re
import sys
from pathlib import Path


def patch_source(path: Path) -> None:
    with path.open(encoding='utf-8', newline='') as source_file:
        source = source_file.read()

    pattern = re.compile(
        r'(?m)^(?P<indent>[ \t]*)set\(SPIRV_WARNINGS (?P<flags>.* /W2) /WX\)(?P<cr>\r?)$'
    )
    matches = list(pattern.finditer(source))
    if len(matches) != 1:
        raise RuntimeError(f'Expected one unconditional SPIRV_WARNINGS /WX setting, found {len(matches)}.')

    match = matches[0]
    source = (
        source[:match.start()]
        + f"{match.group('indent')}set(SPIRV_WARNINGS {match.group('flags')}){match.group('cr')}"
        + source[match.end():]
    )
    with path.open('w', encoding='utf-8', newline='') as source_file:
        source_file.write(source)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: patch_spirv_tools_werror.py <CMakeLists.txt>')
    patch_source(Path(sys.argv[1]))
