.syntax unified
.arch armv7-a
.arm

.section .rodata
.balign 4
address:
    .short 2                       @ AF_INET
    .byte 0x13, 0x37              @ port 4919 (network byte order)
    .byte 127, 0, 0, 1            @ loopback
    .zero 8
.balign 4
enabled:
    .word 1

.section .bss
buffer:
    .space 1024

.section .text
.global _start
_start:
    mov r0, #2
    mov r1, #1
    mov r2, #0
    movw r7, #281                 @ socket(AF_INET, SOCK_STREAM, 0)
    svc #0
    cmp r0, #0
    bmi .failure
    mov r9, r0

    mov r0, r9
    mov r1, #1
    mov r2, #2
    ldr r3, =enabled
    mov r4, #4
    movw r7, #294                 @ setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &enabled, 4)
    svc #0
    cmp r0, #0
    bmi .failure

    mov r0, r9
    ldr r1, =address
    mov r2, #16
    movw r7, #282                 @ bind(server, address, 16)
    svc #0
    cmp r0, #0
    bmi .failure

    mov r0, r9
    mov r1, #1
    movw r7, #284                 @ listen(server, 1)
    svc #0
    cmp r0, #0
    bmi .failure

.accept:
    mov r0, r9
    mov r1, #0
    mov r2, #0
    movw r7, #285                 @ accept(server, NULL, NULL)
    svc #0
    cmn r0, #4                    @ EINTR
    beq .accept
    cmp r0, #0
    bmi .failure
    mov r5, r0

.read:
    mov r0, r5
    ldr r1, =buffer
    mov r2, #1024
    mov r7, #3                    @ read(client, buffer, 1024)
    svc #0
    cmn r0, #4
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
    mov r3, #0x4000
    movw r7, #289                 @ send(client, cursor, count, MSG_NOSIGNAL)
    svc #0
    cmn r0, #4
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
    mov r7, #1                    @ exit(status) closes both sockets
    svc #0

.section .note.GNU-stack,"",%progbits
