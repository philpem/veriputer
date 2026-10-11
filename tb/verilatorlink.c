/*
 * verilatorlink.c - ispy LINK transport over the Phase 7f Unix-socket host
 * link (drop-in for third_party/INMOS-ispy/b004link.c).
 *
 * The harness tb/tb_ispy.cpp exposes the simulated T425's Link0 parallel
 * byte lane as an AF_UNIX SOCK_STREAM socket. This module implements ispy's
 * LINK API (OpenLink/CloseLink/ReadLink/WriteLink/ResetLink/AnalyseLink/
 * TestError/TestRead/TestWrite) on top of the same framed protocol the
 * transport test uses, so a real ispy can talk to the simulated core.
 *
 * Protocol (little-endian multi-byte fields):
 *   'D' 0x44 host->DUT  u16 len + payload   (WriteLink)
 *   'd' 0x64 DUT->host  u16 len + payload   (ReadLink)
 *   'R' 0x52            reset               (ResetLink)
 *   'A' 0x41            pulse Analyse       (AnalyseLink)
 *   'E' 0x45 / 'e' 0x65 query Error pin     (TestError)
 *   'Q' 0x51            quit
 *
 * The socket path is OpenLink's Name if non-empty, else $ISPYSOCK, else
 * /tmp/t425-ispy.sock. As in b004link.c the public functions keep their
 * plain names (linkio.h only renames them to B004* when LNKb004 is defined);
 * check.c links against these directly.
 *
 * Building ispy against this transport (no changes to the pristine submodule):
 *
 *   gcc -c tb/verilatorlink.c -Ithird_party/INMOS-ispy -o verilatorlink.o
 *   gcc -O -o ispy third_party/INMOS-ispy/check.c \
 *       third_party/INMOS-ispy/cklib.c verilatorlink.o \
 *       -Ithird_party/INMOS-ispy -DDEFAULTLINK='"/tmp/t425-ispy.sock"'
 *   ISPYSOCK=/tmp/t425-ispy.sock ./ispy ...
 *   T425_READ_TIMEOUT_MS=1000 ./ispy ...   (ReadLink wait override only)
 *
 * (equivalently: copy verilatorlink.c into the ispy tree and run
 *  make LINKMODULE=verilatorlink.)
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <poll.h>
#include <limits.h>
#include <sys/socket.h>
#include <sys/un.h>

#include "linkio.h"
#include "inmos.h"
#include "iserver.h"

#define VL_DEFAULT_SOCK "/tmp/t425-ispy.sock"

#define FRAME_D 0x44   /* host -> DUT data   */
#define FRAME_d 0x64   /* DUT -> host data   */
#define FRAME_R 0x52   /* reset              */
#define FRAME_A 0x41   /* analyse pulse      */
#define FRAME_E 0x45   /* error-pin query    */
#define FRAME_e 0x65   /* error-pin reply    */

/* one active link, as in b004link.c */
static LINK ActiveLink = NULL_LINK;

/* current 'd'/'e' frame payload, drained by ReadLink */
static unsigned char vl_payload[65536];
static int vl_payload_len = 0;
static int vl_payload_pos = 0;

static int vl_timeout_ms(int Timeout)
{
    /* ispy passes timeouts in tenths of a second (iserver.h TIMEOUT == 10
     * means one second); 0 selects a 10 s default. */
    return (Timeout > 0) ? Timeout * 100 : 10000;
}

/* Optional host-wait allowance for slow external-tick simulations. This
 * affects ReadLink only: device protocol timeouts and other LINK calls keep
 * their existing semantics. Invalid/nonpositive values retain the default. */
static int vl_read_timeout_ms(int Timeout)
{
    const char *value = getenv("T425_READ_TIMEOUT_MS");
    const char *digit;
    char *end;
    long milliseconds;
    int fallback = vl_timeout_ms(Timeout);
    if (!value || !*value)
        return fallback;
    for (digit = value; *digit; ++digit)
        if (*digit < '0' || *digit > '9')
            return fallback;
    errno = 0;
    milliseconds = strtol(value, &end, 10);
    if (errno || *end || milliseconds <= 0 || milliseconds > INT_MAX)
        return fallback;
    return (int)milliseconds;
}

static int vl_read_full(int fd, unsigned char *buf, int n, int timeout_ms)
{
    int got = 0;
    while (got < n) {
        struct pollfd p;
        int pr;
        p.fd = fd;
        p.events = POLLIN;
        p.revents = 0;
        pr = poll(&p, 1, timeout_ms);
        if (pr < 0)
            return -1;
        if (pr == 0)
            return got;   /* timed out */
        {
            ssize_t r = recv(fd, buf + got, (size_t)(n - got), 0);
            if (r <= 0)
                return -1;
            got += (int)r;
        }
    }
    return got;
}

static int vl_write_full(int fd, const unsigned char *buf, int n, int timeout_ms)
{
    int sent = 0;
    while (sent < n) {
        struct pollfd p;
        int pr;
        p.fd = fd;
        p.events = POLLOUT;
        p.revents = 0;
        pr = poll(&p, 1, timeout_ms);
        if (pr < 0)
            return -1;
        if (pr == 0)
            return -1;
        {
            ssize_t r = send(fd, buf + sent, (size_t)(n - sent), MSG_NOSIGNAL);
            if (r <= 0)
                return -1;
            sent += (int)r;
        }
    }
    return sent;
}

