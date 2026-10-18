"""Software boot preparation for the focused control/branch fault fixtures."""
from cpu_boot import build_link_image
from tpasm import assemble


def write_boot(binary, setup=''):
    binary.with_name(binary.name + '.boot').write_bytes(
        build_link_image(binary.read_bytes(), workspace=0x80000800,
                         software_setup=setup).stream)


def high_wait_setup(operation):
    """Park a genuine high process on Event IN, hard-link OUT, or TIN(0)."""
    if operation == 'event':
        source = 'ldc 0x80000b80\nldc 0x80000020\nldc 1\nin\nstopp\n'
    elif operation == 'out':
        source = 'ldc 0x80000b80\nldc 0x80000000\nldc 1\nout\nstopp\n'
    elif operation == 'timer':
        source = 'ldc 0\ntin\nstopp\n'
    else:
        raise ValueError(operation)
    stub = assemble(source)[0]
    setup = ''
    for offset in range(0, len(stub), 4):
        word = int.from_bytes(stub[offset:offset + 4], 'little')
        setup += f'ldc {word}\nldc {0x80000b00 + offset}\nstnl 0\n'
    if operation == 'out':
        setup += 'ldc 65\nldc 0x80000b80\nstnl 0\n'
    setup += 'ldc 0x80000b00\nldc 0x800003fc\nstnl 0\nldc 0x80000400\nrunp\n'
    return setup


def slice_preamble():
    """Over 2048 real retirements without a timeslicing J or LEND."""
    return assemble('''
        ldc 400
        stl 16
spin:   ldl 16
        adc -1
        stl 16
        ldl 16
        eqc 0
        cj spin
    ''')[0]
