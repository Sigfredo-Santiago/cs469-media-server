/**
 * @file playaudio.c
 * @author Sigfredo Santiago, Jose Castilleja
 * @date May 3, 2026
 * @brief Standalone MP3 player. Spawns mpg123 directly with fork+execvp so
 *        the filename never goes through a shell (no injection risk).
 *        Usage: ./playaudio <file.mp3>
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>

int main(int argc, char *argv[]) {
  struct stat st;

  if (argc < 2) {
    fprintf(stderr, "Usage: playaudio <file.mp3>\n");
    return EXIT_FAILURE;
  }

  if (stat(argv[1], &st) < 0) {
    fprintf(stderr, "File not found: %s\n", argv[1]);
    return EXIT_FAILURE;
  }

  printf("Playing: %s (%ld bytes)\n", argv[1], (long)st.st_size);

  pid_t pid = fork();
  if (pid < 0) {
    perror("fork");
    return EXIT_FAILURE;
  }
  if (pid == 0) {
    execlp("mpg123", "mpg123", "-q", argv[1], (char*)NULL);
    // only reached if execlp fails
    fprintf(stderr, "mpg123 is not installed.\n");
    fprintf(stderr, "Install it with: sudo apt install mpg123\n");
    _exit(127);
  }

  int status;
  if (waitpid(pid, &status, 0) < 0) {
    perror("waitpid");
    return EXIT_FAILURE;
  }

  if (WIFEXITED(status) && WEXITSTATUS(status) == 0) {
    printf("Playback finished\n");
    return EXIT_SUCCESS;
  }
  fprintf(stderr, "Playback failed (exit %d)\n",
          WIFEXITED(status) ? WEXITSTATUS(status) : -1);
  return EXIT_FAILURE;
}
