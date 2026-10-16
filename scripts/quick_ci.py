"""Validate explicit warm/cold routing evidence for the required quick gate."""
import argparse
import hashlib
import json
from pathlib import Path


def route(directory, status, head):
    selection = json.loads((directory / 'selection.json').read_text())
    result = json.loads((directory / 'results.json').read_text())
    for key in ('head', 'base', 'selection_sha256', 'tests', 'programs', 'broad_trace'):
        if selection[key] != result[key]:
            raise ValueError('Selection/result mismatch: ' + key)
    if selection['head'] != head:
        raise ValueError('Validation ran at a different head')
    workload = {key: selection[key] for key in ('tests', 'programs', 'broad_trace')}
    if hashlib.sha256(json.dumps(workload, sort_keys=True).encode()).hexdigest() != selection['selection_sha256']:
        raise ValueError('Invalid workload digest')
    clean = not result['failures'] and not result['skipped'] and not result['unexpected_successes']
    if (status == 0 and result['passed'] is True and result['deferred'] is False and
            not result['errors'] and clean and not result['cache_misses']):
        return 'complete'
    if (status == 75 and result['passed'] is False and result['deferred'] is True and
            result['cache_misses'] and result['errors'] == len(result['cache_misses']) and clean):
        return 'deferred'
    raise ValueError('Validation failed; only an explicit cache miss may select cold validation')


def accepted(warm_result, warm_route, cold_result, cold_route):
    return ((warm_result, warm_route, cold_result, cold_route) in
            (('success', 'complete', 'skipped', ''), ('success', 'deferred', 'success', 'complete')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest='command', required=True)
    routing = subcommands.add_parser('route')
    routing.add_argument('--directory', type=Path, required=True)
    routing.add_argument('--exit-code', type=int, required=True)
    routing.add_argument('--head', required=True)
    finish = subcommands.add_parser('finish')
    for name in ('warm-result', 'warm-route', 'cold-result', 'cold-route'):
        finish.add_argument('--' + name, required=True)
    args = parser.parse_args()
    if args.command == 'route':
        print('route=' + route(args.directory, args.exit_code, args.head))
    elif not accepted(args.warm_result, args.warm_route, args.cold_result, args.cold_route):
        raise SystemExit('Required quick coverage did not complete successfully')


if __name__ == '__main__':
    main()
