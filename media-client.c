/**
 * @file media-client.c
 * @author Sigfredo Santiago, Jose Castilleja
 * @date May 3, 2026
 * @brief Media client that connects to a media server and plays MP3 audio files 
 * over SSL/TLS. The server and client support listing available
 * files and downloading them. The server and client are designed for fault
 * tolerance. The client attempts to connect to the primary server first. If
 * the connection fails, it automatically retries on the backup.  
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <sys/socket.h>
#include <arpa/inet.h>
#include <netdb.h>
#include <sys/wait.h>
#include <signal.h>
#include <openssl/ssl.h>
#include <openssl/err.h>

#define BUFFER_SIZE 4096

// Reads exactly until '\n' to safely parse headers without eating into binary payloads
int read_line(SSL *ssl, char *buf, int max_len) {
    int i = 0;
    char c;
    while (i < max_len - 1) {
        // Read exactly one byte at a time from the TLS record
        int n = SSL_read(ssl, &c, 1);
        if (n <= 0) return -1; // Connection lost or error
        
        buf[i++] = c;
        if (c == '\n') break;  // Stop immediately once the header line ends
    }
    buf[i] = '\0'; // Null-terminate the string for safe C-string handling
    return i;
}

// Resolves a hostname and establishes a standard TCP connection.
int connect_to_server(const char *hostname, int port) {
    int sockfd;
    struct sockaddr_in server_addr;
    struct hostent *host;

    // Resolve the hostname to an IP address
    host = gethostbyname(hostname);
    if (host == NULL) return -1;

    // Create a TCP/IPv4 socket
    sockfd = socket(AF_INET, SOCK_STREAM, 0);
    if (sockfd < 0) return -1;

    // Configure the server address struct
    memset(&server_addr, 0, sizeof(server_addr));
    server_addr.sin_family = AF_INET;
    server_addr.sin_port = htons(port);
    memcpy(&server_addr.sin_addr.s_addr, host->h_addr, host->h_length);

    // Attempt to open the TCP connection
    if (connect(sockfd, (struct sockaddr *)&server_addr, sizeof(server_addr)) != 0) {
        close(sockfd);
        return -1;
    }
    return sockfd;
}

// Client-side validation to reject directory traversal attempts.
int is_valid_filename(const char *fname) {
    if (strchr(fname, '/') != NULL || strstr(fname, "..") != NULL) {
        return 0;
    }
    return 1;
}

// Prints the available interactive commands to the user.
void print_menu() {
    printf("\nlist           — show available files\n");
    printf("getfile <name> — download to the current directory\n");
    printf("play <name>    — download if not already local, then play\n");
    printf("quit           — disconnect and exit\n\n");
}

int main(int argc, char **argv) {
    // Ensure the user provides the hostname and both ports for failover
    if (argc != 4) {
        fprintf(stderr, "Usage: %s <hostname> <primary_port> <backup_port>\n", argv[0]);
        exit(EXIT_FAILURE);
    }

    const char *hostname = argv[1];
    int primary_port = atoi(argv[2]);
    int backup_port = atoi(argv[3]);

    // Initialize OpenSSL library algorithms and error messages
    SSL_load_error_strings();
    OpenSSL_add_ssl_algorithms();

    // Create a new TLS client context
    SSL_CTX *ctx = SSL_CTX_new(TLS_client_method());
    if (!ctx) {
        ERR_print_errors_fp(stderr);
        exit(EXIT_FAILURE);
    }

    // Load the shared Certificate Authority (CA) to verify the server's identity
    if (SSL_CTX_load_verify_locations(ctx, "ca-cert.pem", NULL) <= 0) {
        fprintf(stderr, "Error loading CA certificate (ca-cert.pem)\n");
        exit(EXIT_FAILURE);
    }

    // Setup Mutual TLS (mTLS): Load the client's certificate and private key so 
    // the server can verify the client's identity. 
    if (access("client-cert.pem", F_OK) == 0 && access("client-key.pem", F_OK) == 0) {
        SSL_CTX_use_certificate_file(ctx, "client-cert.pem", SSL_FILETYPE_PEM);
        SSL_CTX_use_PrivateKey_file(ctx, "client-key.pem", SSL_FILETYPE_PEM);
    } else {
        // Fallback: Use the server's cert/key if dedicated client certs aren't generated yet
        printf("Notice: client-cert.pem not found. Falling back to cert.pem for mutual TLS.\n");
        SSL_CTX_use_certificate_file(ctx, "cert.pem", SSL_FILETYPE_PEM);
        SSL_CTX_use_PrivateKey_file(ctx, "key.pem", SSL_FILETYPE_PEM);
    }

    // --- FAULT TOLERANCE & FAILOVER LOGIC ---
    // First, attempt to connect to the primary server port.
    int sockfd = connect_to_server(hostname, primary_port);
    if (sockfd >= 0) {
        printf("Connected to primary server on port %d\n", primary_port);
    } else {
        // If the primary fails, silently catch the failure and try the backup port.
        printf("Primary server failed. Trying backup on port %d...\n", backup_port);
        sockfd = connect_to_server(hostname, backup_port);
        if (sockfd < 0) {
            fprintf(stderr, "Error: Could not connect to primary or backup server.\n");
            exit(EXIT_FAILURE);
        }
        printf("Connected to backup server on port %d\n", backup_port);
    }

    // Bind the established TCP socket to the OpenSSL object
    SSL *ssl = SSL_new(ctx);
    SSL_set_fd(ssl, sockfd);

    // Execute the TLS Handshake
    if (SSL_connect(ssl) <= 0) {
        ERR_print_errors_fp(stderr);
        exit(EXIT_FAILURE);
    }
    printf("TLS connection established.\n");
    
    // Display interactive commands
    print_menu();

    char input[BUFFER_SIZE];
    
    // --- MAIN INTERACTIVE COMMAND LOOP ---
    while (1) {
        printf("media-client> ");
        if (!fgets(input, sizeof(input), stdin)) break;

        // Strip the trailing newline from user input
        input[strcspn(input, "\r\n")] = '\0';
        if (strlen(input) == 0) continue;

        // Handle 'quit' command
        if (strcmp(input, "quit") == 0) {
            SSL_write(ssl, input, strlen(input));
            break;
        } 
        // Handle 'list' command
        else if (strcmp(input, "list") == 0) {
            SSL_write(ssl, input, strlen(input));
            char line[BUFFER_SIZE];
            
            // Read lines from the server until it sends the "END\n" marker
            while (read_line(ssl, line, sizeof(line)) > 0) {
                if (strcmp(line, "END\n") == 0) break;
                printf("%s", line);
            }
        } 
        // Handle 'getfile' or 'play' commands
        else if (strncmp(input, "getfile ", 8) == 0 || strncmp(input, "play ", 5) == 0) {
            int is_play = (strncmp(input, "play ", 5) == 0);
            
            // Extract the filename by skipping the command text
            char *fname = is_play ? input + 5 : input + 8;

            // 1. Client-side path traversal validation
            if (!is_valid_filename(fname)) {
                printf("Error: Filename cannot contain '..' or '/'\n");
                continue;
            }

            int file_ready = 0;

            // If the user wants to play a file that is ALREADY downloaded, skip the download phase
            if (is_play && access(fname, F_OK) == 0) {
                file_ready = 1;
            } else {
                // Request the file from the server
                char cmd[BUFFER_SIZE + 16];
                snprintf(cmd, sizeof(cmd), "getfile %s", fname);
                SSL_write(ssl, cmd, strlen(cmd));

                // Read the server's response header
                char line[BUFFER_SIZE];
                if (read_line(ssl, line, sizeof(line)) <= 0) {
                    printf("Connection lost.\n");
                    break;
                }

                // If the server acknowledges the file, it will send a FILESIZE header
                if (strncmp(line, "FILESIZE ", 9) == 0) {
                    long size = atol(line + 9); // Parse the exact byte count expected
                    
                    // Open a local file to write the binary data into
                    FILE *f = fopen(fname, "wb");
                    if (!f) {
                        fprintf(stderr, "Failed to open local file '%s'. Draining socket buffer.\n", fname);
                    }

                    long remaining = size;
                    char buf[BUFFER_SIZE];
                    int conn_lost = 0;
                    
                    // Read exactly 'size' bytes in chunks to handle the binary payload
                    while (remaining > 0) {
                        // Prevent reading past the file size into the next potential message
                        int to_read = (int)(remaining > (long)sizeof(buf) ? (long)sizeof(buf) : remaining);
                        int n = SSL_read(ssl, buf, to_read);
                        
                        if (n <= 0) {
                            printf("\nConnection lost during download.\n");
                            conn_lost = 1;
                            break;
                        }
                        // Write the chunk to disk
                        if (f) fwrite(buf, 1, n, f);
                        remaining -= n; // Decrement the remaining byte tracker
                    }
                    
                    if (f) fclose(f);
                    if (conn_lost) break;
                    
                    if (remaining == 0) {
                        printf("Downloaded %s (%ld bytes)\n", fname, size);
                        file_ready = 1; // Mark as ready for playback
                    }
                } else {
                    // If the header wasn't FILESIZE, it was an error message from the server
                    printf("Server: %s", line);
                }
            }

            // --- MEDIA PLAYBACK LOGIC ---
            if (is_play && file_ready) {
                // Fork a new process to run the mpg123 player asynchronously
                pid_t pid = fork();
                
                if (pid == 0) {
                    // CHILD PROCESS: 
                    // Reset SIGINT (Ctrl+C) to default behavior so the user can kill 
                    // the audio player without killing the entire client application.
                    signal(SIGINT, SIG_DFL);
                    
                    // Replace the child process image with mpg123
                    execlp("mpg123", "mpg123", fname, NULL);
                    
                    // If execlp returns, it means the mpg123 command was not found
                    fprintf(stderr, "Failed to execute mpg123. Is it installed?\n");
                    exit(EXIT_FAILURE);
                } else if (pid > 0) {
                    // PARENT PROCESS: 
                    // Ignore SIGINT so pressing Ctrl+C doesn't crash the client CLI 
                    // while the child process (mpg123) is running.
                    void (*old_handler)(int) = signal(SIGINT, SIG_IGN);
                    
                    // Wait for the mpg123 player to finish (or be killed by the user)
                    waitpid(pid, NULL, 0);
                    
                    // Restore original SIGINT behavior after the child finishes
                    signal(SIGINT, old_handler);
                } else {
                    perror("fork failed");
                }
            }
        } else {
            // Forward unknown commands to the server to receive the appropriate RPCERR
            SSL_write(ssl, input, strlen(input));
            char line[BUFFER_SIZE];
            if (read_line(ssl, line, sizeof(line)) > 0) {
                printf("Server: %s", line);
            }
        }
    }

    // Clean up the SSL connection and free resources
    SSL_shutdown(ssl);
    SSL_free(ssl);
    close(sockfd);
    SSL_CTX_free(ctx);

    return 0;
}//EOF
