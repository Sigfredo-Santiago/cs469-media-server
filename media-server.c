/**
 * @file media-server.c
 * @author Sigfredo Santiago, Jose Castilleja
 * @date May 3, 2026
 * @brief Media server that stores MP3 audio files and serves them to
 *        authenticated clients over SSL/TLS. Supports listing available
 *        files and downloading them. Forks a new process for each client
 *        connection so multiple clients can be handled at the same time.
 *        Designed to run as two replicated instances for fault tolerance.
 */

#include <fcntl.h>
#include <stdio.h>
#include <errno.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <dirent.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <arpa/inet.h>
#include <sys/socket.h>
#include <openssl/ssl.h>
#include <openssl/err.h>

#define BUFFER_SIZE       4096
#define DEFAULT_PORT      4433
#define MUSIC_DIR         "music"
#define CERTIFICATE_FILE  "cert.pem"
#define KEY_FILE          "key.pem"
#define CA_FILE           "ca-cert.pem"

// rpc error codes
#define ERR_INVALID_OP    1
#define ERR_TOO_FEW       2
#define ERR_TOO_MANY      3

// clean up zombie child processes
void sigchld_handler(int sig) {
  (void)sig;
  while (waitpid(-1, NULL, WNOHANG) > 0);
}

int create_socket(unsigned int port) {
  int    s;
  struct sockaddr_in addr;

  addr.sin_family = AF_INET;
  addr.sin_port = htons(port);
  addr.sin_addr.s_addr = htonl(INADDR_ANY);

  s = socket(AF_INET, SOCK_STREAM, 0);
  if (s < 0) {
    fprintf(stderr, "Server: Unable to create socket: %s\n", strerror(errno));
    exit(EXIT_FAILURE);
  }

  if (setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &(int){1}, sizeof(int)) < 0)
    fprintf(stderr, "Server: setsockopt failed: %s\n", strerror(errno));

  if (bind(s, (struct sockaddr*)&addr, sizeof(addr)) < 0) {
    fprintf(stderr, "Server: Unable to bind to socket: %s\n", strerror(errno));
    exit(EXIT_FAILURE);
  }

  if (listen(s, 5) < 0) {
    fprintf(stderr, "Server: Unable to listen: %s\n", strerror(errno));
    exit(EXIT_FAILURE);
  }

  printf("Server: Listening on TCP port %u\n", port);
  return s;
}

// send the list of mp3 files in the music directory
void handle_list(SSL *ssl) {
  DIR *dir;
  struct dirent *entry;
  char line[BUFFER_SIZE];
  int count = 0;

  dir = opendir(MUSIC_DIR);
  if (dir == NULL) {
    snprintf(line, BUFFER_SIZE, "FILEERR %d\n", errno);
    SSL_write(ssl, line, strlen(line));
    return;
  }

  // collect all .mp3 filenames into one buffer so the client gets a
  // single, well-framed response (avoids TLS record boundary surprises)
  char listing[BUFFER_SIZE * 8];
  size_t off = 0;
  listing[0] = '\0';

  while ((entry = readdir(dir)) != NULL) {
    int len = strlen(entry->d_name);
    if (len > 4 && strcmp(entry->d_name + len - 4, ".mp3") == 0) {
      int n = snprintf(listing + off, sizeof(listing) - off, "%s\n", entry->d_name);
      if (n < 0 || (size_t)n >= sizeof(listing) - off) break;
      off += n;
      count++;
    }
  }
  closedir(dir);

  if (count == 0) {
    snprintf(listing + off, sizeof(listing) - off, "NO_FILES\n");
  }

  // END marker terminates the listing on the client side
  off = strlen(listing);
  snprintf(listing + off, sizeof(listing) - off, "END\n");

  SSL_write(ssl, listing, strlen(listing));
  printf("Server: Sent listing of %d file(s)\n", count);
}

