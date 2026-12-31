/* Cross-platform Linux/macOS wall-time + peak RSS harness using wait4(2).
 * Usage: rss_timer <cmd> [args...]
 * Prints on stderr: ms=<wall_ms> rss_kb=<max_rss_kb> rc=<exit_code>
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}

int main(int argc, char **argv) {
    int discard_stdout = 0;
    int argi = 1;
    if (argi < argc && argv[argi][0] == '-' && argv[argi][1] == 'q' && argv[argi][2] == '\0') {
        discard_stdout = 1;
        argi++;
    }
    if (argi >= argc) {
        fprintf(stderr, "usage: %s [-q] <cmd> [args...]\n", argv[0]);
        return 2;
    }

    double t0 = now_ms();
    pid_t pid = fork();
    if (pid < 0) {
        perror("fork");
        return 2;
    }
    if (pid == 0) {
        if (discard_stdout) {
            int dn = open("/dev/null", O_WRONLY);
            if (dn >= 0) {
                dup2(dn, STDOUT_FILENO);
                close(dn);
            }
        }
        execvp(argv[argi], &argv[argi]);
        perror("execvp");
        _exit(127);
    }

    int status = 0;
    struct rusage ru;
    while (wait4(pid, &status, 0, &ru) < 0) {
        if (errno != EINTR) {
            perror("wait4");
            return 2;
        }
    }
    double elapsed = now_ms() - t0;

#ifdef __APPLE__
    /* macOS reports ru_maxrss in bytes. */
    long rss_kb = ru.ru_maxrss / 1024L;
#else
    /* Linux reports ru_maxrss in kilobytes. */
    long rss_kb = ru.ru_maxrss;
#endif

    int rc = WIFEXITED(status) ? WEXITSTATUS(status) : (128 + WTERMSIG(status));
    fprintf(stderr, "ms=%.3f rss_kb=%ld rc=%d\n", elapsed, rss_kb, rc);
    return rc;
}
