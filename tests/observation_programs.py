"""Real ROM/link software for public observation-equivalence witnesses.

Expected bytes are literal oracles derived from initialized data and FP stack
semantics. Programs establish architectural state using CPU instructions.
"""
from dataclasses import dataclass
from cpu_boot import build_link_image, build_rom_program
from tpasm import assemble

NP=0x80000000
OUT=0x80000004
FLAG=0x80000700
DATA=0x80000800
RESULT=0x80000900

@dataclass(frozen=True)
class Scenario:
    name: str
    rom: bool
    image: bytes
    cold: bytes
    warm: bytes
    expected: bytes
    policy: str='plain'
    assembly: tuple=()

def store(address,value):
    return f'ldc {value}\nldc {address}\nstnl 0\n'

def output(address,count):
    return f'ldc {address}\nldc {OUT}\nldc {count}\nout\n'

def initialise():
    return store(OUT,NP)

def move_scheduler_source():
    source='ajw -4\n'+initialise()
    for index,value in enumerate((0x11223344,0x55667788,0x99aabbcc,0xddeeff00)):
        source+=store(0x80000b00+index*4,value)
    byte_writes=store(0x80000b80,0xdeadbeef)
    for lane,value in enumerate((0x12,0x34,0x56,0x78)):
        # t414b.occ o.sb: WIndexByte(Areg,0,Breg), then A:=C.
        byte_writes+=f'ldc {value}\nldc {0x80000b80+lane}\nsb\n'
    return source+'''ldc worker-after_start
ldc 0x80000e00
startp
after_start: stopp
worker:
ldc 0x80000b00
ldc 0x80000b40
ldc 16
move
ldtimer
ldc 2
add
tin
'''+byte_writes+output(0x80000b40,16)+output(0x80000b80,4)+'stopp\n'

def move_timer(rom):
    source=move_scheduler_source()
    program=build_rom_program(source) if rom else build_link_image(assemble(source)[0])
    image=program.image if rom else bytes(65536)
    cold=b'' if rom else program.stream
    return Scenario('move-timer-'+('rom' if rom else 'link'),rom,image,cold,b'',
                    bytes.fromhex('4433221188776655ccbbaa9900ffeedd12345678'),assembly=(('body',source),))

def reset_retention():
    source=initialise()+store(FLAG,0x13579bdf)+store(RESULT,0xa5)
    source+=output(RESULT,1)+'loop: j loop\n'
    cold=build_link_image(assemble(source)[0]).stream
    # Raw count-load enters at MemStart with its natural workspace. Software
    # adopts E00 before any relative local access; sentinel700 is untouched.
    warm_source='ldc 0x80000e00\ngajw\n'+initialise()
    warm_source+=f'ldc {FLAG}\nldnl 0\nldc {RESULT}\nstnl 0\n'
    warm_source+=output(RESULT,4)+'stopp\n'
    body=assemble(warm_source)[0]
    if not 2<=len(body)<=255:raise ValueError('raw reset probe size')
    return Scenario('reset-retention',False,bytes(65536),cold,bytes([len(body)])+body,
                    bytes.fromhex('a5df9b5713'),'reset',assembly=(('cold',source),('warm',warm_source)))

def fp_cancellation(rom):
    # Reused tested cancellation contract: source1.0 then3.0, DIV then START.
    source=initialise()+f'ldc {FLAG}\nldnl 0\ncj first\n'
    for slot in range(3):source+=f'ldc {RESULT+slot*4}\nfpstnlsn\n'
    source+=output(RESULT,12)
    source+='ldc 0x9c\nfpentry\nfpldzerosn\nfpldzerosn\nfpldzerosn\n'
    source+=f'ldc {DATA}\nfpldnlsn\nldc {DATA+4}\nfpldnlsn\nfpdiv\n'
    source+=f'ldc {RESULT}\nfpstnlsn\n'+output(RESULT,4)+'stopp\n'
    source+='first:\n'+store(FLAG,1)+store(DATA,0x3f800000)+store(DATA+4,0x40400000)
    source+='ldc 0x9c\nfpentry\nfpldzerosn\nfpldzerosn\nfpldzerosn\n'
    source+=f'ldc {DATA}\nfpldnlsn\nldc {DATA+4}\nfpldnlsn\nfpdiv\nstart\n'
    if rom:
        image=build_rom_program(source).image;cold=b''
    else:
        payload=assemble(source)[0]
        # Warm staged loader writes raw code only; it preserves flag/data and
        # all live FP operands. Continuously offering both streams is real
        # buffered-control startup, independent of START observation.
        cold=(build_link_image(payload,software_setup=store(FLAG,0)).stream+
              build_link_image(payload).stream)
        image=bytes(65536)
    return Scenario('fp-cancel-'+('rom' if rom else 'link'),rom,image,cold,b'',
                    bytes.fromhex('000040400000803f00000000abaaaa3e'),'start',
                    assembly=(('body',source),('cold-setup','' if rom else store(FLAG,0))))

CANDIDATE_CASES=(move_timer(False),move_timer(True),reset_retention(),
                 fp_cancellation(False),fp_cancellation(True))

