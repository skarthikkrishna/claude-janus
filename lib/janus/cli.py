"""Read-only verbs and request-verb output (spec 7.5, D5). Phase 0: --version only."""

import argparse

from janus import __version__


def build_parser():
    parser = argparse.ArgumentParser(prog="janus", description="Janus v2 harness CLI.")
    parser.add_argument("--version", action="version", version="janus " + __version__)
    return parser


def main(argv=None):
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0
