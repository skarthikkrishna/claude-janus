"""Read-only verbs and request-verb output (spec 7.5, D5). P1-03: doctor."""

import argparse

from janus import __version__


def build_parser():
    parser = argparse.ArgumentParser(prog="janus", description="Janus v2 harness CLI.")
    parser.add_argument("--version", action="version", version="janus " + __version__)
    sub = parser.add_subparsers(dest="verb")
    sub.add_parser("doctor", help="check the installation and the state home")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.verb == "doctor":
        from janus import doctor
        return doctor.run()
    parser.print_help()
    return 0
