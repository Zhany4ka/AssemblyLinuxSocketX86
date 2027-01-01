.intel_syntax noprefix

.section .rodata
address:
    .word 2                        # AF_INET
    .byte 0x13, 0x37               # port 4919 (network byte order)
    .byte 127, 0, 0, 1             # loopback
    .zero 8
.p2align 2
enabled:
    .long 1

.section .bss
buffer:
    .skip 1024

.section .text
.global _start
_start:
    mov eax, 41                    # socket(AF_INET, SOCK_STREAM, 0)
    mov edi, 2
    mov esi, 1
    xor edx, edx
    syscall
    test rax, rax
    js .failure
    mov r12, rax

    mov eax, 54                    # setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &enabled, 4)
    mov edi, r12d
    mov esi, 1
    mov edx, 2
    lea r10, [rip + enabled]
    mov r8d, 4
    syscall
    test rax, rax
    js .failure

    mov eax, 49                    # bind(server, address, 16)
    mov edi, r12d
    lea rsi, [rip + address]
    mov edx, 16
    syscall
    test rax, rax
    js .failure

    mov eax, 50                    # listen(server, 1)
    mov edi, r12d
    mov esi, 1
    syscall
    test rax, rax
    js .failure

.accept:
    mov eax, 43                    # accept(server, NULL, NULL)
    mov edi, r12d
    xor esi, esi
    xor edx, edx
    syscall
    cmp rax, -4                    # EINTR
    je .accept
    test rax, rax
    js .failure
    mov r13, rax

.read:
    xor eax, eax                   # read(client, buffer, 1024)
    mov edi, r13d
    lea rsi, [rip + buffer]
    mov edx, 1024
    syscall
    cmp rax, -4
    je .read
    test rax, rax
    js .failure
    jz .success                    # EOF: the client closed its write side
    mov r14, rax                   # Bytes remaining in this chunk
    lea r15, [rip + buffer]

.send:
    mov eax, 44                    # sendto(client, cursor, count, MSG_NOSIGNAL, NULL, 0)
    mov edi, r13d
    mov rsi, r15
    mov rdx, r14
    mov r10d, 0x4000
    xor r8d, r8d
    xor r9d, r9d
    syscall
    cmp rax, -4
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
    mov eax, 60                    # exit(status) closes both sockets
    syscall

.section .note.GNU-stack,"",@progbits