def event_fp_context(blocking_output=False):
    # Compute the known low bank before RUNP saves it. A separate high
    # announcer sends READY while the high receiver is already EventWaiting;
    # the host therefore needs no clock delay or private execution observation.
    # Keep the original activation test as the computing-low timing oracle.
    from tests.test_fp_preemption_rtl import entry,initialise_high,register_process
    high=0x80000c00; announcer=0x80000e00
    flag=RESULT+8;receive=0x80000a00
    source=(initialise()+register_process('high_receiver',high)+
            register_process('high_announcer',announcer))
    source+=store(DATA,0x3f000000)+store(flag,0)+store(receive,0)+store(RESULT+12,0xe1)
    source+=f'ldc {high}\nrunp\n'
    source+='fpldzerosn\nfpldzerosn\nfpldzerosn\n'
    source+=f'ldc {DATA}\nfpldnlsn\n'+entry(0x23)
    source+='fpldzerosn\nfpadd\n'
    if blocking_output:
        # A blocking OUT may reschedule: spill the live value and explicitly
        # rebuild FP state on return, before using that value again.
        source+=f'ldc {RESULT}\nfpstnlsn\n'+output(RESULT+12,1)
        source+=initialise_high('sn',6)+entry(0x23)+f'ldc {RESULT}\nfpldnlsn\n'
    else:
        source+=f'ldc {announcer}\nrunp\n'
    source+=f'low_numeric: ldc {flag}\nldnl 0\neqc 0\ncj low_resumed\nfpldzerosn\nfpadd\nj low_numeric\n'
    source+='low_resumed:\n'+entry(4)+f'fpint\nldc {RESULT}\nfpstnlsn\nfptesterr\nldc {RESULT+4}\nstnl 0\n'
    source+=output(RESULT,12)+'stopp\nhigh_receiver:\n'+initialise_high('db',6)
    source+=f'ldc {receive}\nldc 0x80000020\nldc 1\nin\n'
    source+=initialise_high('db',6)+store(flag,1)+'stopp\n'
    source+='high_announcer:\n'+output(RESULT+12,1)+'stopp\n'
    return Scenario('event-after-blocking-output' if blocking_output else 'event-fp-context',False,bytes(65536),
                    build_link_image(assemble(source)[0]).stream,b'',
                    bytes.fromhex('e10000803f0000000001000000'),'event',assembly=(('body',source),))

# Keep profile selection explicit in the unittest module.
CANDIDATE_CASES=CANDIDATE_CASES+(event_fp_context(),)

def analyse_snapshot(rom):
    import struct
    from cpu_boot import ROM_BASE,RESET_TRAMPOLINE
    from tp_isa import F,encode_rel
    # Capture A/B/C before any LDC can drop the old C or startup clears ABC.
    capture='stl 1\nstl 2\nstl 3\n'
    export_heads=''
    for index,address in enumerate((0x80000024,0x80000028)):
        export_heads+=f'ldc {address}\nldnl 0\nldc {RESULT+4*index}\nstnl 0\n'
    export_heads+=f'testpranal\nldc {RESULT+8}\nstnl 0\n'+output(RESULT,12)+'stopp\n'
    setup=store(0x80000024,0x80000b00)+store(0x80000028,0x80000b80)
    cold=initialise()+setup+store(RESULT,0xa6)+output(RESULT,1)+'loop: j loop\n'
    if rom:
        # A real ROM software prelude, unlike standard generic startup, stores
        # context before workspace and ABC initialization on every reset.
        source=capture+'ldc 0x80001000\ngajw\nldc 0\nldc 0\nldc 0\n'
        source+=f'ldc {FLAG}\nldnl 0\ncj first\n'+initialise()
        source+=output(0x80000074,12)+export_heads+'first:\n'+store(FLAG,1)+cold
        code,labels=assemble(source,org=ROM_BASE)
        if ROM_BASE+len(code)>=RESET_TRAMPOLINE:raise ValueError('ROM prelude overlap')
        image=bytearray(65536);image[:len(code)]=code
        vector=encode_rel(F['j'],RESET_TRAMPOLINE,ROM_BASE)
        offset=RESET_TRAMPOLINE-ROM_BASE;image[offset:offset+len(vector)]=vector
        image[-2:]=bytes((0x6f,0));cold_stream=warm=b'';loop=labels['loop']
        expected_c=0  # external ROM Reset clears C; link selection is absent.
        assembly=(('rom-prelude-and-body',source),)
    else:
        code,labels=assemble(cold);loop=0x80000070+labels['loop']
        cold_stream=build_link_image(code).stream
        raw=capture+initialise()+'ldlp 1\nldc 0x80000004\nldc 12\nout\n'+export_heads
        body=assemble(raw)[0]
        if not 2<=len(body)<=255:raise ValueError('raw Analyse probe size')
        warm=bytes([len(body)])+body;image=bytes(65536);expected_c=0x8000001c
        assembly=(('cold',cold),('raw-warm',raw))
    expected=b'\xa6'+struct.pack('<IIIIII',loop,0x80001001,expected_c,0x80000b00,0x80000b80,1)
    return Scenario('analyse-'+('rom' if rom else 'link'),rom,bytes(image),cold_stream,warm,
                    expected,'analyse',assembly=assembly)

CANDIDATE_CASES=CANDIDATE_CASES+(analyse_snapshot(False),analyse_snapshot(True))

# The OUT/idle/Event boundary needs a spill/reload, unlike true preemption.
CANDIDATE_CASES=CANDIDATE_CASES+(event_fp_context(blocking_output=True),)
