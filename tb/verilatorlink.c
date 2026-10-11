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
 *   'V' / 'v' u16 len + version 1          (required capability)
 *   'r' host->DUT u32 count + u64 simulated duration in microseconds
 *   'd' DUT->host u16 len + payload, followed by 't' u16 len=1 status
 *   't' status 0=complete, 1=simulated expiry (partial/zero is valid)
 *   'P' / 'p' u16 len=1 readiness          (nonconsuming TestRead)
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
 *   T425_HOST_WATCHDOG_MS=300000 ./ispy ... (wall-clock fault watchdog)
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
#include <stdint.h>
#include <time.h>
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

/* Frames are consumed completely within one synchronous exchange. */
static unsigned char vl_payload[65536];
static int vl_payload_len;
static int vl_payload_pos;

static int vl_timeout_ms(int Timeout)
{
    return Timeout > INT_MAX / 100 ? INT_MAX :
           (Timeout > 0 ? Timeout * 100 : 10000);
}

/* Wall time guards a broken/slow transport; simulated time decides expiry. */
static int vl_watchdog_ms(void)
{
    const char *s = getenv("T425_HOST_WATCHDOG_MS"), *digit;
    char *end;
    long value;
    if (!s || !*s) return 300000;
    for (digit = s; *digit; ++digit)
        if (*digit < '0' || *digit > '9') return 300000;
    errno = 0;
    value = strtol(s, &end, 10);
    return errno || *end || value <= 0 || value > INT_MAX ? 300000 : (int)value;
}

static int64_t vl_now_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static int64_t vl_deadline(int milliseconds)
{
    int64_t now = vl_now_ms();
    return now < 0 ? -1 : now + milliseconds;
}

static int vl_fault(const char *reason)
{
    fprintf(stderr, "verilatorlink: transport fault: %s\n", reason);
    if (ActiveLink != NULL_LINK) close(ActiveLink);
    ActiveLink = NULL_LINK;
    vl_payload_len = vl_payload_pos = 0;
    return -1;
}

/* One absolute watchdog covers all fragmented headers/payloads in a call. */
static int vl_io(int fd, unsigned char *buf, int size, int writing, int64_t deadline)
{
    int done = 0;
    while (done < size) {
        struct pollfd pollfd;
        int64_t now = vl_now_ms(), remaining;
        int result;
        ssize_t amount;
        if (now < 0 || deadline < 0) return vl_fault("monotonic clock failed");
        remaining = deadline - now;
        if (remaining <= 0) return vl_fault("host watchdog expired");
        pollfd.fd = fd;
        pollfd.events = writing ? POLLOUT : POLLIN;
        pollfd.revents = 0;
        result = poll(&pollfd, 1, remaining > INT_MAX ? INT_MAX : (int)remaining);
        if (result < 0 && errno == EINTR) continue;
        if (result == 0) return vl_fault("host watchdog expired");
        if (result < 0 || (pollfd.revents & (POLLERR | POLLNVAL)))
            return vl_fault("socket poll failed");
        amount = writing ? send(fd, buf + done, (size_t)(size - done), MSG_NOSIGNAL | MSG_DONTWAIT) :
                           recv(fd, buf + done, (size_t)(size - done), MSG_DONTWAIT);
        if (amount < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) continue;
        if (amount <= 0) return vl_fault("socket disconnected");
        done += (int)amount;
    }
    return done;
}

static int vl_write_full(int fd, const unsigned char *buf, int size, int timeout_ms)
{
    return vl_io(fd, (unsigned char *)buf, size, 1, vl_deadline(timeout_ms));
}

static int vl_frame(int fd, int64_t deadline)
{
    unsigned char header[3];
    if (vl_io(fd, header, 3, 0, deadline) < 0) return -1;
    if (header[0] != 'd' && header[0] != 'e' && header[0] != 'v' &&
        header[0] != 't' && header[0] != 'p') return vl_fault("unknown frame");
    vl_payload_len = header[1] | (header[2] << 8);
    vl_payload_pos = 0;
    if (vl_io(fd, vl_payload, vl_payload_len, 0, deadline) < 0) return -1;
    return header[0];
}

