#!/usr/bin/env python3
"""Single entry point of the document-translator skill: python3 dt.py <command> ...

This top level must stay valid on old Python versions, so that the version
check below can print its message before any 3.10+ code is parsed.
"""
import os
import sys

sys.dont_write_bytecode = True

if sys.version_info < (3, 10):
    print("STOP")
    print("reason: document-translator needs Python 3.10 or newer; this is Python %d.%d"
          % (sys.version_info[0], sys.version_info[1]))
    print("next: tell the user in one message that Python 3.10 or newer is required, then stop")
    sys.exit(3)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dt.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
