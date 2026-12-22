# Every hart starts here. Hart h takes the stack below 0x800 - 256 * h; hart 0
# clears .bss while the others wait for it, then each calls hart_main(h).
    .section .text.start, "ax"
    .globl _start
_start:
    csrr  a0, mhartid
    la    sp, __stack_top
    slli  t0, a0, 8
    sub   sp, sp, t0
    bnez  a0, 2f
    la    t0, __bss_start
    la    t1, __bss_end
1:  bgeu  t0, t1, 3f
    sw    zero, 0(t0)
    addi  t0, t0, 4
    j     1b
3:  li    t0, 1
    sw    t0, bss_ready, t1
    j     4f
2:  lw    t0, bss_ready
    beqz  t0, 2b
4:  call  hart_main
5:  j     5b

    .section .data
    .p2align 2
    .globl bss_ready
bss_ready: .word 0
