"""Command-line entry: refresh / lookup / dump.

Usage:
    python -m core.mapping refresh
    python -m core.mapping lookup <ecu_display> <connector>
    python -m core.mapping dump
"""
import json
import logging
import sys

from core.mapping import query as lookup_mod


def _cmd_refresh(argv):
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    table = lookup_mod.refresh_cache()
    print("parsed %d entries" % len(table))
    return 0


def _cmd_lookup(argv):
    if len(argv) not in (2, 3):
        print("usage: lookup <ecu_display> <connector> [interface]",
              file=sys.stderr)
        return 2
    ecu, connector = argv[0], argv[1]
    iface = argv[2] if len(argv) == 3 else None
    idx = lookup_mod.lookup(ecu, connector, iface)
    print(idx)
    return 0


def _cmd_dump(argv):
    table = lookup_mod._get_table()
    rows = [{"ecu": k[0], "connector": k[1], "pin": k[2],
             "candidates": [{"interface": c[0], "index": c[1]} for c in v]}
            for k, v in sorted(table.items(),
                               key=lambda kv: (kv[0][0], kv[0][1],
                                               kv[0][2] if kv[0][2] is not None else -1))]
    json.dump(rows, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "refresh":
        return _cmd_refresh(rest)
    if cmd == "lookup":
        return _cmd_lookup(rest)
    if cmd == "dump":
        return _cmd_dump(rest)
    print("unknown command: %s" % cmd, file=sys.stderr)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
