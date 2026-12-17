# The judge image of tig_job_scheduling: Rust nightly-2025-02-10 (TIG's), TIG's monorepo at ae569dc, the runner's and the judge's crates
# vendored and built (the judge binary from judge.main.rs included), so a judge installs and builds nothing when it starts.
# Published as ghcr.io/c3-research/judge-tig-job-scheduling:<hash of this folder>, the image evaluator.yaml names
# (src/c3_swarms/judge_images.py builds and pushes it; CI only checks that it builds).
FROM python:3.12-slim-bookworm

RUN apt-get update -qq \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends curl ca-certificates git build-essential pkg-config \
 && rm -rf /var/lib/apt/lists/*

RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
    | CARGO_HOME=/usr/local/cargo RUSTUP_HOME=/usr/local/rustup sh -s -- -y --profile minimal --default-toolchain nightly-2025-02-10 --no-modify-path \
 && ln -s /usr/local/rustup/toolchains/nightly-2025-02-10-x86_64-unknown-linux-gnu /opt/rust \
 && /opt/rust/bin/cargo --version

RUN mkdir -p /opt/tig && git -C /opt/tig init -q monorepo \
 && git -C /opt/tig/monorepo fetch -q --depth 1 https://github.com/tig-foundation/tig-monorepo.git ae569dcb7efb04b6f071f4e3e8828a2db84dcffd \
 && git -C /opt/tig/monorepo checkout -q FETCH_HEAD && rm -rf /opt/tig/monorepo/.git

COPY runner.Cargo.toml /opt/tig/runner/Cargo.toml
COPY runner.main.rs /opt/tig/runner/src/main.rs
COPY runner.solver.mod.rs /opt/tig/runner/src/solver/mod.rs
COPY judge.Cargo.toml /opt/tig/judge/Cargo.toml
COPY judge.main.rs /opt/tig/judge/src/main.rs
COPY vendor-config.toml /opt/tig/vendor-config.toml

RUN cd /opt/tig/runner && CARGO_HOME=/usr/local/cargo /opt/rust/bin/cargo generate-lockfile \
 && cd /opt/tig/judge && CARGO_HOME=/usr/local/cargo /opt/rust/bin/cargo generate-lockfile \
 && cd /opt/tig/runner && CARGO_HOME=/usr/local/cargo /opt/rust/bin/cargo vendor -q --versioned-dirs -s /opt/tig/judge/Cargo.toml /opt/tig/vendor \
 && mkdir -p /opt/tig/runner/.cargo /opt/tig/judge/.cargo \
 && cp /opt/tig/vendor-config.toml /opt/tig/runner/.cargo/config.toml && cp /opt/tig/vendor-config.toml /opt/tig/judge/.cargo/config.toml \
 && rm -rf /usr/local/cargo/registry

RUN cd /opt/tig/runner && CARGO_HOME=/tmp/ch PATH=/opt/rust/bin:$PATH cargo build --release --offline --locked \
 && cd /opt/tig/judge && CARGO_HOME=/tmp/ch PATH=/opt/rust/bin:$PATH cargo build --release --offline --locked \
 && rm -rf /tmp/ch \
 && chmod -R a+rX /opt/tig /usr/local/rustup \
 && du -sh /opt/tig/runner/target /opt/tig/judge/target /opt/tig/vendor
