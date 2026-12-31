// 자동 실행용 작은 앱. macOS 의 '이동식 볼륨 접근' 권한을 이 앱 하나에만 주면 그 아래에서 도는 도구가 모두 쓴다.
// 권한이 풀리므로 다시 빌드하지 말 것 (install.sh 는 앱이 있으면 건드리지 않는다)
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
extern char **environ;
int main(int c, char **v) {
  char sh[1024]; snprintf(sh, sizeof sh, "%s/aimoney/scripts/run.sh", getenv("HOME"));
  char *a[] = {"/bin/zsh", "-l", sh, c > 1 ? v[1] : "evening", NULL}; pid_t p; int s;
  if (posix_spawn(&p, a[0], NULL, NULL, a, environ)) return 1;
  waitpid(p, &s, 0); return WIFEXITED(s) ? WEXITSTATUS(s) : 1;
}