/* read one framed message into vl_payload; returns the frame type or -1 */
static int vl_read_frame(int fd, int timeout_ms)
{
    unsigned char type;
    unsigned char hdr[2];
    int len;
    if (vl_read_full(fd, &type, 1, timeout_ms) != 1)
        return -1;
    if (type != FRAME_d && type != FRAME_e)
        return (int)type;             /* control/unknown: no length field */
    if (vl_read_full(fd, hdr, 2, timeout_ms) != 2)
        return -1;
    len = hdr[0] | (hdr[1] << 8);
    if (len > (int)sizeof(vl_payload))
        return -1;
    if (len > 0 && vl_read_full(fd, vl_payload, len, timeout_ms) != len)
        return -1;
    vl_payload_len = len;
    vl_payload_pos = 0;
    return (int)type;
}

/*
 *   Open Link
 */
PUBLIC LINK OpenLink(char *Name)
{
    const char *path = Name;
    int fd;
    struct sockaddr_un addr;

    if (ActiveLink != NULL_LINK)
        return ER_LINK_CANT;
    if (!path || *path == '\0') {
        path = getenv("ISPYSOCK");
        if (!path || *path == '\0')
            path = VL_DEFAULT_SOCK;
    }

    fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0)
        return ER_LINK_CANT;

    memset(&addr, 0, sizeof addr);
    addr.sun_family = AF_UNIX;
    strncpy(addr.sun_path, path, sizeof(addr.sun_path) - 1);
    if (connect(fd, (struct sockaddr *)&addr, sizeof addr) < 0) {
        perror(path);
        close(fd);
        return ER_LINK_BUSY;
    }

    ActiveLink = fd;
    return fd;
}

/*
 *   Close Link
 */
PUBLIC int CloseLink(LINK LinkId)
{
    if (LinkId != ActiveLink)
        return -1;
    close(ActiveLink);
    ActiveLink = NULL_LINK;
    return TRUE;
}

/*
 *   Read Link - collect Count bytes from DUT->host 'd' frames
 */
PUBLIC int ReadLink(LINK LinkId, char *Buffer, unsigned int Count, int Timeout)
{
    unsigned int got = 0;
    int timeout_ms = vl_read_timeout_ms(Timeout);

    if (LinkId != ActiveLink)
        return ER_LINK_BAD;

    while (got < Count) {
        if (vl_payload_pos >= vl_payload_len) {
            int type = vl_read_frame(LinkId, timeout_ms);
            if (type < 0)
                return got ? (int)got : ER_LINK_NODATA;
            if (type != FRAME_d)
                continue;   /* skip an unexpected 'e'/control frame */
        }
        {
            unsigned int avail = (unsigned int)(vl_payload_len - vl_payload_pos);
            unsigned int n = Count - got;
            if (n > avail)
                n = avail;
            memcpy(Buffer + got, vl_payload + vl_payload_pos, n);
            got += n;
            vl_payload_pos += (int)n;
        }
    }
    return (int)got;
}

/*
 *   Write Link - send Count bytes as one 'D' data frame
 */
PUBLIC int WriteLink(LINK LinkId, char *Buffer, unsigned int Count, int Timeout)
{
    unsigned char hdr[3];
    int timeout_ms = vl_timeout_ms(Timeout);

    if (LinkId != ActiveLink)
        return ER_LINK_BAD;
    if (Count > 65535)
        Count = 65535;

    hdr[0] = FRAME_D;
    hdr[1] = (unsigned char)(Count & 0xFF);
    hdr[2] = (unsigned char)((Count >> 8) & 0xFF);
    if (vl_write_full(LinkId, hdr, 3, timeout_ms) < 0)
        return -1;
    if (Count && vl_write_full(LinkId, (const unsigned char *)Buffer,
                               (int)Count, timeout_ms) < 0)
        return -1;
    return (int)Count;
}

/*
 *   Reset Link
 */
PUBLIC int ResetLink(LINK LinkId)
{
    unsigned char b = FRAME_R;
    if (LinkId != ActiveLink)
        return -1;
    if (vl_write_full(LinkId, &b, 1, vl_timeout_ms(0)) < 0)
        return -1;
    return 1;
}

/*
 *   Analyse Link
 */
PUBLIC int AnalyseLink(LINK LinkId)
{
    unsigned char b = FRAME_A;
    if (LinkId != ActiveLink)
        return -1;
    if (vl_write_full(LinkId, &b, 1, vl_timeout_ms(0)) < 0)
        return -1;
    return 1;
}

/*
 *   Test Error - query the Error pin
 */
PUBLIC int TestError(LINK LinkId)
{
    unsigned char b = FRAME_E;
    int type;
    if (LinkId != ActiveLink)
        return -1;
    if (vl_write_full(LinkId, &b, 1, vl_timeout_ms(0)) < 0)
        return -1;
    type = vl_read_frame(LinkId, vl_timeout_ms(0));
    if (type != FRAME_e || vl_payload_len < 1)
        return -1;
    return (int)vl_payload[0];
}

/*
 *   Test Read - is a DUT->host frame available?
 */
PUBLIC int TestRead(LINK LinkId)
{
    struct pollfd p;
    if (LinkId != ActiveLink)
        return -1;
    p.fd = LinkId;
    p.events = POLLIN;
    p.revents = 0;
    return (poll(&p, 1, 0) > 0) ? 1 : 0;
}

/*
 *   Test Write - always ready (the socket buffers small frames)
 */
PUBLIC int TestWrite(LINK LinkId)
{
    if (LinkId != ActiveLink)
        return -1;
    return 1;
}

/*
 *   Eof
 */
