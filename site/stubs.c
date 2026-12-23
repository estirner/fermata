// Verilator's thread placement, which a single-threaded page has no use for
int pthread_getaffinity_np(unsigned long t, unsigned long n, void *s) { return 1; }
int pthread_setaffinity_np(unsigned long t, unsigned long n, const void *s) { return 1; }
int sched_getcpu(void) { return 0; }
