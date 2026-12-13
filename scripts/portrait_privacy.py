"""Keep generated portrait work separate from candidate media and bundles."""
from pathlib import Path

MARKER = ".cutroom-private"
VAULT = "portraits.private.json"


def mark(directory):
    """Only for new, dedicated output directories."""
    (directory/MARKER).touch(mode=0o600,exist_ok=False)
    with (directory/".gitignore").open("x",encoding="utf8") as stream:
        stream.write("*\n")


def marked(directory):
    return any((directory/name).exists() or (directory/name).is_symlink()
               for name in (MARKER,VAULT))


def private(directory):
    root = Path(directory).resolve()
    return any(marked(parent) for parent in (root,*root.parents))
