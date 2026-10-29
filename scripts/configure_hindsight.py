#!/usr/bin/env python3
"""Explicitly map this checkout to its stable Hindsight bank in user configuration."""
import argparse
import json
import os
from pathlib import Path
import tempfile

BANK = 'projects::transputer::veriputer'


def configure(path, checkout, api_url=None):
    data = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data, dict) or not isinstance(data.get('mapPathToBank', {}), dict):
        raise ValueError('Hindsight configuration and mapPathToBank must be objects')
    if api_url:
        data['serverMode'] = 'self-hosted'
        data['apiUrl'] = api_url
    data.setdefault('mapPathToBank', {})[str(checkout.resolve())] = BANK
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        json.dump(data, output, indent=2)
        output.write('\n')
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path.home() / '.hindsight/coding-agent.json')
    parser.add_argument('--api-url', help='optional self-hosted server URL; existing connection settings are retained otherwise')
    args = parser.parse_args()
    try:
        configure(args.config.expanduser(), Path(__file__).resolve().parents[1], args.api_url)
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + '\n')
    print('Mapped this checkout to ' + BANK + '; restart the agent session to apply it.')


if __name__ == '__main__':
    main()
