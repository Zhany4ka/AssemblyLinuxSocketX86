# TCP echo server for Linux x86-64 for GNU as in Intel syntax.
#
# Flow: socket -> setsockopt(SO_REUSEADDR) -> bind 127.0.0.1:4919 -> listen(1)
#       -> accept one client -> read and echo chunks until EOF -> exit(0).
# Any failed socket or I/O syscall exits with status 1.
#
# Linux x86-64 syscall ABI: number in rax, arguments in rdi, rsi, rdx, r10,
# r8 and r9, result in rax. A result in [-4095, -1] is -errno. The kernel
# preserves r12-r15 across syscalls, so they hold the sockets and chunk state.
# accept, read and send retry after EINTR. socket, setsockopt, bind and
# listen are setup calls: their errors are checked, but they are not retried.
#
# Register use:
#   r12  listening socket
#   r13  accepted client socket
#   r14  bytes still to send from the current chunk
#   r15  cursor into buffer for the bytes still to send
#
# sockaddr_in (16 bytes, little-endian host): sin_family (2), sin_port (2,
# big-endian), sin_addr (4 bytes: 127.0.0.1), sin_zero (8). MSG_NOSIGNAL
# prevents SIGPIPE when the peer has already closed the connection.

.intel_syntax noprefix

# Linux x86-64 syscall numbers (asm-generic/unistd.h).
.equ SYS_read, 0
.equ SYS_socket, 41
.equ SYS_accept, 43
.equ SYS_send, 46
.equ SYS_bind, 49
.equ SYS_listen, 50
.equ SYS_setsockopt, 54
.equ SYS_exit, 60

# Socket constants shared by the examples.
.equ AF_INET, 2
.equ SOCK_STREAM, 1
.equ SOL_SOCKET, 1
.equ SO_REUSEADDR, 2
.equ MSG_NOSIGNAL, 0x4000
.equ EINTR, 4

# Program configuration.
.equ LISTEN_PORT, 4919
.equ BUFFER_SIZE, 1024

.section .rodata
.balign 4
address:
    .short AF_INET
    .byte LISTEN_PORT >> 8, LISTEN_PORT & 0xff   # network byte order
    .byte 127, 0, 0, 1             # loopback
    .zero 8                        # sin_zero
.p2align 2
enabled:
    .long 1

.section .bss
buffer:
    .skip BUFFER_SIZE

.section .text
.type _start, @function
.global _start
_start:
    mov eax, SYS_socket            # socket(AF_INET, SOCK_STREAM, 0)
    mov edi, AF_INET
    mov esi, SOCK_STREAM
    xor edx, edx
    syscall
    test rax, rax
    js .failure
    mov r12, rax

    mov eax, SYS_setsockopt        # setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &enabled, 4)
    mov edi, r12d
    mov esi, SOL_SOCKET
    mov edx, SO_REUSEADDR
    lea r10, [rip + enabled]
    mov r8d, 4
    syscall
    test rax, rax
    js .failure

    mov eax, SYS_bind              # bind(server, address, 16)
    mov edi, r12d
    lea rsi, [rip + address]
    mov edx, 16
    syscall
    test rax, rax
    js .failure

    mov eax, SYS_listen            # listen(server, 1)
    mov edi, r12d
    mov esi, 1
    syscall
    test rax, rax
    js .failure

.accept:
    mov eax, SYS_accept            # accept(server, NULL, NULL)
    mov edi, r12d
    xor esi, esi
    xor edx, edx
    syscall
    cmp rax, -EINTR
    je .accept
    test rax, rax
    js .failure
    mov r13, rax

.read:
    mov eax, SYS_read              # read(client, buffer, BUFFER_SIZE)
    mov edi, r13d
    lea rsi, [rip + buffer]
    mov edx, BUFFER_SIZE
    syscall
    cmp rax, -EINTR
    je .read
    test rax, rax
    js .failure
    jz .success                    # EOF: the client closed its write side
    mov r14, rax                   # Bytes remaining in this chunk
    lea r15, [rip + buffer]

.send:
    mov eax, SYS_send              # send(client, cursor, count, MSG_NOSIGNAL)
    mov edi, r13d
    mov rsi, r15
    mov rdx, r14
    mov r10d, MSG_NOSIGNAL
    syscall
    cmp rax, -EINTR
    je .send
    test rax, rax
    jle .failure
    add r15, rax
    sub r14, rax
    jnz .send
    jmp .read                      # Echo the next chunk until EOF

.success:
    xor edi, edi
    jmp .exit

.failure:
    mov edi, 1

.exit:
    mov eax, SYS_exit              # exit(status) closes both sockets
    syscall
.size _start, . - _start

.section .note.GNU-stack,"",@progbits