// send a file to the client
void handle_getfile(SSL *ssl, const char *fname) {
  char filepath[BUFFER_SIZE];
  char buffer[BUFFER_SIZE];
  char reply[BUFFER_SIZE];
  struct stat st;

  // reject path traversal: no '/' or '..' allowed in the requested name
  if (strchr(fname, '/') != NULL || strstr(fname, "..") != NULL || fname[0] == '\0') {
    snprintf(reply, BUFFER_SIZE, "FILEERR %d\n", EACCES);
    SSL_write(ssl, reply, strlen(reply));
    printf("Server: Rejected unsafe filename \"%s\"\n", fname);
    return;
  }

  snprintf(filepath, BUFFER_SIZE, "%s/%s", MUSIC_DIR, fname);

  // check if the file exists and get its size
  if (stat(filepath, &st) < 0) {
    int err = errno;
    snprintf(reply, BUFFER_SIZE, "FILEERR %d\n", err);
    SSL_write(ssl, reply, strlen(reply));
    printf("Server: File \"%s\" not found: %s\n", fname, strerror(err));
    return;
  }

  if (S_ISDIR(st.st_mode)) {
    snprintf(reply, BUFFER_SIZE, "FILEERR %d\n", EISDIR);
    SSL_write(ssl, reply, strlen(reply));
    return;
  }

  int fd = open(filepath, O_RDONLY);
  if (fd < 0) {
    int err = errno;
    snprintf(reply, BUFFER_SIZE, "FILEERR %d\n", err);
    SSL_write(ssl, reply, strlen(reply));
    printf("Server: Could not open \"%s\": %s\n", fname, strerror(err));
    return;
  }

  // send a newline-terminated FILESIZE header so the client can
  // read exactly the header (up to '\n') and then switch to
  // reading the announced number of raw file bytes
  snprintf(reply, BUFFER_SIZE, "FILESIZE %ld\n", (long)st.st_size);
  SSL_write(ssl, reply, strlen(reply));
  printf("Server: Sending \"%s\" (%ld bytes)\n", fname, (long)st.st_size);

  // send file contents in chunks
  int nbytes;
  while ((nbytes = read(fd, buffer, BUFFER_SIZE)) > 0) {
    SSL_write(ssl, buffer, nbytes);
  }

  close(fd);
  printf("Server: Finished sending \"%s\"\n", fname);
}

// handle one client session -- runs in a forked child process
void handle_client(SSL *ssl, const char *client_addr) {
  char buffer[BUFFER_SIZE];

  printf("Server: Client (%s) authenticated and connected\n", client_addr);

  // keep handling commands until the client disconnects
  while (1) {
    memset(buffer, 0, BUFFER_SIZE);
    int nbytes = SSL_read(ssl, buffer, BUFFER_SIZE - 1);
    if (nbytes <= 0) break;

    printf("Server: Received from client (%s): \"%s\"\n", client_addr, buffer);

    char op[BUFFER_SIZE];
    char arg[BUFFER_SIZE];
    char extra[BUFFER_SIZE];
    int parsed = sscanf(buffer, "%4095s %4095s %4095s", op, arg, extra);

    if (parsed < 1) continue;

    if (strcmp(op, "list") == 0) {
      if (parsed > 1) {
        char reply[BUFFER_SIZE];
        snprintf(reply, BUFFER_SIZE, "RPCERR %d\n", ERR_TOO_MANY);
        SSL_write(ssl, reply, strlen(reply));
      } else {
        handle_list(ssl);
      }
    } else if (strcmp(op, "getfile") == 0) {
      if (parsed < 2) {
        char reply[BUFFER_SIZE];
        snprintf(reply, BUFFER_SIZE, "RPCERR %d\n", ERR_TOO_FEW);
        SSL_write(ssl, reply, strlen(reply));
      } else if (parsed > 2) {
        char reply[BUFFER_SIZE];
        snprintf(reply, BUFFER_SIZE, "RPCERR %d\n", ERR_TOO_MANY);
        SSL_write(ssl, reply, strlen(reply));
      } else {
        handle_getfile(ssl, arg);
      }
    } else if (strcmp(op, "quit") == 0) {
      printf("Server: Client (%s) requested disconnect\n", client_addr);
      break;
    } else {
      char reply[BUFFER_SIZE];
      snprintf(reply, BUFFER_SIZE, "RPCERR %d\n", ERR_INVALID_OP);
      SSL_write(ssl, reply, strlen(reply));
    }
  }

  printf("Server: Done with client (%s)\n", client_addr);
}

