.syntax unified
.arch armv7-a
.arm

# Linux ARM EABI syscall numbers (asm-generic/unistd.h).
.equ SYS_exit, 1
.equ SYS_read, 3
.equ SYS_socket, 281
.equ SYS_bind, 282
.equ SYS_listen, 284
.equ SYS_accept, 285
.equ SYS_send, 289
.equ SYS_setsockopt, 294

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
    .byte LISTEN_PORT >> 8, LISTEN_PORT & 0xff   @ network byte order
    .byte 127, 0, 0, 1            @ loopback
    .zero 8                       @ sin_zero
.balign 4
enabled:
    .word 1

.section .bss
buffer:
    .space BUFFER_SIZE

.section .text
.global _start
_start:
    mov r0, #AF_INET
    mov r1, #SOCK_STREAM
    mov r2, #0
    movw r7, #SYS_socket          @ socket(AF_INET, SOCK_STREAM, 0)
    svc #0
    cmp r0, #0
    bmi .failure
    mov r9, r0

    mov r0, r9
    mov r1, #SOL_SOCKET
    mov r2, #SO_REUSEADDR
    ldr r3, =enabled
    mov r4, #4
    movw r7, #SYS_setsockopt      @ setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &enabled, 4)
    svc #0
    cmp r0, #0
    bmi .failure

    mov r0, r9
    ldr r1, =address
    mov r2, #16
    movw r7, #SYS_bind            @ bind(server, address, 16)
    svc #0
    cmp r0, #0
    bmi .failure

    mov r0, r9
    mov r1, #1
    movw r7, #SYS_listen          @ listen(server, 1)
    svc #0
    cmp r0, #0
    bmi .failure

.accept:
    mov r0, r9
    mov r1, #0
    mov r2, #0
    movw r7, #SYS_accept          @ accept(server, NULL, NULL)
    svc #0
    cmn r0, #EINTR
    beq .accept
    cmp r0, #0
    bmi .failure
    mov r5, r0

.read:
    mov r0, r5
    ldr r1, =buffer
    mov r2, #BUFFER_SIZE
    mov r7, #SYS_read             @ read(client, buffer, BUFFER_SIZE)
    svc #0
    cmn r0, #EINTR
    beq .read
    cmp r0, #0
    bmi .failure
    beq .success                  @ EOF: the client closed its write side
    mov r6, r0                    @ Bytes remaining in this chunk
    ldr r8, =buffer

.send:
    mov r0, r5
    mov r1, r8
    mov r2, r6
    mov r3, #MSG_NOSIGNAL
    movw r7, #SYS_send            @ send(client, cursor, count, MSG_NOSIGNAL)
    svc #0
    cmn r0, #EINTR
    beq .send
    cmp r0, #0
    ble .failure
    add r8, r8, r0
    subs r6, r6, r0
    bne .send
    b .read                       @ Echo the next chunk until EOF

.success:
    mov r0, #0
    b .exit

.failure:
    mov r0, #1

.exit:
    mov r7, #SYS_exit             @ exit(status) closes both sockets
    svc #0

.ltorg                            @ Keep ldr =symbol literals close to their loads

.section .note.GNU-stack,"",%progbits
