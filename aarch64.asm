// TCP echo server for little-endian Linux AArch64, GNU as syntax.
//
// Flow: socket -> setsockopt(SO_REUSEADDR) -> bind 127.0.0.1:4919 -> listen(1)
//       -> accept one client -> read and echo chunks until EOF -> exit(0).
// Any failed socket or I/O syscall exits with status 1.
//
// Linux AArch64 syscall ABI (asm-generic): the number goes in x8, arguments
// in x0-x5, svc #0 traps to the kernel and x0 returns the result. A result in
// [-4095, -1] is -errno. AArch64 has no separate send(2): the connected
// socket uses sendto(2) with a NULL destination. x19-x22 are callee-saved
// under AAPCS64 and carry state across syscalls; there are no calls.
// accept, read and sendto retry after EINTR. socket, setsockopt, bind and
// listen are setup calls: their errors are checked, but they are not retried.
//
// Register use:
//   x19  listening socket
//   x20  accepted client socket
//   x21  bytes still to send from the current chunk
//   x22  cursor into buffer for the bytes still to send
//
// sockaddr_in (16 bytes, little-endian host): sin_family (2), sin_port (2,
// big-endian), sin_addr (4 bytes: 127.0.0.1), sin_zero (8). MSG_NOSIGNAL
// prevents SIGPIPE when the peer has already closed the connection.

// Linux AArch64 syscall numbers (asm-generic/unistd.h).
.equ SYS_read, 63
.equ SYS_exit, 93
.equ SYS_socket, 198
.equ SYS_bind, 200
.equ SYS_listen, 201
.equ SYS_accept, 202
.equ SYS_sendto, 206
.equ SYS_setsockopt, 208

// Socket constants shared by the examples.
.equ AF_INET, 2
.equ SOCK_STREAM, 1
.equ SOL_SOCKET, 1
.equ SO_REUSEADDR, 2
.equ MSG_NOSIGNAL, 0x4000
.equ EINTR, 4

// Program configuration.
.equ LISTEN_PORT, 4919
.equ BUFFER_SIZE, 1024

.section .rodata
.balign 4
address:
    .short AF_INET
    .byte LISTEN_PORT >> 8, LISTEN_PORT & 0xff   // network byte order
    .byte 127, 0, 0, 1             // loopback
    .zero 8                        // sin_zero
.balign 4
enabled:
    .word 1

.section .bss
.balign 16
buffer:
    .skip BUFFER_SIZE

.section .text
.type _start, %function
.global _start
_start:
    mov x0, #AF_INET
    mov x1, #SOCK_STREAM
    mov x2, #0
    mov x8, #SYS_socket            // socket(AF_INET, SOCK_STREAM, 0)
    svc #0
    cmp x0, #0
    b.mi .failure
    mov x19, x0

    mov x0, x19
    mov x1, #SOL_SOCKET
    mov x2, #SO_REUSEADDR
    adr x3, enabled
    mov x4, #4
    mov x8, #SYS_setsockopt        // setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &enabled, 4)
    svc #0
    cmp x0, #0
    b.mi .failure

    mov x0, x19
    adr x1, address
    mov x2, #16
    mov x8, #SYS_bind              // bind(server, address, 16)
    svc #0
    cmp x0, #0
    b.mi .failure

    mov x0, x19
    mov x1, #1
    mov x8, #SYS_listen            // listen(server, 1)
    svc #0
    cmp x0, #0
    b.mi .failure

.accept:
    mov x0, x19
    mov x1, #0
    mov x2, #0
    mov x8, #SYS_accept            // accept(server, NULL, NULL)
    svc #0
    cmn x0, #EINTR
    b.eq .accept
    cmp x0, #0
    b.mi .failure
    mov x20, x0

.read:
    mov x0, x20
    adr x1, buffer
    mov x2, #BUFFER_SIZE
    mov x8, #SYS_read              // read(client, buffer, BUFFER_SIZE)
    svc #0
    cmn x0, #EINTR
    b.eq .read
    cmp x0, #0
    b.mi .failure
    b.eq .success                  // EOF: the client closed its write side
    mov x21, x0                    // Bytes remaining in this chunk
    adr x22, buffer

.send:
    mov x0, x20
    mov x1, x22
    mov x2, x21
    mov x3, #MSG_NOSIGNAL
    mov x4, #0
    mov x5, #0
    mov x8, #SYS_sendto            // sendto(client, cursor, count, MSG_NOSIGNAL, NULL, 0)
    svc #0
    cmn x0, #EINTR
    b.eq .send
    cmp x0, #0
    b.le .failure
    add x22, x22, x0
    subs x21, x21, x0
    b.ne .send
    b .read                        // Echo the next chunk until EOF

.success:
    mov x0, #0
    b .exit

.failure:
    mov x0, #1

.exit:
    mov x8, #SYS_exit              // exit(status) closes both sockets
    svc #0
.size _start, . - _start

.section .note.GNU-stack,"",%progbits