int main(int argc, char **argv) {
  SSL_CTX*     ssl_ctx;
  unsigned int sockfd;
  unsigned int port;

  signal(SIGPIPE, SIG_IGN);
  signal(SIGCHLD, sigchld_handler);

  // set up SSL
  SSL_load_error_strings();
  OpenSSL_add_ssl_algorithms();

  const SSL_METHOD *method = TLS_server_method();
  ssl_ctx = SSL_CTX_new(method);
  if (ssl_ctx == NULL) {
    fprintf(stderr, "Server: Cannot create SSL context\n");
    ERR_print_errors_fp(stderr);
    exit(EXIT_FAILURE);
  }

  SSL_CTX_set_ecdh_auto(ssl_ctx, 1);

  // load server certificate and key
  if (SSL_CTX_use_certificate_file(ssl_ctx, CERTIFICATE_FILE, SSL_FILETYPE_PEM) <= 0) {
    fprintf(stderr, "Server: Cannot load certificate\n");
    ERR_print_errors_fp(stderr);
    exit(EXIT_FAILURE);
  }
  if (SSL_CTX_use_PrivateKey_file(ssl_ctx, KEY_FILE, SSL_FILETYPE_PEM) <= 0) {
    fprintf(stderr, "Server: Cannot load private key\n");
    ERR_print_errors_fp(stderr);
    exit(EXIT_FAILURE);
  }

  // require client certificate for authentication
  if (SSL_CTX_load_verify_locations(ssl_ctx, CA_FILE, NULL) <= 0) {
    fprintf(stderr, "Server: Cannot load CA certificate\n");
    ERR_print_errors_fp(stderr);
    exit(EXIT_FAILURE);
  }
  SSL_CTX_set_verify(ssl_ctx, SSL_VERIFY_PEER | SSL_VERIFY_FAIL_IF_NO_PEER_CERT, NULL);

  // grab port from command line or use default
  switch(argc) {
  case 1:
    port = DEFAULT_PORT;
    break;
  case 2:
    port = atoi(argv[1]);
    break;
  default:
    fprintf(stderr, "Usage: media-server <port>\n");
    exit(EXIT_FAILURE);
  }

  sockfd = create_socket(port);

  printf("Server: Ready to accept connections (PID %d)\n", getpid());

  while (1) {
    struct sockaddr_in addr;
    unsigned int len = sizeof(addr);
    char client_addr[INET_ADDRSTRLEN];

    int clientfd = accept(sockfd, (struct sockaddr*)&addr, &len);
    if (clientfd < 0) {
      fprintf(stderr, "Server: Accept failed: %s\n", strerror(errno));
      continue;
    }

    inet_ntop(AF_INET, &addr.sin_addr, client_addr, INET_ADDRSTRLEN);
    printf("Server: TCP connection from %s\n", client_addr);

    // fork a child to handle this client
    pid_t pid = fork();
    if (pid < 0) {
      fprintf(stderr, "Server: Fork failed: %s\n", strerror(errno));
      close(clientfd);
      continue;
    }

    if (pid == 0) {
      // child process -- handle the client
      close(sockfd);

      SSL *ssl = SSL_new(ssl_ctx);
      SSL_set_fd(ssl, clientfd);

      if (SSL_accept(ssl) <= 0) {
        fprintf(stderr, "Server: SSL handshake failed (client may not have a valid certificate)\n");
        ERR_print_errors_fp(stderr);
      } else {
        printf("Server: SSL session established with %s\n", client_addr);
        handle_client(ssl, client_addr);
      }

      SSL_free(ssl);
      close(clientfd);
      exit(0);
    }

    // parent -- close the client socket and go back to accepting
    close(clientfd);
  }

  SSL_CTX_free(ssl_ctx);
  EVP_cleanup();
  close(sockfd);

  return EXIT_SUCCESS;
}
