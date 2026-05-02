FROM ubuntu:22.04

RUN apt-get update && apt-get install -y \
    gcc \
    make \
    libssl-dev \
    openssl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY media-server.c Makefile ./
COPY music/ ./music/

RUN make media-server

# IMPORTANT: run `./gen-certs.sh` on the host BEFORE `docker build` so that
# the host-side client and the in-container servers share the same CA and
# the same server cert/key. We copy the already-generated cert files in.
COPY cert.pem key.pem ca-cert.pem ./

# Expose both the primary and backup ports. The actual port is chosen
# at `docker run` time by passing it as an argument (or via compose).
EXPOSE 4433 4434

# ENTRYPOINT + default CMD lets the caller override the port with
# e.g. `docker run <image> 4434` while keeping `docker run <image>`
# start the primary on 4433.
ENTRYPOINT ["./media-server"]
CMD ["4433"]
