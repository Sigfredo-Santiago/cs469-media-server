CC        := gcc
CFLAGS    := -O2 -Wall -Wextra
SSL_FLAGS := -lssl -lcrypto

.PHONY: all clean certs

all: media-server media-client playaudio

media-server: media-server.c
	$(CC) $(CFLAGS) -o media-server media-server.c $(SSL_FLAGS)

media-client: media-client.c
	$(CC) $(CFLAGS) -o media-client media-client.c $(SSL_FLAGS)

playaudio: playaudio.c
	$(CC) $(CFLAGS) -o playaudio playaudio.c

certs:
	./gen-certs.sh

clean:
	rm -f media-server media-client playaudio
