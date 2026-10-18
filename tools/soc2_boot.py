"""Harness-only canonical Link0 startup for the real parallel two-core pair."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cpu_boot import build_link_image_at_entry
from scripts.run_link import boot_machine


def canonical_machine(payload, entry, workspace, *, device_id, t800=False, fpu=False):
    program = build_link_image_at_entry(payload, entry, workspace)
    machine, startup = boot_machine(program, include_t800_ops=t800,
                                    include_t805_fpu=fpu, device_id=device_id)
    return machine, program, startup
