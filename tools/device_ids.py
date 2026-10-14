"""LDDEVID allocations and ISPY labels; identities select no CPU behaviour.

The tracked Verilog header is the common source of numeric constants. Family
ranges come from IMS T400 datasheet p. 63, table 11.3. Named revisions are ISPY
labels, not assertions that the implementation reproduces those steppings.
"""
from pathlib import Path
import re

HEADER = Path(__file__).resolve().parents[1] / 'rtl/t425/t425_device_ids.vh'
CONSTANTS = {name: int(value) for name, value in re.findall(
    r"localparam \[31:0\] (DEVICE_ID_\w+) = 32'd(\d+);", HEADER.read_text())}
globals().update(CONSTANTS)
NAMES = {name.removeprefix('DEVICE_ID_'): value for name, value in CONSTANTS.items()
         if not name.endswith(('_MIN', '_MAX'))}
NAMES.update({name.replace('_', ''): value for name, value in tuple(NAMES.items())})


def parse_device_id(value):
    """Accept an ISPY label or a raw unsigned 32-bit integer (decimal/hex)."""
    if isinstance(value, str):
        label = value.upper().removeprefix('DEVICE_ID_')
        if label in NAMES:
            value = NAMES[label]
        else:
            try:
                value = int(value, 0)
            except ValueError as exc:
                raise ValueError('device-id must be a known identity name or an unsigned 32-bit integer') from exc
    if not isinstance(value, int) or not 0 <= value <= 0xffffffff:
        raise ValueError('device-id must be an unsigned 32-bit integer')
    return value