static int vl_query(int fd, unsigned char request, int response)
{
    int64_t deadline = vl_deadline(vl_watchdog_ms());
    int type;
    if (vl_io(fd, &request, 1, 1, deadline) < 0) return -1;
    type = vl_frame(fd, deadline);
    if (type < 0) return -1;
    if (type != response || vl_payload_len != 1 || vl_payload[0] > 1)
        return vl_fault("malformed query reply");
    return vl_payload[0];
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
    vl_payload_len = vl_payload_pos = 0;
    if (vl_query(fd, 'V', 'v') != 1) {
        if (ActiveLink != NULL_LINK) vl_fault("simulated-time capability required");
        return ER_LINK_CANT;
    }
    return fd;
}

/*
 *   Close Link
 */
PUBLIC int CloseLink(LINK LinkId)
{
    if (LinkId != ActiveLink || ActiveLink == NULL_LINK)
        return -1;
    close(ActiveLink);
    ActiveLink = NULL_LINK;
    vl_payload_len = vl_payload_pos = 0;
    return TRUE;
}

/*
 *   Read Link - collect Count bytes from DUT->host 'd' frames
 */
PUBLIC int ReadLink(LINK LinkId, char *Buffer, unsigned int Count, int Timeout)
{
    unsigned char request[13];
    unsigned int got = 0, i;
    uint64_t duration = Timeout > 0 ? (uint64_t)Timeout * 100000 : 10000000;
    int64_t deadline;
    if (LinkId != ActiveLink || ActiveLink == NULL_LINK) return ER_LINK_BAD;
    if (Count > INT_MAX || (Count && !Buffer)) return ER_LINK_BAD;
    if (!Count) return 0;
    deadline = vl_deadline(vl_watchdog_ms());
    request[0] = 'r';
    for (i = 0; i < 4; ++i) request[1+i] = (unsigned char)(Count >> (8*i));
    for (i = 0; i < 8; ++i) request[5+i] = (unsigned char)(duration >> (8*i));
    if (vl_io(LinkId, request, sizeof request, 1, deadline) < 0) return -1;
    for (;;) {
        int type = vl_frame(LinkId, deadline);
        if (type < 0) return -1;
        if (type == 'd') {
            if (!vl_payload_len || (unsigned int)vl_payload_len > Count - got)
                return vl_fault("read payload exceeds requested count");
            memcpy(Buffer + got, vl_payload, (size_t)vl_payload_len);
            got += (unsigned int)vl_payload_len;
        } else if (type == 't') {
            if (vl_payload_len != 1 || vl_payload[0] > 1 ||
                (vl_payload[0] == 0 && got != Count) ||
                (vl_payload[0] == 1 && got == Count))
                return vl_fault("malformed read terminal marker");
            vl_payload_len = vl_payload_pos = 0;
            return (int)got; /* Ordinary simulated expiry returns partial/zero. */
        } else return vl_fault("unexpected frame during read");
    }
}

/*
 *   Write Link - send Count bytes as one 'D' data frame
 */
PUBLIC int WriteLink(LINK LinkId, char *Buffer, unsigned int Count, int Timeout)
{
    unsigned char hdr[3];
    int timeout_ms = vl_timeout_ms(Timeout);

    if (LinkId != ActiveLink || ActiveLink == NULL_LINK)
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
    if (LinkId != ActiveLink || ActiveLink == NULL_LINK)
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
    if (LinkId != ActiveLink || ActiveLink == NULL_LINK)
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
    if (LinkId != ActiveLink || ActiveLink == NULL_LINK) return -1;
    return vl_query(LinkId, 'E', 'e');
}

/* Nonconsuming readiness query; demand reads do not stream unsolicited data. */
PUBLIC int TestRead(LINK LinkId)
{
    if (LinkId != ActiveLink || ActiveLink == NULL_LINK) return -1;
    return vl_query(LinkId, 'P', 'p');
}

/*
 *   Test Write - always ready (the socket buffers small frames)
 */
PUBLIC int TestWrite(LINK LinkId)
{
    if (LinkId != ActiveLink || ActiveLink == NULL_LINK)
        return -1;
    return 1;
}

/*
 *   Eof
 */
