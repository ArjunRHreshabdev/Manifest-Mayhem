FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    python3 \
    python3-pip \
    sudo \
    unzip \
    sqlite3 \
    && rm -rf /var/lib/apt/lists/*

# Create builder user
RUN useradd -m builder

# Setup flags
RUN echo "ctf{manifest_execution_success}" > /home/builder/user.txt && \
    chown builder:builder /home/builder/user.txt && \
    chmod 644 /home/builder/user.txt

RUN echo "ctf{trusting_metadata_is_dangerous}" > /root/root.txt && \
    chmod 600 /root/root.txt

# Setup restore helper and sudo rule
COPY usr_local_bin/restore-helper /usr/local/bin/restore-helper
RUN chmod 755 /usr/local/bin/restore-helper && \
    chown root:root /usr/local/bin/restore-helper

RUN echo "builder ALL=(root) NOPASSWD: /usr/local/bin/restore-helper" > /etc/sudoers.d/builder && \
    chmod 440 /etc/sudoers.d/builder

# Setup opt directory for config
RUN mkdir -p /opt/backup-center/config && \
    chown -R builder:builder /opt/backup-center

# Setup application directory
WORKDIR /app
COPY requirements.txt .
RUN pip3 install -r requirements.txt

# Create application directories and copy code
COPY app /app
RUN mkdir -p /app/uploads && \
    chown -R builder:builder /app

# Expose port and run as builder user
USER builder
EXPOSE 5000

CMD ["python3", "-m", "flask", "run", "--host=0.0.0.0"]
